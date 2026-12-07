"""Interrupcao do turno: o consumidor tem de saber que o turno terminou.

O botao "parar" do web chamava `AgentClient.abort`, que cancela a task do
turno. `asyncio.CancelledError` herda de `BaseException`, entao o
`except AgentCancelled` (o unico que emitia `TurnCancelled`) nunca rodava: quem
consumia os eventos ficava esperando o `stall_timeout` (90 s) para descobrir que
o turno tinha morrido. Nesse meio-tempo o `POST /turn` respondia 409 "a sessao
ja esta executando" -- a mensagem "a Aya ainda esta no turno anterior".

Os testes aqui cobrem os dois lados: o evento terminal sai, e o proximo turno e'
aceito imediatamente depois do abort.
"""

from __future__ import annotations

import asyncio

import pytest

from aya.agent.providers.base import ChatRequest, Finish, TextDelta
from aya.agent.runtime import AgentClient
from aya.config import Config


class ProvedorLento:
    """Stream que so' termina se ninguem cancelar (simula um turno em curso)."""

    name = "fake"
    base_url = "http://fake"

    def __init__(self, passos: int = 200) -> None:
        self.passos = passos
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        for indice in range(self.passos):
            await asyncio.sleep(0.02)
            yield TextDelta(f"t{indice} ")
        yield Finish("stop")

    async def list_models(self) -> list[str]:
        return ["fake-model"]

    async def ping(self) -> dict[str, str]:
        return {"provider": "fake"}

    async def aclose(self) -> None:
        return None


@pytest.fixture
def client(tmp_path, isolated_env) -> AgentClient:
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.agent.tools = False
    instancia = AgentClient(cfg, tmp_path / "proj")
    instancia._provider = ProvedorLento()
    return instancia


async def _drenar(client: AgentClient, por: float) -> list[str]:
    """Nomes dos eventos que chegarem em `por` segundos."""
    vistos: list[str] = []

    async def consumir() -> None:
        async for evento in client.stream_events():
            vistos.append(type(evento).__name__)

    tarefa = asyncio.create_task(consumir())
    await asyncio.sleep(por)
    tarefa.cancel()
    return vistos


async def test_abort_emite_turn_cancelled(client):
    """O consumidor descobre o fim do turno pelo evento, nao pelo timeout."""
    sessao = await client.create_session("teste")
    await client.prompt_async(sessao.id, "faz alguma coisa")
    await asyncio.sleep(0.1)
    await client.abort(sessao.id)

    vistos = await _drenar(client, 0.6)

    assert "TurnCancelled" in vistos
    # O turno nao pode ter "completado" com a resposta interrompida.
    assert "TurnCompleted" not in vistos


async def test_abort_deixa_a_sessao_idle_antes_de_retornar(client):
    """`abort` so' retorna depois que a sessao saiu de busy."""
    sessao = await client.create_session("teste")
    await client.prompt_async(sessao.id, "faz alguma coisa")
    await asyncio.sleep(0.1)
    assert await client.is_idle(sessao.id) is False

    await client.abort(sessao.id)

    assert await client.is_idle(sessao.id) is True


async def test_turno_novo_e_aceito_imediatamente_apos_abort(client):
    """Era aqui que vinha o 409 'a Aya ainda esta no turno anterior'."""
    sessao = await client.create_session("teste")
    await client.prompt_async(sessao.id, "primeiro")
    await asyncio.sleep(0.1)
    await client.abort(sessao.id)

    # Sem esperar stall_timeout: o turno seguinte tem de entrar na hora.
    await client.prompt_async(sessao.id, "segundo")

    assert (await client.session_status(sessao.id))["type"] == "busy"
    await client.abort(sessao.id)


async def test_abort_de_sessao_sem_turno_e_silencioso(client):
    """Parar sem nada rodando (clique duplo) nao pode explodir nem emitir."""
    sessao = await client.create_session("teste")

    await client.abort(sessao.id)

    assert await client.is_idle(sessao.id) is True
    assert await _drenar(client, 0.3) == []


# ------------------------------------------------------------------ transporte
# O `AgentClient` acima e' metade do caminho. O botao do web chama
# `POST /abort` -> `OrchestratorTarget.abort` -> `_abortar`, e o fim do turno
# passa por `_executar`. O defeito vivia exatamente nessa emenda: `_executar`
# so' terminava por timeout e `_abortar` emitia um `aborted` que a tela tratava
# como fim do turno -- dois donos para o mesmo evento.
class _OrquestradorFake:
    """O que o `OrchestratorTarget` usa do motor: sessao, client e a marca."""

    def __init__(self, interrompido: bool = False, resposta: str = "") -> None:
        self.session_id = "ses_teste"
        self.cfg = None
        self.last_turn_interrupted = interrompido
        self._resposta = resposta
        self.aborts = 0
        fake = self

        class _Cliente:
            @staticmethod
            async def abort(_sid: str) -> None:
                fake.aborts += 1
                fake.last_turn_interrupted = True

        self.client = _Cliente()

    async def answer_once(self, text: str, speak: bool = False, close: bool = True) -> str:
        self.texto = text
        return self._resposta


def _tipos(ui) -> list[str]:
    return [evento["type"] for evento in list(ui.history)]


async def test_turno_interrompido_fecha_como_um_unico_aborted():
    """Um abort = um `aborted`. Nem zero (era o bug) nem dois (o fix ingenuo)."""
    from aya.interface.remote import RemoteUI
    from aya.serve.app import OrchestratorTarget

    orq = _OrquestradorFake(interrompido=True)
    target = OrchestratorTarget(orq, RemoteUI())

    await target._executar("faz alguma coisa")
    await target._abortar()  # o clique em "parar" tambem passa por aqui

    tipos = _tipos(target.ui)
    assert tipos.count("aborted") == 1, tipos
    assert "run_finished" not in tipos, tipos


async def test_turno_normal_fecha_com_run_finished():
    """A marca nao pode contaminar o turno seguinte que deu certo."""
    from aya.interface.remote import RemoteUI
    from aya.serve.app import OrchestratorTarget

    target = OrchestratorTarget(_OrquestradorFake(resposta="pronto"), RemoteUI())

    await target._executar("oi")

    tipos = _tipos(target.ui)
    assert tipos == ["run_finished"], tipos
    assert target.ui.history[-1]["text"] == "pronto"


async def test_post_abort_nao_emite_evento_sozinho():
    """`/abort` pede a parada; quem encerra o turno e' o `_executar`."""
    from aya.interface.remote import RemoteUI
    from aya.serve.app import OrchestratorTarget

    orq = _OrquestradorFake()
    target = OrchestratorTarget(orq, RemoteUI())

    await target._abortar()

    assert orq.aborts == 1
    assert _tipos(target.ui) == []
