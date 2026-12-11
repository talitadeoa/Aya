"""Provider set management: which providers the user actually uses, and the
live model list for each.

Model ids are never typed by hand: the account's own `/models` (or the
Anthropic models API) supplies the options. The static tiers from
`PROVIDER_SPECS` are only a fallback for offline/self-hosted gateways.
"""

from __future__ import annotations

import logging

from ..llm import catalog
from ..llm.providers import PROVIDER_SPECS
from ..security import audit

log = logging.getLogger("aya.providers")

SLOTS = ("main", "economical", "complex", "subagent", "classifier")

# Model families that cannot serve a chat slot. Tagged in the UI instead of
# silently disappearing: seeing them is useful, picking them for a slot is not.
IMAGE_TOKENS = (
    "image", "dall-e", "dalle", "imagen", "seedream", "nano-banana", "flux",
    "stable-diffusion", "midjourney", "recraft", "gpt-image", "canvas",
)
VIDEO_TOKENS = ("video", "seedance", "sora", "veo", "kling", "runway", "wan-")
AUDIO_TOKENS = ("tts", "whisper", "speech", "audio", "voice", "elevenlabs")
EMBED_TOKENS = ("embed", "embedding", "rerank", "moderation")


def model_kind(model_id: str) -> str:
    lowered = model_id.lower()
    if any(token in lowered for token in AUDIO_TOKENS):
        return "audio"
    if any(token in lowered for token in EMBED_TOKENS):
        return "embedding"
    if any(token in lowered for token in VIDEO_TOKENS):
        return "video"
    if any(token in lowered for token in IMAGE_TOKENS):
        return "image"
    return "chat"


