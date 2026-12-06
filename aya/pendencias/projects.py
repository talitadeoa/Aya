"""Registro de projetos do backlog: nome, tipo, executor e onde ele mora.

O backlog deixou de ser "um repo por projeto". Um projeto e uma entrada
declarativa e o **executor** diz o que o worker faz com um item dele:

* ``pr``     - clone do repo, o pi implementa, a Aya commita e abre o PR;
* ``pasta``  - o pi trabalha na pasta do projeto e entrega arquivo(s) na pasta
               de artefatos (animacao, video, documento, automacao local);
* ``manual`` - nada roda; o item e fechado a mao (``/backlog done`` / card) e o
               ``.md`` ganha ``- [x]``.

O TOML guarda a forma crua (``[[backlog.projetos]]``) e este modulo normaliza:
tipo/executor/entrega sao derivados quando vazios e validados quando escritos.
Projeto sem repositorio **nunca** ganha ``owner`` chutado -- so vira ``pr`` se
alguem disse qual e o repo.

Compatibilidade: ``[backlog.repos]`` (o mapa antigo ``projeto -> owner/repo``)
continua valendo. Quem so tem o mapa ganha um projeto ``codigo``/``pr``
implicito, e o card nao muda para essas pessoas.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aya.pendencias.repos import validate_repo

# Tipos de projeto. `codigo` e o default; os outros existem para a tela poder
# sugerir o executor certo e para o prompt do pi mudar de tom.
TIPOS = ("codigo", "automacao", "conteudo", "manual")
# O que o worker faz com o item.
EXECUTORES = ("pr", "pasta", "manual")
# Como o entregavel do executor `pasta` aparece:
#   `escrever` - o pi escreve direto na pasta de artefatos (o normal);
#   `copiar`   - o pi escreve dentro do projeto e a Aya copia os arquivos novos.
ENTREGAS = ("escrever", "copiar")

_TIPO_PADRAO = "codigo"
_ENTREGA_PADRAO = {"codigo": "escrever", "automacao": "escrever",
                   "conteudo": "escrever", "manual": "escrever"}


@dataclass(frozen=True)
class Projeto:
    """Um projeto do backlog ja normalizado (sem I/O)."""

    nome: str
    tipo: str = _TIPO_PADRAO
    executor: str = "pr"
    repo: str = ""
    pasta: str = ""
    artefatos: str = ""
    branch: str = ""
    entrega: str = "escrever"
    # De onde veio o repo: ``toml`` (projeto), ``mapa`` ([backlog.repos]) ou
    # ``derivado`` (o executor nao usa repo). A tela mostra isso.
    origem_repo: str = "derivado"

    @property
    def slug(self) -> str:
        """Nome seguro para pasta/branch (``Edicao de video`` -> ``edicao-de-video``).

        Duplicado de propósito de ``job.slugify``: aquele limita por tamanho de
        branch; este precisa do nome inteiro para a pasta de artefatos.
        """
        limpo = "".join(
            ch if ch.isalnum() or ch in "-_" else "-" for ch in self.nome.lower()
        )
        return "-".join(parte for parte in limpo.split("-") if parte) or "backlog"

    @property
    def usa_repo(self) -> bool:
        return self.executor == "pr"

    @property
    def usa_pasta(self) -> bool:
        return self.executor == "pasta"

    @property
    def precisa_de_repo(self) -> bool:
        """O card pede o repo? So quando o executor escolhido depende dele."""
        return self.executor == "pr" and not self.repo

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.nome,
            "tipo": self.tipo,
            "executor": self.executor,
            "repo": self.repo,
            "pasta": self.pasta,
            "artefatos": self.artefatos,
            "branch": self.branch,
            "entrega": self.entrega,
            "origem_repo": self.origem_repo,
            "needs_repo": self.precisa_de_repo,
        }


def _limpo(valor: Any) -> str:
    return " ".join(str(valor or "").split())


def _derivar_executor(tipo: str, repo: str, pasta: str) -> str:
    """Executor quando ninguem escreveu um (a regra mora so aqui).

    Ordem: repo mapeado -> ``pr`` (nao muda o comportamento de quem ja usa);
    pasta de projeto nao-codigo -> ``pasta``; sem nada -> ``manual``.
    """
    if repo:
        return "pr"
    if pasta:
        return "pasta"
    return "manual"


def normalizar(
    nome: str,
    *,
    tipo: str = "",
    executor: str = "",
    repo: str = "",
    pasta: str = "",
    artefatos: str = "",
    branch: str = "",
    entrega: str = "",
    origem_repo: str = "toml",
) -> Projeto:
    """Valida e completa um projeto. ``ValueError`` com o motivo se incoerente.

    As regras que valem a pena ter em um lugar so:

    * ``executor=pr`` **exige** ``repo`` (nunca chutar dono/projeto);
    * ``executor=pasta`` **exige** ``pasta`` (senao o pi nao tem onde trabalhar);
    * tipo/executor/entrega fora da lista fechada sao recusados (o TOML tambem
      e escrito pela tela, entao a validacao nao pode morar so na pydantic).
    """
    titulo = _limpo(nome)
    if not titulo:
        raise ValueError("projeto vazio (informe o nome)")
    escolhido = _limpo(tipo).lower() or _TIPO_PADRAO
    if escolhido not in TIPOS:
        raise ValueError(
            f"tipo invalido: {tipo!r} (use {' ou '.join(TIPOS)})"
        )
    dono_repo = ""
    if _limpo(repo):
        try:
            dono_repo = validate_repo(repo)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
    caminho = _limpo(pasta)
    alvo_executor = _limpo(executor).lower() or _derivar_executor(
        escolhido, dono_repo, caminho
    )
    if alvo_executor not in EXECUTORES:
        raise ValueError(
            f"executor invalido: {executor!r} (use {' ou '.join(EXECUTORES)})"
        )
    if alvo_executor == "pr" and not dono_repo:
        raise ValueError(
            f"projeto '{titulo}': executor pr precisa de repo (dono/repo)"
        )
    if alvo_executor == "pasta" and not caminho:
        raise ValueError(
            f"projeto '{titulo}': executor pasta precisa de pasta "
            "(o diretorio onde o pi trabalha)"
        )
    forma = _limpo(entrega).lower() or _ENTREGA_PADRAO[escolhido]
    if forma not in ENTREGAS:
        raise ValueError(
            f"entrega invalida: {entrega!r} (use {' ou '.join(ENTREGAS)})"
        )
    return Projeto(
        nome=titulo,
        tipo=escolhido,
        executor=alvo_executor,
        repo=dono_repo,
        pasta=caminho,
        artefatos=_limpo(artefatos),
        branch=_limpo(branch),
        entrega=forma,
        origem_repo=origem_repo if dono_repo else "derivado",
    )


def _entradas(cfg: Any) -> list[dict[str, Any]]:
    """As `[[backlog.projetos]]` cruas (modelo pydantic, dict ou nada)."""
    bruto = getattr(cfg, "projetos", None) or []
    saida: list[dict[str, Any]] = []
    for entrada in bruto:
        if isinstance(entrada, dict):
            saida.append(dict(entrada))
            continue
        dump = getattr(entrada, "model_dump", None)
        if callable(dump):
            dados = dump()
            if isinstance(dados, dict):
                saida.append(dados)
    return saida


def _mapa(cfg: Any) -> dict[str, str]:
    repos = getattr(cfg, "repos", None) or {}
    return {str(k): str(v) for k, v in repos.items()} if isinstance(repos, dict) else {}


def registro(cfg: Any) -> dict[str, Projeto]:
    """Todos os projetos do backlog, por nome (chave normalizada em minusculas).

    Duas fontes, nesta ordem: ``[[backlog.projetos]]`` e o mapa legado
    ``[backlog.repos]``. O mapa entra **so** para os nomes que ainda nao tem
    projeto declarado: quem escreveu o projeto manda.
    """
    projetos: dict[str, Projeto] = {}
    dono_padrao = _limpo(getattr(cfg, "github_owner", ""))
    mapa = _mapa(cfg)
    for entrada in _entradas(cfg):
        nome = _limpo(entrada.get("nome") or entrada.get("name") or "")
        if not nome:
            continue
        chave = nome.lower()
        # Repo pode vir junto com o owner global (`github_owner`), como no mapa.
        repo = _limpo(entrada.get("repo") or "")
        if repo and "/" not in repo and dono_padrao:
            repo = f"{dono_padrao}/{repo}"
        if not repo:
            repo = mapa.get(nome, "")
        origem = "toml" if _limpo(entrada.get("repo") or "") else (
            "mapa" if repo else "derivado"
        )
        try:
            projeto = normalizar(
                nome,
                tipo=str(entrada.get("tipo") or ""),
                executor=str(entrada.get("executor") or ""),
                repo=repo,
                pasta=str(entrada.get("pasta") or ""),
                artefatos=str(entrada.get("artefatos") or ""),
                branch=str(entrada.get("branch") or ""),
                entrega=str(entrada.get("entrega") or ""),
                origem_repo=origem,
            )
        except ValueError:
            # Um projeto invalido no TOML nao pode derrubar o card: os outros
            # continuam e o invalido aparece pelo mapa legado (ou fica de fora).
            continuar = mapa.get(nome, "")
            if not continuar:
                continue
            projeto = normalizar(nome, repo=continuar, origem_repo="mapa")
        projetos[chave] = projeto
    for nome, repo in mapa.items():
        chave = nome.strip().lower()
        if chave in projetos:
            continue
        try:
            projetos[chave] = normalizar(nome, repo=repo, origem_repo="mapa")
        except ValueError:
            continue
    return projetos


def do_projeto(cfg: Any, nome: str) -> Projeto | None:
    """Projeto pelo nome (case-insensitive); ``None`` quando nao ha registro."""
    chave = _limpo(nome).lower()
    if not chave:
        return None
    return registro(cfg).get(chave)


def para_mapa(cfg: Any) -> dict[str, dict[str, Any]]:
    """JSON curto do registro para a tela (``/backlog``)."""
    return {projeto.nome: projeto.to_dict() for projeto in registro(cfg).values()}


__all__ = [
    "ENTREGAS",
    "EXECUTORES",
    "TIPOS",
    "Projeto",
    "do_projeto",
    "normalizar",
    "para_mapa",
    "registro",
]
