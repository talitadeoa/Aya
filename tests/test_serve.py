"""Transporte do `aya serve`: rotas, autorização e framing SSE."""

from __future__ import annotations

import http.client
import json
import socket
from typing import Any

import pytest

from aya.interface.remote import RemoteUI
from aya.serve.server import ServeConfigError, ServeServer


class FakeTarget:
    def __init__(self) -> None:
        self.turnos: list[str] = []
        self.decisoes: list[tuple[str, str]] = []
        self.abortos = 0
        self._n = 0
        self.busy = False

    def health(self) -> dict[str, Any]:
        return {"model": "deepseek/flash", "db": "/tmp/aya.db"}

    def sessions(self) -> list[dict[str, Any]]:
        return [{"id": 1, "channel": "cli", "mode": "assistente"}]

    def models(self) -> list[dict[str, Any]]:
        return [
            {"slug": "deepseek/flash", "provider": "deepseek", "model": "flash", "current": True},
            {"slug": "commandcode/deepseek/deepseek-v4-flash", "provider": "commandcode",
             "model": "deepseek/deepseek-v4-flash", "current": False},
        ]

    def switch_model(self, slug: str) -> list[str]:
        if self.busy:
            raise RuntimeError("turno em andamento")
        if slug == "quebrado":
            raise ValueError("modelo invalido")
        self.trocas = getattr(self, "trocas", [])
        self.trocas.append(slug)
        return [f"modelo da próxima mensagem: {slug}"]

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        self.buscas = getattr(self, "buscas", [])
        self.buscas.append((query, limit))
        if query == "nada":
            return []
        return [
            {
                "title": "Impulsão",
                "rel_path": "Memoria/impulsao.md",
                "section": "Impulsão",
                "snippet": "vontade de mudar",
                "score": 0.1,
            }
        ][:limit]

    def turn(self, text: str) -> str:
        if self.busy:
            raise RuntimeError("turno em andamento")
        self._n += 1
        self.turnos.append(text)
        return f"r_{self._n}"

    def decide(self, request_id: str, decision: str) -> None:
        self.decisoes.append((request_id, decision))

    def abort(self) -> None:
        self.abortos += 1


@pytest.fixture()
def servidor():
    ui = RemoteUI()
    alvo = FakeTarget()
    srv = ServeServer(alvo, ui, host="127.0.0.1", port=0)
    url = srv.start()
    yield srv, alvo, ui, url
    srv.shutdown()


def _porta(url: str) -> int:
    return int(url.rsplit(":", 1)[1])


