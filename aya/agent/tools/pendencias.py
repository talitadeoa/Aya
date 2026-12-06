"""Ferramenta ``anotar_pendencia``: o chat cria tarefa/pendencia/projeto.

O nucleo **nao tem** colecao de pendencias: agenda, backlog, tarefas e projetos
sao dominio de perfil (``AGENTS.md``, seta unica). O que o nucleo tem e' o
*mecanismo*: uma ferramenta cujo corpo quem executa e' a capacidade que
declarou a colecao, via ``Capability.pending_label``.

Assim:

* sem perfil, ``capabilities.pending_label()`` e' vazio e a ferramenta **nao
  entra no ToolSet** — o repo publico continua generico e a suite prova isso;
* com perfil, o modelo ganha uma ferramenta barata e estruturada: um ou dois
  campos, sem turno de conversa e sem descobrir o assunto por conta propria
  (o que gastava token e errava o alvo). O corpo mora em
  ``Orchestrator.pending_create``, que o perfil implementa;
* o nome que a pessoa le ("pendências", "tarefas") vem do perfil, nunca daqui.

``requires_approval=False``: anotar uma pendencia e' registro de intencao, nao
acao irreversivel — quem altera o mundo e' ``bash``/``write``/``edit`` e a
execucao do item, que continuam pedindo aprovacao.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from aya.agent.tools.base import Tool, ToolContext, ToolResult, schema, string

if TYPE_CHECKING:
    pass

logger = logging.getLogger("aya.agent")


def _orquestrador(ctx: ToolContext) -> Any:
    """Motor dono da colecao (injetado pelo ``AgentClient``) ou ``None``."""
    return getattr(ctx, "orchestrator", None)


def anotar_pendencia(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Registra a pendencia no motor e devolve o resumo para a pessoa."""
    motor = _orquestrador(ctx)
    criar = getattr(motor, "pending_create", None) if motor is not None else None
    if not callable(criar):
        # Ferramenta que so' entra com `pending_label`; chegar aqui significa
        # motor antigo (sem o metodo). Falha explicita, nao silencio.
        return ToolResult.failure(
            "este motor nao sabe anotar pendencias: falta o perfil que declara a colecao"
        )
    texto = str(arguments.get("texto") or arguments.get("text") or "").strip()
    if not texto:
        return ToolResult.failure("texto vazio: descreva a pendencia")
    projeto = str(arguments.get("projeto") or "").strip()
    try:
        item = criar(texto, projeto)
    except (ValueError, KeyError, RuntimeError) as exc:
        # Erro de regra (colecao desligada, projeto desconhecido) e' resposta,
        # nao excecao: o modelo repassa o motivo e a pessoa corrige.
        return ToolResult.failure(str(exc))
    except Exception as exc:  # pragma: no cover - motor quebrado
        logger.warning("anotar_pendencia falhou: %s", exc, exc_info=True)
        return ToolResult.failure(f"nao consegui anotar: {exc}")
    dados = item if isinstance(item, dict) else {}
    rotulo = str(arguments.get("_label") or "pendencia")
    partes = [f"{rotulo} anotada"]
    if dados.get("id"):
        partes.append(f"id={dados['id']}")
    if dados.get("project") or projeto:
        partes.append(f"projeto={dados.get('project') or projeto}")
    titulo = str(dados.get("title") or dados.get("text") or texto)
    partes.append(titulo)
    return ToolResult.success(" · ".join(partes))


def build_pending_tools(label: str) -> list[Tool]:
    """Ferramentas de pendencia com o vocabulario da instalacao.

    ``label`` vem de ``capabilities.pending_label()``; vazio = lista vazia (o
    chamador nunca monta a ferramenta sem colecao).
    """
    rotulo = str(label or "").strip()
    if not rotulo:
        return []
    return [
        Tool(
            name="anotar_pendencia",
            description=(
                f"Registra uma {rotulo} (tarefa, ideia ou item de projeto) na "
                f"colecao de {rotulo} desta instalacao. Use quando a pessoa "
                "pedir para anotar/lembrar de fazer algo, ou para criar uma "
                "tarefa num projeto. Nao executa nada: so' registra. Se a "
                "pessoa citar um projeto que pode nao existir, mande o nome em "
                "`projeto` e a ferramenta responde se ele existe."
            ),
            parameters=schema(
                {
                    "texto": string("O que precisa ser feito, na frase da pessoa."),
                    "projeto": string(
                        f"Projeto dono da {rotulo} (opcional; vazio = sem projeto)."
                    ),
                },
                ["texto"],
            ),
            handler=anotar_pendencia,
        )
    ]


__all__ = ["anotar_pendencia", "build_pending_tools"]
