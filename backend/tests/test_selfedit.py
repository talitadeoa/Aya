"""Self-edit lifecycle against a throwaway copy of the repo layout (no real edits)."""

from __future__ import annotations

import pytest


@pytest.fixture
async def fake_repo(tmp_path, monkeypatch):
    """A minimal repo with a backend/ and frontend/ so validation has real steps."""
    root = tmp_path / "repo"
    (root / "backend" / "aya").mkdir(parents=True)
    (root / "backend" / "tests").mkdir(parents=True)
    (root / "backend" / "aya" / "hello.py").write_text("VALUE = 1\n")
    (root / "backend" / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n"
    )
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "frontend" / "src" / "app.css").write_text(":root { --accent-1: #fff; }\n")
    monkeypatch.setenv("AYA_REPO_ROOT", str(root))

    from aya.config import Config
    from aya.main import build_context, wire

    ctx = build_context(Config())
    await wire(ctx)
    yield ctx, root
    await ctx.db.close()


@pytest.mark.asyncio
async def test_checkpoint_and_rollback(fake_repo):
    ctx, root = fake_repo
    checkpoint = await ctx.selfedit.begin("mudar layout", "ajustar css")
    assert checkpoint.id.startswith("cp_")

    # Edit a self file through the same confinement tools use.
    (root / "frontend" / "src" / "app.css").write_text(":root { --accent-1: #000; }\n")
    status = ctx.selfedit.status(checkpoint.id)
    assert "frontend/src/app.css" in status["changed_files"]

    result = await ctx.selfedit.rollback(checkpoint.id)
    assert result["restored_files"] >= 1
    assert (root / "frontend" / "src" / "app.css").read_text().startswith(":root { --accent-1: #fff")


@pytest.mark.asyncio
async def test_publish_requires_validation(fake_repo):
    ctx, _root = fake_repo
    checkpoint = await ctx.selfedit.begin("publicar sem validar")
    with pytest.raises(PermissionError):
        await ctx.selfedit.publish(checkpoint.id)


@pytest.mark.asyncio
async def test_validation_failure_blocks_publish(fake_repo):
    ctx, root = fake_repo
    checkpoint = await ctx.selfedit.begin("quebrar teste")
    (root / "backend" / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert False, 'intencional'\n"
    )
    result = await ctx.selfedit.validate(checkpoint.id)
    assert result["ok"] is False
    with pytest.raises(PermissionError):
        await ctx.selfedit.publish(checkpoint.id)


@pytest.mark.asyncio
async def test_protected_file_requires_force(fake_repo):
    ctx, root = fake_repo
    (root / "CONTRACTS.md").write_text("# Contracts\n")
    checkpoint = await ctx.selfedit.begin("editar contrato")
    (root / "CONTRACTS.md").write_text("# Contracts (edited)\n")
    await ctx.selfedit.validate(checkpoint.id)
    with pytest.raises(PermissionError):
        await ctx.selfedit.publish(checkpoint.id)
    # A [force] summary lets it through after explicit user confirmation.
    forced = await ctx.selfedit.begin("editar contrato", "[force] autorizado pelo usuário")
    (root / "CONTRACTS.md").write_text("# Contracts (forced)\n")
    await ctx.selfedit.validate(forced.id)
    result = await ctx.selfedit.publish(forced.id)
    assert "CONTRACTS.md" in result["changed_files"]