def _pedido(
    url: str,
    metodo: str,
    caminho: str,
    corpo: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", _porta(url), timeout=5)
    dados = json.dumps(corpo).encode() if corpo is not None else None
    cabecalhos = {"Content-Type": "application/json"}
    if token:
        cabecalhos["Authorization"] = f"Bearer {token}"
    conn.request(metodo, caminho, body=dados, headers=cabecalhos)
    resposta = conn.getresponse()
    bruto = resposta.read()
    conn.close()
    try:
        payload = json.loads(bruto or b"{}")
    except ValueError:
        payload = {"_bruto": bruto.decode(errors="replace")}
    return resposta.status, payload


def test_health_responde_modelo_e_banco(servidor):
    _, _, _, url = servidor
    status, corpo = _pedido(url, "GET", "/health")
    assert status == 200
    assert corpo["ok"] is True
    assert corpo["model"] == "deepseek/flash"


def test_models_exige_token_quando_configurado():
    ui = RemoteUI()
    srv = ServeServer(FakeTarget(), ui, host="127.0.0.1", port=0, token="segredo")
    url = srv.start()
    try:
        assert _pedido(url, "GET", "/models")[0] == 401
        assert _pedido(url, "GET", "/models", token="segredo")[0] == 200
    finally:
        srv.shutdown()


def test_model_troca_e_devolve_mensagens(servidor):
    _, alvo, _, url = servidor
    status, corpo = _pedido(
        url, "POST", "/model", {"model": "commandcode/deepseek/deepseek-v4-flash"}
    )
    assert status == 200
    assert corpo["ok"] is True
    assert "commandcode/deepseek/deepseek-v4-flash" in corpo["messages"][0]
    assert alvo.trocas == ["commandcode/deepseek/deepseek-v4-flash"]


def test_model_vazio_e_recusado(servidor):
    _, _, _, url = servidor
    status, corpo = _pedido(url, "POST", "/model", {"model": "  "})
    assert status == 400
    assert corpo["error"] == "empty_model"


def test_turn_agenda_e_devolve_run(servidor):
    _, alvo, _, url = servidor
    status, corpo = _pedido(url, "POST", "/turn", {"text": "oi"})
    assert status == 202
    assert corpo["run"] == "r_1"
    assert alvo.turnos == ["oi"]


def test_turn_vazio_e_recusado(servidor):
    _, alvo, _, url = servidor
    status, corpo = _pedido(url, "POST", "/turn", {"text": "   "})
    assert status == 400
    assert corpo["error"] == "empty_text"
    assert alvo.turnos == []


def test_abort_chama_o_motor(servidor):
    _, alvo, _, url = servidor
    status, _ = _pedido(url, "POST", "/abort")
    assert status == 200
    assert alvo.abortos == 1


def test_json_invalido_devolve_400(servidor):
    _, _, _, url = servidor
    conn = http.client.HTTPConnection("127.0.0.1", _porta(url), timeout=5)
    conn.request("POST", "/turn", body=b"{nao json", headers={"Content-Type": "application/json"})
    assert conn.getresponse().status == 400
    conn.close()


def test_token_obrigatorio_quando_configurado():
    ui = RemoteUI()
    srv = ServeServer(FakeTarget(), ui, host="127.0.0.1", port=0, token="segredo")
    url = srv.start()
    try:
        assert _pedido(url, "GET", "/sessions")[0] == 401
        assert _pedido(url, "GET", "/sessions", token="errado")[0] == 401
        assert _pedido(url, "GET", "/sessions", token="segredo")[0] == 200
        assert _pedido(url, "POST", "/turn", {"text": "oi"})[0] == 401
    finally:
        srv.shutdown()


def test_bind_na_rede_sem_token_e_recusado():
    with pytest.raises(ServeConfigError, match="AYA_SERVE_TOKEN"):
        ServeServer(FakeTarget(), RemoteUI(), host="203.0.113.10", port=0)


def _ler_evento(resposta, limite: int = 12) -> dict | None:
    """Le um bloco SSE (id / event / data / linha vazia) e devolve o data."""
    for _ in range(limite):
        linha = resposta.fp.readline().decode()
        if not linha:
            return None
        if linha.startswith("data: "):
            return json.loads(linha[len("data: ") :])
    return None


def test_sse_entrega_evento_com_id_e_nome(servidor):
    _, _, ui, url = servidor
    conn = http.client.HTTPConnection("127.0.0.1", _porta(url), timeout=5)
    conn.request("GET", "/events")
    resposta = conn.getresponse()
    assert resposta.status == 200
    assert resposta.getheader("Content-Type", "").startswith("text/event-stream")

    ui.info("primeiro")
    linhas: list[str] = []
    while len(linhas) < 4:
        linha = resposta.fp.readline().decode()
        if not linha:
            break
        linhas.append(linha.rstrip("\n"))
    conn.close()

    campos = dict(linha.split(": ", 1) for linha in linhas if ": " in linha)
    assert campos["event"] == "notice"
    assert campos["id"] == "1"
    assert json.loads(campos["data"])["text"] == "primeiro"


def test_sse_reconecta_com_since(servidor):
    _, _, ui, url = servidor
    ui.info("perdido")
    ui.info("tambem perdido")
    conn = http.client.HTTPConnection("127.0.0.1", _porta(url), timeout=5)
    conn.request("GET", "/events?since=2")
    resposta = conn.getresponse()
    ui.info("novo")
    evento = _ler_evento(resposta)
    conn.close()
    assert evento is not None
    assert evento["text"] == "novo"
    assert evento["seq"] == 3


def test_porta_ja_em_uso_levanta_oserror(servidor):
    srv, _, _, _url = servidor
    host, porta = srv.address
    with pytest.raises(OSError):
        ServeServer(FakeTarget(), RemoteUI(), host=host, port=porta)


def test_nao_aceita_conexao_apos_shutdown(servidor):
    srv, _, _, url = servidor
    srv.shutdown()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", _porta(url)), timeout=1).close()


def test_health_quebrado_devolve_json_e_nao_resposta_vazia(servidor):
    """Regressão: `mode_name` era chamado como função e /health sumia."""
    _, alvo, _, url = servidor

    def explodir() -> dict[str, Any]:
        raise TypeError("'str' object is not callable")

    alvo.health = explodir  # type: ignore[method-assign]
    status, corpo = _pedido(url, "GET", "/health")
    assert status == 500
    assert corpo["error"] == "health_failed"
    assert "not callable" in corpo["message"]


def test_get_serve_a_pagina_web_sem_build():
    """`GET /` deixa de ser 404: entrega a pagina unica do cliente web."""
    ui = RemoteUI()
    srv = ServeServer(FakeTarget(), ui, host="127.0.0.1", port=0)
    url = srv.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", _porta(url), timeout=5)
        conn.request("GET", "/")
        resposta = conn.getresponse()
        corpo = resposta.read().decode()
        conn.close()
        assert resposta.status == 200
        assert resposta.getheader("Content-Type", "").startswith("text/html")
        # contrato minimo com o servidor: os quatro caminhos que a tela usa
        for rota in ("/events", "/turn", "/permission/", "/search"):
            assert rota in corpo
        # O token fica no navegador (opt-in, via modulo compartilhado); a
        # pagina carrega esse modulo em vez de guardar segredo no HTML.
        assert "/static/shared.js" in corpo
        assert "lembrar" in corpo
    finally:
        srv.shutdown()


def test_pagina_web_e_publica_mas_nao_expoe_token():
    ui = RemoteUI()
    srv = ServeServer(FakeTarget(), ui, host="127.0.0.1", port=0, token="segredo")
    url = srv.start()
    try:
        status, corpo = _pedido(url, "GET", "/")
        assert status == 200
        assert "segredo" not in str(corpo)
        assert "segredo" not in srv.address[0]
    finally:
        srv.shutdown()


# ------------------------------------------- provedor e raciocinio no chat
def _alvo_com_switching() -> FakeTarget:
    alvo = FakeTarget()

    def switching() -> dict[str, Any]:
        return {
            "provider": "deepseek",
            "label": "DeepSeek",
            "providers": [
                {"name": "deepseek", "label": "DeepSeek", "current": True,
                 "has_key": True, "masked": "sk-…1234", "key_env": "DEEPSEEK_API_KEY"},
                {"name": "opendesign", "label": "OpenDesign", "current": False,
                 "has_key": False, "masked": "", "key_env": "OPENDESIGN_API_KEY"},
            ],
            "thinking": {"level": "", "options": [
                {"key": "", "label": "padrão", "current": True},
                {"key": "alto", "label": "alto", "current": False},
            ]},
        }

    def switch_provider(provider: str, model: str = "") -> list[str]:
        if alvo.busy:
            raise RuntimeError("turno em andamento")
        if provider == "quebrado":
            raise ValueError("provedor desconhecido")
        alvo.provider = (provider, model)  # type: ignore[attr-defined]
        return [f"provedor: {provider}/{model or '(padrão)'}"]

    def set_thinking(level: str) -> list[str]:
        if level == "inventado":
            raise ValueError("nivel de raciocinio invalido")
        alvo.thinking = level  # type: ignore[attr-defined]
        return [f"raciocínio: {level or 'padrão'}"]

    def set_provider_key(provider: str, value: str) -> dict[str, Any]:
        if provider == "ollama":
            raise ValueError("ollama nao usa chave de API")
        return {"ok": True, "provider": provider, "key": "X_API_KEY", "masked": "sk-…9999"}

    alvo.switching = switching  # type: ignore[attr-defined]
    alvo.switch_provider = switch_provider  # type: ignore[attr-defined]
    alvo.set_thinking = set_thinking  # type: ignore[attr-defined]
    alvo.set_provider_key = set_provider_key  # type: ignore[attr-defined]
    return alvo


def test_switching_lista_provedores_e_raciocinio():
    alvo = _alvo_com_switching()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        status, corpo = _pedido(url, "GET", "/switching")
    finally:
        srv.shutdown()
    assert status == 200
    assert corpo["provider"] == "deepseek"
    assert [p["label"] for p in corpo["providers"]] == ["DeepSeek", "OpenDesign"]
    assert corpo["thinking"]["options"][0]["key"] == ""


def test_provider_troca_e_devolve_engine():
    alvo = _alvo_com_switching()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        status, corpo = _pedido(
            url, "POST", "/provider", {"provider": "opendesign", "model": "deepseek-v4.1-flash"}
        )
    finally:
        srv.shutdown()
    assert status == 200
    assert corpo["messages"] == ["provedor: opendesign/deepseek-v4.1-flash"]
    assert corpo["engine"]["model"] == "deepseek/flash"  # o health do fake nao muda


def test_provider_invalido_e_422_e_ocupado_409():
    alvo = _alvo_com_switching()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        status, corpo = _pedido(url, "POST", "/provider", {"provider": "quebrado"})
        assert (status, corpo["error"]) == (422, "bad_provider")
        alvo.busy = True
        status, corpo = _pedido(url, "POST", "/provider", {"provider": "deepseek"})
        assert (status, corpo["error"]) == (409, "busy")
    finally:
        srv.shutdown()


def test_thinking_grava_e_recusa_nivel_invalido():
    alvo = _alvo_com_switching()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        status, corpo = _pedido(url, "POST", "/thinking", {"level": "alto"})
        assert status == 200
        assert alvo.thinking == "alto"  # type: ignore[attr-defined]
        status, corpo = _pedido(url, "POST", "/thinking", {"level": "inventado"})
        assert (status, corpo["error"]) == (422, "bad_thinking")
    finally:
        srv.shutdown()


def test_provider_key_grava_e_nao_devolve_a_chave():
    alvo = _alvo_com_switching()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)
    url = srv.start()
    try:
        status, corpo = _pedido(
            url, "POST", "/provider/key/opendesign", {"value": "sk-segredo-9999"}
        )
        assert status == 200
        assert corpo["masked"] == "sk-…9999"
        assert "sk-segredo-9999" not in json.dumps(corpo)
        status, corpo = _pedido(url, "POST", "/provider/key/ollama", {"value": "x"})
        assert (status, corpo["error"]) == (422, "bad_key")
    finally:
        srv.shutdown()
