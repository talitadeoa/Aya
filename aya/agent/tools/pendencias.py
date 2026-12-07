"""Ferramentas de pendencia: o chat cria, conclui, apaga item e projeto.

O nucleo **nao tem** colecao de pendencias: agenda, backlog, tarefas e projetos
sao dominio de perfil (``AGENTS.md``, seta unica). O que o nucleo tem e' o
*mecanismo*: uma ferramenta cujo corpo quem executa e' o motor, via
``Capability.pending_label`` e ``Orchestrator.pending_edit``.

Assim:

* sem perfil, ``capabilities.pending_label()`` e' vazio e a ferramenta **nao
  entra no ToolSet** — o repo publico continua generico e a suite prova isso;
* com perfil, o modelo ganha uma ferramenta barata e estruturada: a acao e' um
  campo, os argumentos sao poucos, sem turno de conversa e sem descobrir o
  assunto por conta propria;
* o nome que a pessoa le ("pendências", "tarefas") vem do perfil, nunca daqui.

Por que **uma** ferramenta e nao cinco: a descricao de cada ferramenta entra no
prompt em todo turno. Cinco quase iguais ("adicionar", "concluir", "remover",
"criar projeto", "apagar projeto") custariam contexto e dariam mais chance de o
modelo escolher a errada. Com `acao` no schema, o catalogo tem uma linha e o
modelo decide dentro do JSON.

``requires_approval=False``: registrar e fechar pendencia e' organizacao, nao
acao irreversivel. O que altera o mundo continua em ``bash``/``write``/``edit``
e na execucao do item (``/pendencias/run``), que pedem aprovacao.
"""

from __future__ import annotations

import logging
from typing import Any

from aya.agent.tools.base import Tool, ToolContext, ToolResult, schema, string

logger = logging.getLogger("aya.agent")

#: Acoes que a ferramenta aceita. A ordem e' a da descricao (do mais comum ao
#: mais raro): o modelo le de cima para baixo.
ACOES = ("add", "done", "remove", "project_add", "project_remove")


def _orquestrador(ctx: ToolContext) -> Any:
    """Dono do corpo das pendencias (injetado pelo ``AgentClient``) ou ``None``.

    O gancho ``orchestrator`` entrega o **motor**, e o corpo mora no servico
    (``motor.pendencias``, ``PendenciasService``) desde a v14 — o motor nao tem
    ``pending_edit``. Sem esta resolucao a ferramenta respondia "este motor nao
    sabe editar pendencias" e a tela nunca mudava pelo chat: o evento `backlog`
    so' sai do servico.

    Motor antigo (perfil com nucleo velho) responde ``pending_create`` nele
    mesmo: o fallback fica no chamador, aqui so' preferimos o servico.
    """
    motor = getattr(ctx, "orchestrator", None)
    if motor is None:
        return None
    servico = getattr(motor, "pendencias", None)
    if servico is not None and callable(getattr(servico, "pending_edit", None)):
        return servico
    return motor


def _falta_motor() -> ToolResult:
    return ToolResult.failure(
        "este motor nao sabe editar pendencias: falta o perfil que declara a colecao"
    )


