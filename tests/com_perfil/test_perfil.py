"""Suite do motor **com** um perfil instalado (`pytest.mark.perfil`).

A fixture autouse `sem_perfil_instalado` prova o nucleo generico — e e o que o
repo publico entrega. Falta a outra metade: o caminho do perfil, que so o CI
privado exercitava. Aqui um pacote de teste (`tests/perfil_de_teste.py`) declara
uma tela, um comando, uma rota, um mixin, uma automacao, uma tool, uma skill e
uma rotina, e o teste prova que **cada mecanismo** de `Capability` funciona.

Os arquivos deste diretorio rodam com `-m perfil` no CI (job separado) e o
`conftest.py` daqui anula a fixture autouse do nucleo.
"""

from __future__ import annotations

import pytest

from aya import capabilities
from tests import perfil_de_teste


@pytest.fixture(autouse=True)
def com_perfil_instalado(monkeypatch):
    """Instala o perfil de teste no lugar de desligar o registro."""
    from aya.control import routines, skills
    from aya.controller import command_catalog

    monkeypatch.setenv(capabilities.PROFILE_ENV, "tests.perfil_de_teste")
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    capabilities.configure(_cfg())
    try:
        yield
    finally:
        capabilities.clear()
        capabilities.reset_loaded()
        command_catalog.clear_extra()
        skills.clear_extra()
        routines.clear_extra()
        from aya.controller import routines as handlers
        from aya.serve import rotas

        handlers.clear_extra()
        rotas.limpar()


def _cfg():
    """Config com o default do perfil publicado (o que `boot(cfg)` faz no boot)."""
    from aya.config import Config

    cfg = Config()
    cfg.extras = {}
    perfil_de_teste.boot(cfg)
    return cfg


def test_perfil_publica_tudo_o_que_declarou(com_perfil_instalado):
    assert capabilities.get(perfil_de_teste.PERFIL_ID) is not None
    assert [persona.key for persona in capabilities.personas()] == ["curiosa"]
    assert capabilities.persona_aliases() == {"teste": "curiosa"}
    assert [skill.id for skill in capabilities.skills()] == ["teste"]
    assert [rotina.id for rotina in capabilities.routines()] == ["teste:sempre"]
    assert capabilities.mixins()
    assert capabilities.routes()
    assert capabilities.views() == {}
    assert capabilities.roles() == {f"{perfil_de_teste.SECAO}.enabled": "perfil de teste"}


def test_persona_e_sinonimo_entram_no_modo(com_perfil_instalado):
    from aya.controller import modes

    assert modes.get_persona("teste").key == "curiosa"
    assert "curiosa" in modes.all_personas()


def test_comando_do_perfil_aparece_no_catalogo(com_perfil_instalado):
    from aya.controller import command_catalog

    nomes = {nome for item in command_catalog.all_commands() for nome in item.names}
    assert "/teste" in nomes
    assert command_catalog.find_command("/teste") is not None
    catalogo = command_catalog.as_dicts()
    assert any(item["usage"].startswith("/teste") for item in catalogo)


def test_ferramenta_do_perfil_entra_no_agente(com_perfil_instalado, tmp_path):
    from aya.agent.tools import build_tools
    from aya.agent.tools.base import ToolContext

    nomes = build_tools(ToolContext(directory=tmp_path)).names()
    assert "ferramenta_do_perfil" in nomes
    assert "read" in nomes  # as do nucleo continuam la


def test_rotina_do_perfil_passa_pelo_gate_unico(com_perfil_instalado, tmp_path):
    """O gate de config da rotina mora em `Routine.requires` (o laço so chama)."""
    from aya.control import routines as routines_mod
    from aya.memory.store import MemoryStore

    rotina = routines_mod.find("teste:sempre")
    assert rotina is not None
    store = MemoryStore(tmp_path / "aya.db")
    try:
        # Secao ausente = ligada (o perfil publica o default no boot).
        assert routines_mod.config_enabled(_cfg(), rotina) is True
        assert routines_mod.status(rotina, _cfg(), store)[0] == "active"
        store.set_routine("teste:sempre", enabled=False)
        assert routines_mod.status(rotina, _cfg(), store)[0] == "paused"
        # Gate de config: o `false` explicito desliga (o laco nem chama).
        cfg = _cfg()
        # O perfil publica o default no `boot`: o teste troca so o enabled.
        cfg.extras = {perfil_de_teste.SECAO: {"enabled": False}}
        assert routines_mod.config_enabled(cfg, rotina) is False
        assert routines_mod.status(rotina, cfg, store)[0] == "disabled"
    finally:
        store.close()


