"""Foco do ciclo: o estado generico do motor (semana, mes, trimestre).

O ciclo de vida de um foco -- definir, guardar em JSON, vencer, limpar -- e'
mecanismo: qualquer perfil que queira "o foco do momento" usa o mesmo. O que
muda de perfil para perfil e' o **vocabulario**: os periodos, os rotulos e o
disparo (a lua, os rituais, a fase do ciclo) sao do dominio e moram no pacote
do perfil.

Por isso este modulo guarda so' ``Focus`` (o dado), ``FocusStore`` (o JSON) e
``period_label``. A astronomia -- fases, rituais, signos -- nunca entra aqui:
o perfil importa daqui e reexporta o estado, na direcao permitida (perfil ->
motor).

O caminho do arquivo vem de ``focus_path(cfg)``: o perfil declara o dele em
``[focus] path`` (``Config.extras``); sem declaracao, vale o default historico
``~/.config/aya/focus.json``, que nao pode mudar para o data dir sem mover o
arquivo de quem ja usa.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_PERIOD_DAYS = {"week": 7, "month": 30, "quarter": 90}
_PERIOD_LABEL = {"week": "semanal", "month": "mensal", "quarter": "trimestral"}

_DEFAULT_PATH = "~/.config/aya/focus.json"


def _path_valido(valor: object) -> Path | None:
    if isinstance(valor, str) and valor.strip():
        return Path(valor).expanduser()
    return None


def focus_path(cfg: Any = None) -> Path:
    """Onde vive o ``focus.json``: ``[focus] path`` do perfil ou o default.

    Segue a mesma ordem do ``secao()`` do perfil, sem importar o pacote dele:
    o atributo ``cfg.focus`` primeiro (quem monta um objeto -- motor antigo,
    stub de teste -- manda nele), a secao crua em ``cfg.extras`` depois. Sem
    ``cfg``, sem secao ou com ``path`` vazio, devolve o default historico.
    """
    attr = getattr(cfg, "focus", None)
    if attr is not None and not isinstance(attr, dict):
        path = _path_valido(getattr(attr, "path", None))
        if path is not None:
            return path
    extras = getattr(cfg, "extras", None) or {}
    secao = extras.get("focus") if isinstance(extras, dict) else None
    if isinstance(secao, dict):
        path = _path_valido(secao.get("path"))
        if path is not None:
            return path
    return Path(_DEFAULT_PATH).expanduser()


@dataclass
class Focus:
    period: str = "week"
    label: str = ""
    goals: list[str] = field(default_factory=list)
    start: str = ""
    end: str = ""
    created: str = ""


class FocusStore:
    """O foco atual em JSON: tolerante a arquivo ausente ou corrompido."""

    def __init__(self, path: str | Path | None = None):
        self.path = (
            Path(path).expanduser()
            if path
            else Path(_DEFAULT_PATH).expanduser()
        )
        self._data = self._load()

    def _load(self) -> dict:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    @property
    def current(self) -> Focus | None:
        raw = self._data.get("focus")
        if not isinstance(raw, dict):
            return None
        try:
            return Focus(**raw)
        except TypeError:
            return None

    def set(self, period: str, label: str, goals: list[str] | None = None) -> Focus:
        period = period if period in _PERIOD_DAYS else "week"
        now = datetime.now().astimezone()
        end = now + timedelta(days=_PERIOD_DAYS[period])
        focus = Focus(
            period=period,
            label=label.strip(),
            goals=[goal.strip() for goal in (goals or []) if goal.strip()],
            start=now.date().isoformat(),
            end=end.date().isoformat(),
            created=now.isoformat(timespec="seconds"),
        )
        self._data["focus"] = asdict(focus)
        self._save()
        return focus

    def clear(self) -> None:
        self._data.pop("focus", None)
        self._save()

    def is_expired(self, now: datetime | None = None) -> bool:
        focus = self.current
        if focus is None or not focus.end:
            return False
        today = (now or datetime.now()).date().isoformat()
        return today > focus.end

    def last_moon_prompt(self) -> str:
        return str(self._data.get("last_moon_prompt") or "")

    def set_last_moon_prompt(self, value: str) -> None:
        self._data["last_moon_prompt"] = value
        self._save()


def period_label(period: str) -> str:
    return _PERIOD_LABEL.get(period, period)


__all__ = ["Focus", "FocusStore", "focus_path", "period_label"]
