"""Second Brain: Markdown files in a Git-friendly folder, FTS5-indexed.

Layout (data/brain):
  profile/ preferences/ projects/ decisions/ knowledge/ goals/
  automations/ learnings/ activity/ dreams/
Each file starts with optional YAML-ish frontmatter (`title:`, `tags:`).
The folder is a normal directory the user can `git init` and sync.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC
from pathlib import Path

from pydantic import BaseModel

from ..models import now_iso
from ..security import safe_relpath

log = logging.getLogger("aya.memory")

CATEGORIES = [
    "profile", "preferences", "projects", "decisions", "knowledge",
    "goals", "automations", "learnings", "activity", "dreams",
]
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are",
    "de", "da", "do", "das", "dos", "e", "o", "os", "as", "um", "uma", "para",
    "que", "com", "em", "no", "na", "meu", "minha", "sobre", "como",
}


class MemoryDisabled(RuntimeError):
    """Raised when a write is attempted while memory is switched off."""


class MemoryNote(BaseModel):
    path: str
    title: str
    category: str
    updated_at: str | None = None
    excerpt: str = ""


class SearchHit(BaseModel):
    path: str
    title: str
    category: str
    score: float
    excerpt: str


def _split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            head, body = text[4:end], text[end + 5:]
            meta: dict[str, str] = {}
            for line in head.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip().strip('"')
            return meta, body
    return {}, text


def _title_of(path: str, body: str, meta: dict[str, str]) -> str:
    if meta.get("title"):
        return meta["title"]
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return Path(path).stem.replace("-", " ").replace("_", " ").title()


def _tokens(query: str) -> list[str]:
    words = re.findall(r"[\wÀ-ÿ]{2,}", query.lower())
    return [w for w in words if w not in STOPWORDS][:12]


class MemoryService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus
        self.root = ctx.config.brain_dir
        self._ensure_layout()

    def _ensure_layout(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for cat in CATEGORIES:
            (self.root / cat).mkdir(exist_ok=True)
        readme = self.root / "README.md"
        if not readme.exists():
            readme.write_text(
                "# Second Brain\n\nMemória persistente da Aya em Markdown.\n"
                "Cada pasta é uma categoria; cada arquivo é uma nota. "
                "Este diretório pode ser versionado com `git init` e sincronizado.\n"
            )

    # ------------------------------------------------------------ io

    def _abs(self, rel: str) -> Path:
        rel = safe_relpath(rel)
        if not rel.endswith(".md"):
            rel += ".md"
        return self.root / rel

    async def read(self, rel: str) -> dict | None:
        try:
            path = self._abs(rel)
        except ValueError:
            return None
        if not path.exists() or not path.is_file():
            return None
        text = path.read_text(errors="replace")
        meta, body = _split_frontmatter(text)
        relpath = path.relative_to(self.root).as_posix()
        return {
            "path": relpath,
            "title": _title_of(relpath, body, meta),
            "content": text,
            "meta": meta,
            "updated_at": _mtime_iso(path),
        }

    async def write(self, rel: str, content: str, *, append: bool = False, title: str | None = None) -> dict:
        if not self.enabled:
            # Memory off: keep the agent from writing notes behind the user's
            # back (activity log, dreams). The tool reports this clearly.
            raise MemoryDisabled("memory is disabled in settings")
        path = self._abs(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        if append and path.exists():
            previous = path.read_text(errors="replace")
            content = previous.rstrip() + "\n\n" + content.strip() + "\n"
        if title and not content.lstrip().startswith("---"):
            content = f"---\ntitle: {title}\nupdated: {now_iso()}\n---\n\n{content.lstrip()}"
        path.write_text(content if content.endswith("\n") else content + "\n")
        relpath = path.relative_to(self.root).as_posix()
        await self._index(relpath, path.read_text(errors="replace"))
        self.bus.publish("memory.updated", {"path": relpath})
        meta, body = _split_frontmatter(path.read_text(errors="replace"))
        return {"path": relpath, "title": _title_of(relpath, body, meta), "bytes": path.stat().st_size}

    async def delete(self, rel: str) -> bool:
        try:
            path = self._abs(rel)
        except ValueError:
            return False
        if not path.exists():
            return False
        path.unlink()
        relpath = path.relative_to(self.root).as_posix()
        await self.db.execute("DELETE FROM memory_fts_idx WHERE path=?", (relpath,))
        await self.db.execute("DELETE FROM memory_fts WHERE path=?", (relpath,))
        self.bus.publish("memory.updated", {"path": relpath, "deleted": True})
        return True

    async def tree(self) -> list[dict]:
        out: list[dict] = []
        for cat in CATEGORIES:
            folder = self.root / cat
            if not folder.exists():
                continue
            notes = []
            for path in sorted(folder.rglob("*.md")):
                text = path.read_text(errors="replace")
                meta, body = _split_frontmatter(text)
                notes.append({
                    "path": path.relative_to(self.root).as_posix(),
                    "title": _title_of(path.name, body, meta),
                    "updated_at": _mtime_iso(path),
                })
            out.append({"category": cat, "count": len(notes), "notes": notes})
        return out

    async def dreams(self, limit: int = 30) -> list[dict]:
        folder = self.root / "dreams"
        if not folder.exists():
            return []
        items = []
        for path in sorted(folder.glob("*.md"), reverse=True)[:limit]:
            text = path.read_text(errors="replace")
            meta, body = _split_frontmatter(text)
            items.append({
                "path": path.relative_to(self.root).as_posix(),
                "title": _title_of(path.name, body, meta),
                "date": meta.get("date") or path.stem,
                "content": body.strip(),
            })
        return items

    # ------------------------------------------------------------ index

    async def reindex(self) -> int:
        if not self.enabled:
            return 0
        count = 0
        await self.db.execute("DELETE FROM memory_fts_idx")
        await self.db.execute("DELETE FROM memory_fts")
        for path in self.root.rglob("*.md"):
            rel = path.relative_to(self.root).as_posix()
            await self._index(rel, path.read_text(errors="replace"))
            count += 1
        log.info("indexed %d memory notes", count)
        return count

    async def _index(self, rel: str, text: str) -> None:
        meta, body = _split_frontmatter(text)
        title = _title_of(rel, body, meta)
        category = rel.split("/")[0] if "/" in rel else ""
        await self.db.execute("DELETE FROM memory_fts_idx WHERE path=?", (rel,))
        await self.db.execute(
            "INSERT INTO memory_fts_idx(path, title, body, category) VALUES(?,?,?,?)",
            (rel, title, body[:200_000], category),
        )
        await self.db.execute("DELETE FROM memory_fts WHERE path=?", (rel,))
        await self.db.execute(
            "INSERT OR REPLACE INTO memory_fts(path,title,body,category,updated_at) VALUES(?,?,?,?,?)",
            (rel, title, body[:200_000], category, now_iso()),
        )

    # ------------------------------------------------------------ search

    async def search(self, query: str, *, limit: int = 5, category: str | None = None) -> list[SearchHit]:
        terms = _tokens(query)
        if not terms:
            return []
        match = " OR ".join(f'"{t}"*' for t in terms)
        sql = (
            "SELECT path, title, category, snippet(memory_fts_idx, 2, '…', '…', '…', 24) AS excerpt,"
            " bm25(memory_fts_idx, 0, 4.0, 1.0, 0.5) AS score"
            " FROM memory_fts_idx WHERE memory_fts_idx MATCH ?"
        )
        params: list = [match]
        if category:
            sql += " AND category = ?"
            params.append(category)
        sql += " ORDER BY score LIMIT ?"
        params.append(limit)
        try:
            rows = await self.db.fetchall(sql, params)
        except Exception as exc:  # malformed FTS query fallback
            log.warning("fts query failed: %s", exc)
            rows = []
        hits = [
            SearchHit(
                path=r["path"], title=r["title"], category=r["category"],
                score=-float(r["score"] or 0), excerpt=(r["excerpt"] or "").replace("\n", " ")[:280],
            )
            for r in rows
        ]
        if len(hits) < limit:
            # Title/path substring fallback for names FTS tokenization misses.
            extra = await self.db.fetchall(
                "SELECT path, title, category, substr(body,1,220) AS excerpt FROM memory_fts"
                " WHERE (title LIKE ? OR path LIKE ?) AND path NOT IN ({}) LIMIT ?".format(
                    ",".join("?" * len(hits)) or "''"
                ),
                (f"%{query}%", f"%{query}%", *[h.path for h in hits], limit - len(hits)),
            )
            hits.extend(
                SearchHit(path=r["path"], title=r["title"], category=r["category"],
                          score=0.0, excerpt=(r["excerpt"] or "").replace("\n", " ")[:280])
                for r in extra
            )
        return hits

    # ------------------------------------------------------------ settings

    @property
    def cfg(self) -> dict:
        return self.ctx.settings.get("memory", {}) or {}

    @property
    def enabled(self) -> bool:
        """Master switch: when off, no memory is injected or written."""
        return bool(self.cfg.get("enabled", True))

    async def context_for(self, query: str, *, project_id: str | None = None) -> str:
        """Compact memory block injected into the system prompt for a turn."""
        if not self.enabled:
            return ""
        hits = await self.search(query, limit=int(self.cfg.get("recall_limit", 5)))
        blocks = []
        char_budget = 6000
        used = 0
        for hit in hits:
            note = await self.read(hit.path)
            if note is None:
                continue
            body = re.sub(r"\n{3,}", "\n\n", note["content"]).strip()
            excerpt = body[:1600]
            if used + len(excerpt) > char_budget:
                break
            blocks.append(f"### {note['title']} ({hit.path})\n{excerpt}")
            used += len(excerpt)
        if project_id:
            project = await self.ctx.projects.get(project_id)
            if project:
                note = await self.read(f"projects/{_slug(project.name)}.md")
                if note and used + 1200 < char_budget:
                    blocks.insert(0, f"### Project memory ({note['path']})\n{note['content'][:1200]}")
        return "\n\n".join(blocks)

    # ------------------------------------------------------------ activity log

    async def log_activity(self, text: str) -> None:
        """Append one line to today's activity note (cheap, deterministic)."""
        if not self.enabled:
            return
        day = now_iso()[:10]
        rel = f"activity/{day}.md"
        line = f"- {now_iso()[11:16]} · {text.strip()[:300]}"
        await self.write(rel, line, append=True, title=f"Atividade {day}")


def _mtime_iso(path: Path) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(timespec="seconds")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "project"