def anotar_pendencia(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Executa a acao pedida no motor e devolve o resumo para a pessoa."""
    dono = _orquestrador(ctx)
    editar = getattr(dono, "pending_edit", None) if dono is not None else None
    if callable(editar):
        acao = str(arguments.get("acao") or "add").strip()
        campos = {chave: valor for chave, valor in (arguments or {}).items() if chave != "acao"}
        try:
            resultado = editar(acao, **campos)
        except (ValueError, KeyError, RuntimeError) as exc:
            # Erro de regra (id que nao existe, projeto desconhecido, colecao
            # desligada) e' resposta, nao excecao: o modelo repassa o motivo.
            return ToolResult.failure(str(exc))
        except Exception as exc:  # pragma: no cover - motor quebrado
            logger.warning("pendencia: %s falhou: %s", acao, exc, exc_info=True)
            return ToolResult.failure(f"nao consegui {acao}: {exc}")
        return ToolResult.success(_resumo(acao, resultado))

    # Motor antigo (so' `pending_create`): o caminho de antes continua valendo
    # para nao quebrar perfil instalado com nucleo velho.
    criar = getattr(dono, "pending_create", None) if dono is not None else None
    if not callable(criar):
        return _falta_motor()
    acao = str(arguments.get("acao") or "add").strip().lower()
    if acao not in {"", "add", "nova", "novo", "criar"}:
        return ToolResult.failure(
            "este motor so sabe anotar pendencia (nao sabe concluir nem apagar)"
        )
    texto = str(arguments.get("texto") or arguments.get("text") or "").strip()
    if not texto:
        return ToolResult.failure("texto vazio: descreva a pendencia")
    projeto = str(arguments.get("projeto") or "").strip()
    try:
        item = criar(texto, projeto)
    except (ValueError, KeyError, RuntimeError) as exc:
        return ToolResult.failure(str(exc))
    except Exception as exc:  # pragma: no cover
        logger.warning("anotar_pendencia falhou: %s", exc, exc_info=True)
        return ToolResult.failure(f"nao consegui anotar: {exc}")
    return ToolResult.success(_resumo("add", {"item": item}, texto=texto, projeto=projeto))


def _resumo(acao: str, resultado: Any, **extra: Any) -> str:
    """Texto curto que o modelo repassa (uma linha, sem JSON cru)."""
    dados = resultado if isinstance(resultado, dict) else {}
    verbos = {
        "add": "anotada",
        "done": "concluida",
        "remove": "apagada",
        "project_add": "projeto salvo",
        "project_remove": "projeto apagado",
    }
    rotulo = str(dados.get("message") or verbos.get(acao, acao))
    item = dados.get("item") if isinstance(dados.get("item"), dict) else {}
    partes = [rotulo]
    identificador = dados.get("id") or (item or {}).get("id")
    if identificador:
        partes.append(f"id={identificador}")
    projeto = (
        dados.get("project") or (item or {}).get("project") or extra.get("projeto") or ""
    )
    if projeto:
        partes.append(f"projeto={projeto}")
    if acao == "project_remove":
        removidos = (dados.get("result") or {}).get("items")
        if removidos:
            partes.append(f"{removidos} item(ns) removido(s)")
    elif acao == "project_add":
        nota = (dados.get("result") or {}).get("note")
        if nota:
            partes.append(str(nota))
    else:
        titulo = str((item or {}).get("title") or (item or {}).get("text") or extra.get("texto") or "")
        if titulo:
            partes.append(titulo)
    return " · ".join(parte for parte in partes if str(parte).strip())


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
                f"Gerencia a colecao de {rotulo} desta instalacao: cria, conclui, "
                "apaga item e cria/apaga projeto. Use quando a pessoa pedir para "
                "anotar algo, marcar como feito, apagar uma tarefa ou criar/"
                "remover um projeto. A acao sempre vem no campo `acao`. "
                "Nao executa trabalho: so' organiza a lista. Se a pessoa citar "
                "um projeto que pode nao existir, mande o nome em `projeto` e a "
                "ferramenta responde se ele existe."
            ),
            parameters=schema(
                {
                    "acao": {
                        "type": "string",
                        "enum": list(ACOES),
                        "description": (
                            "add = criar item; done = marcar como feito; "
                            "remove = apagar item; project_add = criar/editar "
                            "projeto; project_remove = apagar projeto inteiro."
                        ),
                    },
                    "texto": string(
                        "Só para `add`: o que precisa ser feito, na frase da pessoa."
                    ),
                    "projeto": string(
                        f"Projeto dono da {rotulo}, ou o projeto alvo de "
                        "`project_add`/`project_remove`. Vazio = item solto."
                    ),
                    "id": string(
                        "Só para `done`/`remove`: o número do item (o `#12` que "
                        "a tela mostra)."
                    ),
                    "descricao": string(
                        "Só para `project_add`: o que é o projeto, em uma frase."
                    ),
                    "executor": {
                        "type": "string",
                        "enum": ["pr", "pasta", "manual"],
                        "description": (
                            "Só para `project_add`: pr = abre PR no GitHub; "
                            "pasta = o pi entrega um arquivo; manual = só "
                            "acompanhamento."
                        ),
                    },
                    "repo": string(
                        "Só para `project_add` com executor `pr`: owner/repo."
                    ),
                },
                ["acao"],
            ),
            handler=anotar_pendencia,
        )
    ]


__all__ = ["ACOES", "anotar_pendencia", "build_pending_tools"]
