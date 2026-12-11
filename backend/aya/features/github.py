"""GitHub sync: tasks <-> issues/milestones for projects that opt in.

Design: sync is explicit and idempotent.
  push(project)  -> create missing issues for tasks flagged for sync (github_issue_number NULL)
  pull(project)  -> import issue state changes and new issues as tasks
Tasks store issue numbers in `meta`-style columns? No — tasks table has no issue
column, so we keep the mapping in a dedicated table `github_links` created here.
Projects that never call this are untouched: no background polling, no LLM.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..models import TaskCreate, TaskUpdate, now_iso

log = logging.getLogger("aya.github")

API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


class GitHubService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus

    async def _ensure_schema(self) -> None:
        await self.db.execute(
            """CREATE TABLE IF NOT EXISTS github_links (
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                issue_number INTEGER NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (task_id)
            )"""
        )

    async def _token(self) -> str:
        token = await self.ctx.vault.get("GITHUB_TOKEN")
        if not token:
            raise GitHubError("GITHUB_TOKEN não configurado (Configurações → Chaves de API)")
        return token

    def _repo_parts(self, repo_url: str | None) -> tuple[str, str]:
        if not repo_url:
            raise GitHubError("projeto sem repo_url")
        url = repo_url.removesuffix(".git").rstrip("/")
        parts = url.split("github.com/")[-1].split("/")
        if len(parts) < 2:
            raise GitHubError(f"repo_url inválida: {repo_url}")
        return parts[0], parts[1]

    async def _request(self, method: str, path: str, token: str, **kwargs) -> Any:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(
                method,
                f"{API}{path}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                **kwargs,
            )
        if resp.status_code >= 400:
            raise GitHubError(f"GitHub {resp.status_code}: {resp.text[:200]}")
        return resp.json() if resp.content else {}

    async def status(self, project_id: str) -> dict:
        await self._ensure_schema()
        project = await self.ctx.projects.get(project_id)
        if project is None:
            raise GitHubError("projeto não encontrado")
        rows = await self.db.fetchall(
            "SELECT task_id, issue_number FROM github_links WHERE project_id=?", (project_id,)
        )
        linked = {r["task_id"]: r["issue_number"] for r in rows}
        tasks = await self.ctx.projects.tasks(project_id)
        return {
            "repo": project.repo_url,
            "repo_parseable": bool(project.repo_url and "github.com/" in project.repo_url),
            "token_configured": bool(await self.ctx.vault.get("GITHUB_TOKEN")),
            "linked": len(linked),
            "unlinked": sum(1 for t in tasks if t.id not in linked and t.status != "cancelled"),
            "task_links": [{"task_id": t.id, "issue": linked.get(t.id)} for t in tasks if t.id in linked],
        }

    async def push(self, project_id: str) -> dict:
        """Create issues for tasks that don't have one; update titles/state."""
        await self._ensure_schema()
        project = await self.ctx.projects.get(project_id)
        if project is None:
            raise GitHubError("projeto não encontrado")
        token = await self._token()
        owner, repo = self._repo_parts(project.repo_url)
        tasks = await self.ctx.projects.tasks(project_id)
        links = {
            r["task_id"]: r["issue_number"]
            for r in await self.db.fetchall(
                "SELECT task_id, issue_number FROM github_links WHERE project_id=?", (project_id,)
            )
        }
        created = updated = 0
        for task in tasks:
            if task.status == "cancelled":
                continue
            labels = [task.milestone] if task.milestone else []
            issue_number = links.get(task.id)
            try:
                if issue_number is None:
                    issue = await self._request(
                        "POST", f"/repos/{owner}/{repo}/issues", token,
                        json={
                            "title": task.title,
                            "body": (task.description or "") + f"\n\n---\n_Aya task `{task.id}`_",
                            "labels": labels,
                        },
                    )
                    issue_number = int(issue["number"])
                    await self.db.execute(
                        "INSERT OR REPLACE INTO github_links(project_id, task_id, issue_number, updated_at)"
                        " VALUES(?,?,?,?)",
                        (project_id, task.id, issue_number, now_iso()),
                    )
                    created += 1
                elif task.status == "done":
                    await self._request(
                        "PATCH", f"/repos/{owner}/{repo}/issues/{issue_number}", token,
                        json={"state": "closed"},
                    )
                    updated += 1
                else:
                    await self._request(
                        "PATCH", f"/repos/{owner}/{repo}/issues/{issue_number}", token,
                        json={"title": task.title, "body": (task.description or "")[:60000],
                              "labels": labels},
                    )
                    updated += 1
            except GitHubError as exc:
                log.warning("github push task %s: %s", task.id, exc)
                return {"ok": False, "error": str(exc), "created": created, "updated": updated}
        return {"ok": True, "created": created, "updated": updated, "repo": f"{owner}/{repo}"}

    async def pull(self, project_id: str) -> dict:
        """Import closed/open issue state; create local tasks for new issues."""
        await self._ensure_schema()
        project = await self.ctx.projects.get(project_id)
        if project is None:
            raise GitHubError("projeto não encontrado")
        token = await self._token()
        owner, repo = self._repo_parts(project.repo_url)
        issues = await self._request(
            "GET", f"/repos/{owner}/{repo}/issues?state=all&per_page=100", token
        )
        if not isinstance(issues, list):
            raise GitHubError("resposta inesperada do GitHub")
        links = {
            r["issue_number"]: r["task_id"]
            for r in await self.db.fetchall(
                "SELECT task_id, issue_number FROM github_links WHERE project_id=?", (project_id,)
            )
        }
        updated = imported = 0
        for issue in issues:
            if "pull_request" in issue:
                continue
            number = int(issue["number"])
            task_id = links.get(number)
            if task_id:
                task = await self.ctx.projects.get_task(task_id)
                if task is None:
                    continue
                desired = "done" if issue["state"] == "closed" else (
                    "in_progress" if any(label.get("name") == "in-progress" for label in issue.get("labels", [])) else task.status
                )
                if desired != task.status:
                    await self.ctx.projects.update_task(task_id, TaskUpdate(status=desired))
                    updated += 1
            else:
                task = await self.ctx.projects.create_task(
                    TaskCreate(
                        title=issue["title"],
                        description=(issue.get("body") or "")[:4000],
                        project_id=project_id,
                        status="done" if issue["state"] == "closed" else "todo",
                    )
                )
                await self.db.execute(
                    "INSERT OR REPLACE INTO github_links(project_id, task_id, issue_number, updated_at)"
                    " VALUES(?,?,?,?)",
                    (project_id, task.id, number, now_iso()),
                )
                imported += 1
        await self.bus.publish("github.synced", {"project_id": project_id, "updated": updated, "imported": imported})
        return {"ok": True, "updated": updated, "imported": imported}
