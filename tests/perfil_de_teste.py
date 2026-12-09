"""Um perfil de teste completo: o CI do nucleo exercita o caminho do perfil.

O repo publico instala uma fixture autouse que **desliga** o perfil, entao
nada aqui e carregado na suite normal. Este pacote existe para provar que
`Capability` funciona ponta a ponta quando ha um perfil de verdade: uma tela,
um comando com `handler`, uma rota HTTP, um mixin de motor, uma automacao, uma
tool, uma skill e uma rotina.

`tests/com_perfil/` e o job que o usa (`AYA_PROFILE=tests.perfil_de_teste`).
Nao e um perfil de produto: e a fixture que o `Aya-pessoal` substitui em
producao.

Os imports do nucleo ficam **dentro** das funcoes de proposito: este modulo e
importado por `capabilities.ensure_loaded()` no meio do boot, e importar o
motor no topo criaria ciclo (o proprio nucleo esta sendo importado).
"""

from __future__ import annotations

from typing import Any

PERFIL_ID = "perfil_de_teste"
# Secao de config que este perfil interpreta (o nucleo nao tem o schema).
SECAO = "teste"


def _persona():
    from aya.controller.modes import Persona

    return Persona(
        key="curiosa",
        name="Curiosa",
        summary="perfil de teste do nucleo",
        directive="Voce e a Curiosa, persona instalada por um perfil de teste.",
    )


def _tool(ctx: Any):
    from aya.agent.tools.base import Tool, ToolResult, schema

    return (
        Tool(
            name="ferramenta_do_perfil",
            description="ferramenta instalada por um perfil de teste",
            parameters=schema({}, []),
            handler=lambda arguments, tool_ctx: ToolResult.success("ok do perfil"),
        ),
    )


def _automacoes(cfg: Any):
    from aya.control.automations import Automation

    return (
        Automation(
            id="teste:diaria",
            skill="teste",
            name="Automacao do perfil de teste",
            days=(0, 1, 2, 3, 4, 5, 6),
            at="09:00",
            until="10:00",
            delivery="telegram",
            claim_prefix="teste:{day}",
            enabled_path=f"{SECAO}.enabled",
        ),
    )


def _skill():
    from aya.control.skills import Skill

    return Skill(
        id="teste",
        name="Teste",
        description="skill instalada por um perfil de teste",
        kind="routine",
        requires=(f"{SECAO}.enabled",),
        provides=("teste:diaria",),
        schedule_hint="09:00-10:00",
        module="tests/perfil_de_teste.py",
    )


def _rotina():
    from aya.control.routines import Routine

    return Routine(
        id="teste:sempre",
        name="Rotina do perfil de teste",
        skill="teste",
        description="rotina instalada por um perfil de teste",
        trigger="boot",
        requires=(f"{SECAO}.enabled",),
        module="tests/perfil_de_teste.py",
        runnable=False,
    )


def _comando():
    from aya.controller.command_catalog import Command

    async def handler(orch: Any, argumento: str) -> None:
        """Comando do perfil: `/teste` (o nucleo nao conhece o assunto)."""
        orch.ui.info(f"perfil de teste: {argumento or 'sem argumento'}")

    return Command(
        "/teste [texto]",
        "comando instalado pelo perfil de teste",
        ("/teste",),
        True,
        handler,
    )


def _mixin():
    class TesteMixin:
        """Mixin do perfil: precisa aparecer no motor composto pelo boot.

        Sem herdar contrato: o motor nao tem mais `OrchestratorContract` (F4.9);
        o mixin do perfil e' uma classe comum composta por `orchestrator_base`.
        """

        def teste_do_perfil(self) -> str:
            return "mixin do perfil no motor"

    return TesteMixin


def _rotas():
    from aya.serve.rotas import Rota

    def raiz(ctx):
        ctx.json(200, {"ok": True, "perfil": PERFIL_ID})

    def eco(ctx):
        ctx.json(200, {"ok": True, "recebido": ctx.texto("valor")})

    return (
        Rota("GET", "/teste/perfil", raiz),
        Rota("POST", "/teste/perfil", eco),
    )


def _briefing(cfg: Any):
    """Spec declarativa: o CONTEXTO do briefing; o motor executa o resto.

    Nao ha mixin nem metodo de automacao: o perfil so' declara o que entra na
    mensagem. O mecanismo (reserva, janela, entrega, run) e' do motor
    (``aya/control/briefing.py``), e e' isso que o teste de integracao prova.
    """

    from aya.control.briefing import BriefingSpec

    async def secao(motor: Any):
        return "Tarefas do dia", ["☐ item do perfil de teste"]

    return BriefingSpec(
        abertura=lambda nome, _dia: f"Bom dia, {nome or 'pessoa'}!",
        secoes=(secao,),
        enabled=lambda _cfg: True,
        relogio="_briefing_last_attempt",
    )


def _modelo():
    from pydantic import BaseModel

    class TesteConfig(BaseModel):
        enabled: bool = True
        rotulo: str = "perfil de teste"

    return TesteConfig


def register() -> None:
    """Instala as capacidades (chamado uma vez por `ensure_loaded`)."""
    from aya.capabilities import Capability
    from aya.capabilities import register as registrar

    registrar(
        Capability(
            id=PERFIL_ID,
            personas=(_persona(),),
            aliases={"teste": "curiosa"},
            tools=_tool,
            skills=(_skill(),),
            routines=(_rotina(),),
            automations=_automacoes,
            briefing_specs={"teste:diaria": _briefing},
            mixins=(_mixin(),),
            commands=(_comando(),),
            routes=_rotas(),
            config_models={SECAO: _modelo()},
            roles={f"{SECAO}.enabled": "perfil de teste"},
        )
    )


def boot(cfg: Any) -> None:
    """Gancho de config: publica o default da secao do dominio."""
    extras = getattr(cfg, "extras", None)
    if isinstance(extras, dict):
        extras.setdefault(SECAO, _modelo()())
