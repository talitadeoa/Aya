"""Skills: reusable playbooks stored as folders with a SKILL.md.

A skill is `data/skills/<name>/SKILL.md` plus optional `tools.json`. The body
is instructions Aya can load with the `read_skill` tool; metadata carries the
tools a skill expects and the permissions it needs (surfaced in Settings and
audited on install/enable).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..models import Skill, SkillCreate, dumps, map_skill, new_id, now_iso
from ..security import audit

log = logging.getLogger("aya.skills")

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")


class SkillService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus
        self.root = ctx.config.skills_dir
        self.root.mkdir(parents=True, exist_ok=True)
        self._skills: dict[str, Skill] = {}
        self._by_name: dict[str, Skill] = {}

    def list_sync(self) -> list[Skill]:
        return [s for s in self._skills.values() if s.enabled]

    async def list(self, include_disabled: bool = True) -> list[Skill]:
        if not self._skills:
            await self.load_all()
        items = sorted(self._skills.values(), key=lambda s: s.name)
        return [s for s in items if include_disabled or s.enabled]

    BUILTIN_SKILLS = ("self-design",)

    async def load_all(self) -> None:
        # 0. Seed built-in skills from the repo's data/skills folder (idempotent).
        builtin_dir = self.ctx.config.repo_root / "data" / "skills"
        if builtin_dir.exists():
            for folder in sorted(p for p in builtin_dir.iterdir() if p.is_dir()):
                target = self.root / folder.name
                if not target.exists():
                    import shutil

                    shutil.copytree(folder, target)
        # 1. Import on-disk skill folders that are not registered yet.
        for folder in sorted(p for p in self.root.iterdir() if p.is_dir()):
            manifest = folder / "SKILL.md"
            if not manifest.exists():
                continue
            existing = await self.db.fetchone("SELECT id FROM skills WHERE name=?", (folder.name,))
            if existing:
                continue
            meta, body = _parse_manifest(manifest.read_text(errors="replace"))
            await self._register(
                name=folder.name,
                description=meta.get("description") or _first_paragraph(body),
                version=meta.get("version", "0.1.0"),
                tools=_list_value(meta.get("tools")),
                permissions=_list_value(meta.get("permissions")),
            )
        rows = await self.db.fetchall("SELECT * FROM skills")
        for row in rows:
            skill = map_skill(row)
            self._skills[skill.id] = skill
            self._by_name[skill.name] = skill

    async def _register(self, *, name: str, description: str, version: str,
                        tools: list[str], permissions: list[str], enabled: int = 1) -> Skill:
        sid = new_id("sk")
        now = now_iso()
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        await self.db.execute(
            "INSERT INTO skills(id,name,description,version,enabled,path,tools,permissions,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (sid, name, description[:400], version, enabled, str(folder), dumps(tools), dumps(permissions), now, now),
        )
        row = await self.db.fetchone("SELECT * FROM skills WHERE id=?", (sid,))
        skill = map_skill(row)
        self._skills[skill.id] = skill
        self._by_name[skill.name] = skill
        return skill

    async def get(self, skill_id: str) -> Skill | None:
        if not self._skills:
            await self.load_all()
        return self._skills.get(skill_id)

    async def get_by_name(self, name: str) -> Skill | None:
        if not self._skills:
            await self.load_all()
        return self._by_name.get(name)

    async def create_from_text(self, *, name: str, description: str, instructions: str,
                               tools: list[str] | None = None, permissions: list[str] | None = None) -> Skill:
        name = _slug(name)
        if not NAME_RE.match(name):
            raise ValueError("skill name must be kebab-case (a-z, 0-9, -)")
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        manifest = (
            f"---\ndescription: {description}\nversion: 0.1.0\n"
            f"tools: {json.dumps(tools or [])}\npermissions: {json.dumps(permissions or [])}\n---\n\n"
            + instructions.strip() + "\n"
        )
        (folder / "SKILL.md").write_text(manifest)
        await audit(self.db, "skill.create", {"name": name, "tools": tools or []})
        existing = await self.get_by_name(name)
        if existing:
            await self.db.execute(
                "UPDATE skills SET description=?, updated_at=? WHERE id=?",
                (description[:400], now_iso(), existing.id),
            )
            fresh = await self.db.fetchone("SELECT * FROM skills WHERE id=?", (existing.id,))
            skill = map_skill(fresh)
            self._skills[skill.id] = skill
            self._by_name[skill.name] = skill
        else:
            skill = await self._register(
                name=name, description=description, version="0.1.0",
                tools=tools or [], permissions=permissions or [],
            )
        self.bus.publish("skill.created", skill.model_dump())
        return skill

    async def create(self, data: SkillCreate) -> Skill:
        return await self.create_from_text(
            name=data.name, description=data.description, instructions=data.instructions or f"# {data.name}\n",
            tools=data.tools, permissions=data.permissions,
        )

    async def set_enabled(self, skill_id: str, enabled: bool) -> Skill | None:
        skill = await self.get(skill_id)
        if skill is None:
            return None
        await self.db.execute(
            "UPDATE skills SET enabled=?, updated_at=? WHERE id=?", (1 if enabled else 0, now_iso(), skill_id)
        )
        await audit(self.db, "skill.toggle", {"name": skill.name, "enabled": enabled})
        fresh = await self.db.fetchone("SELECT * FROM skills WHERE id=?", (skill_id,))
        updated = map_skill(fresh)
        self._skills[updated.id] = updated
        self._by_name[updated.name] = updated
        self.bus.publish("skill.updated", updated.model_dump())
        return updated

    async def read_instructions(self, name: str) -> str | None:
        skill = await self.get_by_name(name)
        if skill is None or not skill.enabled:
            return None
        manifest = Path(skill.path) / "SKILL.md"
        if not manifest.exists():
            return None
        _, body = _parse_manifest(manifest.read_text(errors="replace"))
        return body.strip()

    async def read_docs(self, name: str) -> str | None:
        """Full SKILL.md (frontmatter included) for the Settings drawer."""
        skill = await self.get_by_name(name)
        if skill is None:
            return None
        manifest = Path(skill.path) / "SKILL.md"
        return manifest.read_text(errors="replace") if manifest.exists() else None


def _parse_manifest(text: str) -> tuple[dict, str]:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            head, body = text[4:end], text[end + 5:]
            meta = {}
            for line in head.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip()
            return meta, body
    return {}, text


def _list_value(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
        return [str(v) for v in value] if isinstance(value, list) else []
    except ValueError:
        return [x.strip() for x in raw.strip("[]").split(",") if x.strip()]


def _first_paragraph(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line[:300]
    return ""


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
