"""Repositorios dos projetos do backlog: o mapa e a validacao do ``owner/repo``.

O backlog nao chuta repositorio: projeto sem linha em ``[backlog.repos]`` fica
sem despacho e o card pede o repo no ponto de adicionar. O repo e publico, entao
nao existe default com nome de projeto de ninguem — o mapa e sempre local.
"""

from __future__ import annotations

import re
from pathlib import Path

# Sem default de proposito: ``PendingConfig.repos`` nasce vazio e o dono/apelido
# vem do TOML (ou do ``POST /backlog/repo`` do card).
DEFAULT_REPOS: dict[str, str] = {}

# owner/repo do GitHub: letras, numeros, `.`, `-` e `_`. Sem espacos, sem URL.
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,38}/[A-Za-z0-9._-]{1,100}$")


# Formatos que a pessoa pode colar e que o ``github_repo_de`` reconhece:
# ``dono/repo``, ``dono/repo.git``, ``https://github.com/dono/repo`` e
# ``git@github.com:dono/repo.git``.
_GIT_SSH = re.compile(r"^git@github\.com:(?P<repo>[^/\s]+/[^/\s]+?)(?:\.git)?$", re.I)
_OWNER_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,38}/[A-Za-z0-9._-]{1,100}$")

def validate_repo(repo: str) -> str:
    """Normaliza e valida ``dono/repo``; ``ValueError`` com o motivo se nao.

    Aceita ``https://github.com/dono/repo`` e ``dono/repo.git`` (o que a pessoa
    cola do navegador) e devolve sempre ``dono/repo``.
    """
    texto = " ".join(str(repo or "").split())
    if not texto:
        raise ValueError("repositorio vazio (use dono/repo)")
    ssh = _GIT_SSH.match(texto)
    if ssh:
        texto = ssh.group("repo")
    texto = re.sub(r"^https?://(www\.)?github\.com/", "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\.git$", "", texto, flags=re.IGNORECASE)
    texto = texto.strip("/")
    if not _REPO.match(texto):
        raise ValueError(f"repositorio invalido: {repo!r} (esperado dono/repo)")
    return texto

def github_repo_de(remoto: str) -> str:
    """``dono/repo`` de uma URL de remote git, ou ``""`` se nao for GitHub.

    Serve para a deteccao: apontar ``pasta = "~/GitHub/aya"`` ja revela o repo
    (``git remote get-url origin``), sem a pessoa digitar nada. Aceita HTTPS,
    SSH e o formato ``git@github.com:dono/repo.git``.
    """
    texto = " ".join(str(remoto or "").split())
    if not texto:
        return ""
    ssh = _GIT_SSH.match(texto)
    if ssh:
        candidato = ssh.group("repo").removesuffix(".git")
        return candidato if _OWNER_REPO.match(candidato) else ""
    casado = re.search(
        r"github\.com[/:](?P<repo>[^/\s]+/[^/\s]+?)(?:\.git)?$", texto, re.I
    )
    if not casado:
        return ""
    candidato = casado.group("repo").strip("/")
    return candidato if _OWNER_REPO.match(candidato) else ""


def pasta_git(pasta: str) -> Path | None:
    """Diretorio do projeto se ele for um clone git (``.git`` presente)."""
    try:
        caminho = Path(str(pasta or "")).expanduser()
    except (OSError, ValueError):
        return None
    return caminho if (caminho / ".git").exists() else None


__all__ = ["DEFAULT_REPOS", "github_repo_de", "pasta_git", "validate_repo"]
