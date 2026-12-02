"""Rotinas continuas que um perfil publica (Agenda, estudos, foco, backlog).

O nucleo traz so as rotinas que ele mesmo executa (saudacao, lembretes,
ociosidade, memoria/sonho). Quem exercita as do perfil usa este modulo via a
fixture ``rotinas_de_perfil`` do conftest.
"""

from __future__ import annotations

from gaia.control.routines import Routine

ROTINAS_DO_PERFIL: tuple[Routine, ...] = (
    Routine(
        id="initiative:agenda",
        name="Tarefas novas da Agenda",
        skill="agenda",
        description="Le as tarefas pendentes do dia e avisa o que e novo.",
        trigger="loop",
        module="tests/initiative.py",
        requires=("proactive.enabled", "agenda.enabled"),
        worker="iniciativa",
        runnable=True,
    ),
    Routine(
        id="initiative:estudos",
        name="Cobranca de estudo",
        skill="estudos",
        description="Cobra o simulado quando a meta da semana esta atrasada.",
        trigger="loop",
        module="tests/initiative.py",
        requires=("proactive.enabled", "estudos.remind_when_late"),
        worker="iniciativa",
        runnable=True,
    ),
    Routine(
        id="initiative:tasks",
        name="Sincronizacao da pagina de tarefas",
        skill="agenda",
        description="Le a pagina de tarefas e planeja o que e novo.",
        trigger="loop",
        module="tests/initiative.py",
        requires=("proactive.enabled", "agenda.tasks_poll_seconds"),
        worker="iniciativa",
        runnable=True,
    ),
    Routine(
        id="initiative:focus",
        name="Foco e fase da lua",
        skill="initiative",
        description="Pergunta pelo foco nas fases principais da lua.",
        trigger="loop",
        module="tests/focus.py",
        requires=("focus.enabled",),
        worker="iniciativa",
        runnable=True,
    ),
    Routine(
        id="backlog:notify",
        name="Aviso do backlog",
        skill="backlog",
        description="Avisa quando o pi termina um item do backlog.",
        trigger="event",
        module="tests/backlog/",
    ),
)


# Corpo de cada rotina de laco do perfil (id -> metodo no mixin pessoal).
HANDLERS_DO_PERFIL: dict[str, str] = {
    "initiative:agenda": "_check_agenda",
    "initiative:estudos": "_check_estudos",
    "initiative:tasks": "_check_task_page",
    "initiative:focus": "_check_focus",
}

# Relogios que o "rodar agora" da tela zera antes de chamar o corpo.
CLOCKS_DO_PERFIL: dict[str, tuple[str, ...]] = {
    "initiative:agenda": ("_agenda_next_check",),
    "initiative:estudos": ("_estudos_next_check",),
    "initiative:tasks": ("_tasks_next_check",),
}


class PersonalInitiativeMixin:
    """Stub do mixin do perfil: o corpo das rotinas nao e o que se testa aqui."""

    def _check_agenda(self, now):  # pragma: no cover - stub
        return None

    def _check_estudos(self, now):  # pragma: no cover - stub
        return None

    def _check_task_page(self, now):  # pragma: no cover - stub
        return None

    def _check_focus(self, now):  # pragma: no cover - stub
        return None


def instalar(capabilities_mod) -> None:
    from gaia.capabilities import Capability

    capabilities_mod.register(
        Capability(
            id="rotinas_de_teste",
            routines=ROTINAS_DO_PERFIL,
            routine_handlers=dict(HANDLERS_DO_PERFIL),
            routine_clocks=dict(CLOCKS_DO_PERFIL),
            # O mesmo que o perfil de verdade faz: o corpo das rotinas vem de
            # um mixin. E o que `orchestrator_base` compoe no boot.
            mixins=(PersonalInitiativeMixin,),
        )
    )
    capabilities_mod._install_routines()
