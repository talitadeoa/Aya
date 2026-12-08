"""Um perfil de mentira: agenda de automacoes, secoes e skills do chat.

O nucleo agenda apenas a memoria e nao tem schema de dominio. Estes testes
exercitam o mecanismo com uma capacidade instalada via ``Capability``. Este
modulo NAO e importado pelo nucleo: e fixture de teste — o repo publico nao
tem pacote de perfil, entao a referencia mora aqui.

As secoes de config (`Config.extras`) tambem vem daqui: no repo privado o
perfil publica os defaults no boot; aqui, `config_extras` faz o mesmo.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aya.control.automations import Automation


def agenda_do_perfil(cfg) -> list[Automation]:
    briefing = briefing_config(cfg)
    career = career_config(cfg)
    return [
        Automation(
            id="briefing:morning",
            skill="briefing",
            name="Briefing da manha",
            days=(0, 1, 2, 3, 4, 5, 6),
            at=briefing.morning_at,
            until=briefing.noon_at,
            delivery="telegram",
            claim_prefix="briefing:{day}",
            slot="morning",
            enabled_path="briefing.enabled",
        ),
        Automation(
            id="briefing:noon",
            skill="briefing",
            name="Resumo do meio-dia",
            days=(0, 1, 2, 3, 4, 5, 6),
            at=briefing.noon_at,
            until=briefing.noon_until,
            delivery="telegram",
            claim_prefix="briefing:{day}",
            slot="noon",
            enabled_path="briefing.enabled",
        ),
        Automation(
            id="briefing:evening",
            skill="briefing",
            name="Fecho da noite",
            days=(0, 1, 2, 3, 4, 5, 6),
            at=briefing.evening_at,
            until=briefing.evening_until,
            delivery="telegram",
            claim_prefix="briefing:{day}",
            slot="evening",
            enabled_path="briefing.evening_enabled",
        ),
        Automation(
            id="market:watchlist",
            skill="market",
            name="Resumo da carteira",
            days=tuple(briefing.market_days),
            at=briefing.market_at,
            until=briefing.market_until,
            delivery="telegram",
            claim_prefix="briefing:market:{day}",
            enabled_path="briefing.market_enabled",
        ),
        Automation(
            id="career:weekly",
            skill="career",
            name="Pesquisa de vagas",
            days=tuple(career.days),
            at=career.at,
            until=career.until,
            delivery="telegram",
            claim_prefix="career:{day}",
            enabled_path="career.enabled",
        ),
    ]


# ------------------------------------------------------ secoes de config ---
# Schema das secoes de dominio, o que o perfil publica em
# `Capability.config_models`. O painel (`aya/control/settings.py`) so mostra
# uma secao quando o perfil declara o modelo dela; aqui e o schema de mentira
# que os testes do painel usam (tipos e faixas bastam, sem importar perfil).
class BriefingConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    morning_at: str = "08:00"


class CareerConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    days: list[int] = Field(default_factory=lambda: [0])
    at: str = "09:00"


class EstudosConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    remind_at: str = "20:00"


# Secao -> modelo do painel (o mesmo mapa que o perfil entrega).
MODELOS: dict[str, type[BaseModel]] = {
    "briefing": BriefingConfig,
    "career": CareerConfig,
    "estudos": EstudosConfig,
}


# O que `[agenda]`/`[briefing]`/... valem por padrao. O nucleo nao carrega
# isso: quem publica em `Config.extras` e o perfil (aqui, a fixture).
DEFAULTS: dict[str, Any] = {
    "agenda": {
        "enabled": True,
        "env_file": "",
        "poll_minutes": 30.0,
        "max_items": 5,
        "notify_pending": False,
        "tasks_poll_seconds": 0.0,
    },
    "estudos": {
        "enabled": True,
        "env_file": "",
        "poll_minutes": 60.0,
        "remind_when_late": True,
        "remind_at": "20:00",
        "study_days": [],
        "max_items": 5,
    },
    "briefing": {
        "enabled": True,
        "morning_at": "08:00",
        "noon_at": "12:00",
        "noon_until": "18:00",
        "morning_routine": "matinal",
        "max_tasks": 15,
        "check_interval_seconds": 30.0,
        "retry_minutes": 10.0,
        "personalize": False,
        "personalize_slots": ["morning"],
        "evening_enabled": True,
        "evening_at": "18:00",
        "evening_until": "23:00",
        "evening_insight": True,
        "market_enabled": True,
        "market_days": [0, 2, 4],
        "market_at": "12:00",
        "market_until": "18:00",
    },
    "career": {
        "enabled": True,
        "days": [0],
        "at": "09:00",
        "until": "18:00",
        "check_interval_seconds": 30.0,
        "retry_minutes": 10.0,
        "max_items": 8,
        "state_file": "",
        # Perfil de quem procura vaga: generico de proposito (o repo nao
        # carrega cargo/cidade/piso de ninguem).
        "profile": {
            "titles_primary": [],
            "titles_secondary": [],
            "titles_off": [],
            "cities": [],
            "remote_ok": True,
            "salary_floor": 0.0,
            "salary_good": 0.0,
            "currency": "BRL",
            "seniorities": ["junior", "pleno"],
            "max_years": 3,
            "known_companies": [],
            "red_flags": [],
        },
    },
    "backlog": {"enabled": True, "fontes": [], "repos": {}, "github_owner": ""},
    "focus": {"enabled": True, "path": "", "prompt_on_moon": True},
    "x": {"enabled": False, "secrets_dir": ""},
}


def _com_defaults(nome: str, dados: Any) -> dict[str, Any]:
    base = dict(DEFAULTS[nome])
    if isinstance(dados, dict):
        base.update(dados)
    return base


def config_extras(cfg: Any) -> None:
    """Publica os defaults das secoes de dominio em ``cfg.extras``."""
    extras = getattr(cfg, "extras", None)
    if not isinstance(extras, dict):
        return
    for secao in DEFAULTS:
        extras[secao] = _com_defaults(secao, extras.get(secao))


def ajustar(cfg: Any, nome: str, /, **campos: Any) -> dict[str, Any]:
    """Seta campos de uma secao do perfil (o que o teste precisa mudar)."""
    extras = getattr(cfg, "extras", None)
    if not isinstance(extras, dict):
        return {}
    novo = {**_com_defaults(nome, extras.get(nome)), **campos}
    extras[nome] = novo
    return novo


class _Secao:
    """Objeto com os campos da secao (atributo, como antes do Passo B)."""

    def __init__(self, dados: dict[str, Any]) -> None:
        self.__dict__.update(dados)

    def model_dump(self) -> dict[str, Any]:
        return dict(self.__dict__)

    def repo_for(self, projeto: str) -> str:
        """``owner/repo`` do projeto, ou ``""`` (nunca chuta dono)."""
        chave = str(projeto or "").strip().lower()
        repos = getattr(self, "repos", {}) or {}
        mapeado = ""
        for nome, repo in repos.items():
            if str(nome).strip().lower() == chave:
                mapeado = str(repo).strip()
                break
        if mapeado and "/" in mapeado:
            return mapeado
        dono = getattr(self, "github_owner", "")
        return f"{dono}/{mapeado}" if mapeado else ""


def _secao_obj(cfg: Any, nome: str) -> _Secao:
    extras = getattr(cfg, "extras", {}) or {}
    dados = extras.get(nome) if isinstance(extras, dict) else None
    return _Secao(_com_defaults(nome, dados))


def briefing_config(cfg: Any) -> _Secao:
    return _secao_obj(cfg, "briefing")


def career_config(cfg: Any) -> _Secao:
    return _secao_obj(cfg, "career")


def agenda_config(cfg: Any) -> _Secao:
    return _secao_obj(cfg, "agenda")


def estudos_config(cfg: Any) -> _Secao:
    return _secao_obj(cfg, "estudos")


def backlog_config(cfg: Any) -> _Secao:
    return _secao_obj(cfg, "backlog")


# ------------------------------------------------ skills de automacao ---
# No repo privado estas skills (resumo da agenda/estudos) vem do perfil. Aqui
# sao fixture: o teste exercita o mecanismo (registry + despacho), nao o
# dominio de ninguem.
class automation_targets:
    """Stub do `automation_targets` do perfil: dois alvos e seus handlers."""

    SKILL_AGENDA = "agenda_summary"
    SKILL_ESTUDOS = "estudos_summary"

    @staticmethod
    def register() -> None:
        from aya.controller import automation_builder, scheduler

        automation_builder.register_targets(
            {
                automation_targets.SKILL_ESTUDOS: re.compile(
                    r"\b(?:estud(?:o|ar|os)|simulad(?:o|os))\b"
                ),
                automation_targets.SKILL_AGENDA: re.compile(r"\bagend(?:a|as|inha)\b"),
            },
            names={
                automation_targets.SKILL_AGENDA: "Resumo da agenda",
                automation_targets.SKILL_ESTUDOS: "Resumo de estudos",
            },
            requires={
                automation_targets.SKILL_AGENDA: "agenda.enabled",
                automation_targets.SKILL_ESTUDOS: "estudos.enabled",
            },
            # Verbo claro do pedido ("me manda o resumo") vale ponto de
            # confianca; e o mesmo mapa que o perfil publica de verdade.
            clear_verbs={
                automation_targets.SKILL_AGENDA: re.compile(
                    r"\b(?:resum(?:o|e|a|ir)|manda(?:r)?|envia(?:r)?)\b"
                ),
                automation_targets.SKILL_ESTUDOS: re.compile(
                    r"\b(?:resum(?:o|e|a|ir)|manda(?:r)?|envia(?:r)?)\b"
                ),
            },
        )
        scheduler.register_user_skill_methods(
            {
                automation_targets.SKILL_AGENDA: "_user_automation_agenda",
                automation_targets.SKILL_ESTUDOS: "_user_automation_estudos",
            }
        )

    @staticmethod
    def clear() -> None:
        from aya.controller import automation_builder, scheduler

        automation_builder.clear_extra()
        scheduler.clear_extra_user_skills()


SKILL_AGENDA = automation_targets.SKILL_AGENDA
SKILL_ESTUDOS = automation_targets.SKILL_ESTUDOS


def instalar(monkeypatch, capabilities_mod, cfg=None) -> None:
    """Liga a agenda de referencia no registro de capacidades.

    ``cfg`` recebe os defaults das secoes do perfil, como no boot real: sem
    eles `career.enabled` nao existiria e o gate nao teria o que ler.
    """
    from aya.capabilities import Capability

    if cfg is not None:
        config_extras(cfg)
    monkeypatch.setenv(capabilities_mod.PROFILE_ENV, "")
    capabilities_mod.clear()
    capabilities_mod.reset_loaded()
    capabilities_mod.register(
        Capability(id="agenda_de_teste", automations=agenda_do_perfil)
    )
