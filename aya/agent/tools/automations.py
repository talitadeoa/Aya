"""Ferramenta ``criar_automacao``: a frase vira linha na tabela automations.

Quem interpreta e decide a confianca e ``controller/automation_builder.py``
(regras, nao LLM); esta ferramenta so traduz o resultado para o modelo e o
texto de volta para a pessoa. Nada aqui edita ou apaga automacao existente:
pedido repetido devolve a que ja existe e o painel continua sendo o lugar de
pausar/mudar horario.

``requires_approval=False``: criar uma automacao **nao** altera o mundo. Ela
grava uma linha no banco com o horario que a frase ja' disse, e a frase veio da
propria pessoa — o mesmo criterio de ``anotar_pendencia``. O que muda o mundo e'
o que a automacao *executa* (rede, arquivo), e isso continua passando pela
aprovacao de cada ferramenta que ela chamar. Pedir confirmacao aqui so' piorava:
a criacao de baixa confianca ja' nasce pausada e o resto aparece na tela na
hora, sem um dialogo no meio.

Apagar/editar continua sendo do painel/tela (`POST /automations/set` e
`/automations/delete`): esta ferramenta nunca apaga uma existente.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from aya.agent.tools.base import Tool, ToolContext, ToolResult, schema, string

if TYPE_CHECKING:
    from aya.memory.store import MemoryStore


def _store(ctx: ToolContext) -> MemoryStore | None:
    store = getattr(ctx, "store", None)
    return store if store is not None else None


def _avisar(ctx: ToolContext, resultado: Any) -> None:
    """Avisa o canal que a agenda de automacoes mudou (card sem F5).

    Nao e' evento de UI (`ui.emit`): a ferramenta nao tem a UI em maos — ela
    roda em thread, pelo `asyncio.to_thread` do runtime. O canal registra o
    callback em ``AgentClient.set_canal(change_watch=...)``; sem ele, silencio.
    """
    avisar = getattr(ctx, "change_watch", None)
    if not callable(avisar):
        return
    try:
        avisar(
            "automation",
            {
                "id": resultado.automation_id,
                "name": resultado.label,
                "status": resultado.status,
                "skill": resultado.skill,
            },
        )
    except Exception:  # aviso de tela nunca derruba a ferramenta
        import logging

        logging.getLogger("aya.agent").debug(
            "change_watch falhou (automacao %s)", resultado.automation_id, exc_info=True
        )


def criar_automacao(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Interpreta a frase, cria (se seguro) e devolve o resumo para a pessoa."""
    # Import tardio: ``aya.controller`` importa o pacote do agente no
    # ``__init__``, entao carregar o builder no topo fecharia o ciclo
    # agent.tools -> controller -> agent.
    from aya.controller.automation_builder import MAX_PER_DAY, propose_automation

    if ctx.cfg is None:
        return ToolResult.failure("sem configuracao: nao da para criar automacao")
    phrase = str(arguments.get("pedido") or arguments.get("frase") or "").strip()
    if not phrase:
        return ToolResult.failure("pedido vazio: descreva o que deve ser automatizado")
    store = _store(ctx)
    if store is None:
        return ToolResult.failure(
            "sem banco de dados neste processo: a automacao nao pode ser gravada"
        )
    resultado = propose_automation(phrase, ctx.cfg, store)
    if resultado.action == "refuse":
        # Recusa nao e falha da ferramenta: e a resposta certa (o modelo deve
        # repassar o motivo para a pessoa reformular).
        return ToolResult.success(resultado.message)
    # A tela de automacoes escuta este aviso: o card redesenha no fim do
    # turno e mesmo entao `user:*` fora das tres proximas nao aparecia. O
    # evento carrega o id para a tela ANCORAR a automacao recem-criada (ver
    # `pintarCardAutomacoes` no `index.html`).
    if resultado.automation_id:
        _avisar(ctx, resultado)
    return ToolResult.success(
        resultado.message
        + (
            f"\n\n[detalhe] status={resultado.status} confianca="
            f"{resultado.confidence}/10 skill={resultado.skill} "
            f"dias={','.join(str(dia) for dia in resultado.days) or '-'} "
            f"hora={resultado.at or '-'} entrega={resultado.delivery or '-'} "
            f"id={resultado.automation_id or '-'} (teto {MAX_PER_DAY}/dia)"
        )
    )


AUTOMATION_TOOLS: tuple[dict[str, Any], ...] = (
    dict(
        name="criar_automacao",
        description=(
            "Cria uma automacao recorrente a partir do pedido da pessoa. Use "
            "quando ela disser algo como 'toda sexta as 9h me lembre de "
            "estudar', 'todo dia as 8h me mande o resumo da agenda' ou 'toda "
            "quarta as 20h resumo dos estudos'. O parser extrai dia, horario, "
            "skill alvo e entrega; a confianca e medida por regras: alta cria "
            "ativa, media cria pausada para conferir e baixa pede reformular. "
            "Nunca edita nem apaga automacao existente."
        ),
        parameters=schema(
            {
                "pedido": string(
                    "A frase da pessoa, inteira e sem interpretar: o parser "
                    "deterministico precisa dos termos de dia e horario."
                ),
            },
            ["pedido"],
        ),
        handler=criar_automacao,
        requires_approval=False,
    ),
)


def build_automation_tools() -> tuple[Tool, ...]:
    return tuple(Tool(**spec) for spec in AUTOMATION_TOOLS)


__all__ = ["AUTOMATION_TOOLS", "build_automation_tools", "criar_automacao"]
