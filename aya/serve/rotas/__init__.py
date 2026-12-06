"""Router do `aya serve`: tabela de rotas, `Ctx` e middleware de erro.

`server.py` era um arquivo de 1.831 linhas com `do_GET` (140) e `do_POST` (343)
cheios de `if`/`elif`. Aqui a rota e um objeto — metodo, caminho, handler,
politica de corpo e de acesso —, e o transporte faz tres coisas: acha a rota,
monta o `Ctx` e chama o handler dentro do middleware de erro.

Regras deste modulo:

* **acesso e seguro por padrao.** `Acesso.CHAT` e o default; publico e explicito
  (`/health`, `/`, `/static/*`) e a rota do painel (`/control/api/*`) valida o
  token dele por dentro (o token do chat nunca vale la).
* **prefixo e lista, nao regex.** `/provider/key/{nome}` e `/permission/{id}`
  tem `RotaPrefixo` com o caminho base explicito.
* **erro tem um lugar so.** O handler levanta `ErroHttp` para o que ja sabia e
  deixa o resto para o middleware, que traduz excecao em status + `code` e loga.
  Nenhuma rota escreve `except Exception` so para responder.

As rotas do nucleo vivem nos modulos irmaos (`nucleo`, `agente`, `automacoes`,
`voz`), cada um com a sua tabela `ROTAS`. Rota de perfil entra por
``Capability.routes`` e ``registrar``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger(__name__)


class Acesso(StrEnum):
    """Quem precisa provar credencial para entrar na rota."""

    #: Sem credencial (health, pagina, asset, icone). Nada de dado sensivel.
    PUBLICO = "publico"
    #: Token do chat (`AYA_SERVE_TOKEN`) ou cookie `aya_chat`. O default.
    CHAT = "chat"
    #: Prefixo do painel: o `control_api` valida `AYA_CONTROL_TOKEN`.
    PAINEL = "painel"
    #: A rota resolve a credencial sozinha (login/logout de sessao).
    PROPRIO = "proprio"


class Corpo(StrEnum):
    """O que fazer com o corpo antes do handler."""

    #: Nenhum corpo e lido (GET/HEAD).
    NENHUM = "nenhum"
    #: JSON -> `dict`; invalido vira 400 `bad_json`.
    JSON = "json"
    #: Bytes crus, com teto (`limite`); acima do teto vira 413.
    CRU = "cru"
    #: Drena o corpo sem interpretar (login: POST pode vir com `{}`).
    DRENAR = "drenar"


class ErroHttp(Exception):
    """Resposta de erro que a rota conhece; o middleware so serializa.

    Rota que sabe o status/`code` levanta isto; o resto (ValueError, KeyError,
    RuntimeError) o middleware traduz — e assim a tabela de status fica num
    lugar so.
    """

    def __init__(
        self,
        status: int | HTTPStatus,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = HTTPStatus(status)
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def sem_motor(
    nome: str, *, code: str = "unsupported", message: str = ""
) -> ErroHttp:
    """503: o alvo (motor antigo ou fake) nao tem o metodo opcional."""
    return ErroHttp(
        HTTPStatus.SERVICE_UNAVAILABLE,
        code,
        message or f"{nome} indisponivel neste motor",
    )


@dataclass(frozen=True)
class Rota:
    """Uma rota exata: `GET /health`."""

    metodo: str
    caminho: str
    handler: Callable[[Ctx], None]
    acesso: Acesso = Acesso.CHAT
    corpo: Corpo = Corpo.NENHUM
    #: Teto do corpo cru (bytes). Obrigatorio para `Corpo.CRU`.
    limite: int | None = None

    @property
    def chave(self) -> tuple[str, str]:
        return (self.metodo.upper(), self.caminho)


@dataclass(frozen=True)
class RotaPrefixo:
    """Prefixo explicito: `GET /static/{nome}` -> handler(ctx, resto)."""

    metodo: str
    base: str
    handler: Callable[[Ctx, str], None]
    acesso: Acesso = Acesso.CHAT
    corpo: Corpo = Corpo.NENHUM
    limite: int | None = None


@dataclass
class Ctx:
    """Tudo o que um handler de rota precisa, e nada alem disso."""

    handler: Any  # o `_Handler` do transporte (socket, cookie, SSE)
    rota: Rota | RotaPrefixo
    caminho: str
    query: dict[str, list[str]]
    corpo: Any = None
    #: Trecho depois do prefixo (`/provider/key/{nome}` -> `{nome}`).
    resto: str = ""

    # ------------------------------------------------------------- atalhos
    @property
    def app(self) -> Any:
        return self.handler.app

    @property
    def target(self) -> Any:
        return self.app.target

    @property
    def ui(self) -> Any:
        return self.app.ui

    @property
    def centro(self) -> Any:
        return self.app.center

    @property
    def rodape(self) -> str:
        """Nome da rota para o `code` de erro (`bad_<rodape>`)."""
        return self.caminho.strip("/").replace("/", "_").replace("-", "_") or "raiz"

    def query_um(self, nome: str, padrao: str = "") -> str:
        return (self.query.get(nome) or [padrao])[0]

    def inteiro(self, nome: str, padrao: int, *, teto: int | None = None) -> int:
        try:
            valor = int(self.query_um(nome, str(padrao)))
        except (TypeError, ValueError):
            valor = padrao
        if teto is not None:
            valor = min(valor, teto)
        return max(1, valor)

    def campo(self, nome: str, padrao: Any = "") -> Any:
        """Campo do corpo (dict); corpo nao-dict devolve o padrao."""
        if not isinstance(self.corpo, dict):
            return padrao
        return self.corpo.get(nome, padrao)

    def texto(self, nome: str) -> str:
        return str(self.campo(nome) or "").strip()

    def alvo(self, nome: str, *, code: str = "unsupported", message: str = "") -> Any:
        """Metodo do alvo que a rota exige; ausente = 503 (nao AttributeError)."""
        funcao = getattr(self.target, nome, None)
        if not callable(funcao):
            raise sem_motor(nome, code=code, message=message)
        return funcao

    def opcional(self, nome: str) -> Any:
        """Metodo do alvo que pode nao existir (`None` = motor antigo/fake)."""
        funcao = getattr(self.target, nome, None)
        return funcao if callable(funcao) else None

    def aguardar(self, resultado: Any) -> Any:
        """Resolve awaitable no loop do motor (o HTTP roda noutra thread)."""
        return self.handler._aguardar(resultado)

    # -------------------------------------------------------------- resposta
    def json(
        self,
        status: int | HTTPStatus,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> None:
        self.handler._json(HTTPStatus(status), payload, headers)

    def erro(
        self,
        status: int | HTTPStatus,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.handler._erro(HTTPStatus(status), code, message, headers)

    def arquivo(
        self, corpo: bytes, tipo: str, headers: dict[str, str] | None = None
    ) -> None:
        self.handler._arquivo(corpo, tipo, headers)

    def bytes_crus(self) -> bytes:
        """Corpo cru ja lido (rota `Corpo.CRU`)."""
        return self.corpo or b""


# ------------------------------------------------------------------ registro
# Efetivas (nucleo + perfil) e as duas listas que as compoem, para `limpar`
# devolver o estado do nucleo sem reimportar modulo.
_ROTAS: dict[tuple[str, str], Rota] = {}
_PREFIXOS: dict[tuple[str, str], RotaPrefixo] = {}
_NUCLEO: tuple[Rota | RotaPrefixo, ...] = ()
_EXTRAS: list[Rota | RotaPrefixo] = []


def registrar(*rotas: Rota | RotaPrefixo) -> None:
    """Registra rotas do perfil (nunca sombreia uma rota do nucleo).

    Idempotente: o perfil pode declarar a mesma rota mais de uma vez (boot
    chama `register()` por caminhos diferentes, e o fixture de teste reinstala
o perfil). O que continua sendo erro e' **sombrear o nucleo**: rota de perfil
    no mesmo caminho de uma rota do motor e' bug, nao extensao.
    """
    do_nucleo = {
        (r.metodo.upper(), r.caminho if isinstance(r, Rota) else r.base)
        for r in _NUCLEO
    }
    for rota in rotas:
        chave = (rota.metodo.upper(), rota.caminho if isinstance(rota, Rota) else rota.base)
        if chave in do_nucleo:
            raise ValueError(
                f"rota de perfil sombreia o nucleo ({chave[0]} {chave[1]})"
            )
        if rota not in _EXTRAS:
            _EXTRAS.append(rota)
        _add(rota)


def limpar() -> None:
    """Volta ao router do nucleo (troca de perfil, testes)."""
    _ROTAS.clear()
    _PREFIXOS.clear()
    _EXTRAS.clear()
    for rota in _NUCLEO:
        _add(rota)


def _add(rota: Rota | RotaPrefixo) -> None:
    if isinstance(rota, Rota):
        _ROTAS[rota.chave] = rota
    else:
        _PREFIXOS[(rota.metodo.upper(), rota.base)] = rota


def _carregar_nucleo() -> None:
    global _NUCLEO
    from aya.serve.rotas import agente, automacoes, nucleo, pendencias, voz

    # `pendencias` serve `/pendencias/*` e o alias `/backlog/*` (link salvo e
    # cliente antigo). As pendencias sao do motor: nao ha mais "dominio que
    # mora no nucleo" aqui — o `legado.py` era isso e morreu com a promocao.
    _NUCLEO = (
        *nucleo.ROTAS,
        *agente.ROTAS,
        *automacoes.ROTAS,
        *voz.ROTAS,
        *pendencias.TODAS,
    )
    for rota in _NUCLEO:
        _add(rota)
    # Rotas do perfil que ja estavam registradas antes deste import (o boot
    # pode carregar o perfil antes do transporte): reinstala.
    for rota in _EXTRAS:
        _add(rota)


_carregar_nucleo()


# ------------------------------------------------------------------ despacho
def encontrar(
    metodo: str, caminho: str
) -> tuple[Rota | None, RotaPrefixo | None, str]:
    """(rota exata, rota de prefixo, resto). O prefixo mais longo ganha."""
    metodo = metodo.upper()
    exata = _ROTAS.get((metodo, caminho))
    if exata is not None:
        return exata, None, ""
    melhor: RotaPrefixo | None = None
    resto = ""
    for (verbo, base), rota in _PREFIXOS.items():
        if verbo != metodo:
            continue
        if caminho == base or caminho.startswith(f"{base}/"):
            if melhor is None or len(base) > len(melhor.base):
                melhor = rota
                resto = caminho[len(base) :].strip("/")
    return None, melhor, resto


def tem(metodo: str, caminho: str) -> bool:
    """A rota esta declarada na tabela? (o transporte usa para despachar)."""
    exata, prefixo, _ = encontrar(metodo, caminho)
    return exata is not None or prefixo is not None


def _ler_corpo(ctx: Ctx, rota: Rota | RotaPrefixo) -> None:
    if rota.corpo is Corpo.NENHUM:
        return
    if rota.corpo is Corpo.JSON:
        corpo = ctx.handler._corpo()
        if corpo is None:
            raise ErroHttp(HTTPStatus.BAD_REQUEST, "bad_json", "corpo JSON invalido")
        ctx.corpo = corpo
        return
    if rota.corpo is Corpo.DRENAR:
        ctx.handler._corpo()
        return
    if not rota.limite:
        raise ValueError("rota com corpo cru precisa de `limite`")
    corpo = ctx.handler._corpo_bytes(rota.limite)
    if corpo is None:
        raise ErroHttp(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            "audio_too_large",
            f"corpo acima de {rota.limite // (1024 * 1024)} MB",
        )
    ctx.corpo = corpo


def _autorizar(ctx: Ctx) -> None:
    acesso = ctx.rota.acesso
    if acesso in {Acesso.PUBLICO, Acesso.PROPRIO, Acesso.PAINEL}:
        return
    if not ctx.handler._autorizado():
        raise ErroHttp(HTTPStatus.UNAUTHORIZED, "unauthorized", "token invalido")


def _traduzir(ctx: Ctx, exc: Exception) -> ErroHttp | None:
    """Tabela unica excecao -> resposta (None = 400 generico no chamador)."""
    if isinstance(exc, ErroHttp):
        return exc
    if isinstance(exc, ValueError):
        return ErroHttp(
            HTTPStatus.UNPROCESSABLE_ENTITY, f"bad_{ctx.rodape}", str(exc)
        )
    if isinstance(exc, KeyError):
        detalhe = exc.args[0] if exc.args else "nao encontrado"
        return ErroHttp(HTTPStatus.NOT_FOUND, "not_found", str(detalhe))
    if isinstance(exc, RuntimeError):
        return ErroHttp(HTTPStatus.CONFLICT, "busy", str(exc))
    if isinstance(exc, NotImplementedError):
        return sem_motor(ctx.rodape)
    return None


def _executar(ctx: Ctx) -> None:
    rota = ctx.rota
    try:
        _ler_corpo(ctx, rota)
        _autorizar(ctx)
        if isinstance(rota, RotaPrefixo):
            rota.handler(ctx, ctx.resto)
        else:
            rota.handler(ctx)
    except ErroHttp as exc:
        ctx.handler._erro(exc.status, exc.code, exc.message, exc.headers)
    except Exception as exc:  # ultimo recurso: rota nao derruba o socket
        erro = _traduzir(ctx, exc)
        if erro is not None:
            ctx.handler._erro(erro.status, erro.code, erro.message, erro.headers)
            return
        logger.warning(
            "serve: %s %s falhou: %s", rota.metodo, ctx.caminho, exc, exc_info=True
        )
        ctx.handler._erro(
            HTTPStatus.BAD_REQUEST, f"{ctx.rodape}_failed", str(exc)
        )


def contexto(handler: Any, metodo: str, caminho: str) -> Ctx:
    """`Ctx` para uma chamada interna (ex.: o painel pedindo o cabecalho).

    Nao executa nada: quem chama o handler interno usa os atalhos do `Ctx` para
    nao precisar montar rota/query na mao.
    """
    exata, prefixo, resto = encontrar(metodo, caminho)
    rota: Rota | RotaPrefixo | None = exata or prefixo
    if rota is None:
        # Rota interna sempre existe (e a do proprio modulo); o fallback evita
        # um `None` que estouraria longe daqui.
        rota = Rota(metodo, caminho, lambda _ctx: None)
    return Ctx(handler=handler, rota=rota, caminho=caminho, query={}, resto=resto)


def despachar(handler: Any, metodo: str) -> None:
    """Ponto unico do transporte: acha a rota e responde (ou 404)."""
    url = urlparse(handler.path)
    caminho = url.path.rstrip("/") or "/"
    exata, prefixo, resto = encontrar(metodo, caminho)
    rota: Rota | RotaPrefixo | None = exata or prefixo
    if rota is None:
        handler._erro(
            HTTPStatus.NOT_FOUND, "not_found", f"rota desconhecida: {caminho}"
        )
        return
    ctx = Ctx(
        handler=handler,
        rota=rota,
        caminho=caminho,
        query=parse_qs(url.query),
        resto=resto,
    )
    _executar(ctx)


def rotas_publicas() -> list[tuple[str, str]]:
    """(metodo, caminho) publicas — o teste usa para provar que nao vazou."""
    itens = [
        (rota.metodo, rota.caminho)
        for rota in _ROTAS.values()
        if rota.acesso is Acesso.PUBLICO
    ]
    itens.extend(
        (rota.metodo, f"{rota.base}/*")
        for rota in _PREFIXOS.values()
        if rota.acesso is Acesso.PUBLICO
    )
    return sorted(itens)


__all__ = [
    "Acesso",
    "Corpo",
    "Ctx",
    "ErroHttp",
    "Rota",
    "RotaPrefixo",
    "contexto",
    "despachar",
    "encontrar",
    "limpar",
    "registrar",
    "rotas_publicas",
    "sem_motor",
    "tem",
]
