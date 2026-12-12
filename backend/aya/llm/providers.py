"""Provider abstraction. `Provider.complete()` yields stream events.

Event shapes (dicts):
  {"type":"text","text":str}
  {"type":"thinking","text":str}
  {"type":"tool_use","id":str,"name":str,"input":dict}
  {"type":"done","stop_reason":str,"content":[blocks...],"usage":{...}}

`content` on done is a list of assistant content blocks in each provider's
native message format, ready to append to history (Anthropic content blocks,
OpenAI dicts, ...). The runtime persists provider-native history via
`Provider.dump_history` / `load_history`.

Adapters must be resilient: a provider that is unconfigured raises
`ProviderUnavailable` so the router can fall back without failing a run.
"""

from __future__ import annotations

import abc
import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import pricing

log = logging.getLogger("aya.llm.providers")


class ProviderUnavailable(RuntimeError):
    pass


@dataclass
class LLMResult:
    text: str = ""
    thinking: str = ""
    content: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = "end_turn"
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    model: str = ""
    provider: str = ""
    refused: bool = False


@dataclass
class LLMRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    effort: str = "medium"
    max_tokens: int = 16000
    server_fallbacks: bool = True


class Provider(abc.ABC):
    name: str = "base"

    def __init__(self, secrets, settings):
        self.secrets = secrets
        self.settings = settings

    async def is_configured(self) -> bool:
        return False

    async def _key(self) -> str | None:
        return None

    @abc.abstractmethod
    async def complete(self, req: LLMRequest) -> AsyncIterator[dict[str, Any]]:
        raise NotImplementedError
        yield {}  # pragma: no cover

    async def verify_key(self) -> tuple[bool, str]:
        """Free credential check (models endpoint, no tokens spent)."""
        return await self.is_configured(), "configured"

    async def list_models(self) -> list[str]:
        """Model ids this account can use. Cheap (models endpoint, no tokens)."""
        spec = PROVIDER_SPECS.get(self.name)
        return [model for model, _ in spec.tiers.items()] if spec else []

    # History is kept provider-native; the runtime stores a JSON list.
    def initial_history(self) -> list[dict[str, Any]]:
        return []

    def user_turn(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def dump_turn(self, turn: dict[str, Any]) -> dict[str, Any]:
        return {"role": turn["role"], "content": turn["content"]}

    def load_turn(self, stored: dict[str, Any]) -> dict[str, Any] | None:
        return {"role": stored["role"], "content": stored["content"]}

    def estimate_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)


# ------------------------------------------------------------------ Anthropic

