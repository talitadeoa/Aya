"""Model router: effort -> model slot, provider fallback, usage accounting.

Routing rules (cheapest that can do the job):
  effort low  -> `economical` model
  effort high -> `main` model
  effort xhigh-> `complex` model
  medium      -> `main`, except pure small talk/classification calls that pass
                 `kind="classify"` and use `classifier`
A provider that is unconfigured or auth-fails falls through to the next
available provider in PREFERENCE, and the run records which one served it.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from ..events import EventBus
from ..models import now_iso
from .providers import (
    PROVIDER_SPECS,
    LLMRequest,
    LLMResult,
    Provider,
    ProviderUnavailable,
    build_providers,
)

log = logging.getLogger("aya.llm.router")

# Order used when the configured provider is unavailable.
PREFERENCE = [
    "anthropic", "openai", "google", "openrouter",
    "commandcode", "opencode", "deepseek", "opendesign", "ollama",
]


@dataclass
class Route:
    provider: str
    model: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


class ModelRouter:
    def __init__(self, secrets, settings, db, bus: EventBus):
        self.secrets = secrets
        self.settings = settings
        self.db = db
        self.bus = bus
        self.providers: dict[str, Provider] = build_providers(secrets, settings)

    # ------------------------------------------------------------ routing

    def slot_for(self, effort: str, kind: str = "chat") -> str:
        if kind in ("classify", "extract"):
            return "classifier"
        if effort == "low":
            return "economical"
        if effort == "xhigh":
            return "complex"
        if effort == "high":
            return "main"
        return "main"

    def model_string(self, effort: str, kind: str = "chat") -> str:
        models = self.settings.get("models", {})
        slot = self.slot_for(effort, kind)
        value = models.get(slot) or models.get("main") or "anthropic:claude-opus-5-5"
        if ":" not in value:
            value = f"anthropic:{value}"
        return value

    def parse(self, model_string: str) -> Route:
        provider, _, model = model_string.partition(":")
        if not model:
            provider, model = "anthropic", model_string
        return Route(provider or "anthropic", model)

    async def candidates(self, effort: str, kind: str = "chat") -> list[Route]:
        primary = self.parse(self.model_string(effort, kind))
        routes = [primary]
        for name in PREFERENCE:
            if name == primary.provider:
                continue
            spec = PROVIDER_SPECS.get(name)
            if spec and spec.fallback_model:
                routes.append(Route(name, spec.fallback_model))
        available = []
        for route in routes:
            provider = self.providers.get(route.provider)
            if provider and await provider.is_configured():
                available.append(route)
        return available

    # ------------------------------------------------------------ streaming

    async def stream(
        self,
        *,
        effort: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        kind: str = "chat",
        max_tokens: int | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
        on_route=None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream events from the first usable provider; falls back on failure.

        Before any text has been emitted, a provider error silently retries the
        next candidate. After output has begun, the error surfaces.
        """
        routes = await self.candidates(effort, kind)
        if not routes:
            yield {"type": "error", "error": "No LLM provider configured. Add an API key in Settings."}
            return
        mt = max_tokens or int(self.settings.get("agent_max_tokens" if tools else "chat_max_tokens") or 16000)
        server_fallbacks = bool(self.settings.get("server_fallbacks", True))
        last_error: Exception | None = None
        for route in routes:
            provider = self.providers[route.provider]
            req = LLMRequest(
                model=route.model,
                system=system,
                messages=messages,
                tools=tools or [],
                effort=effort,
                max_tokens=mt,
                server_fallbacks=server_fallbacks,
            )
            if on_route:
                await on_route(route)
            emitted = False
            try:
                async for event in provider.complete(req):
                    if event["type"] in ("text", "tool_use"):
                        emitted = True
                    if event["type"] == "done":
                        result: LLMResult = event["result"]
                        await self.record_usage(result, run_id=run_id, session_id=session_id, kind=kind)
                    yield event
                return
            except ProviderUnavailable as exc:
                last_error = exc
                log.warning("provider %s unavailable: %s", route.provider, exc)
                if emitted:
                    yield {"type": "error", "error": str(exc)}
                    return
                continue
            except Exception as exc:  # network / API errors
                last_error = exc
                log.exception("provider %s failed", route.provider)
                if emitted:
                    yield {"type": "error", "error": str(exc)}
                    return
                continue
        yield {"type": "error", "error": f"All providers failed: {last_error}"}

    async def complete_text(
        self,
        *,
        prompt: str,
        system: str,
        effort: str = "low",
        kind: str = "classify",
        max_tokens: int = 2000,
        run_id: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """One-shot helper for features that need a small LLM judgement."""
        parts: list[str] = []
        async for event in self.stream(
            effort=effort,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            kind=kind,
            max_tokens=max_tokens,
            run_id=run_id,
            session_id=session_id,
        ):
            if event["type"] == "text":
                parts.append(event["text"])
        return "".join(parts).strip()

    # ------------------------------------------------------------ usage

    async def record_usage(self, result: LLMResult, *, run_id=None, session_id=None, kind="chat") -> None:
        if not result.provider or result.provider == "mock":
            return
        await self.db.execute(
            "INSERT INTO usage_events(run_id, session_id, provider, model, input_tokens, output_tokens,"
            " cache_read_tokens, cache_write_tokens, cost_usd, latency_ms, kind, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                run_id,
                session_id,
                result.provider,
                result.model,
                result.input_tokens,
                result.output_tokens,
                result.cache_read_tokens,
                result.cache_write_tokens,
                result.cost_usd,
                result.latency_ms,
                kind,
                now_iso(),
            ),
        )
        self.bus.publish(
            "usage.updated",
            {
                "provider": result.provider,
                "model": result.model,
                "cost_usd": result.cost_usd,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            },
        )
