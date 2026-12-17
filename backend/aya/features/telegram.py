"""Telegram bridge: the same agent, another channel.

Long-polling (no public URL needed). Access is allow-listed to configured user
ids. Voice notes in → transcribed with the same STT service → agent turn →
reply (by voice when the user sent voice and `reply_with_voice` is on).
Each Telegram chat maps to a session titled `telegram:<chat_id>` so context is
shared with web/CLI through the same session store and Second Brain.

Pairing: every sender the bot sees is remembered (`seen` in `status()`), so the
Settings panel can show "this person messaged the bot, authorize them" instead
of asking the user to dig a numeric id out of the Telegram app. `detect()`
waits for the next incoming message (borrowing the poller when it is running,
or long-polling itself when it is not). An unauthorized sender gets their own
id back in the refusal, so pairing also works from the phone alone.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time

import httpx

from ..models import SessionCreate, dumps, now_iso

log = logging.getLogger("aya.telegram")

API = "https://api.telegram.org/bot{token}/{method}"

# Detect() waits this long by default for a message to arrive.
DETECT_TIMEOUT_S = 25.0
# How many recent senders are remembered for the Settings panel.
SEEN_MAX = 12
SEEN_TTL_S = 24 * 3600
# An unauthorized sender is told their id at most once per window, so an open
# bot cannot be used to spam replies.
NOTICE_INTERVAL_S = 300.0

# Aya fala só português (ver AGENTS.md): a recusa é escrita direto, sem tabela
# de idiomas. Ela carrega o id de quem escreveu, então a autorização pode ser
# feita pelo próprio painel ou copiando o número da resposta.
_REFUSAL = (
    "Acesso não autorizado. Seu id do Telegram é {user_id} — "
    "autorize-o em Aya → Configurações → Telegram."
)
_REFUSAL_NON_PRIVATE = " Este é um grupo: autorize seu id e fale com o bot no privado."


class TelegramService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._task: asyncio.Task | None = None
        self._background: set[asyncio.Task] = set()
        self._offset = 0
        self._stopped = True
        # Pairing state: user id -> what we saw of them, with a monotonic `_ts`
        # so detect() can tell new messages from old ones.
        self._seen: dict[str, dict] = {}
        self._noticed: dict[str, float] = {}
        # Telegram allows one getUpdates consumer per bot; this serialises the
        # poller and an on-demand detect() call.
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ state

    @property
    def running(self) -> bool:
        return bool(self._task and not self._task.done())

    def _allowed(self) -> set[str]:
        raw = self.ctx.settings.get("telegram", {}).get("allowed_user_ids", []) or []
        return {str(x) for x in raw}

    async def status(self) -> dict:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        me = await self._me(token) if token else None
        return {
            "configured": bool(token),
            "running": self.running,
            "bot": (me or {}).get("username"),
            "allowed_user_ids": self.ctx.settings.get("telegram", {}).get("allowed_user_ids", []),
            "seen": self._senders(),
        }

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> dict:
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not configured")
        if self.running:
            return await self.status()
        me = await self._me(token)
        if me is None:
            raise ValueError("Telegram rejected the token. Check it with @BotFather and paste it again.")
        if not self._allowed():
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

    # ------------------------------------------------------------ pairing

    async def detect(self, timeout_s: float = DETECT_TIMEOUT_S) -> dict:
        """Wait for the next message to the bot and return the refreshed status.

        When the bot is running the poller is the only getUpdates consumer, so
        we just watch the senders it records. When it is not, we drain any
        backlog and long-poll ourselves; the offset keeps the next start from
        replaying messages consumed here.
        """
        token = await self.ctx.vault.get("TELEGRAM_BOT_TOKEN")
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not configured")
        timeout_s = max(0.0, min(float(timeout_s), 60.0))
        deadline = time.monotonic() + timeout_s
        started = time.monotonic()

        if self.running:
            while not self._fresh_since(started) and time.monotonic() < deadline:
                await asyncio.sleep(0.4)
            return await self.status()

        async with httpx.AsyncClient(timeout=max(20.0, timeout_s + 15)) as client:
            # Drop the backlog: an old message should not be replayed as if it
            # had just arrived.
            await self._drain(client, token)
            while time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                updates = await self._updates(client, token, timeout=min(20.0, remaining))
                for update in updates:
                    message = update.get("message")
                    if message:
                        self._record(message)
                if self._fresh_since(started):
                    break
        return await self.status()

    def _fresh_since(self, started: float) -> bool:
        return any(entry["_ts"] >= started for entry in self._seen.values())

    def _record(self, message: dict) -> None:
        sender = message.get("from") or {}
        user_id = str(sender.get("id") or "")
        if not user_id:
            return
        chat = message.get("chat") or {}
        now = time.monotonic()
        self._seen[user_id] = {
            "user_id": user_id,
            "username": sender.get("username") or "",
            "name": " ".join(
                part for part in (sender.get("first_name"), sender.get("last_name")) if part
            ),
            "chat_id": str(chat.get("id") or ""),
            "chat_type": chat.get("type") or "",
            "chat_title": chat.get("title") or "",
            "seen_at": now_iso(),
            "_ts": now,
        }
        self._prune()

    def _prune(self) -> None:
        cutoff = time.monotonic() - SEEN_TTL_S
        for user_id in [key for key, entry in self._seen.items() if entry["_ts"] < cutoff]:
            self._seen.pop(user_id, None)
        if len(self._seen) > SEEN_MAX:
            oldest = sorted(self._seen, key=lambda key: self._seen[key]["_ts"])
            for user_id in oldest[: len(self._seen) - SEEN_MAX]:
                self._seen.pop(user_id, None)

    def _senders(self) -> list[dict]:
        allowed = self._allowed()
        out = []
        for entry in sorted(self._seen.values(), key=lambda item: item["_ts"], reverse=True):
            row = {key: value for key, value in entry.items() if not key.startswith("_")}
            row["authorized"] = entry["user_id"] in allowed
            out.append(row)
        return out

    # ------------------------------------------------------------ messaging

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
        targets = sorted(self._allowed())
        icon = {"info": "💭", "success": "✓", "warning": "⚠", "error": "✕"}.get(level, "•")
        for chat_id in targets[:5]:
            await self.send(chat_id, f"{icon} *{title}*\n{body}")

    # ------------------------------------------------------------ polling

    async def _poll(self, token: str) -> None:
        log.info("telegram polling started")
        async with httpx.AsyncClient(timeout=70) as client:
            while not self._stopped:
                try:
                    updates = await self._updates(client, token, timeout=50.0)
                    for update in updates:
                        message = update.get("message")
                        if message:
                            self._record(message)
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
        self._record(message)
        if not self._allowed() or user_id not in self._allowed():
            log.warning("telegram: refused user %s (allowed: %s)", user_id, sorted(self._allowed()))
            await self._refuse(chat_id, user_id, message)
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

    async def _refuse(self, chat_id: int, user_id: str, message: dict) -> None:
        """Tell an unknown sender their own id (rate-limited), so pairing works
        from the phone: message the bot, receive the id, add it in Settings."""
        now = time.monotonic()
        if now - self._noticed.get(user_id, 0.0) < NOTICE_INTERVAL_S:
            return
        self._noticed[user_id] = now
        text = _REFUSAL.format(user_id=user_id)
        if (message.get("chat") or {}).get("type") not in (None, "private"):
            text += _REFUSAL_NON_PRIVATE
        await self.send(chat_id, text)

    # ------------------------------------------------------------ Telegram API

    async def _api(
        self, client: httpx.AsyncClient, token: str, method: str, params: dict | None = None
    ) -> dict:
        resp = await client.get(API.format(token=token, method=method), params=params or {})
        if resp.status_code == 200:
            return resp.json()
        detail = ""
        with contextlib.suppress(ValueError):
            detail = str(resp.json().get("description") or "")
        if resp.status_code in (401, 404):
            raise ValueError("Telegram rejected the bot token. Check it with @BotFather and paste it again.")
        if resp.status_code == 409:
            raise ValueError(
                "Telegram refused long polling (another bot instance or a webhook is using this token): "
                + (detail or "conflict")
            )
        raise ValueError(f"Telegram API error {resp.status_code}: {detail or 'unknown error'}")

    async def _me(self, token: str) -> dict | None:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                return (await self._api(client, token, "getMe")).get("result") or None
        except (httpx.HTTPError, ValueError):
            return None

    async def _updates(self, client: httpx.AsyncClient, token: str, *, timeout: float) -> list[dict]:
        """One getUpdates call; advances `_offset` and serialises consumers."""
        async with self._lock:
            body = await self._api(
                client,
                token,
                "getUpdates",
                {
                    "offset": self._offset,
                    "timeout": max(0, int(timeout)),
                    "allowed_updates": dumps(["message"]),
                },
            )
        updates = body.get("result") or []
        for update in updates:
            self._offset = max(self._offset, int(update["update_id"]) + 1)
        return updates

    async def _drain(self, client: httpx.AsyncClient, token: str) -> None:
        """Acknowledge updates already waiting so detection only sees new ones."""
        async with self._lock:
            body = await self._api(client, token, "getUpdates", {"offset": -1, "timeout": 0})
            updates = body.get("result") or []
            if updates:
                self._offset = max(self._offset, max(int(u["update_id"]) for u in updates) + 1)
                await self._api(
                    client,
                    token,
                    "getUpdates",
                    {"offset": self._offset, "timeout": 0},
                )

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