class ProviderService:
    def __init__(self, ctx):
        self.ctx = ctx

    # ------------------------------------------------------------ set

    async def bootstrap(self) -> None:
        """First run after this feature landed: adopt what the user already has.

        Only explicit evidence counts — a saved key, or model slots on an install
        that finished onboarding. A fresh install ships default slots pointing at
        Anthropic, and those must not make it "added" before the user chooses.
        """
        if self.ctx.settings.get("providers_added"):
            return
        onboarding = self.ctx.settings.get("onboarding") or {}
        adopting = self._slot_providers() if onboarding.get("complete") else []
        presence = await self.ctx.vault.presence()
        for name, spec in PROVIDER_SPECS.items():
            if name == "mock" or name in adopting:
                continue
            if any(secret in presence for secret in spec.secret_names):
                adopting.append(name)
        if adopting:
            await self.ctx.settings.set("providers_added", adopting)

    def _explicit(self) -> list[str]:
        return [name for name in self.ctx.settings.get("providers_added", []) if name in PROVIDER_SPECS]

    def _slot_providers(self) -> list[str]:
        """Providers referenced by a model slot (kept for internal bookkeeping)."""
        seen: list[str] = []
        for value in (self.ctx.settings.get("models") or {}).values():
            provider = str(value).partition(":")[0]
            if provider in PROVIDER_SPECS and provider not in seen:
                seen.append(provider)
        return seen

    def visible(self) -> list[str]:
        """Only providers the user added or connected: never the whole registry."""
        return self._explicit()

    async def status(self) -> dict:
        out: dict[str, dict] = {}
        for name, provider in self.ctx.router.providers.items():
            if name == "mock":
                continue
            spec = PROVIDER_SPECS[name]
            out[name] = {
                "configured": await provider.is_configured(),
                "added": name in self._explicit(),
                "local": spec.local,
                "secret": spec.secret_names[0] if spec.secret_names else None,
            }
        return out

    async def add(self, provider: str) -> dict:
        if provider not in PROVIDER_SPECS or provider == "mock":
            return {"ok": False, "error": f"unknown provider: {provider}"}
        added = self._explicit()
        if provider not in added:
            added.append(provider)
            await self.ctx.settings.set("providers_added", added)
            await audit(self.ctx.db, "provider.add", {"provider": provider})
            # A provider with no model anywhere is invisible in the router; seed
            # one slot so the model menu has something to show immediately.
            await self._seed_slot(provider)
        return {"ok": True, "providers": self.visible(), "status": await self.status()}

    async def remove(self, provider: str) -> dict:
        if provider not in PROVIDER_SPECS:
            return {"ok": False, "error": f"unknown provider: {provider}"}
        added = [name for name in self._explicit() if name != provider]
        await self.ctx.settings.set("providers_added", added)

        spec = PROVIDER_SPECS[provider]
        models = {**self.ctx.settings.get("models", {})}
        replacement = await self._replacement(provider)
        changed_slots = []
        for slot, value in list(models.items()):
            if str(value).partition(":")[0] != provider:
                continue
            if replacement is None:
                continue  # nothing usable to move the slot to
            models[slot] = f"{replacement[0]}:{replacement[1]}"
            changed_slots.append(slot)
        if changed_slots:
            await self.ctx.settings.set("models", models)

        for secret_name in spec.secret_names:
            await self.ctx.vault.delete(secret_name)
        catalog.invalidate(provider)
        await audit(
            self.ctx.db,
            "provider.remove",
            {"provider": provider, "slots_moved": changed_slots},
        )
        return {
            "ok": True,
            "providers": self.visible(),
            "status": await self.status(),
            "moved_slots": {slot: models[slot] for slot in changed_slots},
        }

    # ------------------------------------------------------------ models

    async def models(self, provider: str, *, refresh: bool = False) -> dict:
        if provider not in PROVIDER_SPECS or provider == "mock":
            return {"provider": provider, "models": [], "source": "unknown", "error": "unknown provider"}
        spec = PROVIDER_SPECS[provider]
        adapter = self.ctx.router.providers[provider]
        result = await catalog.get_models(adapter, spec, refresh=refresh)
        models = []
        for entry in result["models"]:
            model_id = entry["id"]
            models.append(
                {
                    "id": model_id,
                    "label": entry.get("label") or model_id,
                    "tier": entry.get("tier") or "",
                    "kind": model_kind(model_id),
                }
            )
        models.sort(key=lambda item: (item["kind"] != "chat", item["id"].lower()))
        return {
            "provider": provider,
            "models": models,
            "source": result["source"],
            "configured": await adapter.is_configured(),
        }

    async def models_for_current(self, refresh: bool = False) -> dict:
        return {
            provider: await self.models(provider, refresh=refresh)
            for provider in self.visible()
        }

    # ------------------------------------------------------------ helpers

    async def _seed_slot(self, provider: str) -> None:
        spec = PROVIDER_SPECS[provider]
        models = self.ctx.settings.get("models", {}) or {}
        if any(str(value).partition(":")[0] == provider for value in models.values()):
            return
        adapter = self.ctx.router.providers[provider]
        try:
            live = await adapter.list_models()
        except Exception:
            live = []
        first_chat = next((m for m in live if model_kind(m) == "chat"), None)
        model = first_chat or next(iter(spec.tiers), None) or spec.fallback_model
        if not model:
            return
        # Fill a slot no other provider owns yet (subagent/keyword slots first),
        # so main keeps serving chats until the user picks this provider there.
        models = {**models}
        for slot in ("subagent", "complex", "classifier", "economical", "main"):
            if slot not in models or not str(models[slot]).partition(":")[0]:
                models[slot] = f"{provider}:{model}"
                break
        else:
            models["subagent"] = f"{provider}:{model}"
        await self.ctx.settings.set("models", models)

    async def _replacement(self, excluding: str) -> tuple[str, str] | None:
        """First usable (provider, chat model) to move orphaned slots to."""
        for provider in self.visible():
            if provider == excluding or provider not in PROVIDER_SPECS:
                continue
            adapter = self.ctx.router.providers.get(provider)
            if adapter is None or not await adapter.is_configured():
                continue
            try:
                live = await adapter.list_models()
            except Exception:
                live = []
            chat = next((m for m in live if model_kind(m) == "chat"), None)
            spec = PROVIDER_SPECS[provider]
            model = chat or next(iter(spec.tiers), None) or spec.fallback_model
            if model:
                return provider, model
        return None
