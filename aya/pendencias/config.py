"""Config das pendencias: os projetos e as tarefas de quem instalou.

O `.md` e' a fonte (`# projeto` + `- item`), o banco guarda so' o estado do
despacho (fila, PR/entregavel). Cada projeto declara **quem executa**:

* ``pr``     — clone do repo + commit + PR (usa o ``pi``);
* ``pasta``  — o pi trabalha numa pasta e entrega um arquivo;
* ``manual`` — o item so' e' acompanhado (feito a mao, sem despacho).

Isto mora no motor porque **todo usuario tem pendencias**: o repo publico abre
com a colecao vazia e a pessoa cria projetos pelo card, pelo chat ou por
``[[pendencias.projetos]]``. Perfil nao acrescenta nada aqui — ele so' aponta
fontes e limites, pelo TOML.

A chave antiga (``[backlog]``) continua valendo: `Config.pendencias_config()`
le' a nova e cai na velha, entao um TOML de antes do rename nao quebra.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# Rotulo que a pessoa le. O nome tecnico (rota, tabela, chave do TOML antigo)
# continua `backlog` onde mudar quebraria link salvo ou dado — ver
# `aya/pendencias/README`-style comments em `capabilities.py`.
ROTULO = "Pendências"


class ProjetoConfig(BaseModel):
    """Um projeto das pendencias (uma entrada de ``[[pendencias.projetos]]``)."""

    model_config = ConfigDict(extra="ignore")

    nome: str = ""
    # ``codigo`` | ``automacao`` | ``conteudo`` | ``manual``.
    tipo: str = "codigo"
    # ``pr`` | ``pasta`` | ``manual`` (vazio = derivado do tipo/repo/pasta).
    executor: str = ""
    # Dono/repo do GitHub (so' o executor ``pr`` usa).
    repo: str = ""
    # Diretorio onde o pi trabalha (executor ``pasta`` e dica de repo).
    pasta: str = ""
    # Onde os entregaveis ficam (vazio = ``pendencias.artifacts_dir``).
    artefatos: str = ""
    # Branch base propria deste projeto (vazio = ``pendencias.base_branch``).
    branch: str = ""
    # ``escrever`` | ``copiar`` (como o entregavel da pasta e' recolhido).
    entrega: str = ""


class PendingConfig(BaseModel):
    """Card "Pendências": um `.md` por projeto + itens do chat -> entrega.

    O ARQUIVO e' a fonte: `projeto.md` vira o projeto `projeto` e escrever no
    arquivo (ou pelo chat) mexe nas pendencias de verdade. Sem nenhuma fonte
    declarada, so' os itens criados pelo chat aparecem — e' o estado inicial de
    quem acabou de instalar.
    """

    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    # Onde estao os `.md`: arquivos, pastas ou globs. Uma pasta traz todos os
    # `*.md` dela, um por projeto. Vazio = nenhuma fonte.
    fontes: list[str] = Field(default_factory=lambda: ["~/pendencias"])
    # Onde os `.md` nascem quando a pessoa cria um projeto pelo card
    # (vazio = a primeira pasta de `fontes`, ou ``~/pendencias``).
    pasta: str = ""
    # O registro de projetos: tipo, executor, repo, pasta e artefatos.
    projetos: list[ProjetoConfig] = Field(default_factory=list)
    # Projeto -> repositorio (owner/repo). Mapa legado, ainda vale.
    repos: dict[str, str] = Field(default_factory=dict)
    # Onde os entregaveis de projeto ``pasta`` caem (vazio = dentro de
    # ``workspace``, em ``artefatos/``).
    artifacts_dir: str = ""
    # Ferramenta de artefato do pi ``open-design``; o prompt cita o comando.
    artifacts_tool: str = "open-design"
    # Owner usado quando o mapa acima so' tem o nome do repo (vazio = nada).
    github_owner: str = ""
    # Raiz dos clones que o pi usa (uma subpasta por repo).
    workspace: str = "~/pr-workspace"
    # Branch base e prefixo do branch de trabalho.
    base_branch: str = "main"
    branch_prefix: str = "aya/pendencias"
    # Ferramenta de PR (`gh` autenticado).
    gh_binary: str = "gh"
    # Itens concluidos ha mais de N dias somem da tela (mas ficam no banco).
    prune_days: int = 7
    # Teto de itens por pagina sincronizada.
    max_items: int = 200
    # Teto do texto enviado ao pi (o resto e' cortado com aviso).
    max_prompt_chars: int = 12000

    def repo_for(self, project: str) -> str:
        """``owner/repo`` do projeto, ou ``""`` quando nao ha mapeamento.

        Nunca chuta ``owner/<projeto>``: abrir PR no repositorio errado (ou num
        que nao existe) e' pior que recusar o item. ``github_owner`` so'
        completa um valor **ja' mapeado** e sem dono, nunca inventa o nome.
        """
        chave = project.strip().lower()
        if not chave:
            return ""
        dono = str(self.github_owner or "").strip()
        for entrada in self.projetos:
            nome = str(entrada.nome or "").strip().lower()
            if nome != chave:
                continue
            repo = str(entrada.repo or "").strip()
            if "/" in repo:
                return repo
            if repo and dono:
                # Config parcial: o projeto trouxe so' o nome do repo.
                return f"{dono}/{repo}"
            break
        antigo = str(self.repos.get(chave) or "").strip()
        if "/" in antigo:
            return antigo
        if antigo and dono:
            return f"{dono}/{antigo}"
        return ""

    def projeto(self, nome: str) -> ProjetoConfig | None:
        chave = str(nome or "").strip().lower()
        for entrada in self.projetos:
            if str(entrada.nome or "").strip().lower() == chave:
                return entrada
        return None


def slug(nome: str) -> str:
    """Nome de projeto -> nome de arquivo/branch seguro."""
    limpo = re.sub(r"[^a-z0-9]+", "-", nome.strip().lower())
    return limpo.strip("-") or "pendencias"


def pasta_de_escrita(fontes: list[str], base: Path | None = None) -> Path:
    """Pasta onde um projeto novo vira `.md` (a primeira de `fontes`)."""
    raiz = Path(base) if base is not None else Path.home()
    for bruto in fontes:
        caminho = Path(str(bruto)).expanduser()
        if not caminho.is_absolute():
            caminho = raiz / caminho
        if caminho.is_dir():
            return caminho
        if caminho.suffix == ".md" or any(ch in str(bruto) for ch in "*?["):
            continue
        return caminho
    return raiz / "pendencias"


def fontes_de(cfg: Any) -> list[str]:
    """`fontes` da config, aceitando o schema antigo do perfil."""
    return list(getattr(cfg, "fontes", []) or [])
