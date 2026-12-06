"""Rotas de paginas e assets do chat e do painel.

Tudo o que entrega arquivo: a pagina unica, o icone, o CSS/JS por allowlist e o
`.js` das telas do perfil. Nenhuma delas le dado do motor: por isso sao
publicas (o navegador pede antes de ter token e a propria tela pede o token).
"""

from __future__ import annotations

from http import HTTPStatus

from aya.serve import control_api, session, web
from aya.serve.rotas import Acesso, Corpo, Ctx, ErroHttp, Rota, RotaPrefixo

STATIC_PREFIX = "/static"
CONTROL_PREFIX = "/control"


def raiz(ctx: Ctx) -> None:
    """`GET /`: a pagina unica do chat (publica: ela pede o token)."""
    ctx.arquivo(web.page(), web.content_type())


def favicon(ctx: Ctx) -> None:
    """`GET /favicon.ico`: o navegador pede sozinho, na raiz do site."""
    corpo, tipo = web.icon()
    ctx.arquivo(corpo, tipo)


def _asset(nome: str, *, controle: bool = False) -> tuple[bytes, str] | None:
    if controle:
        return web.control_asset(nome)
    # Depois da allowlist do nucleo, a do perfil: as telas dele trazem o
    # proprio `.js` e o nucleo nao precisa conhecer o nome.
    return web.static_asset(nome) or web.profile_asset(nome)


def asset(ctx: Ctx, nome: str) -> None:
    """`GET /static/{nome}`: assets do chat por allowlist explicita."""
    achado = _asset(nome)
    if achado is None:
        ctx.erro(HTTPStatus.NOT_FOUND, "not_found", f"asset: {nome}")
        return
    corpo, tipo = achado
    ctx.arquivo(corpo, tipo)


def asset_controle(ctx: Ctx, nome: str) -> None:
    """`GET /control/static/{nome}`: assets do painel por allowlist."""
    achado = _asset(nome, controle=True)
    if achado is None:
        ctx.erro(HTTPStatus.NOT_FOUND, "not_found", f"asset: {nome}")
        return
    corpo, tipo = achado
    ctx.arquivo(corpo, tipo)


def pagina_controle(ctx: Ctx) -> None:
    """`GET /control`: HTML do painel (sem token, a pagina explica o porque).

    A pagina e publica de proposito: ela pede o token. Sem
    ``AYA_CONTROL_TOKEN`` nao existe rota de API, entao nao ha o que
    administrar — e a resposta e 503 com a instrucao.
    """
    if not ctx.app.control_token:
        corpo = (
            b"<!doctype html><html lang=pt-BR><meta charset=utf-8>"
            b"<link rel=icon href=/static/icon.png>"
            b"<title>Control Center desativado</title>"
            b"<body style='font:15px system-ui;padding:2rem;max-width:60ch'>"
            b"<h1>Control Center desativado</h1>"
            b"<p>Defina <code>AYA_CONTROL_TOKEN</code> no "
            b"<code>~/.config/aya/.env</code> e reinicie o "
            b"<code>aya serve</code>.</p>"
            b"<p>O token do chat (<code>AYA_SERVE_TOKEN</code>) nao vale "
            b"aqui: o painel administra credenciais e configuracao.</p>"
            b"</body></html>"
        )
        # 503: a pagina existe mas nao ha o que administrar.
        ctx.handler.send_response(HTTPStatus.SERVICE_UNAVAILABLE)
        ctx.handler.send_header("Content-Type", "text/html; charset=utf-8")
        ctx.handler.send_header("Content-Length", str(len(corpo)))
        ctx.handler.send_header("Cache-Control", "no-cache")
        ctx.handler.end_headers()
        ctx.handler.wfile.write(corpo)
        return
    ctx.arquivo(
        web.control_page(),
        "text/html; charset=utf-8",
        {"X-Content-Type-Options": "nosniff"},
    )


def post_sessao_painel(ctx: Ctx) -> None:
    """`POST /control/api/session`: Bearer do painel -> cookie do painel."""
    esperado = ctx.app.control_token
    if not esperado:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_control_token",
            "control center desativado: defina AYA_CONTROL_TOKEN",
        )
    if not session.segredo_igual(ctx.handler._bearer(), esperado):
        raise ErroHttp(
            HTTPStatus.UNAUTHORIZED, "unauthorized", "token do painel invalido"
        )
    nonce = ctx.app.control_sessions.grant()
    ctx.json(
        HTTPStatus.OK,
        {"ok": True, "expires_in": session.SESSION_TTL_SECONDS},
        {"Set-Cookie": session.set_cookie(nonce)},
    )


def delete_sessao_painel(ctx: Ctx) -> None:
    """`DELETE /control/api/session`: apaga o nonce e o cookie.

    Funciona mesmo sem sessao valida (idempotente): o objetivo e esquecer.
    """
    ctx.app.control_sessions.revoke(ctx.handler.control_session)
    ctx.json(
        HTTPStatus.OK,
        {"ok": True},
        {"Set-Cookie": session.clear_cookie()},
    )


def get_painel(ctx: Ctx, resto: str) -> None:
    control_api.get(ctx.handler, f"{CONTROL_PREFIX}/api/{resto}", ctx.query)


def post_painel(ctx: Ctx, resto: str) -> None:
    control_api.post(ctx.handler, f"{CONTROL_PREFIX}/api/{resto}", ctx.corpo)


def delete_painel(ctx: Ctx, resto: str) -> None:
    control_api.delete(ctx.handler, f"{CONTROL_PREFIX}/api/{resto}")


ROTAS = (
    Rota("GET", "/", raiz, Acesso.PUBLICO),
    Rota("GET", "/favicon.ico", favicon, Acesso.PUBLICO),
    Rota("GET", CONTROL_PREFIX, pagina_controle, Acesso.PUBLICO),
    RotaPrefixo("GET", f"{CONTROL_PREFIX}/static", asset_controle, Acesso.PUBLICO),
    RotaPrefixo("GET", STATIC_PREFIX, asset, Acesso.PUBLICO),
    # O painel valida `AYA_CONTROL_TOKEN` por dentro do `control_api`; por isso
    # a rota nao pede o token do chat (Acesso.PAINEL) e a de sessao e publica.
    Rota(
        "POST",
        f"{CONTROL_PREFIX}/api/session",
        post_sessao_painel,
        Acesso.PROPRIO,
        Corpo.DRENAR,
    ),
    Rota(
        "DELETE",
        f"{CONTROL_PREFIX}/api/session",
        delete_sessao_painel,
        Acesso.PROPRIO,
    ),
    RotaPrefixo("GET", f"{CONTROL_PREFIX}/api", get_painel, Acesso.PAINEL),
    RotaPrefixo("POST", f"{CONTROL_PREFIX}/api", post_painel, Acesso.PAINEL, Corpo.JSON),
    RotaPrefixo("PUT", f"{CONTROL_PREFIX}/api", post_painel, Acesso.PAINEL, Corpo.JSON),
    RotaPrefixo("PATCH", f"{CONTROL_PREFIX}/api", post_painel, Acesso.PAINEL, Corpo.JSON),
    RotaPrefixo("DELETE", f"{CONTROL_PREFIX}/api", delete_painel, Acesso.PAINEL),
)

__all__ = ["CONTROL_PREFIX", "ROTAS", "STATIC_PREFIX"]
