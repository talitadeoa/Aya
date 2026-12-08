"""Triagem de vagas declarada pelo perfil: o motor coleta, pontua e entrega.

O mecanismo de uma rotina semanal de vagas e' sempre o mesmo e nao e' de
ninguem: buscar nas fontes abertas, descartar o que nao serve, deduplicar,
pontuar, guardar o estado em JSON e entregar o que ficou pendente no canal
configurado. O que muda de perfil para perfil e' **o criterio**: os cargos
alvo, o vocabulario de requisitos, os filtros e os pesos.

Ate aqui cada perfil reimplementava o mecanismo (``career/score.py`` 617 +
``service.py`` 351 + um handler de 141 no perfil pessoal) so' para mudar a
rubrica. Este modulo separa as duas coisas, no mesmo molde do
``aya/control/briefing.py``:

* o **perfil** publica, por ``Capability.scoring_specs``, uma ``ScoringSpec``
  por automacao (``id -> (cfg) -> ScoringSpec``);
* o **motor** executa a spec: busca (``fetch``), filtra (``reject``), pontua
  (``score``), grava o estado e entrega. Sem spec, a automacao nao existe.

Uma ``ScoringSpec`` e' dado puro (nada de importar o pacote do perfil): o motor
a consome sem conhecer dominio. Os callables recebem/entregam dicionarios
(``_job`` e os registros do estado): o perfil decide o que significam; o motor
decide como aparecem e onde ficam.
"""

from __future__ import annotations

import json
import os
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from aya.control.runs import record_run

# Busca as vagas cruas: devolve ``(jobs, falhas)``. O perfil e' dono das
# fontes (HTTP) e da extracao; o motor so' espera esta forma.
Fetch = Callable[[Any], Awaitable[tuple[Sequence[dict[str, Any]], Sequence[str]]]]
# Descarta uma vaga e diz o motivo (string vazia = passa).
Reject = Callable[[dict[str, Any]], str]
# Pontua uma vaga: devolve ``{"score": int, "reasons": tuple[str, ...]}``.
# ``known`` sao os pares (empresa, cargo) ja registrados.
Score = Callable[[dict[str, Any], set[tuple[str, str]]], dict[str, Any]]
# Chave de dedupe (empresa, cargo) de uma vaga crua.
Key = Callable[[dict[str, Any]], tuple[str, str]]
Norm = Callable[[object], str]
# Monta o texto da mensagem: (estado, resultado, dia, limite) -> str.
Compose = Callable[[dict[str, Any], "SearchResult", date, int], str]
# Fecha uma rodada vazia (nada novo, fontes mudas): o perfil decide se insiste.
DeveEnviar = Callable[["SearchResult"], bool]

_WEEKDAYS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")