class AnthropicProvider(Provider):
    name = "anthropic"

    async def is_configured(self) -> bool:
        return bool(await self._key()) or _has_oauth_profile()

    async def _key(self) -> str | None:
        return await self.secrets.get("ANTHROPIC_API_KEY")

    async def _client(self):
        import anthropic

        kwargs: dict[str, Any] = {"max_retries": 2}
        key = await self._key()
        if key:
            kwargs["api_key"] = key
        elif not _has_oauth_profile():
            raise ProviderUnavailable("No Anthropic credentials configured")
        base = self.settings.get("provider_base_urls", {}).get("anthropic")
        if base:
            kwargs["base_url"] = base
        return anthropic.AsyncAnthropic(**kwargs)

    async def verify_key(self) -> tuple[bool, str]:
        import anthropic

        try:
            await self._key()
        except ProviderUnavailable as exc:
            return False, str(exc)
        key = await self._key()
        if not key and not _has_oauth_profile():
            return False, "no credentials"
        try:
            client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
            await client.models.list(limit=1)
            await client.close()
            return True, "ok"
        except anthropic.AuthenticationError:
            return False, "invalid API key"
        except anthropic.PermissionDeniedError:
            return True, "key valid (limited permissions)"
        except anthropic.APIConnectionError as exc:
            return False, f"connection error: {exc}"
        except Exception as exc:
            return False, str(exc)[:160]

    async def list_models(self) -> list[str]:
        """Active models for this key; empty list means "use the static catalog"."""
        try:
            from anthropic import AsyncAnthropic

            key = await self._key()
            client = AsyncAnthropic(api_key=key) if key else AsyncAnthropic()
        except Exception:
            return []
        try:
            ids: list[str] = []
            page = await client.models.list(limit=1000)
            for model in page.data:
                lifecycle = getattr(model, "lifecycle", None) or "active"
                if lifecycle == "active":
                    ids.append(model.id)
            return ids
        except Exception as exc:
            log.info("anthropic model list failed: %s", exc)
            return []
        finally:
            try:
                await client.close()
            except Exception:
                pass

    @staticmethod
    def _thinking_params(model: str, effort: str) -> dict[str, Any]:
        if model.startswith(("claude-fable-5-2", "claude-fable-5-1", "claude-fable-5")):
            return {}
        if "haiku-4-5" in model or "sonnet-4-5" in model:
            return {"thinking": {"type": "enabled", "budget_tokens": 4096}}
        return {"thinking": {"type": "adaptive", "display": "summarized"}}

    async def complete(self, req: LLMRequest) -> AsyncIterator[dict[str, Any]]:
        client = await self._client()
        started = time.monotonic()
        params: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "system": req.system,
            "messages": req.messages,
            "cache_control": {"type": "ephemeral"},
        }
        params.update(self._thinking_params(req.model, req.effort))
        if req.tools:
            params["tools"] = req.tools
        fallbacks = (
            req.server_fallbacks
            and req.model in ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
        )
        if fallbacks:
            params["betas"] = ["server-side-fallback-2026-07-01"]
            params["fallbacks"] = "default"
        # effort: high/xhigh run internal to thinking; pass through when supported.
        effort = {"low": "low", "medium": "medium", "high": "high", "xhigh": "max"}.get(req.effort, "high")
        output_config: dict[str, Any] = {}
        if req.effort in ("low", "medium", "high", "xhigh"):
            output_config["effort"] = effort
        if output_config:
            params["output_config"] = output_config

        result = LLMResult(provider="anthropic", model=req.model)
        blocks_started: dict[int, dict[str, Any]] = {}
        try:
            create = client.beta.messages.stream if fallbacks else client.messages.stream
            async with create(**params) as stream:
                async for event in stream:
                    etype = getattr(event, "type", None)
                    if etype == "content_block_start":
                        block = event.content_block
                        if block.type == "tool_use":
                            blocks_started[event.index] = {
                                "type": "tool_use",
                                "name": block.name,
                                "id": block.id,
                                "_input": "",
                            }
                            yield {"type": "tool_start", "id": block.id, "name": block.name}
                        elif block.type == "text":
                            blocks_started[event.index] = {"type": "text", "_text": ""}
                    elif etype == "content_block_delta":
                        delta = event.delta
                        if delta.type == "text_delta":
                            blocks_started.setdefault(event.index, {"type": "text", "_text": ""})
                            blocks_started[event.index]["_text"] += delta.text
                            result.text += delta.text
                            yield {"type": "text", "text": delta.text}
                        elif delta.type == "thinking_delta":
                            result.thinking += delta.thinking
                            yield {"type": "thinking", "text": delta.thinking}
                        elif delta.type == "input_json_delta":
                            entry = blocks_started.get(event.index)
                            if entry is not None:
                                entry["_input"] += delta.partial_json
                    elif etype == "message_delta":
                        if getattr(event, "delta", None) and event.delta.stop_reason:
                            result.stop_reason = event.delta.stop_reason
                        if getattr(event, "usage", None):
                            u = event.usage
                            result.output_tokens = getattr(u, "output_tokens", result.output_tokens) or 0
                final = await stream.get_final_message()
        except Exception as exc:
            err = str(exc)
            if "api_key" in err.lower() or "authentication" in err.lower():
                raise ProviderUnavailable(err) from exc
            raise
        usage = getattr(final, "usage", None)
        result.input_tokens = getattr(usage, "input_tokens", 0) or 0
        result.output_tokens = getattr(usage, "output_tokens", result.output_tokens) or 0
        result.cache_read_tokens = getattr(usage, "cache_read_input_tokens", 0) or 0
        result.cache_write_tokens = getattr(usage, "cache_creation_input_tokens", 0) or 0
        result.cost_usd = pricing.cost_usd(
            "anthropic",
            req.model,
            result.input_tokens,
            result.output_tokens,
            result.cache_read_tokens,
            result.cache_write_tokens,
        )
        result.latency_ms = int((time.monotonic() - started) * 1000)
        result.refused = result.stop_reason == "refusal"
        result.content = _anthropic_content(final.content)
        for block in result.content:
            if block.get("type") == "tool_use":
                yield {"type": "tool_use", "id": block["id"], "name": block["name"], "input": block.get("input", {})}
        yield {"type": "done", "result": result}
        await client.close()

    def initial_history(self) -> list[dict[str, Any]]:
        return []

    def user_turn(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": [{"type": "text", "text": text}]}

    def dump_turn(self, turn: dict[str, Any]) -> dict[str, Any]:
        return {"role": turn["role"], "content": turn["content"]}

    def load_turn(self, stored: dict[str, Any]) -> dict[str, Any] | None:
        return {"role": stored["role"], "content": stored["content"]}


def _anthropic_content(content) -> list[dict[str, Any]]:
    blocks = []
    for b in content:
        if b.type == "text":
            blocks.append({"type": "text", "text": b.text})
        elif b.type == "thinking":
            blocks.append({"type": "thinking", "thinking": b.thinking, "signature": getattr(b, "signature", "")})
        elif b.type == "tool_use":
            blocks.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
    return blocks


# ------------------------------------------------------------------ OpenAI-compatible

class OpenAICompatProvider(Provider):
    """Works for OpenAI, OpenRouter, Groq, Ollama (any OpenAI-compatible API)."""

    def __init__(self, secrets, settings, name: str, base_url: str, secret_names: list[str]):
        super().__init__(secrets, settings)
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.secret_names = secret_names

    async def is_configured(self) -> bool:
        if self.name == "ollama":
            return True
        return bool(await self._key())

    async def _key(self) -> str | None:
        for n in self.secret_names:
            v = await self.secrets.get(n)
            if v:
                return v
        return None

    async def verify_key(self) -> tuple[bool, str]:
        if self.name == "ollama":
            return True, "local"
        key = await self._key()
        if not key:
            return False, "no API key"
        base = self.settings.get("provider_base_urls", {}).get(self.name) or self.base_url
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
            if resp.status_code == 200:
                return True, "ok"
            if resp.status_code in (401, 403):
                return False, "invalid API key"
            return False, f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            return False, f"connection error: {exc}"

    async def list_models(self) -> list[str]:
        """`/models` for this account. Empty list means "use the static catalog"."""
        key = await self._key()
        if not key and self.name != "ollama":
            return []
        base = self.settings.get("provider_base_urls", {}).get(self.name) or self.base_url
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f"{base}/models", headers=headers)
            if resp.status_code != 200:
                return []
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            return []
        rows = payload.get("data") if isinstance(payload, dict) else None
        if rows is None and isinstance(payload, list):
            rows = payload
        ids: list[str] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            model_id = row.get("id") or row.get("name") or row.get("model")
            if not model_id or not isinstance(model_id, str):
                continue
            # Ollama marks chat models' capability; everything else is an embedding.
            if row.get("enabled") is False:
                continue
            ids.append(model_id)
        return sorted(set(ids), key=str.lower)

    @staticmethod
    def _tool_schema(tool: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
            },
        }

    def _messages(self, req: LLMRequest) -> list[dict[str, Any]]:
        out = [{"role": "system", "content": req.system}]
        for m in req.messages:
            role = m["role"]
            content = m["content"]
            if isinstance(content, list):
                parts = []
                for b in content:
                    if b.get("type") == "text":
                        parts.append(b["text"])
                    elif b.get("type") == "tool_result":
                        c = b.get("content")
                        parts.append(c if isinstance(c, str) else json.dumps(c))
                out.append({"role": role, "content": "\n".join(parts)})
            else:
                out.append({"role": role, "content": content})
        return out

    async def complete(self, req: LLMRequest) -> AsyncIterator[dict[str, Any]]:
        key = await self._key()
        base = self.settings.get("provider_base_urls", {}).get(self.name) or self.base_url
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        body: dict[str, Any] = {
            "model": req.model,
            "messages": self._messages(req),
            "max_tokens": req.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if req.tools:
            body["tools"] = [self._tool_schema(t) for t in req.tools]
        if req.effort in ("low", "medium", "high", "xhigh") and req.model.startswith(("gpt-5", "o")):
            body["reasoning_effort"] = {"xhigh": "high"}.get(req.effort, req.effort)

        started = time.monotonic()
        result = LLMResult(provider=self.name, model=req.model)
        text_parts: list[str] = []
        tool_calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=15.0)) as client:
            async with client.stream("POST", f"{base}/chat/completions", headers=headers, json=body) as resp:
                if resp.status_code in (401, 403):
                    raise ProviderUnavailable(f"{self.name} auth failed ({resp.status_code})")
                if resp.status_code >= 400:
                    detail = (await resp.aread()).decode()[:500]
                    raise RuntimeError(f"{self.name} error {resp.status_code}: {detail}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            text_parts.append(delta["content"])
                            result.text += delta["content"]
                            yield {"type": "text", "text": delta["content"]}
                        for tc in delta.get("tool_calls") or []:
                            idx = tc.get("index", 0)
                            entry = tool_calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                entry["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                entry["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["arguments"] += fn["arguments"]
                        if choice.get("finish_reason"):
                            result.stop_reason = (
                                "tool_use" if choice["finish_reason"] == "tool_calls" else "end_turn"
                            )
        result.input_tokens = int(usage.get("prompt_tokens") or 0)
        result.output_tokens = int(usage.get("completion_tokens") or 0)
        cached = int(usage.get("prompt_tokens_details", {}).get("cached_tokens", 0) or 0)
        result.cache_read_tokens = cached
        result.cost_usd = pricing.cost_usd(self.name, req.model, result.input_tokens, result.output_tokens, cached)
        result.latency_ms = int((time.monotonic() - started) * 1000)
        content: list[dict[str, Any]] = []
        if result.text:
            content.append({"type": "text", "text": result.text})
        for idx, tc in sorted(tool_calls.items()):
            try:
                args = json.loads(tc["arguments"] or "{}")
            except ValueError:
                args = {}
            block = {"type": "tool_use", "id": tc["id"] or f"call_{idx}", "name": tc["name"], "input": args}
            content.append(block)
            yield {"type": "tool_use", **{k: block[k] for k in ("id", "name", "input")}}
        result.content = content
        yield {"type": "done", "result": result}


# ------------------------------------------------------------------ Mock

# Optional pacing for the mock provider (tests/demo only). Set
# AYA_MOCK_DELAY_MS to keep an execution visibly live.
_MOCK_DELAY = float(os.environ.get("AYA_MOCK_DELAY_MS", "0") or 0) / 1000.0


class MockProvider(Provider):
    """Deterministic provider for tests and offline demos (never auto-selected)."""

    name = "mock"

    async def is_configured(self) -> bool:
        # Routable only when a model slot names it (tests/dev), never as fallback.
        models = self.settings.get("models", {})
        return any(str(v).startswith("mock:") for v in models.values())

    async def complete(self, req: LLMRequest) -> AsyncIterator[dict[str, Any]]:
        if _MOCK_DELAY:
            # Test/demo knob: keep a run visibly "executing" long enough to
            # inspect live reasoning and exercise interruption.
            await asyncio.sleep(_MOCK_DELAY)
        last = req.messages[-1]["content"] if req.messages else ""
        if isinstance(last, list):
            prompt = "\n".join(
                b.get("text") or b.get("content") or "" for b in last if isinstance(b, dict)
            )
        else:
            prompt = str(last)
        tool_names = [t["name"] for t in req.tools]
        result = LLMResult(
            provider="mock", model="mock-1",
            input_tokens=(len(req.system) + len(prompt)) // 4, output_tokens=8,
        )
        has_tool_result = any(
            isinstance(m.get("content"), list)
            and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"])
            for m in req.messages
        )
        if tool_names and not has_tool_result:
            # Exercise the tool path exactly once.
            name = "create_project" if "create_project" in tool_names else tool_names[0]
            args = {"name": "Mock Project", "description": "created by mock provider"}
            yield {"type": "tool_use", "id": "toolu_mock_1", "name": name, "input": args}
            result.content = [{"type": "tool_use", "id": "toolu_mock_1", "name": name, "input": args}]
            result.stop_reason = "tool_use"
            yield {"type": "done", "result": result}
            return
        prompt = prompt[:200]
        reply = "Mock reply: " + prompt
        for word in reply.split(" "):
            yield {"type": "text", "text": word + " "}
            await asyncio.sleep(0)
        result.text = reply + " "
        result.content = [{"type": "text", "text": result.text}]
        yield {"type": "done", "result": result}


def _has_oauth_profile() -> bool:
    import os
    from pathlib import Path

    return (Path.home() / ".config" / "anthropic").exists() or bool(os.environ.get("ANTHROPIC_API_KEY"))


# ------------------------------------------------------------------ registry
# Adding a provider = adding one ProviderSpec entry (or registering a class).
# The router, settings catalog and onboarding all read from this registry.

@dataclass(frozen=True)
class ProviderSpec:
    """Static description of a provider and how to construct its adapter.

    `kind` selects the adapter family: "anthropic", "openai-compat" or "mock".
    `tier` maps a catalog tier to a default role for the router/onboarding.
    """

    name: str
    label: str
    kind: str
    base_url: str = ""
    secret_names: tuple[str, ...] = ()
    docs: str = ""
    fallback_model: str = ""
    tiers: dict[str, str] = field(default_factory=dict)  # model -> tier
    local: bool = False


PROVIDER_SPECS: dict[str, ProviderSpec] = {
    "anthropic": ProviderSpec(
        name="anthropic",
        label="Anthropic",
        kind="anthropic",
        secret_names=("ANTHROPIC_API_KEY",),
        docs="https://platform.claude.com/docs",
        fallback_model="claude-opus-5-5",
        tiers={
            "claude-opus-5-5": "flagship",
            "claude-sonnet-5-5": "balanced",
            "claude-haiku-5-5": "fast",
        },
    ),
    "openai": ProviderSpec(
        name="openai",
        label="OpenAI",
        kind="openai-compat",
        base_url="https://api.openai.com/v1",
        secret_names=("OPENAI_API_KEY",),
        docs="https://platform.openai.com/docs",
        fallback_model="gpt-5.1",
        tiers={"gpt-5.1": "flagship", "gpt-5-mini": "fast", "gpt-4.1": "balanced"},
    ),
    "google": ProviderSpec(
        name="google",
        label="Google",
        kind="openai-compat",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        secret_names=("GOOGLE_API_KEY",),
        docs="https://ai.google.dev",
        fallback_model="gemini-2.5-pro",
        tiers={"gemini-2.5-pro": "flagship", "gemini-2.5-flash": "fast"},
    ),
    "openrouter": ProviderSpec(
        name="openrouter",
        label="OpenRouter",
        kind="openai-compat",
        base_url="https://openrouter.ai/api/v1",
        secret_names=("OPENROUTER_API_KEY",),
        docs="https://openrouter.ai/docs",
        fallback_model="anthropic/claude-opus-5-5",
        tiers={
            "anthropic/claude-opus-5-5": "flagship",
            "anthropic/claude-sonnet-5-5": "balanced",
            "anthropic/claude-haiku-5-5": "fast",
        },
    ),
    "ollama": ProviderSpec(
        name="ollama",
        label="Ollama (local)",
        kind="openai-compat",
        base_url="http://localhost:11434/v1",
        secret_names=(),
        docs="https://ollama.com",
        fallback_model="llama3.1",
        tiers={"llama3.1": "local"},
        local=True,
    ),
    "commandcode": ProviderSpec(
        name="commandcode",
        label="CommandCode",
        kind="openai-compat",
        base_url="https://api.commandcode.ai/provider/v1",
        secret_names=("COMMANDCODE_API_KEY", "CMD_API_KEY"),
        docs="https://commandcode.ai/docs/provider-api",
        fallback_model="deepseek/deepseek-v4-flash",
        # Open models only: Claude models on CommandCode exist only on /messages.
        tiers={
            "deepseek/deepseek-v4-flash": "fast",
            "deepseek/deepseek-v4-pro": "balanced",
            "glm-5.3": "balanced",
            "kimi-k3": "flagship",
        },
    ),
    "opencode": ProviderSpec(
        name="opencode",
        label="OpenCode",
        kind="openai-compat",
        base_url="https://opencode.ai/inference/openai/v1",
        secret_names=("OPENCODE_API_KEY",),
        docs="https://opencode.ai/docs/zen/",
        fallback_model="claude-sonnet-4-6",
        tiers={
            "claude-sonnet-4-6": "flagship",
            "gpt-6.1-sol": "flagship",
            "gemini-3.8-flash": "fast",
            "qwen3.8-max": "balanced",
            "deepseek-v4-pro": "balanced",
            "kimi-k3": "balanced",
            "glm-5.3": "balanced",
            "minimax-m3": "fast",
        },
    ),
    "deepseek": ProviderSpec(
        name="deepseek",
        label="DeepSeek",
        kind="openai-compat",
        base_url="https://api.deepseek.com/v1",
        secret_names=("DEEPSEEK_API_KEY",),
        docs="https://api-docs.deepseek.com",
        fallback_model="deepseek-v4-pro",
        tiers={"deepseek-v4-pro": "flagship", "deepseek-flash": "fast"},
    ),
    "opendesign": ProviderSpec(
        name="opendesign",
        label="OpenDesign",
        kind="openai-compat",
        base_url="https://amr-link.open-design.ai/v1",
        secret_names=("OPENDESIGN_API_KEY",),
        docs="https://open-design.ai",
        fallback_model="default",
        tiers={},  # model ids are account-specific; the UI accepts a custom id
    ),
    "mock": ProviderSpec(name="mock", label="Mock (tests)", kind="mock", fallback_model="mock-1"),
}


def build_provider(spec: ProviderSpec, secrets, settings) -> Provider:
    if spec.kind == "anthropic":
        return AnthropicProvider(secrets, settings)
    if spec.kind == "openai-compat":
        return OpenAICompatProvider(secrets, settings, spec.name, spec.base_url, list(spec.secret_names))
    if spec.kind == "mock":
        return MockProvider(secrets, settings)
    raise ValueError(f"unknown provider kind: {spec.kind}")


def build_providers(secrets, settings) -> dict[str, Provider]:
    return {name: build_provider(spec, secrets, settings) for name, spec in PROVIDER_SPECS.items()}


def provider_catalog() -> dict[str, dict]:
    """Settings/onboarding catalog, derived from PROVIDER_SPECS (single source)."""
    catalog: dict[str, dict] = {}
    for name, spec in PROVIDER_SPECS.items():
        if spec.kind == "mock":
            continue
        catalog[name] = {
            "label": spec.label,
            "models": [
                {"id": model, "label": model, "tier": tier} for model, tier in spec.tiers.items()
            ],
            "secret": spec.secret_names[0] if spec.secret_names else None,
            "docs": spec.docs,
            "local": spec.local,
            "fallback_model": spec.fallback_model,
            # The UI always reports live models per provider; this flag only tells
            # it whether an empty live list is plausible (self-hosted gateways).
            "allow_custom_model": not spec.tiers,
        }
    return catalog
