"""Rotas `/backlog/*` — **passivo do nucleo**, alvo de extracao (F2.2).

O backlog (paginas "backlog" da Agenda + itens do chat despachados ao `pi`) e
dominio de perfil: o motor generico nao tem `[backlog]`, nem `backlog_items`,
nem fila de worker. Estas rotas existem aqui porque o perfil **ainda nao as
declarou** por `Capability.routes`; quando declarar (e o teste do perfil
cobrir), este modulo sai inteiro e o nucleo perde ~300 linhas + 10 rotas.

Duas consequencias que valem registro enquanto isso:

* **o nucleo tem um buraco de teste aqui.** A suite do repo publico nao
  exercita estas rotas (a cobertura mora em `Aya-pessoal/tests/
  test_pessoal_backlog.py`) — foi por isso que a migracao para o router
  deixou as dez de fora sem nada ficar vermelho. `tests/test_serve_legado.py`
  passou a cobrir a matriz, para o mesmo buraco nao repetir;
* **sem alvo, cada rota responde 503 `backlog_unavailable`** (e nao 404): e o
  mesmo contrato de quando o motor nao tem o metodo, e o card do web mostra
  "indisponivel" em vez de "rota nao existe".

A ordem de extracao esta em `docs/refatoracao.md` (F2.2): (a) `Capability.
routes` — feito; (b) o perfil declara as dez e o nucleo segue servindo; (c)
remover daqui. Nao pule (b).
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from aya.serve.rotas import Corpo, Ctx, ErroHttp, Rota, sem_motor


def _alvo(ctx: Ctx, nome: str) -> Any:
    """Metodo do alvo ou 503 `backlog_unavailable` (contrato do card)."""
    return ctx.alvo(nome, code="backlog_unavailable", message="backlog indisponivel neste motor")


def _id_do_corpo(ctx: Ctx) -> int:
    """Id inteiro do corpo; 400 `missing_id` quando falta ou nao e numero."""
    bruto = ctx.campo("id")
    try:
        if bruto is None:
            raise TypeError("id ausente")
        return int(bruto)
    except (TypeError, ValueError) as exc:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "missing_id", "informe o id do item"
        ) from exc


def _traduzir(ctx: Ctx, exc: Exception, *, acao: str) -> ErroHttp:
    """Tabela dos erros do despacho (as rotas tinham a mesma, copiada 10x)."""
    if isinstance(exc, ErroHttp):
        return exc
    if isinstance(exc, KeyError):
        item = exc.args[0] if exc.args else ""
        return ErroHttp(
            HTTPStatus.NOT_FOUND, "unknown_item", f"item de backlog desconhecido: {item}"
        )
    if isinstance(exc, RuntimeError):
        # Backlog desligado na config ou motor sem loop: a pessoa corrige.
        return ErroHttp(HTTPStatus.SERVICE_UNAVAILABLE, "backlog_disabled", str(exc))
    if isinstance(exc, ValueError):
        return ErroHttp(HTTPStatus.BAD_REQUEST, f"bad_{acao}", str(exc))
    return ErroHttp(
        HTTPStatus.INTERNAL_SERVER_ERROR, "backlog_failed", str(exc)
    )


def get_backlog(ctx: Ctx) -> None:
    """`GET /backlog`: grupos por projeto, contadores e estado do worker."""
    funcao = _alvo(ctx, "backlog_snapshot")
    try:
        dados = funcao()
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, dados)


def post_sync(ctx: Ctx) -> None:
    """`POST /backlog/sync`: le as paginas da Agenda e grava os itens."""
    funcao = _alvo(ctx, "backlog_sync")
    try:
        # `backlog_sync` e async no alvo: sem `run_awaitable` (fake/motor
        # antigo) o 503 abaixo precisa fechar o awaitable antes, senao ele
        # fica "never awaited".
        resultado = funcao()
        try:
            resultado = ctx.aguardar(resultado)
        except RuntimeError:
            fechar = getattr(resultado, "close", None)
            if callable(fechar):
                fechar()
            raise
    except RuntimeError as exc:
        # Backlog desligado ou motor sem loop: a pessoa corrige config.
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "backlog_disabled", str(exc)
        ) from exc
    except Exception as exc:
        # Agenda fora do ar/credencial: a tela mostra o motivo real.
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "agenda_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, resultado)


def post_add(ctx: Ctx) -> None:
    """`POST /backlog/add`: item novo pelo chat/voz."""
    funcao = _alvo(ctx, "backlog_add")
    texto = ctx.texto("text")
    if not texto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_text", "texto vazio")
    try:
        item = funcao(texto, ctx.texto("project"))
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_run(ctx: Ctx) -> None:
    """`POST /backlog/run`: enfileira o item para o mini/pi."""
    funcao = _alvo(ctx, "backlog_enqueue")
    item_id = _id_do_corpo(ctx)
    try:
        item = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.ACCEPTED, {"ok": True, "item": item})


def post_repo(ctx: Ctx) -> None:
    """`POST /backlog/repo`: grava ``[backlog.repos].<projeto>`` no TOML.

    O card pede o repo do projeto novo (pagina ``x backlog`` sem mapeamento) no
    proprio formulario de item. Sem a rota, o grupo apareceria e o despacho
    recusaria para sempre.
    """
    funcao = _alvo(ctx, "backlog_set_repo")
    projeto = ctx.texto("project")
    if not projeto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_project", "informe o projeto")
    repo = ctx.texto("repo")
    if not repo:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_repo", "informe dono/repo")
    try:
        resultado = funcao(projeto, repo)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="repo") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **resultado})


def post_project(ctx: Ctx) -> None:
    """`POST /backlog/project`: cria/atualiza um projeto do registro.

    O projeto tem **tipo** (codigo/automacao/conteudo/manual) e **executor**
    (pr/pasta/manual). E o que tira o backlog do "so repo": um projeto de
    animacao e uma pasta, um de automacao e um script, um manual e so a lista.
    A gravacao passa pelo TOML (backup) e pelo `.md`.
    """
    funcao = _alvo(ctx, "backlog_set_project")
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
    """`POST /backlog/detect`: sugestao de projeto a partir de pasta/repo."""
    funcao = _alvo(ctx, "backlog_detect")
    try:
        resultado = funcao(ctx.texto("pasta"), ctx.texto("repo"))
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **resultado})


def post_item(ctx: Ctx) -> None:
    """`POST /backlog/item`: edita tamanho/executor do item."""
    funcao = _alvo(ctx, "backlog_set_item")
    item_id = _id_do_corpo(ctx)
    campos = {
        chave: valor for chave in ("size", "executor") if (valor := ctx.campo(chave, None)) is not None
    }
    try:
        item = funcao(item_id, campos)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_done(ctx: Ctx) -> None:
    """`POST /backlog/done`: fecha o item (executor manual)."""
    funcao = _alvo(ctx, "backlog_concluir")
    item_id = _id_do_corpo(ctx)
    try:
        item = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "item": item})


def post_remove(ctx: Ctx) -> None:
    """`POST /backlog/remove`: apaga o item (banco e `.md`)."""
    funcao = _alvo(ctx, "backlog_remove")
    item_id = _id_do_corpo(ctx)
    try:
        removido = funcao(item_id)
    except Exception as exc:
        raise _traduzir(ctx, exc, acao="item") from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "removed": bool(removido)})


ROTAS = (
    Rota("GET", "/backlog", get_backlog),
    Rota("POST", "/backlog/sync", post_sync, corpo=Corpo.JSON),
    Rota("POST", "/backlog/add", post_add, corpo=Corpo.JSON),
    Rota("POST", "/backlog/run", post_run, corpo=Corpo.JSON),
    Rota("POST", "/backlog/repo", post_repo, corpo=Corpo.JSON),
    Rota("POST", "/backlog/project", post_project, corpo=Corpo.JSON),
    Rota("POST", "/backlog/detect", post_detect, corpo=Corpo.JSON),
    Rota("POST", "/backlog/item", post_item, corpo=Corpo.JSON),
    Rota("POST", "/backlog/done", post_done, corpo=Corpo.JSON),
    Rota("POST", "/backlog/remove", post_remove, corpo=Corpo.JSON),
)

__all__ = ["ROTAS", "sem_motor"]