def test_automacao_do_perfil_entra_na_agenda(com_perfil_instalado):
    from aya import capabilities as cap

    agendas = cap.automations(_cfg())
    assert [automacao.id for automacao in agendas] == ["teste:diaria"]
    assert agendas[0].enabled_path == f"{perfil_de_teste.SECAO}.enabled"


def test_rota_do_perfil_responde_e_some_sem_perfil(com_perfil_instalado):
    import http.client

    from aya.interface.remote import RemoteUI
    from aya.serve.server import ServeServer

    class Alvo:
        def health(self):
            return {}

        def sessions(self):
            return []

        def models(self):
            return []

        def switch_model(self, slug):
            return []

        def search(self, query, limit=8):
            return []

        def turn(self, text):
            return "r"

        def decide(self, request_id, decision):
            return None

        def abort(self):
            return None

    # `capabilities.clear` (fixture) nao mexe no router: quem recarrega o
    # perfil e o `reset_loaded`, e aqui ele roda antes de registrar de novo.
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    srv = ServeServer(Alvo(), RemoteUI(), host="127.0.0.1", port=0)
    base = srv.start()
    host, porta = base.removeprefix("http://").split(":")
    try:
        conexao = http.client.HTTPConnection(host, int(porta), timeout=5)
        conexao.request("GET", "/teste/perfil")
        resposta = conexao.getresponse()
        assert resposta.status == 200
        assert b"perfil_de_teste" in resposta.read()

        conexao = http.client.HTTPConnection(host, int(porta), timeout=5)
        conexao.request("POST", "/teste/perfil", body=b'{"valor": "x"}')
        assert conexao.getresponse().status == 200
    finally:
        srv.shutdown()
    capabilities.reset_loaded()  # limpa as rotas do perfil
    srv = ServeServer(Alvo(), RemoteUI(), host="127.0.0.1", port=0)
    base = srv.start()
    host, porta = base.removeprefix("http://").split(":")
    try:
        conexao = http.client.HTTPConnection(host, int(porta), timeout=5)
        conexao.request("GET", "/teste/perfil")
        assert conexao.getresponse().status == 404
    finally:
        srv.shutdown()


def test_mixin_do_perfil_entra_no_motor(com_perfil_instalado):
    from aya.controller.orchestrator import Orchestrator

    composto = capabilities.orchestrator_base(Orchestrator)
    assert hasattr(composto, "teste_do_perfil")
    assert not hasattr(Orchestrator, "teste_do_perfil")
    # Sem `__init__`: o mixin so declara o metodo (o estado vem do motor).
    assert composto.teste_do_perfil(type("X", (), {})) == "mixin do perfil no motor"


async def test_briefing_declarado_roda_ponta_a_ponta(com_perfil_instalado, tmp_path):
    """O perfil declara a spec; o motor compoe, entrega e registra o run."""
    import logging
    from datetime import datetime

    from aya.config import Config
    from aya.control import automations as automations_mod
    from aya.controller.scheduler import SchedulerMixin
    from aya.memory.store import MemoryStore

    class Telegram:
        enabled = True

        def __init__(self):
            self.mensagens: list[str] = []

        async def send_message(self, texto: str) -> None:
            self.mensagens.append(texto)

    class Motor:
        _briefing_spec = SchedulerMixin._briefing_spec
        _scoring_spec = SchedulerMixin._scoring_spec
        _spec_declarada = SchedulerMixin._spec_declarada
        _intervalo_da_spec = SchedulerMixin._intervalo_da_spec
        _handler_de_spec = SchedulerMixin._handler_de_spec
        _automation_handler = SchedulerMixin._automation_handler
        _reset_attempt_clock = SchedulerMixin._reset_attempt_clock
        _automation_result = SchedulerMixin._automation_result

        def __init__(self, cfg, store):
            self.cfg = cfg
            self.store = store
            self.telegram = Telegram()
            self.logger = logging.getLogger("teste.perfil")
            self._retry_plan = {}

        def _user_name(self):
            return "pessoa"

        async def _notify_automation_failure(self, *a, **k):
            pass

    cfg = Config()
    cfg.extras = {"teste": {"enabled": True}}
    store = MemoryStore(tmp_path / "com_perfil.db")
    try:
        motor = Motor(cfg, store)
        item = next(
            a for a in automations_mod.describe(cfg) if a.id == "teste:diaria"
        )
        now = datetime(2026, 12, 7, 9, 30).astimezone()
        ok = await SchedulerMixin._run_automation(
            motor, item, now, trigger="schedule", attempt=1
        )
        assert ok is True
        assert motor.telegram.mensagens
        texto = motor.telegram.mensagens[0]
        assert "item do perfil de teste" in texto
        assert store.last_run("teste", "teste:diaria")["status"] == "completed"
    finally:
        store.close()
