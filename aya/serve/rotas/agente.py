"""Rotas do agente: conversa, sessao, modelo, idioma, automacoes e busca.

Cada handler recebe o `Ctx` e responde pelo proprio `ctx`; o status/codigo de
erro que a rota ja sabe vira `ErroHttp`, e o resto o middleware traduz.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import Any

from aya.controller import command_catalog as commands
from aya.serve import rotas, session, web
from aya.serve.rotas import Acesso, Corpo, Ctx, ErroHttp, Rota, RotaPrefixo

# Teto do upload de voz (WAV de ate 3 minutos ~5,5 MB). Acima disso a rota
# responde 413 sem entregar bytes ao STT.
UPLOAD_MAX_BYTES = 8 * 1024 * 1024

DECISIONS = {"once", "always", "reject"}
# Idiomas do eco conhecidos pelo transporte. O motor real responde pela lista
# completa (`Target.languages`); isto e o minimo para um alvo antigo/sem
# `languages()` nao deixar o botao "idiomas" sem nada.
IDIOMAS_BASICOS: dict[str, str] = {"zh": "中文", "en": "English", "fr": "Français"}
HEARTBEAT_SECONDS = 15.0


# ------------------------------------------------------------------- leitura
def health(ctx: Ctx) -> None:
    """`GET /health`: uma falha aqui vira JSON, nunca "empty reply"."""
    try:
        saude = ctx.target.health()
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "health_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **saude})


def sessao_atual(ctx: Ctx) -> None:
    """`GET /session`: estado da credencial (sem revelar nada)."""
    ctx.json(
        HTTPStatus.OK,
        {
            "authenticated": ctx.handler._autorizado(),
            "required": bool(ctx.app.token),
            "mode": "session" if ctx.handler.chat_session else "bearer",
        },
    )


def instancias(ctx: Ctx) -> None:
    """`GET /instances`: lista publica com status medido em paralelo."""
    try:
        itens = ctx.app.instances_current(probe=True, host_header=ctx.handler._host())
    except Exception:  # sonda nunca derruba a rota
        itens = []
    ctx.json(HTTPStatus.OK, {"instances": itens})


def _provedor_do_centro(ctx: Ctx) -> dict[str, Any]:
    """Provedor atual pela API do Control Center (chave sempre mascarada)."""
    centro = ctx.centro
    if centro is None:
        return {}
    try:
        info = centro.providers()
    except Exception:
        return {}
    atual: dict[str, Any] = next(
        (item for item in info.get("providers", []) if item.get("current")), {}
    )
    return {
        "provider": atual.get("name") or info.get("agent", {}).get("provider", ""),
        "label": atual.get("label", "")
        or info.get("agent", {}).get("provider_label", ""),
        "masked": atual.get("masked", ""),
        "has_key": bool(atual.get("has_key")),
        "auth_source": atual.get("auth_source", ""),
        "local": bool(atual.get("local")),
        "thinking": info.get("thinking", {}).get("level", ""),
    }


def _provedor_do_alvo(ctx: Ctx) -> dict[str, Any]:
    """Sem Control Center, o proprio alvo diz provedor/chave/nivel."""
    ler = ctx.opcional("switching")
    if ler is None:
        return {}
    try:
        dados = dict(ler() or {})
    except Exception:
        return {}
    return {
        "provider": dados.get("provider", ""),
        "label": dados.get("label", ""),
        "masked": dados.get("masked", ""),
        "has_key": bool(dados.get("has_key")),
        "auth_source": dados.get("auth_source", ""),
        "local": False,
        "thinking": (dados.get("thinking") or {}).get("level", ""),
    }


def engine(ctx: Ctx) -> dict[str, Any]:
    """Cabecalho do web: instancia, modelo, provedor, chave mascarada, modo."""
    try:
        dados = dict(ctx.target.health() or {})
    except Exception as exc:  # motor quebrado ainda responde algo
        dados = {"error": str(exc)}
    provedor = _provedor_do_centro(ctx) or _provedor_do_alvo(ctx)
    lista = ctx.app.instances_current(host_header=ctx.handler._host())
    ativa = next((i for i in lista if i.get("current")), None)
    return {
        "instance": ativa or ctx.app.instance_identity(),
        "instances": lista,
        "model": dados.get("model", ""),
        "provider": provedor.get("provider", ""),
        "provider_label": provedor.get("label", ""),
        "masked": provedor.get("masked", ""),
        "has_key": provedor.get("has_key", False),
        "auth_source": provedor.get("auth_source", ""),
        "thinking": provedor.get("thinking", ""),
        "mode": dados.get("mode", ""),
        "busy": bool(dados.get("busy")),
        "chinese": bool(dados.get("chinese")),
        "language": idioma_atual(ctx),
        # Lista dos idiomas do eco junto do resto do cabecalho: o botao
        # "idiomas" so pode aparecer se a tela souber que existe idioma.
        "languages": idiomas(ctx),
        "session": dados.get("session", ""),
        "version": dados.get("version", ""),
        "control_enabled": bool(ctx.app.control_token),
    }


def get_engine(ctx: Ctx) -> None:
    ctx.json(HTTPStatus.OK, engine(ctx))


def engine_do_transporte(handler: Any) -> dict[str, Any]:
    """Cabecalho para quem chama de dentro do transporte (o painel)."""
    return engine(rotas.contexto(handler, "GET", "/engine"))


def modos(ctx: Ctx) -> list[dict[str, Any]]:
    funcao = ctx.opcional("modes")
    if funcao is None:
        return []
    return list(funcao())


def idiomas(ctx: Ctx) -> list[dict[str, Any]]:
    """Lista de idiomas do motor; motor antigo cai nos tres do basico."""
    funcao = ctx.opcional("languages")
    if funcao is not None:
        return list(funcao())
    atual = idioma_atual(ctx)
    return [
        {
            "key": chave,
            "label": rotulo,
            "code": chave,
            "current": chave == atual,
            "enabled": chines_ativo(ctx),
        }
        for chave, rotulo in IDIOMAS_BASICOS.items()
    ]


def idioma_atual(ctx: Ctx, chave: str | None = None) -> str:
    """Idioma do eco em uso: o do alvo quando existe, senao o chines."""
    ler = ctx.opcional("echo_language")
    escolhido = ler() if ler is not None else None
    codigo = str(chave or escolhido or "zh").strip().lower()
    return codigo if codigo in IDIOMAS_BASICOS else "zh"


def chines_ativo(ctx: Ctx) -> bool:
    """Estado do eco sem exigir que o alvo tenha `chinese()`."""
    ler = ctx.opcional("chinese")
    if ler is not None:
        return bool(ler())
    saude = ctx.target.health()
    return bool((saude or {}).get("chinese"))


def idioma(ctx: Ctx, chave: str, ligado: bool | None) -> bool:
    trocar = ctx.opcional("set_language")
    if trocar is not None:
        return bool(trocar(chave, ligado))
    # Motor antigo: so existe o chines.
    if chave.lower() != "zh":
        raise ValueError(f"idioma desconhecido: {chave}")
    return chines(ctx, True if ligado is None else ligado)


def chines(ctx: Ctx, ligado: bool) -> bool:
    funcao = ctx.opcional("set_chinese")
    if funcao is None:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST,
            "chinese_failed",
            "eco em chines indisponivel neste motor",
        )
    return bool(funcao(ligado))


def historico(ctx: Ctx) -> list[dict[str, Any]]:
    """Turnos da sessao no formato do fio: role, text e reasoning.

    O `reasoning` e sempre enviado (vazio quando o motor nao guarda): a tela
    redesenha o bloco recolhido sem precisar de campo opcional.
    """
    funcao = ctx.opcional("history")
    if funcao is None:
        return []
    turnos: list[dict[str, Any]] = []
    for turno in list(funcao() or []):
        if isinstance(turno, dict):
            turnos.append(
                {
                    "role": str(turno.get("role") or ""),
                    "text": str(turno.get("text") or ""),
                    "reasoning": str(turno.get("reasoning") or ""),
                }
            )
        else:  # motor antigo: (role, text)
            role, text = turno
            turnos.append({"role": role, "text": text, "reasoning": ""})
    return turnos


def get_modes(ctx: Ctx) -> None:
    ctx.json(HTTPStatus.OK, {"modes": modos(ctx)})


def get_languages(ctx: Ctx) -> None:
    ctx.json(
        HTTPStatus.OK,
        {"languages": idiomas(ctx), "language": idioma_atual(ctx)},
    )


def get_views(ctx: Ctx) -> None:
    """Telas proprias instaladas pelo perfil (vazio = so o chat e automacoes)."""
    ctx.json(HTTPStatus.OK, {"views": web.views()})


def get_commands(ctx: Ctx) -> None:
    ctx.json(HTTPStatus.OK, {"commands": commands.as_dicts()})


def get_history(ctx: Ctx) -> None:
    ctx.json(HTTPStatus.OK, {"history": historico(ctx)})


def get_search(ctx: Ctx) -> None:
    query = ctx.query_um("q").strip()
    try:
        limite = int(ctx.query_um("limit", "8"))
    except ValueError:
        limite = 8
    limite = max(1, min(limite, 50))
    hits = ctx.target.search(query, limite) if query else []
    ctx.json(HTTPStatus.OK, {"query": query, "hits": hits})


def get_sessions(ctx: Ctx) -> None:
    ctx.json(HTTPStatus.OK, {"sessions": ctx.target.sessions()})


def get_models(ctx: Ctx) -> None:
    try:
        modelos = ctx.target.models()
    except Exception as exc:  # lista indisponivel nao derruba o servidor
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "models_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"models": modelos})


# ------------------------------------------------------------------ escrita
def post_sessao(ctx: Ctx) -> None:
    """`POST /session`: Bearer do chat correto -> cookie HttpOnly."""
    esperado = ctx.app.token
    if not esperado:
        ctx.json(HTTPStatus.OK, {"ok": True, "authenticated": True, "session": False})
        return
    if not session.segredo_igual(ctx.handler._bearer(), esperado):
        raise ErroHttp(HTTPStatus.UNAUTHORIZED, "unauthorized", "token invalido")
    nonce = ctx.app.chat_sessions.grant()
    ctx.json(
        HTTPStatus.OK,
        {
            "ok": True,
            "authenticated": True,
            "session": True,
            "expires_in": session.SESSION_TTL_SECONDS,
        },
        {"Set-Cookie": session.chat_set_cookie(nonce)},
    )


def delete_sessao(ctx: Ctx) -> None:
    """`DELETE /session`: apaga o nonce do chat. Idempotente."""
    ctx.app.chat_sessions.revoke(ctx.handler.chat_session)
    ctx.json(
        HTTPStatus.OK,
        {"ok": True},
        {"Set-Cookie": session.chat_clear_cookie()},
    )


def post_turn(ctx: Ctx) -> None:
    texto = ctx.texto("text")
    if not texto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_text", "texto vazio")
    run = ctx.target.turn(texto)
    ctx.json(HTTPStatus.ACCEPTED, {"run": run})


def post_abort(ctx: Ctx) -> None:
    ctx.target.abort()
    ctx.json(HTTPStatus.OK, {"ok": True})


def post_permission(ctx: Ctx, request_id: str) -> None:
    decisao = ctx.texto("decision")
    if not request_id:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_id", "request_id vazio")
    if decisao not in DECISIONS:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST,
            "bad_decision",
            "decision deve ser once, always ou reject",
        )
    # Quem espera e o `RemoteUI` (a thread do turno esta bloqueada nele), entao
    # o transporte destrava primeiro e avisa o alvo depois, para ele registrar
    # ou encaminhar se quiser.
    resolvido = ctx.app.ui.resolve_permission(request_id, decisao)
    ctx.target.decide(request_id, decisao)
    ctx.json(HTTPStatus.OK, {"ok": True, "resolved": resolvido})


def post_chinese(ctx: Ctx) -> None:
    ligado = bool(ctx.campo("enabled", True))
    try:
        ativo = chines(ctx, ligado)
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "chinese_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "chinese": ativo})


def post_language(ctx: Ctx) -> None:
    chave = str(ctx.campo("key") or ctx.campo("language") or "").strip()
    if not chave:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_language", "idioma vazio")
    ativar = ctx.campo("enabled", None)
    try:
        idioma(ctx, chave, None if ativar is None else bool(ativar))
    except ValueError as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "bad_language", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "language_failed", str(exc)
        ) from exc
    ctx.json(
        HTTPStatus.OK,
        {
            "ok": True,
            "key": chave.lower(),
            "chinese": chines_ativo(ctx),
            "language": idioma_atual(ctx, chave),
            "languages": idiomas(ctx),
        },
    )


def post_provider(ctx: Ctx) -> None:
    trocar = ctx.alvo("switch_provider")
    nome = ctx.texto("provider")
    if not nome:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_provider", "provedor vazio")
    try:
        mensagens = trocar(nome, ctx.texto("model"))
    except RuntimeError as exc:  # turno em andamento
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ValueError as exc:
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "bad_provider", str(exc)
        ) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "provider_failed", str(exc)
        ) from exc
    ctx.json(
        HTTPStatus.OK,
        {"ok": True, "engine": engine(ctx), "messages": mensagens},
    )


def post_thinking(ctx: Ctx) -> None:
    """Nivel de raciocinio: grava `agent.thinking` no TOML."""
    trocar = ctx.alvo("set_thinking")
    try:
        mensagens = trocar(ctx.texto("level"))
    except ValueError as exc:
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "bad_thinking", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "thinking_failed", str(exc)
        ) from exc
    ctx.json(
        HTTPStatus.OK,
        {"ok": True, "engine": engine(ctx), "messages": mensagens},
    )


def post_provider_key(ctx: Ctx, nome: str) -> None:
    """Colar a chave de um provedor pelas duas telas (vai para o `.env`)."""
    gravar = ctx.alvo("set_provider_key")
    if not nome:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_provider", "provider vazio")
    try:
        resultado = gravar(nome, ctx.texto("value"))
    except ValueError as exc:
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "bad_key", str(exc)
        ) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "key_failed", str(exc)) from exc
    ctx.json(HTTPStatus.OK, {**resultado, "engine": engine(ctx)})


def post_model(ctx: Ctx) -> None:
    slug = ctx.texto("model")
    if not slug:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_model", "modelo vazio")
    try:
        mensagens = ctx.target.switch_model(slug)
    except RuntimeError as exc:  # turno em andamento
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "model_failed", str(exc)) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "model": slug, "messages": mensagens})


def post_mode(ctx: Ctx) -> None:
    chave = ctx.texto("mode")
    if not chave:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_mode", "modo vazio")
    trocar = ctx.alvo("select_mode", code="mode_failed")
    try:
        mensagens = list(trocar(chave))
    except RuntimeError as exc:
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ValueError as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "mode_failed", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "mode_failed", str(exc)
        ) from exc
    ctx.json(
        HTTPStatus.OK,
        {"ok": True, "mode": chave, "messages": mensagens, "engine": engine(ctx)},
    )


def post_session_open(ctx: Ctx) -> None:
    try:
        identificador = int(ctx.campo("id") or 0)
    except (TypeError, ValueError):
        identificador = 0
    if identificador <= 0:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "bad_id", "informe o id da sessao")
    abrir = ctx.alvo("open_session", code="session_failed")
    try:
        mensagens = list(abrir(identificador))
    except RuntimeError as exc:
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "session_failed", str(exc)) from exc
    _resposta_sessao(ctx, mensagens)


def post_session_new(ctx: Ctx) -> None:
    nova = ctx.alvo("new_session", code="session_failed")
    try:
        mensagens = list(nova())
    except RuntimeError as exc:
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "session_failed", str(exc)) from exc
    _resposta_sessao(ctx, mensagens)


def _resposta_sessao(ctx: Ctx, mensagens: list[str]) -> None:
    ctx.json(
        HTTPStatus.OK,
        {
            "ok": True,
            "messages": mensagens,
            "engine": engine(ctx),
            "history": historico(ctx),
        },
    )


# --------------------------------------------------------------------- SSE
def eventos(ctx: Ctx) -> None:
    """`GET /events`: SSE com `id:` (seq) e `event:` (tipo)."""
    since: int | None = None
    bruto = ctx.query_um("since")
    if bruto:
        try:
            since = int(bruto)
        except ValueError:
            since = None
    if since is None:
        cabecalho = ctx.handler.headers.get("Last-Event-ID")
        if cabecalho:
            try:
                since = int(cabecalho)
            except ValueError:
                since = None
    fila = ctx.app.ui.subscribe(since=since)
    # Assinar ANTES dos cabecalhos: o cliente desbloqueia no header e pode
    # emitir imediatamente; assinar depois perderia esse evento.
    ctx.handler.send_response(HTTPStatus.OK)
    ctx.handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    ctx.handler.send_header("Cache-Control", "no-cache")
    ctx.handler.send_header("Connection", "keep-alive")
    ctx.handler.send_header("X-Accel-Buffering", "no")
    ctx.handler.end_headers()
    try:
        while not ctx.app.parar.is_set():
            try:
                evento = fila.get(timeout=HEARTBEAT_SECONDS)
            except Exception:  # Empty: mantem a conexao viva
                ctx.handler.wfile.write(b": keep-alive\n\n")
                ctx.handler.wfile.flush()
                continue
            _escrever(ctx, evento)
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        ctx.app.ui.unsubscribe(fila)


def _escrever(ctx: Ctx, evento: dict[str, Any]) -> None:
    dados = json.dumps(evento, ensure_ascii=False)
    bloco = (
        f"id: {evento.get('seq', 0)}\n"
        f"event: {evento.get('type', 'message')}\n"
        f"data: {dados}\n\n"
    )
    ctx.handler.wfile.write(bloco.encode("utf-8"))
    ctx.handler.wfile.flush()


ROTAS = (
    Rota("GET", "/health", health, Acesso.PUBLICO),
    Rota("GET", "/session", sessao_atual, Acesso.PROPRIO),
    Rota("POST", "/session", post_sessao, Acesso.PROPRIO, Corpo.DRENAR),
    Rota("DELETE", "/session", delete_sessao, Acesso.PROPRIO),
    Rota("GET", "/instances", instancias, Acesso.PUBLICO),
    Rota("GET", "/events", eventos),
    Rota("GET", "/engine", get_engine),
    Rota("GET", "/modes", get_modes),
    Rota("GET", "/languages", get_languages),
    Rota("GET", "/views", get_views),
    Rota("GET", "/commands", get_commands),
    Rota("GET", "/history", get_history),
    Rota("GET", "/search", get_search),
    Rota("GET", "/sessions", get_sessions),
    Rota("GET", "/models", get_models),
    Rota("POST", "/turn", post_turn, corpo=Corpo.JSON),
    Rota("POST", "/abort", post_abort, corpo=Corpo.DRENAR),
    RotaPrefixo("POST", "/permission", post_permission, corpo=Corpo.JSON),
    Rota("POST", "/chinese", post_chinese, corpo=Corpo.JSON),
    Rota("POST", "/language", post_language, corpo=Corpo.JSON),
    Rota("POST", "/provider", post_provider, corpo=Corpo.JSON),
    Rota("POST", "/thinking", post_thinking, corpo=Corpo.JSON),
    RotaPrefixo("POST", "/provider/key", post_provider_key, corpo=Corpo.JSON),
    Rota("POST", "/model", post_model, corpo=Corpo.JSON),
    Rota("POST", "/mode", post_mode, corpo=Corpo.JSON),
    Rota("POST", "/session/open", post_session_open, corpo=Corpo.JSON),
    Rota("POST", "/session/new", post_session_new, corpo=Corpo.JSON),
)

__all__ = [
    "HEARTBEAT_SECONDS",
    "ROTAS",
    "UPLOAD_MAX_BYTES",
    "engine",
    "engine_do_transporte",
]
