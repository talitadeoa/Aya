"""First-run onboarding: register the user, pick a provider/model, verify the key.

Persists an `onboarding` block in settings so the UI can gate first access and
so a completed setup never reappears. The API key goes straight to the vault.
Verification uses a free models-list call; `skip_verification` exists for
networks where that call is blocked but the key is known-good (e.g. proxies).
"""

from __future__ import annotations

import logging
import re

from ..security import audit

log = logging.getLogger("aya.onboarding")

MODEL_TIER_TO_SLOT = {
    "flagship": "main",
    "balanced": "main",
    "fast": "economical",
    "local": "main",
}

PROVIDER_SECRET = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GOOGLE_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "commandcode": "COMMANDCODE_API_KEY",
    "opencode": "OPENCODE_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "opendesign": "OPENDESIGN_API_KEY",
    "ollama": None,
}


class OnboardingService:
    def __init__(self, ctx):
        self.ctx = ctx

    async def status(self) -> dict:
        state = self.ctx.settings.get("onboarding", {}) or {}
        user_name = self.ctx.settings.get("user_name")
        providers = await self.ctx.provider_status_fn()
        return {
            "complete": bool(state.get("complete")),
            "step": state.get("step", "welcome"),
            "user_name": user_name if user_name and user_name != "there" else None,
            "language": self.ctx.settings.get("language", "pt"),
            "theme": self.ctx.settings.get("theme", "aya"),
            "providers_ready": [name for name, s in providers.items() if s.get("configured")],
            "has_any_provider": any(s.get("configured") for s in providers.values()),
        }

    async def verify(self, *, provider: str, api_key: str, model: str) -> dict:
        """Validate inputs and verify the credential without spending tokens."""
        provider = provider.lower().strip()
        if provider not in PROVIDER_SECRET:
            return {"ok": False, "error": f"unknown provider: {provider}"}
        api_key = (api_key or "").strip()
        if provider != "ollama" and not api_key:
            return {"ok": False, "error": "API key is required"}
        if provider != "ollama" and len(api_key) < 12:
            return {"ok": False, "error": "That API key looks too short"}

        # Verify against a live, free endpoint using a temporary provider.
        secret_name = PROVIDER_SECRET[provider]
        use_stored = api_key == "__stored__"
        previous = await self.ctx.vault.get(secret_name) if secret_name else None
        try:
            if secret_name and api_key and not use_stored:
                await self.ctx.vault.set(secret_name, api_key)
            provider_obj = self.ctx.router.providers[provider]
            ok, message = await provider_obj.verify_key()
        except Exception as exc:
            ok, message = False, str(exc)[:200]
        finally:
            # Leave the vault clean unless the caller completes setup.
            if secret_name and not use_stored:
                if previous:
                    await self.ctx.vault.set(secret_name, previous)
                else:
                    await self.ctx.vault.delete(secret_name)
        result = {"ok": ok, "message": message, "provider": provider}
        if ok:
            result["model"] = model
        return result

    async def complete(
        self,
        *,
        user_name: str,
        provider: str,
        model: str,
        api_key: str | None = None,
        language: str = "pt",
        theme: str = "aya",
        effort: str = "medium",
        skip_verification: bool = False,
    ) -> dict:
        name = re.sub(r"\s+", " ", (user_name or "").strip())[:60]
        if not name:
            return {"ok": False, "error": "Name is required"}
        provider = (provider or "anthropic").lower()
        if provider not in PROVIDER_SECRET:
            return {"ok": False, "error": f"unknown provider: {provider}"}
        if language not in ("pt", "en", "es", "fr", "zh"):
            language = "pt"
        if theme not in ("aya", "dawn", "noir", "aurora"):
            theme = "aya"
        if effort not in ("low", "medium", "high", "xhigh"):
            effort = "medium"

        # 1. Credential: persist + verify (unless the provider needs no key).
        secret_name = PROVIDER_SECRET[provider]
        if secret_name and api_key:
            await self.ctx.vault.set(secret_name, api_key.strip())
            await audit(self.ctx.db, "onboarding.set_key", {"provider": provider})
        provider_obj = self.ctx.router.providers.get(provider)
        if provider_obj is None:
            return {"ok": False, "error": f"provider not available: {provider}"}
        if not await provider_obj.is_configured():
            return {"ok": False, "error": f"{provider} is not configured (key missing or invalid)"}
        if not skip_verification:
            ok, message = await provider_obj.verify_key()
            if not ok and message != "local":
                return {"ok": False, "error": f"credential check failed: {message}"}

        # 2. Models: honor the chosen model for the matching slot, keep the rest.
        #    Ids from the live model list aren't in the static tiers, so they take
        #    the flagship role (a deliberate choice beats an unknown tier).
        catalog = {p: data for p, data in _catalog().items()}
        tiers = {m["id"]: m.get("tier", "balanced") for m in catalog.get(provider, {}).get("models", [])}
        models = {**self.ctx.settings.get("models", {})}
        slot = MODEL_TIER_TO_SLOT.get(tiers.get(model, "flagship"), "main")
        models[slot] = f"{provider}:{model}"
        if slot != "main":
            models["main"] = models.get("main") or f"{provider}:{model}"
        # Keep the companion slots (cheap + subagent) on the chosen provider when
        # it has live models; otherwise leave what the settings already hold.
        if provider != "anthropic":
            try:
                live = await self.ctx.router.providers[provider].list_models()
            except Exception:
                live = []
            chat_models = [m for m in live if m != model]
            if chat_models:
                cheap = chat_models[-1]
                models.setdefault("economical", f"{provider}:{cheap}")
                models.setdefault("classifier", f"{provider}:{cheap}")
                models.setdefault("subagent", f"{provider}:{chat_models[0]}")

        await self.ctx.settings.patch(
            {
                "user_name": name,
                "language": language,
                "theme": theme,
                "default_effort": effort,
                "models": models,
                # The panel shows only providers the user chose or connected.
                "providers_added": [provider],
                "onboarding": {
                    "complete": True,
                    "step": "done",
                    "provider": provider,
                    "model": model,
                    "completed_at": __import__("aya.models", fromlist=["now_iso"]).now_iso(),
                },
            }
        )

        # 3. Register the user in the Second Brain (idempotent).
        await self.ctx.memory.write(
            "profile/user.md",
            f"---\ntitle: Perfil de {name}\n---\n\n# {name}\n\n"
            f"- Nome: {name}\n- Idioma preferido: {language}\n- Tema: {theme}\n"
            f"- Provedor principal: {provider}\n- Modelo: {model}\n"
            f"- Cadastrado em: {__import__('aya.models', fromlist=['now_iso']).now_iso()[:10]}\n",
        )
        await self.ctx.memory.write(
            "preferences/work-style.md",
            "---\ntitle: Estilo de trabalho\n---\n\n# Preferências\n\n"
            "_(A Aya atualiza este arquivo conforme aprende suas preferências.)_\n",
        )
        await self.ctx.memory.log_activity("onboarding concluído")
        await audit(self.ctx.db, "onboarding.complete", {"provider": provider, "model": model})

        # 4. Give the user a session to land in.
        from ..models import SessionCreate

        existing = await self.ctx.sessions.list()
        session_id = existing[0].id if existing else (await self.ctx.sessions.create(SessionCreate(title="Olá, Aya"))).id
        self.ctx.bus.publish("onboarding.completed", {"user_name": name, "session_id": session_id})
        return {"ok": True, "session_id": session_id, "settings": self.ctx.settings.all()}


def _catalog() -> dict:
    from ..llm.providers import provider_catalog

    return provider_catalog()
