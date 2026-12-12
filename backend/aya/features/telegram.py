"""Telegram bridge: the same agent, another channel.

Long-polling (no public URL needed). Access is allow-listed to configured user
ids. Voice notes in → transcribed with the same STT service → agent turn →
reply (by voice when the user sent voice and `reply_with_voice` is on).
Each Telegram chat maps to a session titled `telegram:<chat_id>` so context is
shared with web/CLI through the same session store and Second Brain.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re

import httpx

from ..models import SessionCreate, dumps

log = logging.getLogger("aya.telegram")

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._task: asyncio.Task | None = None
        self._background: set[asyncio.Task] = set()
        self._offset = 0
        self._stopped = True

    async def status(self) -> dict:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        me = None
        if token:
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    resp = await client.get(API.format(token=token, method="getMe"))
                if resp.status_code == 200:
                    me = resp.json().get("result", {})
            except httpx.HTTPError:
                me = None
        return {
            "configured": bool(token),
            "running": bool(self._task and not self._task.done()),
            "bot": (me or {}).get("username"),
            "allowed_user_ids": self.ctx.settings.get("telegram", {}).get("allowed_user_ids", []),
        }

    async def start(self) -> dict:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not configured")
        if self._task and not self._task.done():
            return await self.status()
        me = None
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(API.format(token=token, method="getMe"))
        if resp.status_code != 200:
            raise ValueError(f"Telegram rejected the token: {resp.text[:120]}")
        me = resp.json().get("result", {})
        if not self.ctx.settings.get("telegram", {}).get("allowed_user_ids"):
            log.warning("telegram running with an empty allow-list; the first sender will be refused")
        self._stopped = False
        self._task = asyncio.create_task(self._poll(token), name="aya:telegram")
        self.ctx.bus.publish("telegram.status", {"running": True, "bot": me.get("username")})
        return await self.status()

    async def stop(self) -> None:
        self._stopped = True
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self.ctx.bus.publish("telegram.status", {"running": False})

    async def send(self, chat_id: int | str, text: str) -> None:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            return
        async with httpx.AsyncClient(timeout=30) as client:
            await client.post(
                API.format(token=token, method="sendMessage"),
                json={"chat_id": chat_id, "text": text[:4000], "parse_mode": "Markdown"},
            )

    async def send_voice(self, chat_id: int | str, text: str) -> bool:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            return False
        try:
            audio, content_type = await self.ctx.voice.tts(text)
        except Exception as exc:
            log.warning("telegram TTS failed: %s", exc)
            return False
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                API.format(token=token, method="sendVoice"),
                data={"chat_id": str(chat_id)},
                files={"voice": ("reply.mp3", audio, content_type)},
            )
        return resp.status_code == 200

    async def broadcast(self, *, title: str, body: str, level: str = "info") -> None:
        """Proactive notifications go to every allowed user that has a session."""
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            return
        targets = await self._chat_ids()
        icon = {"info": "💭", "success": "✓", "warning": "⚠", "error": "✕"}.get(level, "•")
        for chat_id in targets[:5]:
            await self.send(chat_id, f"{icon} *{title}*\n{body}")

    async def _chat_ids(self) -> list[str]:
        allowed = self.ctx.settings.get("telegram", {}).get("allowed_user_ids", [])
        return [str(x) for x in allowed]

    # ------------------------------------------------------------ polling

    async def _poll(self, token: str) -> None:
        log.info("telegram polling started")
        async with httpx.AsyncClient(timeout=70) as client:
            while not self._stopped:
                try:
                    resp = await client.get(
                        API.format(token=token, method="getUpdates"),
                        params={"offset": self._offset, "timeout": 50, "allowed_updates": dumps(["message"])},
                    )
                    if resp.status_code != 200:
                        await asyncio.sleep(5)
                        continue
                    for update in resp.json().get("result", []):
                        self._offset = max(self._offset, int(update["update_id"]) + 1)
                        message = update.get("message")
                        if message:
                            task = asyncio.create_task(self._handle(token, message))
                            self._background.add(task)
                            task.add_done_callback(self._background.discard)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("telegram poll error")
                    await asyncio.sleep(5)

    async def _handle(self, token: str, message: dict) -> None:
        chat_id = message["chat"]["id"]
        user_id = str((message.get("from") or {}).get("id", ""))
        allowed = {str(x) for x in self.ctx.settings.get("telegram", {}).get("allowed_user_ids", [])}
        if not allowed or user_id not in allowed:
            await self.send(chat_id, "Acesso não autorizado. Adicione seu id em Configurações → Telegram.")
            log.warning("telegram: refused user %s (allowed: %s)", user_id, sorted(allowed))
            return

        text = message.get("text") or ""
        voice_in = False
        transcript_note = ""
        if message.get("voice") or message.get("audio"):
            voice_in = True
            media = message.get("voice") or message.get("audio")
            try:
                audio = await self._download(token, media["file_id"])
                result = await self.ctx.voice.stt(audio, "telegram.ogg")
                text = result.get("text", "")
                transcript_note = f"_(transcrição)_ {text[:400]}"
            except Exception as exc:
                await self.send(chat_id, f"Não consegui transcrever o áudio: {exc}")
                return
        if not text.strip():
            return

        session_id = await self._session_for(chat_id)
        try:
            if text.strip().lower() in ("/resume", "continuar", "continue"):
                # Continue the last interrupted turn from this chat, if any.
                last = await self._last_interrupted(session_id)
                if last is None:
                    await self.send(chat_id, "Nada para retomar nesta conversa.")
                    return
                _run, queue = await self.ctx.runtime.start_chat_run(
                    session_id=session_id, text="Continue de onde parou.",
                    effort=last.effort, resume_run_id=last.id,
                )
            else:
                _run, queue = await self.ctx.runtime.start_chat_run(
                    session_id=session_id, text=text, effort="medium"
                )
            answer = await self._collect(queue)
        except Exception as exc:
            log.exception("telegram agent turn failed")
            await self.send(chat_id, f"Erro ao processar: {exc}")
            return

        reply = answer.strip() or "Concluído."
        reply_clean = _strip_markdown_for_voice(reply)
        sent_voice = False
        cfg = self.ctx.settings.get("telegram", {})
        if voice_in and cfg.get("reply_with_voice", True) and reply_clean:
            sent_voice = await self.send_voice(chat_id, reply_clean[:1200])
        if not sent_voice:
            footer = f"\n\n{transcript_note}" if transcript_note else ""
            await self.send(chat_id, reply + footer)

    async def _collect(self, queue: asyncio.Queue) -> str:
        chunks: list[str] = []
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=240)
            kind = event["type"]
            if kind == "message.delta" and event["payload"].get("channel") == "text":
                chunks.append(event["payload"].get("delta", ""))
            elif kind == "done" or (kind in ("run.completed",) and event["payload"].get("error")):
                break
        return "".join(chunks)

    async def _last_interrupted(self, session_id: str):
        """The most recent interrupted run in this chat, if it is still the
        latest run — resuming an old one would replay stale work."""
        runs = await self.ctx.runs.list(limit=1)
        for run in runs:
            if run.session_id != session_id:
                return None
            return run if run.state == "interrupted" else None
        return None

    async def _download(self, token: str, file_id: str) -> bytes:
        async with httpx.AsyncClient(timeout=60) as client:
            meta = await client.get(API.format(token=token, method="getFile"), params={"file_id": file_id})
            meta.raise_for_status()
            path = meta.json()["result"]["file_path"]
            url = f"https://api.telegram.org/file/bot{token}/{path}"
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.content

    async def _session_for(self, chat_id: int) -> str:
        marker = f"telegram:{chat_id}"
        sessions = await self.ctx.sessions.list()
        existing = next((s for s in sessions if s.title == marker), None)
        if existing:
            return existing.id
        session = await self.ctx.sessions.create(SessionCreate(title=marker))
        return session.id


def _strip_markdown_for_voice(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>•-]+", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return " ".join(text.split())
