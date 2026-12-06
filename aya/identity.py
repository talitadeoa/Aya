"""Quem usa a Aya: o nome que entra no prompt, no historico e nos cards.

O repo e publico e nao sabe o nome de ninguem. ``interface.user_name`` guarda o
nome no TOML local; quando esta vazio, o rotulo e "você" e tudo continua
funcionando. Um helper so, para nao espalhar `if cfg.interface...` por todo o
codigo. Um helper so, para nao espalhar `if cfg.interface...` por todo o
motor.
"""

from __future__ import annotations

from typing import Any

# Rotulo do usuario quando ninguem configurou o nome.
DEFAULT_USER_NAME = "você"

# Nome que assina as falas da propria Aya (nao e config: e o produto).
AGENT_NAME = "Aya"


def user_name(cfg: Any) -> str:
    """Nome de quem usa, vindo de ``interface.user_name`` (vazio => "você").

    Aceita qualquer objeto com ``interface.user_name`` (o ``Config`` inteiro ou
    so a ``InterfaceConfig``) para servir tanto ao controlador quanto as
    interfaces.
    """
    interface = getattr(cfg, "interface", cfg)
    nome = str(getattr(interface, "user_name", "") or "").strip()
    return nome or DEFAULT_USER_NAME


def user_label(cfg: Any) -> str:
    """Rotulo curto para cards e cabecalhos (nome, ou "você")."""
    return user_name(cfg)


def speaker_label(role: str, cfg: Any) -> str:
    """Quem falou numa linha de historico: ``user`` -> nome, resto -> Aya."""
    return user_name(cfg) if role == "user" else AGENT_NAME


__all__ = [
    "AGENT_NAME",
    "DEFAULT_USER_NAME",
    "speaker_label",
    "user_label",
    "user_name",
]
