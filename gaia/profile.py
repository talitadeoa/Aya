"""Perfil pessoal: pasta com ``profile.toml`` + pacote que instala capacidades.

A Gaia publica e generica: nao conhece schema de banco, rotina nem persona de
ninguem. Tudo isso vive no *perfil*, que e um diretorio simples:

```
~/.config/gaia/profile/
    profile.toml     # secoes que o nucleo nao conhece (agenda, estudos, ...)
    prompts/         # opcional: contexto de projeto, personas em texto
```

Precedencia: ``config.toml`` local > ``profile.toml`` > default do nucleo. O
perfil carrega as secoes dele sempre, e o que existir no ``config.toml`` ganha
(ajuste de maquina nao e sobrescrito pelo arquivo portatil).

Comandos: ``gaia profile show|dir|export|import`` (``docs/perfil.md``).
"""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

ENV_DIR = "GAIA_PROFILE_DIR"
ENV_PACKAGE = "GAIA_PROFILE"
ARQUIVO = "profile.toml"


def default_dir() -> Path:
    return Path.home() / ".config" / "gaia" / "profile"


def resolve_dir(cfg: Any = None) -> Path:
    """Pasta do perfil: config > ambiente > ``~/.config/gaia/profile``."""
    bruto = str(getattr(getattr(cfg, "profile", None), "dir", "") or "").strip()
    if not bruto:
        bruto = (os.environ.get(ENV_DIR) or "").strip()
    if not bruto:
        return default_dir()
    return Path(bruto).expanduser()


def read_file(caminho: Path) -> dict[str, Any]:
    if not caminho.is_file():
        return {}
    try:
        with caminho.open("rb") as fh:
            dados = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"perfil invalido ({caminho}): {exc}") from exc
    return dados if isinstance(dados, dict) else {}


def load(cfg: Any) -> dict[str, Any]:
    """Secoes do ``profile.toml`` (o ``[profile]`` de dentro e ignorado)."""
    dados = read_file(resolve_dir(cfg) / ARQUIVO)
    dados.pop("profile", None)
    return dados


def merge(perfil: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    """Junta perfil + config local; o local ganha secao por secao (raso)."""
    resultado = dict(perfil)
    for secao, valor in local.items():
        if isinstance(valor, dict) and isinstance(resultado.get(secao), dict):
            resultado[secao] = {**resultado[secao], **valor}
        else:
            resultado[secao] = valor
    return resultado


# ------------------------------------------------------------------- escrita
def _valor(item: Any) -> str:
    if isinstance(item, bool):
        return "true" if item else "false"
    if isinstance(item, (int, float)):
        return str(item)
    if isinstance(item, str):
        escaped = item.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(item, (list, tuple)):
        itens = ", ".join(_valor(v) for v in item)
        if len(itens) > 70:
            itens = ",\n    ".join(_valor(v) for v in item)
        return f"[{itens}]"
    if isinstance(item, dict):
        return "{ " + ", ".join(f"{k} = {_valor(v)}" for k, v in item.items()) + " }"
    return f'"{item}"'


def dumps(dados: dict[str, Any], *, titulo: str = "") -> str:
    """TOML simples (string/numero/bool/lista/dict raso): sem dependencia nova."""
    linhas: list[str] = []
    if titulo:
        for linha in titulo.strip().splitlines():
            linhas.append(f"# {linha}".rstrip())
        linhas.append("")
    raizes = {k: v for k, v in dados.items() if not isinstance(v, dict)}
    for chave, valor in raizes.items():
        linhas.append(f"{chave} = {_valor(valor)}")
    if raizes:
        linhas.append("")

    def _secao(prefixo: str, corpo: dict[str, Any]) -> None:
        simples = {k: v for k, v in corpo.items() if not isinstance(v, dict)}
        aninhadas = {k: v for k, v in corpo.items() if isinstance(v, dict)}
        if simples or not aninhadas:
            linhas.append(f"[{prefixo}]")
            for chave, valor in simples.items():
                linhas.append(f"{chave} = {_valor(valor)}")
            linhas.append("")
        for chave, valor in aninhadas.items():
            _secao(f"{prefixo}.{chave}", valor)

    for chave, valor in dados.items():
        if isinstance(valor, dict):
            _secao(chave, valor)
    return "\n".join(linhas).rstrip() + "\n"


def exportar(cfg: Any, destino: Path | None = None) -> Path:
    """Grava o perfil portatil: secoes de perfil + persona/prompt de quem usa."""
    pasta = resolve_dir(cfg)
    alvo = Path(destino) if destino else pasta / ARQUIVO
    alvo.parent.mkdir(parents=True, exist_ok=True)
    dados: dict[str, Any] = {}
    dados.update(
        {
            secao: valor
            for secao, valor in (getattr(cfg, "extras", {}) or {}).items()
            if isinstance(valor, dict)
        }
    )
    interface = getattr(cfg, "interface", None)
    pessoas = list(getattr(interface, "personas", None) or [])
    aliases = list(getattr(interface, "persona_aliases", None) or [])
    usuario: dict[str, Any] = {}
    nome = str(getattr(interface, "user_name", "") or "").strip()
    if nome:
        usuario["user_name"] = nome
    if pessoas:
        usuario["personas"] = pessoas
    if aliases:
        usuario["persona_aliases"] = aliases
    if usuario:
        dados["interface"] = usuario
    alvo.write_text(
        dumps(
            dados,
            titulo=(
                "Perfil pessoal da Gaia.\n"
                "Este arquivo e portatil: pode ir para um repo privado e ser\n"
                "importado em outra maquina com `gaia profile import`.\n"
                "Nada aqui e obrigatorio: sem ele, a Gaia e o app generico."
            ),
        ),
        encoding="utf-8",
    )
    return alvo


def importar(origem: Path, cfg: Any = None) -> Path:
    """Copia um ``profile.toml`` para a pasta do perfil (com backup do antigo)."""
    dados = read_file(origem)
    if not dados:
        raise ValueError(f"perfil vazio ou ilegivel: {origem}")
    pasta = resolve_dir(cfg)
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / ARQUIVO
    if alvo.is_file():
        shutil.copy2(alvo, alvo.with_suffix(".toml.bak"))
    shutil.copy2(origem, alvo)
    return alvo


def resumo(cfg: Any) -> dict[str, Any]:
    """O que o painel/doctor mostram: pasta, arquivo, secoes e pacote."""
    pasta = resolve_dir(cfg)
    dados = load(cfg)
    return {
        "dir": str(pasta),
        "file": str(pasta / ARQUIVO),
        "exists": (pasta / ARQUIVO).is_file(),
        "sections": sorted(dados),
        "package": str(getattr(getattr(cfg, "profile", None), "package", "") or ""),
        "enabled": bool(getattr(getattr(cfg, "profile", None), "enabled", True)),
    }


def to_json(cfg: Any) -> str:
    return json.dumps(resumo(cfg), ensure_ascii=False, indent=2)


__all__ = [
    "ARQUIVO",
    "ENV_DIR",
    "ENV_PACKAGE",
    "default_dir",
    "dumps",
    "exportar",
    "importar",
    "load",
    "merge",
    "read_file",
    "resolve_dir",
    "resumo",
    "to_json",
]
