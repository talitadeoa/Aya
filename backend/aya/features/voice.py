"""Voice: speech-to-text and text-to-speech behind a swappable provider seam.

Providers are swappable behind this service:
  STT: OpenAI Whisper (api.openai.com/v1/audio/transcriptions) or Deepgram.
  TTS: OpenAI /audio/speech or ElevenLabs.
Auto mode picks whichever key is present; without a key the API returns 503
with a clear message (the UI shows 'configure voice providers' instead of
silently failing). Browser-native STT/TTS remains available client-side.
"""

from __future__ import annotations

import logging

import httpx

log = logging.getLogger("aya.voice")

OPENAI_TTS_VOICES = {"alloy", "ash", "ballad", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer", "verse"}
ELEVEN_VOICES = {"Rachel", "Domi", "Bella", "Antoni", "Elli", "Josh", "Arnold", "Adam", "Sam"}


class VoiceService:
    def __init__(self, ctx):
        self.ctx = ctx

    def cfg(self) -> dict:
        return self.ctx.settings.get("voice", {})

    async def _keys(self) -> dict[str, str | None]:
        vault = self.ctx.vault
        return {
            "openai": await vault.get("OPENAI_API_KEY"),
            "deepgram": await vault.get("DEEPGRAM_API_KEY"),
            "eleven": await vault.get("ELEVENLABS_API_KEY"),
        }

    async def config(self) -> dict:
        keys = await self._keys()
        cfg = self.cfg()
        stt = cfg.get("stt_provider", "auto")
        tts = cfg.get("tts_provider", "auto")
        stt_avail = [p for p, ok in (("openai", keys["openai"]), ("deepgram", keys["deepgram"])) if ok]
        tts_avail = [p for p, ok in (("openai", keys["openai"]), ("elevenlabs", keys["eleven"])) if ok]
        return {
            "silence_end_s": cfg.get("silence_end_s", 4.5),
            "silence_exit_s": cfg.get("silence_exit_s", 15.0),
            "stt_provider": stt if stt != "auto" else (stt_avail[0] if stt_avail else None),
            "tts_provider": tts if tts != "auto" else (tts_avail[0] if tts_avail else None),
            "stt_available": stt_avail,
            "tts_available": tts_avail,
            "voice": cfg.get("voice", ""),
            "rate": cfg.get("rate", 1.0),
            "server_available": bool(stt_avail) and bool(tts_avail),
            "browser_fallback": True,
        }

    async def stt(self, audio: bytes, filename: str, *, language: str | None = None) -> dict:
        keys = await self._keys()
        cfg = self.cfg()
        provider = cfg.get("stt_provider", "auto")
        if provider == "auto":
            provider = "openai" if keys["openai"] else ("deepgram" if keys["deepgram"] else None)
        if provider is None:
            raise VoiceUnavailable("No STT provider configured (set OPENAI_API_KEY or DEEPGRAM_API_KEY)")
        lang = language or cfg.get("language") or _lang_hint(self.ctx.settings.get("language", "pt"))

        if provider == "openai":
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {keys['openai']}"},
                    files={"file": (filename, audio, "audio/webm")},
                    data={"model": cfg.get("stt_model", "gpt-4o-mini-transcribe"),
                          **({"language": lang} if lang else {})},
                )
            if resp.status_code >= 400:
                raise VoiceUnavailable(f"OpenAI STT error {resp.status_code}: {resp.text[:200]}")
            return {"text": resp.json().get("text", ""), "provider": "openai"}

        if provider == "deepgram":
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    "https://api.deepgram.com/v1/listen",
                    params={"model": cfg.get("stt_model", "nova-3"), "smart_format": "true",
                            **({"language": lang} if lang else {})},
                    headers={"Authorization": f"Token {keys['deepgram']}", "Content-Type": "audio/webm"},
                    content=audio,
                )
            if resp.status_code >= 400:
                raise VoiceUnavailable(f"Deepgram STT error {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            try:
                transcript = data["results"]["channels"][0]["alternatives"][0]["transcript"]
            except (KeyError, IndexError):
                transcript = ""
            return {"text": transcript, "provider": "deepgram"}

        raise VoiceUnavailable(f"unknown STT provider {provider}")

    async def tts(self, text: str, *, voice: str | None = None) -> tuple[bytes, str]:
        keys = await self._keys()
        cfg = self.cfg()
        provider = cfg.get("tts_provider", "auto")
        if provider == "auto":
            provider = "elevenlabs" if keys["eleven"] else ("openai" if keys["openai"] else None)
        if provider is None:
            raise VoiceUnavailable("No TTS provider configured (set ELEVENLABS_API_KEY or OPENAI_API_KEY)")
        chosen = voice or cfg.get("voice") or ""

        if provider == "elevenlabs":
            voice_id = chosen or cfg.get("eleven_voice_id") or "21m00Tcm4TlvDq8ikWAM"  # Rachel
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                    params={"output_format": "mp3_44100_128"},
                    headers={"xi-api-key": keys["eleven"], "Content-Type": "application/json"},
                    json={
                        "text": text,
                        "model_id": cfg.get("eleven_model", "eleven_multilingual_v2"),
                        "voice_settings": {"stability": 0.4, "similarity_boost": 0.75, "style": 0.35},
                    },
                )
            if resp.status_code >= 400:
                raise VoiceUnavailable(f"ElevenLabs TTS error {resp.status_code}: {resp.text[:200]}")
            return resp.content, "audio/mpeg"

        if provider == "openai":
            voice_name = chosen if chosen in OPENAI_TTS_VOICES else (cfg.get("openai_voice") or "nova")
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/audio/speech",
                    headers={"Authorization": f"Bearer {keys['openai']}"},
                    json={
                        "model": cfg.get("tts_model", "gpt-4o-mini-tts"),
                        "voice": voice_name,
                        "input": text,
                        "speed": float(cfg.get("rate", 1.0) or 1.0),
                        "response_format": "mp3",
                    },
                )
            if resp.status_code >= 400:
                raise VoiceUnavailable(f"OpenAI TTS error {resp.status_code}: {resp.text[:200]}")
            return resp.content, "audio/mpeg"

        raise VoiceUnavailable(f"unknown TTS provider {provider}")


class VoiceUnavailable(RuntimeError):
    pass


def _lang_hint(app_language: str) -> str:
    return {"pt": "pt", "en": "en", "es": "es", "fr": "fr", "zh": "zh"}.get(app_language, "")
