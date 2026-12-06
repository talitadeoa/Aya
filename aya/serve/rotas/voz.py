"""Rotas do modo voz do web: microfone do motor e WAV do navegador.

Duas portas, um Whisper: `POST /voice/listen` grava no microfone do motor
(`source = server`) e `POST /voice/upload` recebe o WAV do navegador
(`source = browser`), para o mini headless. O resto (`/voice`, `/voice/speak`,
`/voice/stop`) e comum aos dois.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from aya.serve.rotas import Corpo, Ctx, ErroHttp, Rota, sem_motor
from aya.serve.rotas.agente import UPLOAD_MAX_BYTES
from aya.serve.voice import VoiceUnavailable, clamp_window

# Status padrao de `GET /voice` quando o motor nao tem modo voz: a tela precisa
# dos mesmos campos para desenhar o botao desligado.
VOZ_INDISPONIVEL: dict[str, Any] = {
    "available": False,
    "reason": "modo voz indisponivel neste motor",
    "tts": False,
    "state": "idle",
    "source": "browser",
    "microphone": False,
}


def voz_status(ctx: Ctx) -> dict[str, Any]:
    funcao = ctx.opcional("voice_status")
    if funcao is None:
        return dict(VOZ_INDISPONIVEL)
    try:
        dados = dict(funcao() or {})
    except Exception as exc:  # microfone quebrado nao derruba o header
        return {**VOZ_INDISPONIVEL, "reason": str(exc)}
    dados.setdefault("available", False)
    dados.setdefault("reason", "")
    dados.setdefault("tts", False)
    dados.setdefault("state", "idle")
    dados.setdefault("source", "browser")
    dados.setdefault("microphone", False)
    return dados


def get_voice(ctx: Ctx) -> None:
    """`GET /voice`: o modo voz existe nesta maquina? (microfone + STT + TTS)"""
    ctx.json(HTTPStatus.OK, voz_status(ctx))


def _texto_da_fala(dados: Any, janela: float) -> dict[str, Any]:
    texto = str((dados or {}).get("text") or "").strip()
    return {
        "ok": True,
        "text": texto,
        "heard": bool((dados or {}).get("heard", bool(texto))),
        "window": janela,
    }


def post_listen(ctx: Ctx) -> None:
    """`POST /voice/listen`: grava uma fala no motor e devolve o texto."""
    funcao = ctx.opcional("listen")
    if funcao is None:
        raise sem_motor(
            "listen", code="voice_unavailable", message="modo voz indisponivel neste motor"
        )
    try:
        janela = clamp_window(ctx.campo("window", 15.0))
    except (TypeError, ValueError):  # pragma: no cover - clamp_window normaliza
        janela = 15.0
    try:
        dados = funcao(janela)
    except VoiceUnavailable as exc:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "voice_unavailable", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "voice_unavailable", str(exc)
        ) from exc
    except ErroHttp:
        raise
    except Exception as exc:  # microfone/STT nunca vira connection reset
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "voice_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, _texto_da_fala(dados, janela))


def post_upload(ctx: Ctx) -> None:
    """`POST /voice/upload`: WAV do microfone do navegador -> texto.

    Mesmo JSON de ``/voice/listen`` (a tela so troca a origem do audio). WAV
    invalido/longo demais e 400, nunca 500: o erro e do pedido, nao do motor.
    Nada e gravado em disco.
    """
    funcao = ctx.opcional("upload_voice")
    if funcao is None:
        raise sem_motor(
            "upload_voice",
            code="voice_unavailable",
            message="modo voz indisponivel neste motor",
        )
    corpo = ctx.bytes_crus()
    if not corpo:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_audio", "audio vazio")
    try:
        dados = funcao(corpo)
    except VoiceUnavailable as exc:
        raise ErroHttp(
            HTTPStatus.SERVICE_UNAVAILABLE, "voice_unavailable", str(exc)
        ) from exc
    except ValueError as exc:  # WAV invalido ou longo demais
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "invalid_audio", str(exc)) from exc
    except ErroHttp:
        raise
    except Exception as exc:  # STT quebrado nao vira connection reset
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "voice_failed", str(exc)
        ) from exc
    ctx.json(HTTPStatus.OK, _texto_da_fala(dados, 0))


def post_stop(ctx: Ctx) -> None:
    """`POST /voice/stop`: solta a janela de escuta (idempotente)."""
    parar = ctx.opcional("stop_listening")
    if parar is not None:
        parar()
    ctx.json(HTTPStatus.OK, {"ok": True})


def post_speak(ctx: Ctx) -> None:
    """`POST /voice/speak`: audio (base64) da resposta para o `<audio>`."""
    funcao = ctx.opcional("speak")
    if funcao is None:
        raise sem_motor(
            "speak", code="voice_unavailable", message="modo voz indisponivel neste motor"
        )
    texto = ctx.texto("text")
    if not texto:
        raise ErroHttp(HTTPStatus.BAD_REQUEST, "empty_text", "texto vazio")
    try:
        dados = funcao(texto)
    except ErroHttp:
        raise
    except Exception as exc:
        raise ErroHttp(
            HTTPStatus.INTERNAL_SERVER_ERROR, "voice_failed", str(exc)
        ) from exc
    audio = str((dados or {}).get("audio") or "")
    ctx.json(
        HTTPStatus.OK,
        {"ok": True, "audio": audio, "mime": str((dados or {}).get("mime") or "")},
    )


ROTAS = (
    Rota("GET", "/voice", get_voice),
    Rota("POST", "/voice/listen", post_listen, corpo=Corpo.JSON),
    Rota("POST", "/voice/stop", post_stop, corpo=Corpo.DRENAR),
    Rota("POST", "/voice/speak", post_speak, corpo=Corpo.JSON),
    Rota(
        "POST",
        "/voice/upload",
        post_upload,
        corpo=Corpo.CRU,
        limite=UPLOAD_MAX_BYTES,
    ),
)

__all__ = ["ROTAS"]
