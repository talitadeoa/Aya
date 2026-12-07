"""Rotas de automacoes, rotinas, proatividade e provedores (Control Center).

Leitura e escrita do que a Aya faz sozinha. Todas exigem o token do **chat**
(`Acesso.CHAT`): pausar uma rotina e operacao da conversa, nao administracao de
credencial — o painel (`/control/api/*`, token proprio) continua dono disso.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from aya.serve.rotas import Corpo, Ctx, ErroHttp, Rota, sem_motor


def get_automations(ctx: Ctx) -> None:
    """Agenda + estado da proatividade para a tela de automacoes do chat."""
    centro = ctx.centro
    if centro is None:
        mensagem = (
            "automacoes exigem AYA_CONTROL_TOKEN configurado"
            if not ctx.app.control_token
            else "automacoes indisponiveis: este motor subiu sem Control Center"
        )
        raise ErroHttp(HTTPStatus.SERVICE_UNAVAILABLE, "no_center", mensagem)
    try:
        dados = centro.automations()
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "automations_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, dados)


def get_providers(ctx: Ctx) -> None:
    """Mesmo JSON de `/control/api/providers` (chaves sempre mascaradas)."""
    centro = ctx.centro
    if centro is None:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_center",
            "provedores exigem AYA_CONTROL_TOKEN configurado",
        )
    try:
        dados = centro.providers()
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "providers_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, dados)


def get_switching(ctx: Ctx) -> None:
    """Presets + nivel de raciocinio para o card do aside.

    Usa o alvo quando ele sabe responder (`switching`, sem rede e sem
    segredo). Sem o metodo, cai no ControlCenter e, sem centro, responde 503
    como `/providers` — a tela simplesmente nao mostra o seletor.
    """
    funcao = ctx.opcional("switching")
    if funcao is not None:
        try:
            payload = dict(funcao())
        except ErroHttp:
            raise
        except Exception as exc:
            raise ErroHttp(
                HTTPStatus.INTERNAL_SERVER_ERROR, "switching_failed", str(exc)
            ) from exc
        ctx.json(HTTPStatus.OK, payload)
        return
    get_providers(ctx)


def post_automation_set(ctx: Ctx) -> None:
    """Liga/desliga automacao (`automations`) ou rotina (`routines`).

    Os ids sao disjuntos (`briefing:*`/`memory:daily` vs
    `initiative:*`/`memory:previous_day`), entao o despacho e por lookup no
    registry. A tela usa a MESMA rota para as duas familias: e o mesmo conceito
    (o que a Aya faz sozinha), so com driver diferente (janela de horario vs
    gate de config/evento).
    """
    from aya.control import routines as routines_mod

    centro = ctx.centro
    if centro is None:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_center",
            "automacoes exigem AYA_CONTROL_TOKEN configurado",
        )
    automation_id = ctx.texto("id")
    if not automation_id:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_id", "informe id")
    campos = {
        chave: valor
        for chave, valor in dict(ctx.corpo or {}).items()
        if chave != "id"
    }
    if not campos:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "missing_value", "informe enabled (ou outro campo)"
        )
    try:
        if routines_mod.find(automation_id) is not None:
            atual = centro.update_routine(automation_id, campos)
            ctx.json(HTTPStatus.OK, {"ok": True, "routine": atual})
            return
        ctx.json(
            HTTPStatus.OK,
            {"ok": True, "automation": centro.update_automation(automation_id, campos)},
        )
    except KeyError as exc:
        raise ErroHttp(
            HTTPStatus.NOT_FOUND,
            "unknown_automation",
            f"automacao desconhecida: {automation_id}",
        ) from exc
    except ValueError as exc:
        # Inclui id desconhecido sem tabela semeada e payload invalido: a
        # mensagem ja diz o que corrigir.
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_automation", str(exc)
        ) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "automation_failed", str(exc)
        ) from exc


def post_automation_delete(ctx: Ctx) -> None:
    """`POST /automations/delete`: apaga a automacao criada pelo chat.

    So' as ``user:*`` sao apagaveis: as do registry voltam no proximo ``seed``
    (o descritor mora no codigo) e apagar mentiria para a pessoa. Quem decide
    e o ``ControlCenter``; aqui so' traduzimos o motivo em 422.
    """
    centro = ctx.centro
    if centro is None:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_center",
            "apagar automacao exige AYA_CONTROL_TOKEN configurado",
        )
    automation_id = ctx.texto("id")
    if not automation_id:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_id", "informe id")
    try:
        resultado = centro.delete_automation(automation_id)
    except KeyError as exc:
        raise ErroHttp(
            HTTPStatus.NOT_FOUND,
            "unknown_automation",
            f"automacao desconhecida: {automation_id}",
        ) from exc
    except (ValueError, RuntimeError) as exc:
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_automation", str(exc)
        ) from exc
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "automation_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, **dict(resultado or {})})


def post_automation_run(ctx: Ctx) -> None:
    """Executa automacao (ou rotina) agora e devolve o run registrado.

    404 = id desconhecido (ou rotina sem handler), 409 = motor ocupado com um
    turno, 503 = motor sem Control Center. A espera roda no loop do motor
    (`run_awaitable`), porque a rotina faz rede e pode levar minutos.
    """
    from aya.control import routines as routines_mod

    centro = ctx.centro
    if centro is None:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_center",
            "automacoes exigem AYA_CONTROL_TOKEN configurado",
        )
    automation_id = ctx.texto("id")
    if not automation_id:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_id", "informe id")
    try:
        if routines_mod.find(automation_id) is not None:
            resultado = ctx.aguardar(centro.run_routine(automation_id))
        else:
            resultado = ctx.aguardar(centro.run_automation(automation_id))
    except KeyError as exc:
        raise ErroHttp(
            HTTPStatus.NOT_FOUND,
            "unknown_automation",
            f"automacao desconhecida: {automation_id}",
        ) from exc
    except RuntimeError as exc:
        # Motor ocupado (turno em andamento) ou motor sem o metodo: nos dois
        # casos a acao certa e tentar depois, nao corrigir payload.
        raise ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "automation_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "run": resultado})


def post_proactive(ctx: Ctx) -> None:
    """Liga/desliga a proatividade no TOML e no processo."""
    centro = ctx.centro
    if centro is None:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "no_center",
            "proatividade editavel exige AYA_CONTROL_TOKEN configurado",
        )
    if "enabled" not in dict(ctx.corpo or {}):
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "missing_value", "informe enabled")
    ligado: Any = ctx.campo("enabled")
    if not isinstance(ligado, bool):
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST, "bad_enabled", "enabled deve ser true ou false"
        )
    try:
        resultado = ctx.aguardar(centro.set_proactive(ligado))
    except ValueError as exc:
        # Valor vem do .env: a tela mostra o motivo em vez de mentir.
        raise ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_setting", str(exc)
        ) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "proactive_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, {"ok": True, "proactive": resultado})


def post_automation_create(ctx: Ctx) -> None:
    """`POST /automations/create`: frase -> automacao, SEM rodar o modelo.

    E' a rota estruturada e barata que o chat do web usa quando a pessoa
    escreve o pedido no campo de automacao (ou o botao "criar" do card):
    quem interpreta a frase e' ``propose_automation`` — regras deterministicas,
    zero token, zero provedor. O agente (ferramenta ``criar_automacao``) e' o
    caminho conversacional, para quando a pessoa nao quer preencher campo.

    O corpo e' ``{"pedido": "toda sexta as 9h me lembre de estudar"}``. A
    resposta e' o ``ProposalResult`` em JSON: ``action`` diz o que fazer
    (``create``/``ask``/``refuse``), entao a tela mostra o motivo real em vez
    de adivinhar por status HTTP.
    """
    # `orch` e' o motor generico que o alvo embrulha: o mesmo caminho que
    # `GET /automations` usa (`ctx.centro` e' o ControlCenter, opcional).
    orch = getattr(ctx.target, "orch", None)
    if orch is None:
        raise sem_motor(
            "automation_propose",
            code="automations_unavailable",
            message="criar automacao exige um motor com config e banco",
        )
    pedido = ctx.texto("pedido") or ctx.texto("text")
    if not pedido:
        raise ErroHttp(
            HTTPStatus.BAD_REQUEST,
            "empty_text",
            "descreva o pedido, com dia e horario",
        )
    try:
        from aya.serve.app import _propor_automacao

        proposta = _propor_automacao(orch, pedido)
    except ValueError as exc:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "bad_request", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "automation_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, dict(proposta or {}))


ROTAS = (
    Rota("GET", "/automations", get_automations),
    Rota("GET", "/providers", get_providers),
    Rota("GET", "/switching", get_switching),
    Rota("POST", "/automations/create", post_automation_create, corpo=Corpo.JSON),
    Rota("POST", "/automations/set", post_automation_set, corpo=Corpo.JSON),
    Rota("POST", "/automations/delete", post_automation_delete, corpo=Corpo.JSON),
    Rota("POST", "/automations/run", post_automation_run, corpo=Corpo.JSON),
    Rota("POST", "/proactive", post_proactive, corpo=Corpo.JSON),
)

__all__ = ["ROTAS"]
