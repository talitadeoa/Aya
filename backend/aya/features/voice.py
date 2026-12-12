"""Voice: speech-to-text and text-to-speech behind a swappable provider seam.

Providers are swappable behind this service:
  STT: local whisper (faster-whisper, no key, offline), OpenAI Whisper or Deepgram.
  TTS: macOS `say` (no key, offline), OpenAI /audio/speech or ElevenLabs.
Auto mode picks a server key when present, then the local engine, then the
browser. Without any of them the API returns 503 with a clear message (the UI
shows 'configure voice providers' instead of silently failing). Browser-native
STT/TTS remains available client-side.

The local engines are deliberate: a machine running Aya can talk to it with no
account, no key and no network — the common case, and the only one that works
in browsers that block the Web Speech service (Brave among them).
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import httpx

log = logging.getLogger("aya.voice")

OPENAI_TTS_VOICES = {"alloy", "ash", "ballad", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer", "verse"}
ELEVEN_VOICES = {"Rachel", "Domi", "Bella", "Antoni", "Elli", "Josh", "Arnold", "Adam", "Sam"}

# faster-whisper sizes worth offering. `small` is the default: on a 4-core Mac
# it transcribes an utterance in ~1s and gets pt-BR accented speech right,
# where `base` mangles proper nouns.
LOCAL_STT_MODELS = {"tiny", "base", "small", "medium", "large-v3"}
DEFAULT_LOCAL_MODEL = "small"

# macOS voices that sound right per app language. `say -v ?` lists what the
# machine has; a missing voice falls back to the system default.
MACOS_VOICES = {"pt": "Luciana", "en": "Samantha", "es": "Paulina", "fr": "Amélie", "zh": "Tingting"}
MACOS_LANG_TAGS = {"pt": "pt_BR", "en": "en_US", "es": "es_ES", "fr": "fr_FR", "zh": "zh_CN"}


def macos_say_available() -> bool:
    return shutil.which("say") is not None


def local_stt_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # optional dependency
        return False
    return True


class VoiceService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._model = None
        self._model_name: str | None = None
        self._model_lock = threading.Lock()
        self._stt_lock = threading.Lock()
        self._warm_task: asyncio.Task | None = None

    def cfg(self) -> dict:
        return self.ctx.settings.get("voice", {})

    async def _keys(self) -> dict[str, str | None]:
        vault = self.ctx.vault
        return {
            "openai": await vault.get("OPENAI_API_KEY"),
            "deepgram": await vault.get("DEEPGRAM_API_KEY"),
            "eleven": await vault.get("ELEVENLABS_API_KEY"),
        }

    # ------------------------------------------------------------ config

    async def config(self) -> dict:
        keys = await self._keys()
        cfg = self.cfg()
        stt = cfg.get("stt_provider", "auto")
        tts = cfg.get("tts_provider", "auto")
        stt_avail = [p for p, ok in (("openai", keys["openai"]), ("deepgram", keys["deepgram"])) if ok]
        tts_avail = [p for p, ok in (("openai", keys["openai"]), ("elevenlabs", keys["eleven"])) if ok]
        local_stt = local_stt_available()
        local_tts = macos_say_available()
        # `stt_available` leads with what auto mode would actually pick, so the
        # UI, the settings tab and the server agree on the chosen engine.
        local_first = cfg.get("stt_provider", "auto") == "auto"
        if local_stt:
            if local_first:
                stt_avail.insert(0, "local")
            else:
                stt_avail.append("local")
        if local_tts:
            if cfg.get("tts_provider", "auto") == "auto":
                tts_avail.insert(0, "macos")
            else:
                tts_avail.append("macos")
        return {
            "silence_end_s": cfg.get("silence_end_s", 2.2),
            "silence_exit_s": cfg.get("silence_exit_s", 25.0),
            "stt_provider": stt if stt != "auto" else (stt_avail[0] if stt_avail else None),
            "tts_provider": tts if tts != "auto" else (tts_avail[0] if tts_avail else None),
            "stt_available": stt_avail,
            "tts_available": tts_avail,
            "voice": cfg.get("voice", ""),
            "rate": cfg.get("rate", 1.0),
            # The server can transcribe as long as any STT engine exists — the
            # client keys its recorder off this, not off paid keys alone.
            "server_available": bool(stt_avail) and bool(tts_avail),
            "local_stt": local_stt,
            "local_tts": local_tts,
            "local_stt_model": cfg.get("stt_model") or DEFAULT_LOCAL_MODEL,
            "browser_fallback": True,
        }

    async def warm(self) -> None:
        """Load the local model in the background so the first utterance is quick.

        Best-effort: a missing model, no network on the very first download or a
        failed import must never block startup.
        """
        if not local_stt_available():
            return
        try:
            await asyncio.to_thread(self._get_model)
        except Exception as exc:  # warming is optional
            log.info("voice: local STT warmup skipped (%s)", exc)

    def start_warmup(self) -> None:
        # Tests and throwaway contexts must not download a model on boot.
        if os.environ.get("AYA_SKIP_VOICE_WARMUP"):
            return
        if self._warm_task is None and local_stt_available():
            self._warm_task = asyncio.ensure_future(self.warm())

    def _get_model(self):
        with self._model_lock:
            name = self.cfg().get("stt_model") or DEFAULT_LOCAL_MODEL
            if name not in LOCAL_STT_MODELS:
                name = DEFAULT_LOCAL_MODEL
            if self._model is not None and self._model_name == name:
                return self._model
            from faster_whisper import WhisperModel

            root = Path(self.ctx.config.data_dir) / "models"
            root.mkdir(parents=True, exist_ok=True)
            log.info("voice: loading local STT model %s", name)
            self._model = WhisperModel(
                name,
                device="cpu",
                compute_type="int8",
                cpu_threads=min(4, max(1, (os.cpu_count() or 2) // 2)),
                download_root=str(root),
            )
            self._model_name = name
            return self._model

    # ------------------------------------------------------------ STT

    async def stt(self, audio: bytes, filename: str, *, language: str | None = None) -> dict:
        keys = await self._keys()
        cfg = self.cfg()
        provider = cfg.get("stt_provider", "auto")
        if provider == "auto":
            # No account needed: a machine running Aya can always hear, even
            # where the browser's speech service is blocked.
            provider = "local" if local_stt_available() else None
            if provider is None:
                provider = "openai" if keys["openai"] else ("deepgram" if keys["deepgram"] else None)
        if provider is None:
            raise VoiceUnavailable("No STT provider configured (set OPENAI_API_KEY, DEEPGRAM_API_KEY, or install faster-whisper)")
        lang = language or cfg.get("language") or _lang_hint(self.ctx.settings.get("language", "pt"))

        if provider == "openai":
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {keys['openai']}"},
                    files={"file": (filename, audio, _content_type(filename))},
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
                    headers={"Authorization": f"Token {keys['deepgram']}",
                             "Content-Type": _content_type(filename)},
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

        if provider == "local":
            if not local_stt_available():
                raise VoiceUnavailable("Local STT is not installed (pip install faster-whisper)")
            text = await asyncio.to_thread(self._transcribe_local, audio, lang)
            return {"text": text, "provider": "local"}

        raise VoiceUnavailable(f"unknown STT provider {provider}")

    def _transcribe_local(self, audio: bytes, lang: str | None) -> str:
        pcm = _decode_pcm(audio)
        if pcm is None:
            return ""
        model = self._get_model()
        # One transcription at a time: the model is not safe for concurrent
        # decodes and the mic is a single source anyway.
        with self._stt_lock:
            segments, _info = model.transcribe(
                pcm,
                language=lang or None,
                beam_size=1,
                vad_filter=True,
                without_timestamps=True,
                condition_on_previous_text=False,
                initial_prompt=self._biasing_prompt(),
            )
            return " ".join(segment.text.strip() for segment in segments).strip()

    def _biasing_prompt(self) -> str | None:
        """Spell the words a speech model mangles: the agent's name and the user's.

        Whisper invents a spelling for a name it has never seen ("Aya" came
        out as "AY1A"); naming it in the prompt fixes the transcript without a
        bigger model.
        """
        names = ["Aya"]
        user_name = str(self.ctx.settings.get("user_name", "") or "").strip()
        if user_name and user_name.lower() not in ("there", "você"):
            names.append(user_name)
        if not names:
            return None
        return "Conversa com um assistente pessoal chamado " + ", ".join(names) + "."

    # ------------------------------------------------------------ TTS

    async def tts(self, text: str, *, voice: str | None = None) -> tuple[bytes, str]:
        keys = await self._keys()
        cfg = self.cfg()
        provider = cfg.get("tts_provider", "auto")
        if provider == "auto":
            provider = "macos" if macos_say_available() else None
            if provider is None:
                provider = "elevenlabs" if keys["eleven"] else ("openai" if keys["openai"] else None)
        if provider is None:
            raise VoiceUnavailable("No TTS provider configured (set ELEVENLABS_API_KEY, OPENAI_API_KEY, or run on macOS)")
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
            speed = float(cfg.get("rate", 1.0) or 1.0)
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/audio/speech",
                    headers={"Authorization": f"Bearer {keys['openai']}"},
                    json={
                        "model": cfg.get("tts_model", "gpt-4o-mini-tts"),
                        "voice": voice_name,
                        "input": text,
                        "speed": speed,
                        "response_format": "mp3",
                    },
                )
            if resp.status_code >= 400:
                raise VoiceUnavailable(f"OpenAI TTS error {resp.status_code}: {resp.text[:200]}")
            return resp.content, "audio/mpeg"

        if provider == "macos":
            if not macos_say_available():
                raise VoiceUnavailable("macOS 'say' is not available on this machine")
            return await self._say(text, chosen)

        raise VoiceUnavailable(f"unknown TTS provider {provider}")

    async def _say(self, text: str, voice: str) -> tuple[bytes, str]:
        cfg = self.cfg()
        app_lang = self.ctx.settings.get("language", "pt")
        chosen = voice or cfg.get("voice") or MACOS_VOICES.get(app_lang, "Luciana")
        rate = round(180 * float(cfg.get("rate", 1.0) or 1.0))

        def run() -> bytes:
            with tempfile.TemporaryDirectory(prefix="aya-say-") as tmp:
                aiff = Path(tmp) / "out.aiff"
                wav = Path(tmp) / "out.wav"
                cmd = ["say", "-v", chosen, "-r", str(rate), "-o", str(aiff), text]
                result = subprocess.run(cmd, capture_output=True, timeout=120)
                if result.returncode != 0 or not aiff.exists():
                    # Unknown voice on this machine: retry with the system default.
                    result = subprocess.run(["say", "-r", str(rate), "-o", str(aiff), text],
                                            capture_output=True, timeout=120)
                    if result.returncode != 0 or not aiff.exists():
                        raise VoiceUnavailable(f"macOS say failed: {result.stderr.decode()[:200]}")
                # WAV plays in every browser with no codec questions.
                convert = subprocess.run(
                    ["afconvert", "-f", "WAVE", "-d", "LEI16@22050", "-c", "1", str(aiff), str(wav)],
                    capture_output=True, timeout=120,
                )
                if convert.returncode == 0 and wav.exists():
                    return wav.read_bytes()
                return aiff.read_bytes()

        try:
            audio = await asyncio.to_thread(run)
        except VoiceUnavailable:
            raise
        except Exception as exc:  # surface a clear error
            raise VoiceUnavailable(f"macOS say failed: {exc}") from exc
        return audio, "audio/wav"


class VoiceUnavailable(RuntimeError):
    pass


def _lang_hint(app_language: str) -> str:
    return {"pt": "pt", "en": "en", "es": "es", "fr": "fr", "zh": "zh"}.get(app_language, "")


def _content_type(filename: str) -> str:
    name = (filename or "").lower()
    if name.endswith(".mp4") or name.endswith(".m4a"):
        return "audio/mp4"
    if name.endswith(".ogg") or name.endswith(".oga"):
        return "audio/ogg"
    if name.endswith(".wav"):
        return "audio/wav"
    return "audio/webm"


def _decode_pcm(data: bytes, sample_rate: int = 16000):
    """Decode browser audio (webm/opus, ogg, mp4, wav) to mono float32 PCM.

    PyAV (bundled with faster-whisper) handles every container the browsers
    produce, so nothing has to be written to disk or shelled out to ffmpeg.
    """
    try:
        import av
        import numpy as np
    except Exception as exc:  # optional dependency
        raise VoiceUnavailable("Local STT needs PyAV and numpy (pip install av numpy)") from exc
    try:
        with av.open(io.BytesIO(data), mode="r") as container:
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
            chunks = []
            for frame in container.decode(stream):
                for resampled in resampler.resample(frame):
                    chunks.append(resampled.to_ndarray().reshape(-1))
            for resampled in resampler.resample(None):
                chunks.append(resampled.to_ndarray().reshape(-1))
    except Exception as exc:  # bad/empty upload
        log.info("voice: could not decode audio (%s)", exc)
        return None
    if not chunks:
        return None
    pcm = np.concatenate(chunks).astype("float32") / 32768.0
    return pcm
