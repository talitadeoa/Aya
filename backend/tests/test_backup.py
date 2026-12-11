"""Backup round-trip: export, inspect, import — over a live wired context.

The point of these tests is that a restore puts the person's state back, not
just that files move: rows, brain notes, skills and (optionally) secrets.
"""

from __future__ import annotations

import pytest

from aya.features.backup import BackupError

pytestmark = pytest.mark.asyncio


async def _seed(ctx, tmp_path):
    from aya.models import SessionCreate

    session = await ctx.sessions.create(SessionCreate())
    await ctx.db.execute(
        "INSERT INTO messages(id,session_id,role,content,meta,created_at) VALUES(?,?,?,?,?,?)",
        ("m_test1", session.id, "user", "olá memória", "{}", "2026-12-11T10:00:00+00:00"),
    )
    await ctx.settings.set("user_name", "Ana")
    await ctx.memory.write("preferences/gosto.md", "# Gosto\n\nglass, editorial", title="Gosto")
    await ctx.skills.create_from_text(
        name="minha-skill", description="teste", instructions="# faça isso"
    )
    await ctx.vault.set("TEST_KEY", "segredo-123")
    return session


async def test_export_inspect_import_roundtrip(ctx, tmp_path):
    session = await _seed(ctx, tmp_path)
    out = await ctx.backup.export(include_secrets=True, destination=str(tmp_path / "bkp"))
    archive = out["path"]
    assert out["counts"]["sessions"] >= 1
    assert out["counts"]["messages"] >= 1
    assert out["secrets"] is True
    assert (tmp_path / "bkp" / out["name"]).stat().st_mode & 0o777 == 0o600

    # Wipe what the import should bring back.
    await ctx.db.execute("DELETE FROM messages")
    await ctx.db.execute("DELETE FROM sessions")
    await ctx.vault.delete("TEST_KEY")
    await ctx.memory.delete("preferences/gosto.md")
    assert await ctx.db.scalar("SELECT COUNT(*) FROM sessions") == 0

    info = await ctx.backup.inspect(archive)
    assert info["sessions"] >= 1 and info["secrets"] is True and info["notes"] >= 1

    result = await ctx.backup.import_archive(archive)
    assert result["ok"] is True
    assert result["rollback"]

    assert await ctx.sessions.get(session.id) is not None
    texts = await ctx.db.fetchall("SELECT content FROM messages WHERE session_id=?", (session.id,))
    assert [r["content"] for r in texts] == ["olá memória"]
    assert await ctx.vault.get("TEST_KEY") == "segredo-123"
    note = await ctx.memory.read("preferences/gosto.md")
    assert note is not None and "editorial" in note["content"]
    assert await ctx.skills.get_by_name("minha-skill") is not None
    # Conversation search was rebuilt over the imported rows.
    hits = await ctx.db.fetchall(
        "SELECT message_id FROM sessions_fts_idx WHERE sessions_fts_idx MATCH 'memória'"
    )
    assert any(r["message_id"] == "m_test1" for r in hits)


async def test_export_without_secrets_stays_portable(ctx, tmp_path):
    await _seed(ctx, tmp_path)
    out = await ctx.backup.export(include_secrets=False, destination=str(tmp_path / "bkp"))
    assert out["secrets"] is False
    info = await ctx.backup.inspect(out["path"])
    assert info["secrets"] is False

    await ctx.vault.delete("TEST_KEY")
    await ctx.backup.import_archive(out["path"])
    # No secret travelled, so the vault is untouched by the restore.
    assert await ctx.vault.get("TEST_KEY") is None


async def test_import_rejects_foreign_archive(ctx, tmp_path):
    bad = tmp_path / "nao-e-backup.tar.gz"
    import tarfile

    payload = tmp_path / "x.txt"
    payload.write_text("nada a ver")
    with tarfile.open(bad, "w:gz") as tar:
        tar.add(payload, arcname="x.txt")
    with pytest.raises(BackupError):
        await ctx.backup.inspect(str(bad))
    with pytest.raises(BackupError):
        await ctx.backup.import_archive(str(bad))
