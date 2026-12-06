"""As 10 rotas das pendencias (`/pendencias/*` e o alias `/backlog/*`).

**Por que este arquivo existe:** a suite do repo publico nao cobria nenhuma
dessas rotas — a cobertura vivia so no repo do perfil. Quando o `server.py`
virou tabela de rotas (F1), as dez sumiram e o CI do nucleo ficou verde. Hoje
elas sao do motor (`aya/serve/rotas/pendencias.py`), entao a matriz completa e'
coberta aqui, que e' o repo de quem sempre esta instalado.

O contrato e o mesmo de `tests/test_serve_rotas.py` (status/codigo), com um
alvo no formato do `OrchestratorTarget`: as rotas so' chamam os metodos
`pendencias_*` do alvo. O alias `/backlog/*` responde pelo mesmo handler —
link salvo, `[backlog]` do TOML antigo e cliente aberto continuam valendo.
"""

from __future__ import annotations

from typing import Any

import pytest

from aya.interface.remote import RemoteUI
from aya.serve.server import ServeServer
from tests.http_de_teste import pedir


class AlvoComPendencias:
    """Alvo com os metodos do backlog, no formato do `OrchestratorTarget`."""

    def __init__(self) -> None:
        self.pedidos: list[tuple[str, Any]] = []
        self.erro: Exception | None = None

    # ---- o minimo que toda rota do transporte pode chamar
    def health(self) -> dict[str, Any]:
        return {}

    def sessions(self) -> list[dict[str, Any]]:
        return []

    def models(self) -> list[dict[str, Any]]:
        return []

    def switch_model(self, slug: str) -> list[str]:
        return []

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        return []

    def turn(self, text: str) -> str:
        return "r_1"

    def decide(self, request_id: str, decision: str) -> None:
        return None

    def abort(self) -> None:
        return None

    # ---- backlog
    def _registrar(self, acao: str, *args: Any) -> None:
        self.pedidos.append((acao, args))
        if self.erro is not None:
            raise self.erro

    def pendencias_snapshot(self) -> dict[str, Any]:
        self._registrar("snapshot")
        return {"groups": [], "counts": {"pending": 0}}

    def pendencias_sync(self) -> Any:
        self._registrar("sync")

        async def resultado() -> dict[str, Any]:
            return {"inserted": 2}

        return resultado()

    def run_awaitable(self, aguardavel: Any, timeout: float = 60.0) -> Any:
        """Ponte do alvo real: o HTTP roda noutra thread, o awaitable no loop.

        Sem isto a rota `Corpo.JSON` que devolve coroutine nao tem onde esperar
        e responde 503 (`sem_motor`) -- era o que este teste pegava.
        """
        import asyncio

        return asyncio.run(aguardavel)

    def pendencias_add(self, text: str, project: str = "") -> dict[str, Any]:
        self._registrar("add", text, project)
        return {"id": 1, "title": text, "project": project}

    def pendencias_enqueue(self, item_id: int) -> dict[str, Any]:
        self._registrar("run", item_id)
        if item_id == 99:
            raise KeyError(item_id)
        return {"id": item_id, "status": "queued"}

    def pendencias_set_repo(self, project: str, repo: str) -> dict[str, Any]:
        self._registrar("repo", project, repo)
        if "/" not in repo:
            raise ValueError("repo deve ser dono/repo")
        return {"project": project, "repo": repo, "saved": True}

    def pendencias_set_project(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._registrar("project", dados)
        return {"project": dados.get("nome"), "saved": True}

    def pendencias_detect(self, pasta: str = "", repo: str = "") -> dict[str, Any]:
        self._registrar("detect", pasta, repo)
        return {"nome": "detectado", "repo": repo}

    def pendencias_set_item(self, item_id: int, campos: dict[str, Any]) -> dict[str, Any]:
        self._registrar("item", item_id, campos)
        return {"id": item_id, **campos}

    def pendencias_concluir(self, item_id: int) -> dict[str, Any]:
        self._registrar("done", item_id)
        return {"id": item_id, "status": "done"}

    def pendencias_remove(self, item_id: int) -> bool:
        self._registrar("remove", item_id)
        return True


@pytest.fixture()
def servidor():
    alvo = AlvoComPendencias()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    base = srv.start()
    try:
        yield alvo, base
    finally:
        srv.shutdown()


def _pedir(base: str, metodo: str, caminho: str, corpo: Any = None):
    """Adaptador local do `tests.http_de_teste.pedir` (2-tupla historica)."""
    r = pedir(base, metodo, caminho, corpo)
    return r.status, r.corpo


def test_pendencias_le_o_snapshot(servidor):
    alvo, base = servidor
    status, corpo = _pedir(base, "GET", "/backlog")
    assert status == 200 and corpo == {"groups": [], "counts": {"pending": 0}}
    assert alvo.pedidos == [("snapshot", ())]


def test_pendencias_sync_espera_o_awaitable_no_loop(servidor):
    _alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/sync", {})
    assert status == 200 and corpo["inserted"] == 2


def test_pendencias_add_enfileira_pelo_texto(servidor):
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/add", {"text": "novo", "project": "aya"})
    assert status == 200 and corpo["item"]["id"] == 1
    assert ("add", ("novo", "aya")) in alvo.pedidos


def test_pendencias_add_sem_texto_e_400(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/add", {})
    assert status == 400 and corpo["error"] == "empty_text"


def test_pendencias_run_devolve_202(servidor):
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/run", {"id": 1})
    assert status == 202 and corpo["item"]["status"] == "queued"
    assert ("run", (1,)) in alvo.pedidos


def test_pendencias_run_id_desconhecido_e_404(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/run", {"id": 99})
    assert status == 404 and corpo["error"] == "unknown_item"


def test_pendencias_run_sem_id_e_400(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/run", {})
    assert status == 400 and corpo["error"] == "missing_id"


def test_pendencias_repo_valida_nome_e_grava(servidor):
    alvo, base = servidor
    status, corpo = _pedir(
        base, "POST", "/backlog/repo", {"project": "youtube", "repo": "dono/youtube"}
    )
    assert status == 200 and corpo["repo"] == "dono/youtube"
    assert ("repo", ("youtube", "dono/youtube")) in alvo.pedidos

    assert _pedir(base, "POST", "/backlog/repo", {"repo": "dono/youtube"})[1]["error"] == (
        "missing_project"
    )
    assert _pedir(base, "POST", "/backlog/repo", {"project": "youtube"})[1]["error"] == (
        "missing_repo"
    )
    status, corpo = _pedir(
        base, "POST", "/backlog/repo", {"project": "youtube", "repo": "sem-barra"}
    )
    assert status == 400 and corpo["error"] == "bad_repo"


def test_pendencias_project_exige_nome(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/project", {"nome": "animacao"})
    assert status == 200 and corpo["saved"] is True
    status, corpo = _pedir(base, "POST", "/backlog/project", {})
    assert status == 400 and corpo["error"] == "missing_project"


def test_pendencias_detect_nao_grava(servidor):
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/detect", {"pasta": "~/x"})
    assert status == 200 and corpo["nome"] == "detectado"
    assert ("detect", ("~/x", "")) in alvo.pedidos


def test_pendencias_item_edita_campos_conhecidos(servidor):
    alvo, base = servidor
    status, corpo = _pedir(
        base, "POST", "/backlog/item", {"id": 3, "size": "p", "executor": "pasta"}
    )
    assert status == 200 and corpo["item"]["size"] == "p"
    assert ("item", (3, {"size": "p", "executor": "pasta"})) in alvo.pedidos


def test_pendencias_done_e_remove(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/backlog/done", {"id": 7})
    assert status == 200 and corpo["item"]["status"] == "done"
    status, corpo = _pedir(base, "POST", "/backlog/remove", {"id": 7})
    assert status == 200 and corpo["removed"] is True


def test_pendencias_indisponivel_e_503_em_todas_as_rotas():
    """Motor generico (sem o mixin): 503 `pendencias_unavailable`, nunca 404."""

    class AlvoGenerico(AlvoComPendencias):
        pendencias_snapshot = None  # type: ignore[assignment]
        pendencias_sync = None  # type: ignore[assignment]
        pendencias_add = None  # type: ignore[assignment]
        pendencias_enqueue = None  # type: ignore[assignment]
        pendencias_set_repo = None  # type: ignore[assignment]
        pendencias_set_project = None  # type: ignore[assignment]
        pendencias_detect = None  # type: ignore[assignment]
        pendencias_set_item = None  # type: ignore[assignment]
        pendencias_concluir = None  # type: ignore[assignment]
        pendencias_remove = None  # type: ignore[assignment]

    srv = ServeServer(AlvoGenerico(), RemoteUI(), host="127.0.0.1", port=0)
    base = srv.start()
    try:
        matriz = (
            ("GET", "/backlog", None),
            ("POST", "/backlog/sync", {}),
            ("POST", "/backlog/add", {"text": "x"}),
            ("POST", "/backlog/run", {"id": 1}),
            ("POST", "/backlog/repo", {"project": "p", "repo": "d/p"}),
            ("POST", "/backlog/project", {"nome": "p"}),
            ("POST", "/backlog/detect", {}),
            ("POST", "/backlog/item", {"id": 1}),
            ("POST", "/backlog/done", {"id": 1}),
            ("POST", "/backlog/remove", {"id": 1}),
        )
        for metodo, rota, corpo in matriz:
            status, payload = _pedir(base, metodo, rota, corpo)
            assert status == 503, (rota, status, payload)
            assert payload["error"] == "pendencias_unavailable", rota
    finally:
        srv.shutdown()


def test_pendencias_desligado_no_motor_e_503(servidor):
    alvo, base = servidor
    alvo.erro = RuntimeError("backlog desligado (backlog.enabled=false)")
    status, corpo = _pedir(base, "POST", "/backlog/run", {"id": 1})
    assert status == 503 and corpo["error"] == "pendencias_disabled"