def _default_norm(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def _default_key(job: dict[str, Any]) -> tuple[str, str]:
    return _default_norm(job.get("company")), _default_norm(job.get("title"))


@dataclass(frozen=True)
class ScoringSpec:
    """O criterio de uma rotina de vagas, declarado por quem instalou o perfil.

    ``estado`` e' o caminho do JSON de estado (perfil + vagas + historico).
    ``enabled`` e' o gate de config (sem ele, a automacao responde "nada a
    fazer"). ``fetch`` faz a rede; o motor nunca sabe de qual API veio.
    """

    # --- obrigatorios: o criterio em si ---
    # Rede: ``(jobs, falhas)``.
    fetch: Fetch
    # Filtro: motivo de descarte ('' = passa).
    reject: Reject
    # Rubrica: ``{"score": int, "reasons": tuple}``.
    score: Score
    # Mensagem: (estado, resultado, dia, limite) -> str.
    compose: Compose

    # --- opcionais com padrao sensato ---
    # Gate de config: avaliado com o ``Config`` do motor.
    enabled: Callable[[Any], bool] = lambda _cfg: True
    # Nome do estado em ``<data_dir>/<pasta>/state.json``.
    pasta_estado: str = "vagas"
    # Caminho explicito do estado (sobrepoe a pasta; vazio = default).
    estado: str = ""
    # Dedupe e normalizacao (padrao: company/title e casefold simples).
    key: Key = _default_key
    norm: Norm = _default_norm
    # Teto de itens por mensagem (0 = o perfil decide em ``compose``).
    limite: Callable[[Any], int] = lambda _cfg: 8
    # Canal de entrega (hoje: ``telegram``).
    canal: str = "telegram"
    # Nome do atributo do motor que guarda o relogio entre tentativas.
    relogio: str = ""
    # Fecha a rodada sem fonte respondida? ``None`` = nunca (comportamento do
    # briefing): tudo e' decidido pelo ``compose`` e pelo estado.
    deve_enviar: DeveEnviar | None = None


@dataclass
class SearchResult:
    """O que uma rodada produziu, antes de virar mensagem (vai para o perfil)."""

    novas: list[dict[str, Any]] = field(default_factory=list)
    descartadas: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    conhecidas: int = 0
    duplicadas: int = 0
    falhas: list[str] = field(default_factory=list)
    bruto: int = 0

    @property
    def total(self) -> int:
        return len(self.novas)


@dataclass
class TriagemResultado:
    """O que aconteceu numa execucao (o run ja foi registrado)."""

    enviado: bool = False
    motivo: str = ""
    detalhe: str = ""


def spec_do_perfil(cfg: Any, spec_id: str) -> ScoringSpec | None:
    """Spec publicado pelo perfil para ``spec_id`` (``None`` = nao existe)."""
    from aya import capabilities

    fabrica = capabilities.scoring_spec(cfg, spec_id)
    if fabrica is None:
        return None
    return fabrica(cfg)


# --------------------------------------------------------------------- estado
def state_path(data_dir: Path | str, pasta: str, explicit: str = "") -> Path:
    """Onde vive o ``state.json`` da triagem (pasta do perfil + caminho)."""
    if explicit.strip():
        return Path(explicit).expanduser()
    return Path(data_dir).expanduser() / pasta / "state.json"


def load_state(path: Path | str) -> dict[str, Any]:
    """Le o estado; devolve um esqueleto valido se o arquivo nao existir."""
    path = Path(path).expanduser()
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {"vagas": [], "updated_at": ""}
    except json.JSONDecodeError as exc:
        raise ValueError(f"state.json inválido em {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"state.json deveria ser um objeto em {path}")
    data.setdefault("vagas", [])
    if not isinstance(data["vagas"], list):
        raise ValueError(f"state.json: 'vagas' deveria ser uma lista em {path}")
    return data


def save_state(path: Path, state: dict[str, Any]) -> None:
    """Grava de forma atomica: um crash no meio nao corrompe o estado."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def known_keys(state: dict[str, Any], spec: ScoringSpec) -> set[tuple[str, str]]:
    """Chaves (empresa, cargo) ja registradas -- o dedupe real e este."""
    keys: set[tuple[str, str]] = set()
    for item in state.get("vagas") or []:
        if not isinstance(item, dict):
            continue
        company = spec.norm(item.get("empresa"))
        title = spec.norm(item.get("cargo"))
        if company and title:
            keys.add((company, title))
    return keys


def _next_id(state: dict[str, Any]) -> int:
    maior = 0
    for item in state.get("vagas") or []:
        if not isinstance(item, dict):
            continue
        raw = str(item.get("id") or "")
        if raw.startswith("vaga-"):
            try:
                maior = max(maior, int(raw.removeprefix("vaga-")))
            except ValueError:
                continue
    return maior + 1


def is_pending(item: dict[str, Any]) -> bool:
    """Vaga registrada pela rotina e ainda nao entregue no canal.

    Entradas manuais antigas nao tem ``score`` nem ``entrega`` -- nunca foram
    para o canal por esta rotina e ficam de fora. Ja as vagas pontuadas sem o
    campo (gravadas antes da marca de entrega existir) contam como pendentes:
    e' o que evita perde-las quando o envio falha.
    """
    if item.get("status", "nova") != "nova":
        return False
    if item.get("entrega") == "entregue":
        return False
    return item.get("score") is not None


def pending_jobs(state: dict[str, Any], *, limit: int = 0, spec: ScoringSpec | None = None) -> list[dict[str, Any]]:
    """Vagas registradas e ainda nao entregues, da maior nota para a menor."""
    pendentes = [
        item for item in state.get("vagas") or [] if isinstance(item, dict) and is_pending(item)
    ]
    norm = spec.norm if spec is not None else _default_norm
    pendentes.sort(key=lambda item: (-int(item.get("score") or 0), norm(item.get("cargo"))))
    return pendentes[:limit] if limit > 0 else pendentes


def mark_delivered(state: dict[str, Any], ids: Iterable[str], *, when: str = "") -> int:
    """Marca como entregues no canal; so isso libera o reenvio."""
    stamp = when or datetime.now().astimezone().isoformat(timespec="seconds")
    alvo = set(ids)
    marcadas = 0
    for item in state.get("vagas") or []:
        if not isinstance(item, dict) or item.get("id") not in alvo:
            continue
        item["entrega"] = "entregue"
        item["entregue_em"] = stamp
        marcadas += 1
    return marcadas


# ------------------------------------------------------------------- a rodada
async def collect(state: dict[str, Any], spec: ScoringSpec) -> SearchResult:
    """Busca todas as fontes e devolve so o que e' novo e passa nos filtros."""
    jobs, falhas = await spec.fetch(None)
    result = SearchResult(falhas=list(falhas), bruto=len(jobs))

    seen = known_keys(state, spec)
    batch: set[tuple[str, str]] = set()
    for job in jobs:
        chave = spec.key(job)
        if chave in seen:
            result.conhecidas += 1
            continue
        if chave in batch:
            result.duplicadas += 1
            continue
        motivo = spec.reject(job)
        if motivo:
            result.descartadas.append((job, motivo))
            continue
        batch.add(chave)
        pontuada = dict(job)
        avaliada = spec.score(job, seen)
        pontuada["score"] = int(avaliada.get("score") or 0)
        pontuada["reasons"] = tuple(str(r) for r in avaliada.get("reasons") or ())
        result.novas.append(pontuada)

    result.novas.sort(key=lambda vaga: (-int(vaga.get("score") or 0), spec.norm(vaga.get("title"))))
    return result


def record_results(state: dict[str, Any], result: SearchResult, spec: ScoringSpec) -> list[dict[str, Any]]:
    """Anota as vagas novas no estado e devolve os registros criados."""
    vagas = state.setdefault("vagas", [])
    number = _next_id(state)
    criadas: list[dict[str, Any]] = []
    for vaga in result.novas:
        entry = {
            "id": f"vaga-{number:03d}",
            "cargo": vaga.get("title", ""),
            "empresa": vaga.get("company", ""),
            "local": vaga.get("location", ""),
            "remoto": bool(vaga.get("remote")),
            "local_tipo": vaga.get("location_kind", "restriction"),
            "salario": vaga.get("salary") or None,
            "fonte": vaga.get("source", ""),
            "link": vaga.get("url", ""),
            "status": "nova",
            "entrega": "pendente",
            "score": int(vaga.get("score") or 0),
            "motivo": ", ".join(vaga.get("reasons") or ()) or "aderencia parcial",
            "encontrada_em": date.today().isoformat(),
        }
        number += 1
        vagas.append(entry)
        criadas.append(entry)
    state["updated_at"] = date.today().isoformat()
    return criadas


def due(now_hm: str, at: str, until: str, weekday: int, days: Iterable[int]) -> bool:
    """Diz se a rotina deve sair agora (0 = segunda)."""
    if weekday not in set(days):
        return False
    return at <= now_hm < until


# --------------------------------------------------------------- relogio/log
def _relogio_do_motor(motor: Any, atributo: str) -> float:
    if not atributo:
        return 0.0
    return float(getattr(motor, atributo, 0.0) or 0.0)


def _zera_intervalo(motor: Any, spec: ScoringSpec, *, reset: bool) -> None:
    if not spec.relogio:
        return
    ultimo = _relogio_do_motor(motor, spec.relogio)
    if reset or not ultimo:
        setattr(motor, spec.relogio, datetime.now().timestamp())


def _reservar_slot(
    spec: ScoringSpec,
    motor: Any,
    chave: str,
    *,
    interval_minutes: float,
    trigger: str,
) -> TriagemResultado | None:
    """Gate da janela: ``None`` = pode executar; senao, o motivo de pular.

    A reserva (`claim_meta`) e' a barreira entre processos; o relogio e' a
    barreira entre tentativas do mesmo processo. O disparo manual zera o
    relogio antes de reservar (pedido explicito vence o intervalo), mas a
    reserva do dia continua valendo.
    """
    if not spec.enabled(motor.cfg):
        return TriagemResultado(motivo="desligado")
    if trigger == "manual" and spec.relogio:
        setattr(motor, spec.relogio, 0.0)
    if chave and motor.store.get_meta(chave):
        return TriagemResultado(motivo="ja entregue")
    if spec.relogio:
        ultimo = _relogio_do_motor(motor, spec.relogio)
        if ultimo and datetime.now().timestamp() - ultimo < interval_minutes * 60:
            return TriagemResultado(motivo="intervalo")
    if chave and not motor.store.claim_meta(chave, "sending"):
        return TriagemResultado(motivo="reservado")
    _zera_intervalo(motor, spec, reset=False)
    return None


async def _entregar(spec: ScoringSpec, motor: Any, texto: str) -> None:
    """Entrega no canal da spec; sem canal vira falha de config, nao de rede."""
    from aya.control.briefing import _entrega, _FalhaEntrega

    entrega = _entrega(spec.canal, motor)
    if entrega is None:
        raise _FalhaEntrega(f"canal {spec.canal} indisponivel", "config")
    try:
        await entrega(texto)
    except Exception as exc:  # rede/canal: o retry do agendador decide
        raise _FalhaEntrega(str(exc), "network") from exc


async def _rodada(spec: ScoringSpec, motor: Any, path: Path) -> SearchResult:
    """Busca e grava o estado (resolve erro de arquivo/estado como config)."""
    try:
        state = load_state(path)
    except ValueError as exc:
        motor.logger.warning("triagem de vagas: %s", exc)
        raise _ErroConfig(str(exc)) from exc
    result = await collect(state, spec)
    # Grava antes de enviar: se o canal falhar, as vagas ficam pendentes e a
    # proxima rodada entrega em vez de perde-las.
    try:
        record_results(state, result, spec)
        save_state(path, state)
    except OSError as exc:
        motor.logger.warning("triagem de vagas: falha ao gravar o estado: %s", exc)
        raise
    return result


class _ErroConfig(Exception):
    """Estado ilegivel: problema humano, nao conta como retry de rede."""


async def executar(
    spec: ScoringSpec,
    motor: Any,
    item: Any,
    now: datetime,
    *,
    trigger: str = "schedule",
    interval_minutes: float = 10.0,
) -> TriagemResultado:
    """Executa uma triagem: gate, reserva, coleta, estado, entrega e run."""
    dia = now.date()
    chave = item.claim_key(now)
    pulado = _reservar_slot(
        spec, motor, chave, interval_minutes=interval_minutes, trigger=trigger
    )
    if pulado is not None:
        return pulado

    from aya.control.briefing import _FalhaEntrega

    data_dir = motor.cfg.resolved_data_dir()
    path = state_path(data_dir, spec.pasta_estado, spec.estado)
    async with record_run(
        motor.store,
        kind=item.skill or "triagem",
        automation=item.id,
        trigger=trigger,
        delivery=spec.canal,
    ) as run:
        try:
            result = await _rodada(spec, motor, path)
        except _ErroConfig as exc:
            return _falha(motor, chave, run, str(exc), "config")
        except Exception as exc:
            # Rede/disco e qualquer falha inesperada do perfil: o run registra
            # e o retry do agendador decide. Nada derruba o laco.
            return _falha(motor, chave, run, str(exc), "unknown")

        state = load_state(path)
        pendentes = pending_jobs(state, spec=spec)
        if (
            spec.deve_enviar is not None
            and not spec.deve_enviar(result)
            and not pendentes
        ):
            if chave:
                motor.store.delete_meta(chave)
            run.detail = "sem vagas novas; fontes nao responderam"
            return TriagemResultado(motivo=run.detail)

        texto = spec.compose(state, result, dia, spec.limite(motor.cfg))
        try:
            await _entregar(spec, motor, texto)
        except _FalhaEntrega as falha:
            return _falha(motor, chave, run, falha.motivo, falha.tipo)
        except Exception as exc:
            return _falha(motor, chave, run, str(exc), "unknown")
        return _concluir(motor, spec, run, state, pendentes, result, path, chave, dia)


def _falha(motor: Any, chave: str, run: Any, motivo: str, tipo: str) -> TriagemResultado:
    """Devolve a reserva e fecha o run com o motivo classificado."""
    if chave:
        motor.store.delete_meta(chave)
    run.fail(motivo, tipo)
    return TriagemResultado(motivo=motivo)


def _concluir(
    motor: Any,
    spec: ScoringSpec,
    run: Any,
    state: dict[str, Any],
    pendentes: list[dict[str, Any]],
    result: SearchResult,
    path: Path,
    chave: str,
    dia: date,
) -> TriagemResultado:
    """Entrega feita: marca as vagas, fecha o run e loga a rodada."""
    ids = [str(item_estado.get("id")) for item_estado in pendentes]
    if ids:
        mark_delivered(state, ids)
        try:
            save_state(path, state)
        except OSError as exc:  # pragma: no cover - disco cheio
            motor.logger.warning("triagem de vagas: entrega nao registrada: %s", exc)
    if chave:
        motor.store.set_meta(
            chave, datetime.now().astimezone().isoformat(timespec="seconds")
        )
    run.detail = (
        f"{len(ids)} entregues de {result.bruto} lidas"
        if ids
        else f"{result.bruto} lidas, nada novo"
    )
    motor.logger.info(
        "vagas de %s enviadas: %d entregues de %d lidas",
        dia.isoformat(),
        len(ids),
        result.bruto,
    )
    return TriagemResultado(enviado=True, detalhe=run.detail)


def summary_line(result: SearchResult) -> str:
    """Uma linha para o log/CLI do perfil."""
    return (
        f"{result.bruto} vagas lidas · {result.total} novas · "
        f"{len(result.descartadas)} descartadas · {result.duplicadas} repetidas · "
        f"{result.conhecidas} já registradas"
    )


def weekdays() -> tuple[str, ...]:
    return _WEEKDAYS


__all__ = [
    "ScoringSpec",
    "SearchResult",
    "TriagemResultado",
    "collect",
    "due",
    "executar",
    "is_pending",
    "known_keys",
    "load_state",
    "mark_delivered",
    "pending_jobs",
    "record_results",
    "save_state",
    "spec_do_perfil",
    "state_path",
    "summary_line",
    "weekdays",
]
