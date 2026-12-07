"""Rotas `/pendencias/*` — os projetos e tarefas do motor.

O que antes era domínio de perfil (`/backlog/*`, com 503 `backlog_unavailable`
quando o perfil não estava instalado) agora é do motor: qualquer instalação tem a
coleção, vazia até a pessoa criar o primeiro projeto.

**Duas famílias de caminho, um handler.** `/pendencias/*` é o nome novo;
`/backlog/*` continua respondendo para não quebrar link salvo, `[backlog]` do
TOML antigo nem cliente já aberto. `ALIASES` abaixo é a tabela — o dia em que o
alias sair, ele sai daqui e nada mais muda.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from aya.serve.rotas import Corpo, Ctx, ErroHttp, Rota

#: Caminho antigo -> novo. O handler é o mesmo; só o prefixo muda.
ALIASES = {
    "/backlog": "/pendencias",
    "/backlog/sync": "/pendencias/sync",
    "/backlog/add": "/pendencias/add",
    "/backlog/run": "/pendencias/run",
    "/backlog/repo": "/pendencias/repo",
    "/backlog/project": "/pendencias/project",
    "/backlog/detect": "/pendencias/detect",
    "/backlog/item": "/pendencias/item",
    "/backlog/done": "/pendencias/done",
    "/backlog/remove": "/pendencias/remove",
    "/backlog/edit": "/pendencias/edit",
    "/backlog/project/remove": "/pendencias/project/remove",
}


def _alvo(ctx: Ctx, nome: str) -> Any:
    return ctx.alvo(
        nome, code="pendencias_unavailable", message="pendências indisponíveis neste motor"
    )


def _id_do_corpo(ctx: Ctx) -> int:
    """Id inteiro do corpo; 400 `missing_id` quando falta ou não é número."""
    bruto = ctx.campo("id")
    try:
        if bruto is None:
            raise TypeError("id ausente")
        return int(bruto)
    except (TypeError, ValueError) as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_id", "informe o id do item") from exc


def _traduzir(ctx: Ctx, exc: Exception, *, acao: str) -> ErroHttp:
    """Tabela dos erros do despacho (a rota não repete `except` por caso)."""
    if isinstance(exc, ErroHttp):
        return exc
    if isinstance(exc, KeyError):
        item = exc.args[0] if exc.args else ""
        return ErroHttp(HTTPStatus.NOT_FOUND, "unknown_item", f"item desconhecido: {item}")
    if isinstance(exc, RuntimeError):
        return ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "pendencias_disabled", str(exc)
        )
    if isinstance(exc, ValueError):
        return ErroHttp(HTTPStatus.BAD_REQUEST, f"bad_{acao}", str(exc))
    return ErroHttp(HTTPStatus.INTERNAL_SERVER_ERROR, "pendencias_failed", str(exc))


def get_pendencias(ctx: Ctx) -> None:
    """`GET /pendencias`: grupos por projeto, contadores e estado do worker."""
    funcao = _alvo(ctx, "pendencias_snapshot")
    try:
        dados = funcao()
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, dados)


def post_sync(ctx: Ctx) -> None:
    """`POST /pendencias/sync`: lê os `.md` das fontes e grava os itens."""
    funcao = _alvo(ctx, "pendencias_sync")
    try:
        resultado = funcao()
        try:
            resultado = ctx.aguardar(resultado)
        except RuntimeError:
            # Sem loop (fake/motor antigo): fecha o awaitable, senão o Python
            # avisa "never awaited" e o 503 esconde a causa.
            fechar = getattr(resultado, "close", None)
            if callable(fechar):
                fechar()
            raise
    except RuntimeError as exc:
        raise ErroHttp(HTTPStatus.SERVICE_UNAVAILABLE, "pendencias_disabled", str(exc)) from exc
    except Exception as exc:
        raise ErroHttp(HTTPStatus.SERVICE_UNAVAILABLE, "fontes_failed", str(exc)) from exc
    ctx.json(HTTPStatus.OK, resultado)


def post_add(ctx: Ctx) -> None:
    """`POST /pendencias/add`: item novo pelo chat/voz."""
    funcao = _alvo(ctx, "pendencias_add")
    texto = ctx.texto("text")
    if not texto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_text", "texto vazio")
    try:
        item = funcao(texto, ctx.texto("project"))
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_run(ctx: Ctx) -> None:
    """`POST /pendencias/run`: enfileira o item para o executor."""
    funcao = _alvo(ctx, "pendencias_enqueue")
    item_id = _id_do_corpo(ctx)
    try:
        item = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    # 202: enfileirou, o executor ainda vai rodar (nao e' resposta final).
    ctx.json(HTTPStatus.ACCEPTED, {"ok": True, "item": item})


def post_repo(ctx: Ctx) -> None:
    """`POST /pendencias/repo`: grava o repositório do projeto no TOML."""
    funcao = _alvo(ctx, "pendencias_set_repo")
    projeto = ctx.texto("project")
    if not projeto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_project", "informe o projeto")
    repo = ctx.texto("repo")
    if not repo:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_repo", "informe dono/repo")
    try:
        dados = funcao(projeto, repo)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="repo") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **dados})


def post_project(ctx: Ctx) -> None:
    """`POST /pendencias/project`: cria/edita um projeto (TOML + `.md`)."""
    funcao = _alvo(ctx, "pendencias_set_project")
    dados = dict(ctx.corpo or {})
    nome = str(dados.get("nome") or dados.get("name") or "").strip()
    if not nome:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_project", "informe o projeto")
    try:
        resultado = funcao(dados)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="project") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **resultado})


def post_detect(ctx: Ctx) -> None:
    """`POST /pendencias/detect`: sugere um projeto a partir de pasta/repo."""
    funcao = _alvo(ctx, "pendencias_detect")
    try:
        dados = funcao(ctx.texto("pasta"), ctx.texto("repo"))
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="detect") from exc
    ctx.json(HTTPStatus.OK, dados)


def post_item(ctx: Ctx) -> None:
    """`POST /pendencias/item`: edita tamanho/esforço e executor do item."""
    funcao = _alvo(ctx, "pendencias_set_item")
    item_id = _id_do_corpo(ctx)
    campos = dict(ctx.corpo or {})
    campos.pop("id", None)
    try:
        item = funcao(item_id, campos)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_done(ctx: Ctx) -> None:
    """`POST /pendencias/done`: fecha o item (banco + `- [x]` no `.md`)."""
    funcao = _alvo(ctx, "pendencias_concluir")
    item_id = _id_do_corpo(ctx)
    try:
        item = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="done") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_remove(ctx: Ctx) -> None:
    """`POST /pendencias/remove`: apaga o item (banco e `.md`)."""
    funcao = _alvo(ctx, "pendencias_remove")
    item_id = _id_do_corpo(ctx)
    try:
        removido = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "removed": bool(removido)})


def post_project_remove(ctx: Ctx) -> None:
    """`POST /pendencias/project/remove`: apaga um projeto inteiro.

    Sai o grupo do banco, o `.md` vai para o lixo do motor (recuperavel) e o
    registro some do TOML. E' a rota que o botao "apagar projeto" do card usa,
    e a que o chat chama quando a pessoa pede "apaga o projeto X".
    """
    funcao = _alvo(ctx, "pendencias_remove_project")
    projeto = ctx.texto("project") or ctx.texto("nome")
    if not projeto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_project", "informe o projeto")
    try:
        resultado = funcao(projeto)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="project") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **(dict(resultado or {}))})


def post_edit(ctx: Ctx) -> None:
    """`POST /pendencias/edit`: a rota unica do chat/card (sem modelo).

    Corpo: ``{"action": "add|done|remove|edit|move|project_add|project_edit|
    project_remove", ...}``. E' a mesma acao que a ferramenta do agente e o
    atalho de conversa usam (``PendenciasService.pending_edit``): um pedido, um
    handler, e a tela recebe o evento `backlog` antes de a resposta HTTP voltar.
    """
    funcao = _alvo(ctx, "pendencias_edit")
    acao = ctx.texto("action") or ctx.texto("acao") or "add"
    campos = {
        chave: valor
        for chave, valor in dict(ctx.corpo or {}).items()
        if chave not in {"action", "acao"}
    }
    if acao in {"remove", "done", "edit", "move"} and not campos.get("id") and not campos.get("texto"):
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "missing_id", "informe o id (ou o texto) do item"
        )
    try:
        resultado = funcao(acao, **campos)
    except ErroHttp:
        raise
    except KeyError as exc:
        item = exc.args[0] if exc.args else ""
        raise ErroHttp(
            HTTPStatus.NOT_FOUND, "unknown_item", f"desconhecido: {item}"
        ) from exc
    except (ValueError, RuntimeError) as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "edit_failed", str(exc)) from exc
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "edit_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, dict(resultado or {}))


#: Tabela canônica (nome novo). O alias antigo é montado em `ROTAS_ALIAS`.
ROTAS = (
    Rota("GET", "/pendencias", get_pendencias),
    Rota("POST", "/pendencias/sync", post_sync, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/add", post_add, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/run", post_run, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/repo", post_repo, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/project", post_project, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/detect", post_detect, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/item", post_item, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/done", post_done, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/remove", post_remove, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/edit", post_edit, corpo=Corpo.JSON),
    Rota("POST", "/pendencias/project/remove", post_project_remove, corpo=Corpo.JSON),
)


def _aliases() -> tuple[Rota, ...]:
    """As mesmas rotas em `/backlog/*` (link salvo e cliente antigo)."""
    por_caminho = {r.caminho: r for r in ROTAS}
    saida: list[Rota] = []
    for antigo, novo in ALIASES.items():
        original = por_caminho.get(novo)
        if original is None:  # pragma: no cover - tabela inconsistente
            continue
        saida.append(
            Rota(
                original.metodo,
                antigo,
                original.handler,
                corpo=original.corpo,
                acesso=original.acesso,
                limite=original.limite,
            )
        )
    return tuple(saida)


ROTAS_ALIAS = _aliases()

#: O que o router registra: nome novo + alias, um handler cada.
TODAS = ROTAS + ROTAS_ALIAS

__all__ = [
    "ALIASES",
    "ROTAS",
    "ROTAS_ALIAS",
    "TODAS",
]
