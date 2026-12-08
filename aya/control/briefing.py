"""Briefing declarado pelo perfil: o motor compoe, entrega e registra o run.

O mecanismo de um briefing diario e' sempre o mesmo e nao e' de ninguem:
reservar o slot uma vez por dia, respeitar a janela, montar o texto, entregar
no canal configurado e registrar a execucao em ``runs``. O que muda de perfil
para perfil e' **o conteudo**: quais secoes entram, de onde vem o dado, em que
ordem.

Ate aqui cada perfil reimplementava o mecanismo (``BriefingMixin``, 412 linhas
no perfil pessoal) so' para mudar a composicao. Este modulo separa as duas
coisas:

* o **perfil** publica, por ``Capability.briefing_specs``, um ``BriefingSpec``
  por automacao (``id -> (cfg) -> BriefingSpec``);
* o **motor** executa o spec: resolve as secoes, compoe o texto, envia e
  registra o run. Sem spec, a automacao nao existe naquela instalacao.

Um ``BriefingSpec`` e' dado puro (nada de importar o pacote do perfil): o motor
o consome sem conhecer dominio. Uma secao e' uma funcao async que devolve
``(titulo, linhas)`` -- o perfil decide o que significam; o motor decide como
aparecem.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from aya.control.runs import record_run

logger = logging.getLogger("aya.control.briefing")

# (titulo, linhas) -- titulo vazio = secao sem cabecalho.
Secao = Callable[[Any], Awaitable[tuple[str, Sequence[str]]]]

_WEEKDAYS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")


def _humor_directive(motor: Any) -> str:
    """Diretriz de humor configurada (vazia sem a secao ``interface``)."""
    from aya.controller.prompt import humor_directive

    interface = getattr(getattr(motor, "cfg", None), "interface", None)
    return humor_directive(getattr(interface, "humor", None))
# Texto opcional gerado pelo modelo a partir do contexto ja montado.
Nota = Callable[[str, date], Awaitable[str]]


@dataclass(frozen=True)
class BriefingSpec:
    """O conteudo de um briefing, declarado por quem instalou o perfil.

    ``secoes`` recebem o motor (``Orchestrator``) e devolvem o texto; o motor
    so' as junta na ordem. ``enabled`` e' o gate de config do perfil (sem ele,
    a automacao responde "nada a fazer"). ``nota`` e' opcional: quando existe,
    o motor chama o modelo com o contexto das secoes e anexa a frase no fim.
    """

    # Linha de abertura ("Bom dia, Ana!"). Recebe (nome, dia).
    abertura: Callable[[str, date], str]
    # Secoes na ordem em que aparecem.
    secoes: Sequence[Secao] = ()
    # Rodape fixo (ex.: "Feito 3/7"). Recebe o motor e o dia.
    rodape: Callable[[Any, date], Awaitable[Sequence[str]]] | None = None
    # Gate de config: avaliado com o ``Config`` do motor.
    enabled: Callable[[Any], bool] = lambda _cfg: True
    # Nome do canal de entrega (hoje: ``telegram``).
    canal: str = "telegram"
    # Instrucao do modelo para a frase pessoal (vazia = sem nota).
    prompt_nota: str = ""
    # Contexto extra para o prompt da nota, alem das secoes.
    contexto_nota: Callable[[Any, date], Awaitable[str]] | None = None
    # Atributo do motor que guarda o relogio de "espaco entre tentativas".
    relogio: str = ""


@dataclass
class BriefingResultado:
    """O que aconteceu numa execucao (o run ja foi registrado)."""

    enviado: bool = False
    motivo: str = ""
    texto: str = ""
    detalhe: str = ""


def spec_do_perfil(cfg: Any, spec_id: str) -> BriefingSpec | None:
    """Spec publicado pelo perfil para ``spec_id`` (``None`` = nao existe)."""
    from aya import capabilities

    fabrica = capabilities.briefing_spec(cfg, spec_id)
    if fabrica is None:
        return None
    return fabrica(cfg)


async def compor(spec: BriefingSpec, motor: Any, dia: date, *, nome: str = "") -> str:
    """Junta abertura + secoes + rodape num texto (sem chamar o modelo)."""
    linhas: list[str] = [spec.abertura(nome, dia), ""]
    for secao in spec.secoes:
        titulo, corpo = await secao(motor)
        if titulo:
            linhas.append(titulo)
        linhas.extend(str(linha) for linha in corpo)
        linhas.append("")
    if spec.rodape is not None:
        rodape = await spec.rodape(motor, dia)
        if rodape:
            linhas.extend(str(linha) for linha in rodape)
            linhas.append("")
    # Remove a linha em branco final e espacos duplicados dentro de cada linha.
    while linhas and not linhas[-1].strip():
        linhas.pop()
    return "\n".join(" ".join(linha.split()) if linha else "" for linha in linhas)


async def _nota_do_modelo(
    spec: BriefingSpec, motor: Any, dia: date, texto: str
) -> str:
    """Chama o modelo uma vez para a frase pessoal; falha vira string vazia."""
    if not spec.prompt_nota:
        return ""
    contexto = texto
    if spec.contexto_nota is not None:
        try:
            extra = await spec.contexto_nota(motor, dia)
        except Exception:
            extra = ""
        if extra:
            contexto = f"{contexto}\n\n{extra}"
    cliente = getattr(motor, "client", None)
    if cliente is None:
        return ""
    de_quem = f" de {motor._user_name()}" if motor._user_name() else ""
    # O prompt e' do perfil, mas o motor e' quem conhece o relogio e o humor:
    # as chaves abaixo sao preenchidas aqui, nao no pacote de quem instalou.
    params = {
        "contexto": contexto,
        "de_quem": de_quem,
        "hora": datetime.now().astimezone().strftime("%H:%M"),
        "weekday": _WEEKDAYS[dia.weekday()],
        "date": dia.strftime("%d/%m/%Y"),
        "humor": _humor_directive(motor),
    }
    try:
        prompt = spec.prompt_nota.format(**params)
    except (KeyError, IndexError):
        # Prompt com chave que o motor nao conhece: manda o contexto mesmo
        # assim em vez de derrubar o briefing.
        prompt = contexto
    sessao = ""
    try:
        criada = await cliente.create_session(title=f"briefing {dia.isoformat()}")
        sessao = criada.id
        mensagem = await asyncio.wait_for(
            cliente.prompt_sync(sessao, prompt), timeout=30.0
        )
        return " ".join(str(mensagem.text or "").split()).strip().strip('"').strip("'")
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # pragma: no cover - depende do provedor
        logger.warning("briefing: nota pessoal falhou: %s", exc)
        return ""
    finally:
        if sessao:
            try:
                await cliente.delete_session(sessao)
            except Exception:  # pragma: no cover - depende do provedor
                logger.warning("briefing: falha ao limpar a sessao", exc_info=True)


def _relogio_do_motor(motor: Any, atributo: str) -> float:
    if not atributo:
        return 0.0
    return float(getattr(motor, atributo, 0.0) or 0.0)


def _descartar_reserva(motor: Any, chave: str) -> None:
    """Falha depois da reserva: devolve o slot para o retry tentar de novo."""
    if chave:
        motor.store.delete_meta(chave)


async def _texto_do_briefing(
    spec: BriefingSpec, motor: Any, dia: date
) -> tuple[str, str]:
    """(texto, motivo) do conteudo; motivo vazio = texto pronto para enviar."""
    try:
        texto = await compor(spec, motor, dia, nome=motor._user_name())
    except Exception as exc:  # secao quebrada nao vira stack no agendador
        logger.warning("briefing %s: composicao falhou: %s", id(spec), exc)
        return "", str(exc)
    if not texto.strip():
        return "", "sem conteudo"
    if spec.prompt_nota:
        nota = await _nota_do_modelo(spec, motor, dia, texto)
        if nota:
            texto = f"{texto}\n\n{nota}"
    return texto, ""


def _reservar_slot(
    spec: BriefingSpec,
    motor: Any,
    chave: str,
    *,
    interval_minutes: float,
) -> BriefingResultado | None:
    """Gate da janela: ``None`` = pode executar; senao, o motivo de pular.

    A reserva (`claim_meta`) e' a barreira entre processos; o relogio e' a
    barreira entre tentativas do mesmo processo. As duas existem porque o
    briefing pode ser pedido pelo agendador e pelo "rodar agora" da tela.
    """
    if not spec.enabled(motor.cfg):
        return BriefingResultado(motivo="desligado")
    if chave and motor.store.get_meta(chave):
        return BriefingResultado(motivo="ja enviado")
    if spec.relogio:
        ultimo = _relogio_do_motor(motor, spec.relogio)
        if ultimo and datetime.now().timestamp() - ultimo < interval_minutes * 60:
            return BriefingResultado(motivo="intervalo")
    if chave and not motor.store.claim_meta(chave, "sending"):
        return BriefingResultado(motivo="reservado")
    if spec.relogio:
        setattr(motor, spec.relogio, datetime.now().timestamp())
    return None


async def executar(
    spec: BriefingSpec,
    motor: Any,
    item: Any,
    now: datetime,
    *,
    trigger: str = "schedule",
    interval_minutes: float = 10.0,
) -> BriefingResultado:
    """Executa um briefing: gate, reserva, composicao, entrega e run.

    Devolve ``BriefingResultado``; o run so' e' registrado quando houve de fato
    tentativa de execucao (gate desligado nao gera linha em ``runs``).
    """
    dia = now.date()
    chave = item.claim_key(now)
    pulado = _reservar_slot(spec, motor, chave, interval_minutes=interval_minutes)
    if pulado is not None:
        return pulado

    async with record_run(
        motor.store,
        kind=item.skill or "briefing",
        automation=item.id,
        trigger=trigger,
        delivery=spec.canal,
    ) as run:
        texto, motivo = await _texto_do_briefing(spec, motor, dia)
        if not texto:
            _descartar_reserva(motor, chave)
            run.detail = motivo
            return BriefingResultado(motivo=motivo)
        try:
            await _entregar(spec, motor, texto)
        except _FalhaEntrega as falha:
            _descartar_reserva(motor, chave)
            run.fail(falha.motivo, falha.tipo)
            return BriefingResultado(motivo=falha.motivo)
        if chave:
            motor.store.set_meta(
                chave, datetime.now().astimezone().isoformat(timespec="seconds")
            )
        run.detail = f"{item.id} enviado"
        logger.info("briefing %s de %s enviado", item.id, dia.isoformat())
        return BriefingResultado(
            enviado=True, texto=texto, detalhe=f"{item.id} enviado"
        )


class _FalhaEntrega(Exception):
    """A entrega nao aconteceu; o run registra o motivo classificado."""

    def __init__(self, motivo: str, tipo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.tipo = tipo


async def _entregar(spec: BriefingSpec, motor: Any, texto: str) -> None:
    """Entrega no canal da spec; sem canal vira falha de config, nao de rede."""
    entrega = _entrega(spec.canal, motor)
    if entrega is None:
        raise _FalhaEntrega(f"canal {spec.canal} indisponivel", "config")
    try:
        await entrega(texto)
    except Exception as exc:  # rede/canal: o retry do agendador decide
        raise _FalhaEntrega(str(exc), "network") from exc


def _entrega(canal: str, motor: Any) -> Callable[[str], Awaitable[None]] | None:
    """Funcao de entrega do canal declarado (``None`` = nao disponivel)."""
    if canal == "telegram":
        telegram = getattr(motor, "telegram", None)
        if telegram is None or not getattr(telegram, "enabled", False):
            return None
        return telegram.send_message
    if canal == "local":
        speak = getattr(motor, "_speak", None)
        return speak if speak is not None else None
    return None


__all__ = [
    "BriefingResultado",
    "BriefingSpec",
    "compor",
    "executar",
    "spec_do_perfil",
]
