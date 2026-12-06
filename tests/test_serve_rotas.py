"""Matriz de contrato das rotas: `(metodo, rota, corpo) -> status`.

O `tests/test_serve.py` prova o transporte (SSE, token, cookie). Este arquivo
prova a **tabela**: toda rota responde o status que a tela espera, inclusive os
erros — e e o teste que impede a refatoracao do router de mudar um codigo de
volta. Se um status mudar de proposito, mude a linha aqui na mesma mudanca.
"""

from __future__ import annotations

import http.client
import json
from typing import Any

import pytest

from aya.interface.remote import RemoteUI
from aya.serve import rotas
from aya.serve.server import ServeServer


class Alvo:
    """Motor minimo: so o que qualquer alvo tem (o resto e 503)."""

    def health(self) -> dict[str, Any]:
        return {"model": "deepseek/flash"}

    def sessions(self) -> list[dict[str, Any]]:
        return []

    def models(self) -> list[dict[str, Any]]:
        return []

    def switch_model(self, slug: str) -> list[str]:
        if slug == "quebrado":
            raise ValueError("modelo invalido")
        if self.busy:
            raise RuntimeError("turno em andamento")
        return ["ok"]

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        return []

    def turn(self, text: str) -> str:
        if self.busy:
            raise RuntimeError("turno em andamento")
        return "r_1"

    def decide(self, request_id: str, decision: str) -> None:
        return None

    def abort(self) -> None:
        return None

    def __init__(self) -> None:
        self.busy = False


@pytest.fixture()
def base():
    srv = ServeServer(Alvo(), RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        yield url
    finally:
        srv.shutdown()


def _pedido(
    base: str, metodo: str, caminho: str, corpo: Any = None
) -> tuple[int, dict[str, Any]]:
    host, porta = base.removeprefix("http://").split(":")
    conexao = http.client.HTTPConnection(host, int(porta), timeout=10)
    dados = None
    if corpo is not None:
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
    cabecalhos = {"Content-Type": "application/json"} if dados else {}
    conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
    resposta = conexao.getresponse()
    bruto = resposta.read()
    conexao.close()
    try:
        return resposta.status, json.loads(bruto or b"{}")
    except ValueError:
        return resposta.status, {"_bruto": bruto.decode(errors="replace")}


# (metodo, rota, corpo, status). `None` no corpo = sem corpo.
MATRIZ: tuple[tuple[str, str, Any, int], ...] = (
    # publicas
    ("GET", "/health", None, 200),
    ("GET", "/", None, 200),
    ("GET", "/favicon.ico", None, 200),
    ("GET", "/static/shared.js", None, 200),
    ("GET", "/static/nao-existe.js", None, 404),
    ("GET", "/instances", None, 200),
    ("GET", "/session", None, 200),
    # leitura do chat
    ("GET", "/engine", None, 200),
    ("GET", "/modes", None, 200),
    ("GET", "/languages", None, 200),
    ("GET", "/views", None, 200),
    ("GET", "/commands", None, 200),
    ("GET", "/history", None, 200),
    ("GET", "/search", None, 200),
    ("GET", "/search?q=x&limit=9", None, 200),
    ("GET", "/sessions", None, 200),
    ("GET", "/models", None, 200),
    ("GET", "/voice", None, 200),
    # 503: alvo sem Control Center / sem voz / sem o metodo
    ("GET", "/automations", None, 503),
    ("GET", "/providers", None, 503),
    ("GET", "/switching", None, 503),
    ("POST", "/voice/listen", {}, 503),
    ("POST", "/voice/speak", {"text": "oi"}, 503),
    ("POST", "/provider", {"provider": "x"}, 503),
    ("POST", "/thinking", {"level": "alto"}, 503),
    ("POST", "/session/open", {"id": 1}, 503),
    ("POST", "/session/new", {}, 503),
    ("POST", "/automations/set", {"id": "x", "enabled": True}, 503),
    ("POST", "/automations/run", {"id": "x"}, 503),
    ("POST", "/proactive", {"enabled": True}, 503),
    # escrita do chat
    ("POST", "/turn", {"text": "oi"}, 202),
    ("POST", "/turn", {"text": "  "}, 400),
    ("POST", "/abort", {}, 200),
    ("POST", "/model", {"model": "x"}, 200),
    ("POST", "/model", {"model": ""}, 400),
    ("POST", "/model", {"model": "quebrado"}, 400),
    ("POST", "/permission/p1", {"decision": "once"}, 200),
    ("POST", "/permission/p1", {"decision": "sempre"}, 400),
    ("POST", "/chinese", {"enabled": True}, 400),
    ("POST", "/language", {}, 400),
    ("POST", "/voice/stop", {}, 200),
    ("POST", "/voice/upload", b"", 503),
    # painel: sem token configurado, nenhuma API existe
    ("GET", "/control", None, 503),
    ("GET", "/control/api/overview", None, 401),
    ("POST", "/control/api/session", {}, 503),
    ("DELETE", "/control/api/session", None, 200),
    # desconhecida
    ("GET", "/nao-existe", None, 404),
    ("POST", "/nao-existe", {}, 404),
)


@pytest.mark.parametrize(("metodo", "rota", "corpo", "status"), MATRIZ)
def test_matriz_de_rotas(base, metodo, rota, corpo, status):
    obtido, payload = _pedido(base, metodo, rota, corpo)
    assert obtido == status, payload


def test_json_invalido_e_400_em_rota_com_corpo(base):
    status, corpo = _pedido(base, "POST", "/turn", b"{nao json")
    assert status == 400 and corpo["error"] == "bad_json"


def test_body_grande_demais_e_413(base):
    from aya.serve.rotas.agente import UPLOAD_MAX_BYTES

    grande = b"RIFF" + b"\x00" * (UPLOAD_MAX_BYTES + 1)
    status, corpo = _pedido(base, "POST", "/voice/upload", grande)
    assert status == 413 and corpo["error"] == "audio_too_large"


def test_rota_do_perfil_entra_pelo_registro(base):
    """Rota de capacidade: mesma tabela, nenhuma edicao no nucleo."""

    def ola(ctx):
        ctx.json(200, {"ok": True})

    rotas.registrar(rotas.Rota("GET", "/teste/matriz", ola))
    try:
        assert _pedido(base, "GET", "/teste/matriz")[0] == 200
    finally:
        rotas.limpar()
    assert _pedido(base, "GET", "/teste/matriz")[0] == 404


def test_rota_do_perfil_nao_sombreia_a_do_nucleo():
    def ola(ctx):
        ctx.json(200, {"ok": True})

    with pytest.raises(ValueError, match=r"duplicada|sombreia"):
        rotas.registrar(rotas.Rota("GET", "/health", ola))


def test_prefixo_mais_longo_ganha():
    exata, prefixo, resto = rotas.encontrar("POST", "/provider/key/deepseek")
    assert exata is None and prefixo is not None
    assert prefixo.base == "/provider/key" and resto == "deepseek"


def test_publicas_nao_vao_alem_do_que_pode(base):
    publicas = {caminho for _metodo, caminho in rotas.rotas_publicas()}
    assert publicas == {
        "/",
        "/favicon.ico",
        "/health",
        "/instances",
        "/control",
        "/static/*",
        "/control/static/*",
    }
