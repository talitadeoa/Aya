"""Live model discovery per provider, with the static catalog as a fallback.

The Settings UI must never ask the user to type a model id when the provider can
enumerate its own models for the configured key. Results are cached briefly so
the panel can be revisited freely without hammering provider APIs.
"""

from __future__ import annotations

import logging
import time

from .providers import PROVIDER_SPECS, Provider, ProviderSpec

log = logging.getLogger("aya.llm.catalog")

CACHE_TTL_S = 600

# provider name -> (monotonic timestamp, models, source)
_cache: dict[str, tuple[float, list[dict], str]] = {}


def static_models(spec: ProviderSpec) -> list[dict]:
    return [{"id": model, "label": model, "tier": tier} for model, tier in spec.tiers.items()]


def invalidate(provider: str | None = None) -> None:
    if provider is None:
        _cache.clear()
    else:
        _cache.pop(provider, None)


async def get_models(
    provider: Provider, spec: ProviderSpec, *, refresh: bool = False
) -> dict:
    """Models this account can actually use, plus where the list came from."""
    cached = _cache.get(spec.name)
    if cached and not refresh and time.monotonic() - cached[0] < CACHE_TTL_S:
        return {"provider": spec.name, "models": cached[1], "source": cached[2]}

    models: list[dict] = []
    source = "catalog"
    try:
        if await provider.is_configured():
            ids = await provider.list_models()
            models = [{"id": model, "label": model} for model in ids]
            if models:
                source = "live"
    except Exception as exc:  # network, auth, malformed response
        log.info("model discovery failed for %s: %s", spec.name, exc)

    if not models:
        models = static_models(spec)
    _cache[spec.name] = (time.monotonic(), models, source)
    return {"provider": spec.name, "models": models, "source": source}


def specs_without_mock() -> dict[str, ProviderSpec]:
    return {name: spec for name, spec in PROVIDER_SPECS.items() if spec.kind != "mock"}
