"""As tres correcoes do backlog de seguranca (`docs/prompt-correcoes.md`).

1. "sempre permitir" e' por sessao, nao global ao processo;
2. lembrete perdido nao toca fora de hora (sai num resumo);
3. a saida longa do `bash` mantem o fim, nao o comeco.

Aqui ficam os testes de ponta a ponta; o teste do store esta em
`tests/test_memory.py`-style dentro deste arquivo (o repo nao tem outro teste
de `MemoryStore` para lembrete) e o do texto agregado e' direto no mixin.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from aya.agent.events import PermissionAsked
from aya.agent.runtime import AgentClient
from aya.agent.tools.base import Tool, ToolResult
from aya.agent.tools.shell import OUTPUT_LIMIT, bash
from aya.agent.types import ToolCall
from aya.config import Config
from aya.controller.initiative import InitiativeService
from aya.memory.store import MemoryStore


def _cfg(tmp_path, isolated_env) -> Config:
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.agent.tools = False
    return cfg


def _tool_de_teste(nome: str) -> Tool:
    return Tool(
        name=nome,
        description="ferramenta de teste",
        parameters={"type": "object", "properties": {}},
        handler=lambda arguments, ctx: ToolResult.success("ok"),
        requires_approval=True,
    )


async def _sessao_nova(client: AgentClient, titulo: str):
    """Cria pela API publica e le a `AgentSession` completa do runtime."""
    info = await client.create_session(title=titulo)
    sessao = client._session(info.id)
    assert sessao is not None
    return sessao


def _chamada(nome: str, call_id: str = "c1") -> ToolCall:
    return ToolCall(id=call_id, name=nome, arguments={})


async def _rodar_sem_responder(client: AgentClient, sessao) -> list[object]:
    """Roda `grep` uma vez; devolve os eventos. O pedido fica pendente."""
    eventos: list[object] = []
    try:
        await asyncio.wait_for(
            client._run_tool(sessao, _chamada("grep"), True, eventos.append),
            timeout=0.2,
        )
    except TimeoutError:
        pass
    return eventos


# ---------------------------------------------------- 1. always por sessao


async def test_always_vale_na_mesma_sessao(tmp_path, isolated_env):
    client = AgentClient(_cfg(tmp_path, isolated_env), tmp_path / "proj")
    client.tools.add(_tool_de_teste("grep"))
    a = await _sessao_nova(client, "A")

    # Primeira chamada: pede permissao (e o futuro fica pendente).
    eventos = await _rodar_sem_responder(client, a)
    assert any(isinstance(evento, PermissionAsked) for evento in eventos)

    a.always_approved.add("grep")
    eventos = await _rodar_sem_responder(client, a)
    assert not any(isinstance(evento, PermissionAsked) for evento in eventos)


async def test_always_nao_vaza_para_outra_sessao(tmp_path, isolated_env):
    client = AgentClient(_cfg(tmp_path, isolated_env), tmp_path / "proj")
    client.tools.add(_tool_de_teste("grep"))
    a = await _sessao_nova(client, "A")
    b = await _sessao_nova(client, "B")

    a.always_approved.add("grep")
    eventos = await _rodar_sem_responder(client, b)
    assert any(isinstance(evento, PermissionAsked) for evento in eventos)


async def test_auto_approve_nao_pergunta_em_nenhuma_sessao(tmp_path, isolated_env):
    cfg = _cfg(tmp_path, isolated_env)
    cfg.agent.auto_approve = True
    client = AgentClient(cfg, tmp_path / "proj")
    client.tools.add(_tool_de_teste("grep"))
    for titulo in ("A", "B"):
        sessao = await _sessao_nova(client, titulo)
        eventos: list[object] = []
        await client._run_tool(sessao, _chamada("grep"), True, eventos.append)
        assert not any(isinstance(evento, PermissionAsked) for evento in eventos)


# ------------------------------------------------ 2. lembretes perdidos


def test_due_reminders_split(tmp_path):
    store = MemoryStore(tmp_path / "aya.db")
    try:
        agora = datetime.now().astimezone()
        recente = store.add_reminder(
            "recente", (agora - timedelta(minutes=10)).isoformat(timespec="seconds")
        )
        perdido = store.add_reminder(
            "perdido", (agora - timedelta(hours=5)).isoformat(timespec="seconds")
        )
        cutoff = (agora - timedelta(hours=3)).isoformat(timespec="seconds")

        recentes, perdidos = store.due_reminders_split(
            agora.isoformat(timespec="seconds"), cutoff
        )
        assert [int(row["id"]) for row in recentes] == [recente]
        assert [int(row["id"]) for row in perdidos] == [perdido]
        # `due_reminders` continua devolvendo os dois (voice.py usa de sinal).
        assert len(store.due_reminders(agora.isoformat(timespec="seconds"))) == 2
    finally:
        store.close()


class _MotorDeLembrete:
    """So' o que `fire_due_reminders` le: cfg, store e a fala.

    Nao herda o contrato do orquestrador: o servico (F4.2) recebe este stub
    como dependencia e a fala e' interceptada para o teste ver o texto.
    """

    def __init__(self, cfg: Config, store: MemoryStore):
        self.cfg = cfg
        self.store = store
        self.falas: list[str] = []
        self.service = InitiativeService(self)  # type: ignore[arg-type]
        # `say_proactive` do servico fala pelo ``ui``; aqui a fala e' capturada.
        self.service.say_proactive = self._say_proactive  # type: ignore[method-assign]

    async def _say_proactive(self, text: str, count: bool = True) -> None:
        self.falas.append(text)

    async def _fire_due_reminders(self) -> None:
        await self.service.fire_due_reminders()

    def _resumo_perdidos(self, perdidos):
        return InitiativeService.resumo_perdidos(perdidos)


async def test_perdido_vira_um_resumo_depois_do_recente(tmp_path, isolated_env):
    store = MemoryStore(tmp_path / "aya.db")
    motor = _MotorDeLembrete(_cfg(tmp_path, isolated_env), store)
    try:
        agora = datetime.now().astimezone()
        store.add_reminder(
            "urgente", (agora - timedelta(minutes=10)).isoformat(timespec="seconds")
        )
        for horas in (5, 7):
            store.add_reminder(
                f"perdido {horas}", (agora - timedelta(hours=horas)).isoformat(timespec="seconds")
            )

        await motor._fire_due_reminders()

        assert motor.falas[0] == "Lembrete: urgente"
        assert len(motor.falas) == 2
        assert motor.falas[1].startswith("Enquanto eu estava fora, venceram 2 lembretes:")
        assert "perdido 5" in motor.falas[1] and "perdido 7" in motor.falas[1]
        # Todos marcados como falados.
        assert store.due_reminders(agora.isoformat(timespec="seconds")) == []
    finally:
        store.close()


async def test_resumo_corta_em_cinco(tmp_path, isolated_env):
    store = MemoryStore(tmp_path / "aya.db")
    motor = _MotorDeLembrete(_cfg(tmp_path, isolated_env), store)
    try:
        agora = datetime.now().astimezone()
        for indice in range(7):
            store.add_reminder(
                f"item {indice}",
                (agora - timedelta(hours=12 - indice)).isoformat(timespec="seconds"),
            )
        motor.cfg.proactive.reminder_grace_hours = 1.0
        await motor._fire_due_reminders()
        assert len(motor.falas) == 1
        assert "venceram 7 lembretes" in motor.falas[0]
        assert "e mais 2" in motor.falas[0]
        # Os 5 primeiros por due_at entram; os 2 mais recentes viram "e mais 2".
        assert "item 0" in motor.falas[0]
        assert "item 5" not in motor.falas[0]
        assert "item 6" not in motor.falas[0]
    finally:
        store.close()


async def test_um_perdido_sem_recente(tmp_path, isolated_env):
    store = MemoryStore(tmp_path / "aya.db")
    motor = _MotorDeLembrete(_cfg(tmp_path, isolated_env), store)
    try:
        agora = datetime.now().astimezone()
        store.add_reminder(
            "so este", (agora - timedelta(hours=5)).isoformat(timespec="seconds")
        )
        await motor._fire_due_reminders()
        assert motor.falas == [
            "Enquanto eu estava fora, venceu este lembrete: so este ("
            + (agora - timedelta(hours=5)).strftime("%d/%m às %H:%M")
            + ")."
        ]
    finally:
        store.close()


# ------------------------------------------------ 3. bash mantem o fim


class _Ctx:
    def __init__(self, directory):
        self.directory = directory


def test_bash_curto_nao_tem_marcador(tmp_path):
    resultado = bash({"command": "printf oi"}, _Ctx(tmp_path))
    assert resultado.ok
    assert resultado.content == "oi"


def test_bash_longo_mantem_o_fim(tmp_path):
    # Marcador no inicio e no fim + 30k no meio: se mantivesse o comeco, a
    # saída acabaria em 'a' e perderia o FIM.
    resultado = bash(
        {
            "command": (
                "python3 -c \"print('INICIO_MARCADOR' + 'a' * 30000 + 'FIM_MARCADOR')\""
            )
        },
        _Ctx(tmp_path),
    )
    assert resultado.ok
    assert "FIM_MARCADOR" in resultado.content
    assert "inicio da saida omitido" in resultado.content
    assert "INICIO_MARCADOR" not in resultado.content
    assert len(resultado.content) < OUTPUT_LIMIT + 200


def test_bash_que_falha_mostra_o_fim_do_erro(tmp_path):
    resultado = bash(
        {
            "command": (
                "python3 -c \"import sys; "
                "sys.stderr.write('x' * 30000 + 'ERRO_FINAL'); sys.exit(1)\""
            )
        },
        _Ctx(tmp_path),
    )
    assert not resultado.ok
    assert "ERRO_FINAL" in resultado.content
    assert "[exit 1]" in resultado.content
