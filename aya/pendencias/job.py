"""Executa um item do backlog: PR no GitHub, entrega numa pasta, ou nada.

O executor vem do **projeto** (``aya/pendencias/projects.py``), nao do
item: e a pessoa que declara "este projeto e um repo com PR", "este e uma pasta
onde o pi trabalha" ou "este e so uma lista que eu fecho a mao".

``pr`` - o caminho deterministico que ja existia:

1. **clone** - o repositorio mapeado vive em ``<workspace>/<owner>-<repo>``. Se
   nao existe, ``gh repo clone``; se existe, ``git fetch`` e o branch do item e
   recriado a partir de ``origin/<base>``. Workspace sujo recusa: nao se joga
   trabalho de ninguem fora.
2. **pi** - o harness recebe o item + contexto e implementa; ele trabalha no
   clone, roda os testes e **nao** faz commit/push/PR (isso e daqui, para o
   estado do card nao depender do que o modelo resolveu fazer no fim).
3. **commit/push** - se o pi nao mudou nada, o item falha com a mensagem do
   proprio pi (nao ha PR vazio).
4. **PR** - ``gh pr create`` com ``--repo`` e ``--head <owner>:<branch>``. No
   setup do mini o ``origin`` pode ser um fork e o alvo outro; ``--head``
   explicito e o que faz o PR sair do repositorio certo.
   Se ja existe PR para o branch, reaproveita (idempotente).

``pasta`` - o pi roda **na pasta do projeto** (animacao, video, automacao local)
e o entregavel cai em ``<artefatos>/<projeto>/<id>-<slug>/``. Nada de git, nada
de PR: o que ficou pronto e um arquivo. ``entrega = "escrever"`` manda o pi
escrever direto na pasta de artefatos; ``"copiar"`` deixa o pi escrever dentro
do projeto e a Aya recolhe o que mudou (o projeto continua limpo).

``manual`` - nao executa nada. O item e acompanhado no ``.md`` (``- [x]``) e no
card; o worker so devolve o motivo para a pessoa ver.

Nada aqui toca rede nos testes: ``run`` e injetavel e o ``pi`` e um callable.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aya.config import normalizar_thinking
from aya.pendencias.config import PendingConfig
from aya.pendencias.projects import Projeto, do_projeto
from aya.pi.config import PiConfig
from aya.pi.runner import PiError, PiResult, PiRunner

logger = logging.getLogger("aya.pendencias")

# Resultado de um comando: (returncode, stdout, stderr). Injetavel nos testes.
CommandRunner = Callable[[list[str], Path], tuple[int, str, str]]

# Arquivos que NAO contam como entregavel de projeto `pasta` (lixo de editor,
# cache, o .git do projeto). O recolhimento nao copia nada disto.
_IGNORAR = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".DS_Store",
}
# Extensoes que a pasta de artefatos aceita (o resto fica no projeto: e codigo).
_ARTEFATOS = {
    ".mp4", ".mov", ".webm", ".gif", ".png", ".jpg", ".jpeg", ".svg", ".webp",
    ".mp3", ".wav", ".m4a", ".pdf", ".md", ".txt", ".csv", ".json", ".zip",
    ".pptx", ".docx", ".xlsx", ".html", ".blend", ".aep", ".psd", ".fig",
}


class BacklogJobError(RuntimeError):
    """Falha que vira ``failed`` no card, com mensagem para a pessoa."""


@dataclass
class BacklogResult:
    ok: bool
    text: str = ""
    repo: str = ""
    branch: str = ""
    pr_url: str = ""
    pr_number: int = 0
    detail: str = ""
    error: str = ""
    # Executor que rodou (`pr`/`pasta`/`manual`) e o entregavel de quem nao
    # abre PR (caminho do arquivo/pasta, ou o motivo do manual).
    executor: str = ""
    artifact: str = ""
    files: list[str] = field(default_factory=list)


def _run_command(args: list[str], cwd: Path) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=180,
        )
    except FileNotFoundError as exc:
        return 127, "", f"comando nao encontrado: {exc}"
    except subprocess.TimeoutExpired:
        return 124, "", "comando excedeu 180s"
    except OSError as exc:
        return 1, "", str(exc)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def slugify(text: str, limit: int = 40) -> str:
    bruto = unicodedata.normalize("NFKD", str(text or "").lower())
    limpo = "".join(ch for ch in bruto if not unicodedata.combining(ch))
    limpo = re.sub(r"[^a-z0-9]+", "-", limpo).strip("-")
    return (limpo[:limit].rstrip("-") or "item")


def branch_name(prefix: str, item_id: int, title: str) -> str:
    base = (prefix or "aya/backlog").strip().strip("/")
    return f"{base}/{int(item_id)}-{slugify(title)}"


def clone_dir(workspace: Path, repo: str) -> Path:
    owner, _, nome = repo.partition("/")
    return workspace / f"{owner}-{nome or 'repo'}"


def _owner_of(repo: str) -> str:
    return repo.partition("/")[0].strip()


def pasta_de_artefatos(cfg: PendingConfig, item: dict[str, Any], projeto: Projeto) -> Path:
    """Onde o entregavel de um item ``pasta`` cai.

    ``<artefatos>/<projeto>/<id>-<slug>/`` -- uma pasta por item, nunca o
    projeto inteiro: um nome de arquivo igual em dois itens nao se sobrescreve.
    """
    raiz = str(projeto.artefatos or cfg.artifacts_dir or "").strip()
    base = Path(raiz).expanduser() if raiz else (
        Path(cfg.workspace).expanduser() / "artefatos"
    )
    item_id = int(item.get("id") or 0)
    return base / projeto.slug / f"{item_id}-{slugify(str(item.get('title') or ''))}"


def _foto(pasta: Path) -> dict[str, float]:
    """Arquivos (fora do lixo) com mtime, para saber o que o pi criou/alterou."""
    achados: dict[str, float] = {}
    if not pasta.is_dir():
        return achados
    for caminho in pasta.rglob("*"):
        if not caminho.is_file():
            continue
        if any(parte in _IGNORAR for parte in caminho.relative_to(pasta).parts):
            continue
        try:
            achados[str(caminho)] = caminho.stat().st_mtime
        except OSError:
            continue
    return achados


class BacklogJob:
    """Um item -> branch/PR, arquivo na pasta de artefatos, ou so o registro."""

    def __init__(
        self,
        cfg: PendingConfig,
        pi_cfg: PiConfig,
        *,
        run: CommandRunner | None = None,
        pi_runner: Any = None,
        workspace: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.pi_cfg = pi_cfg
        self._run = run or _run_command
        # O workspace do backlog cai no do pi quando nao ha um proprio: e a
        # mesma raiz que o runner valida (fora dela ele recusa por seguranca).
        self.workspace = Path(
            workspace or cfg.workspace or pi_cfg.workspace
        ).expanduser()
        self._pi = pi_runner or PiRunner(self._runner_config())

    def _runner_config(self) -> PiConfig:
        """PiConfig com o workspace do backlog como raiz permitida.

        O ``PiRunner`` recusa caminho fora de ``pi.workspace``. Se o backlog
        aponta para outra pasta (comum no mini), o runner precisa saber dela;
        tudo o mais (binario, modelo, timeout, protect) continua o do pi.
        """
        try:
            atual = Path(self.pi_cfg.workspace).expanduser().resolve()
            pedida = self.workspace.expanduser().resolve()
        except OSError:
            return self.pi_cfg
        if atual == pedida:
            return self.pi_cfg
        return self.pi_cfg.model_copy(update={"workspace": str(pedida)})

    def _runner_para(self, raiz: Path) -> Any:
        """Runner com ``raiz`` permitida (projeto ``pasta`` fica fora do workspace)."""
        try:
            permitida = raiz.expanduser().resolve()
        except OSError:
            permitida = raiz
        try:
            atual = Path(self.pi_cfg.workspace).expanduser().resolve()
        except OSError:
            atual = Path(self.pi_cfg.workspace)
        if permitida == atual:
            return self._pi
        # O `protect` continua valendo: a pasta do projeto nao pode ser o repo
        # que o deploy reseta.
        protegido = [p for p in self.pi_cfg.protected() if p == permitida]
        if protegido:
            raise BacklogJobError(
                f"{permitida} esta em pi.protect; aponte outra pasta no projeto"
            )
        config = self.pi_cfg.model_copy(update={"workspace": str(permitida)})
        return PiRunner(config, env=getattr(self._pi, "_env", None))

    # ------------------------------------------------------------------ repo
    def projeto_de(self, item: dict[str, Any]) -> Projeto | None:
        """Projeto declarado do item (``None`` = so o mapa legado conhece)."""
        return do_projeto(self.cfg, str(item.get("project") or ""))

    def repo_of(self, item: dict[str, Any]) -> str:
        """``owner/repo`` do projeto, ou ``""`` (nunca chuta dono/Projeto).

        Projeto sem mapeamento em ``[[backlog.projetos]]``/``[backlog.repos]``
        nao despacha: ``execute`` recusa antes de tocar em git/gh/pi, com o
        motivo no card.
        """
        projeto = str(item.get("project") or "").strip()
        return self.cfg.repo_for(projeto) if projeto else ""

    def executor_of(self, item: dict[str, Any]) -> str:
        """Executor do item: o do projeto; sem projeto, o do mapa legado.

        Item sem projeto (chat) tambem pode ter executor proprio (`manual`, por
        exemplo, quando a pessoa marcou "so anotar").
        """
        do_item = str(item.get("executor") or "").strip().lower()
        projeto = self.projeto_de(item)
        if projeto is not None and projeto.executor != "manual":
            return projeto.executor
        if do_item in {"pr", "pasta", "manual"}:
            return do_item
        if projeto is not None:
            return projeto.executor
        # Projeto sem registro: quem tem repo mapeado continua indo para o PR
        # (comportamento antigo). Sem repo, cai no executor ``pr`` de proposito
        # -- o erro do despacho explica que falta o repo/executor, em vez de
        # fingir que o projeto e ``manual``.
        return "pr"

    def destination(self, item: dict[str, Any]) -> Path:
        return clone_dir(self.workspace, self.repo_of(item))

    def _exec(
        self, args: list[str], cwd: Path, *, aceitar: tuple[int, ...] = (0,)
    ) -> str:
        codigo, saida, erro = self._run(args, cwd)
        if codigo not in aceitar:
            detalhe = (erro or saida).strip()[:1200]
            raise BacklogJobError(
                f"`{' '.join(args[:3])}` falhou ({codigo}): {detalhe}"
            )
        return saida

    # ---------------------------------------------------------- executor pr
    def prepare_clone(self, item: dict[str, Any], branch: str) -> Path:
        """Clone existente ou novo, no branch do item, a partir de ``origin/base``."""
        repo = self.repo_of(item)
        destino = self.destination(item)
        self.workspace.mkdir(parents=True, exist_ok=True)
        if not (destino / ".git").is_dir():
            if destino.exists() and any(destino.iterdir()):
                raise BacklogJobError(
                    f"{destino} existe e nao e um clone git; esvazie ou aponte "
                    "backlog.workspace para outra pasta"
                )
            self.workspace_guard(destino)
            self._exec(
                [self.cfg.gh_binary, "repo", "clone", repo, str(destino)],
                self.workspace,
            )
        # Workspace sujo = alguem mexeu a mao. Recusar e melhor que commit
        # misturado com item alheio; o card mostra o motivo.
        status = self._exec(["git", "status", "--porcelain"], destino)
        if status.strip():
            raise BacklogJobError(
                f"o clone {destino} tem alteracoes nao commitadas; limpe antes "
                "de despachar outro item"
            )
        self._exec(["git", "fetch", "origin", "--prune"], destino)
        base = self._base_de(item)
        # `-B` recria o branch do zero a partir da base: se o item ja tinha
        # branch (retry), o resultado nao acumula commit de tentativa anterior.
        self._exec(["git", "checkout", "-B", branch, f"origin/{base}"], destino)
        return destino

    def _base_de(self, item: dict[str, Any]) -> str:
        """Branch base do projeto (``projeto.branch``) ou a global."""
        projeto = self.projeto_de(item)
        if projeto is not None and projeto.branch:
            return projeto.branch
        return self.cfg.base_branch

    def workspace_guard(self, destino: Path) -> None:
        """O clone nao pode cair dentro dos caminhos protegidos do pi."""
        alvo = destino.resolve()
        for proibido in self.pi_cfg.protected():
            if alvo == proibido or proibido in alvo.parents:
                raise BacklogJobError(
                    f"{alvo} esta em pi.protect; o deploy reseta esse clone"
                )

    # -------------------------------------------------------------------- pi
    def prompt(self, item: dict[str, Any], repo: str, branch: str) -> str:
        projeto = str(item.get("project") or "backlog")
        arquivo = str(item.get("page_id") or "").strip()
        origem = f"arquivo {arquivo}" if arquivo else "chat"
        contexto = str(item.get("context") or "").strip()
        texto = (
            f"Voce esta trabalhando no repositorio {repo}, no branch {branch} "
            f"(cwd atual).\n\n"
            f"Item do backlog do projeto '{projeto}' (origem: {origem}):\n"
            f"{item.get('title', '')}\n"
        )
        if contexto:
            texto += f"\nContexto do backlog:\n{contexto}\n"
        texto += (
            "\nImplemente esse item neste repositorio. Regras:\n"
            "- siga o AGENTS.md/README do repositorio e o estilo dele;\n"
            "- rode os testes e o lint relevantes antes de terminar;\n"
            "- nao faca commit, push nem abra PR (o orquestrador faz isso);\n"
            "- se o item for ambiguo demais, implemente o minimo defensavel e "
            "explique o que ficou de fora;\n"
            "- no texto final, diga em uma linha o que mudou e quais testes rodaram."
        )
        return self._limitar(texto)

    def prompt_pasta(
        self, item: dict[str, Any], projeto: Projeto, trabalho: Path, entrega: Path
    ) -> str:
        """Prompt de projeto ``pasta``: produzir arquivo, nao alterar codigo.

        A pasta de artefatos e criada antes e o pi sabe o caminho exato: e o que
        faz o entregavel existir como arquivo (o equivalente ao artifact do
        Duet) em vez de "texto no chat".
        """
        titulo = str(item.get("title") or "").strip()
        contexto = str(item.get("context") or "").strip()
        ferramenta = str(self.cfg.artifacts_tool or "").strip()
        descricao = getattr(projeto, "descricao", "") or ""
        texto = (
            "Voce esta trabalhando no projeto "
            f"'{projeto.nome}' ({projeto.tipo}/{projeto.executor}), na pasta "
            f"{trabalho} (cwd atual).\n\n"
            f"Tarefa do backlog:\n{titulo}\n"
        )
        if contexto:
            texto += f"\nContexto do backlog:\n{contexto}\n"
        if descricao:
            texto += f"\nSobre o projeto (do arquivo .md):\n{descricao}\n"
        texto += (
            f"\nEntregue o resultado como ARQUIVO em:\n{entrega}\n\n"
            "Regras:\n"
            "- o entregavel e o arquivo (imagem, video, documento, script, "
            "planilha); nao responda so com texto;\n"
            "- use os arquivos e a estrutura que ja existem na pasta do projeto "
            "como referencia de estilo;\n"
            f"- escreva os arquivos finais dentro de {entrega} (crie se preciso);\n"
        )
        if ferramenta:
            texto += (
                f"- se a ferramenta `{ferramenta}` estiver disponivel, use-a para "
                "o entregavel visual;\n"
            )
        texto += (
            "- nao use git, nao faca commit e nao mexa em nada fora dessas duas "
            "pastas;\n"
            "- no texto final, liste os arquivos criados (caminho completo) e "
            "resuma o que ficou pronto."
        )
        return self._limitar(texto)

    def _limitar(self, texto: str) -> str:
        limite = max(500, int(self.cfg.max_prompt_chars))
        if len(texto) > limite:
            return texto[:limite] + "\n\n[contexto truncado]"
        return texto

    def run_pi(self, item: dict[str, Any], destino: Path, repo: str, branch: str):
        try:
            resultado: PiResult = self._runner_do_item(item).run(
                self.prompt(item, repo, branch), destino
            )
        except PiError as exc:
            raise BacklogJobError(f"pi: {exc}") from exc
        except Exception as exc:  # runner quebrado nao pode virar stack no card
            raise BacklogJobError(f"pi: {exc}") from exc
        return resultado

    def run_pi_pasta(
        self,
        item: dict[str, Any],
        projeto: Projeto,
        trabalho: Path,
        entrega: Path,
        runner: Any,
    ) -> PiResult:
        try:
            return self._runner_do_item(item, base=runner).run(
                self.prompt_pasta(item, projeto, trabalho, entrega), trabalho
            )
        except PiError as exc:
            raise BacklogJobError(f"pi: {exc}") from exc
        except Exception as exc:
            raise BacklogJobError(f"pi: {exc}") from exc

    def thinking_of(self, item: dict[str, Any]) -> str:
        """Nivel de raciocinio do item (``""`` = nenhum, o do motor).

        O vocabulario e' o de ``agent.thinking``
        (``aya/config/models.py::THINKING_LEVELS``): a mesma coluna ``size`` do
        banco e o mesmo `[medio]` do `.md`. Valor fora da lista nao vira flag --
        a tag antiga do `.md` (`[chato]`) nao pode viajar como
        ``--thinking chato`` para o pi, que so' conhece os niveis dele.
        """
        return normalizar_thinking(str(item.get("size") or ""))

    def _runner_do_item(self, item: dict[str, Any], *, base: Any = None) -> Any:
        """Runner do pi com o ``--thinking`` do item (so' quando ele declara).

        O nivel e' por item, nao global: no mesmo projeto um item pede
        ``[alto]`` (escrever o ensaio) e outro ``[leve]`` (trocar o titulo). Sem
        nivel declarado o runner e' o do motor, entao ``[pi] extra_args``
        (``extra_args = ["--thinking", "high"]``) continua valendo e nao e'
        sobrescrito por um item que nao pediu nada.
        """
        runner = base if base is not None else self._pi
        nivel = self.thinking_of(item)
        if not nivel:
            return runner
        config = getattr(runner, "cfg", None)
        if not isinstance(config, PiConfig):
            return runner
        return PiRunner(
            config.model_copy(
                update={"extra_args": [*config.extra_args, "--thinking", nivel]}
            ),
            env=getattr(runner, "_env", None),
        )

    # ------------------------------------------------------- commit e push
    def commit_and_push(
        self, destino: Path, item: dict[str, Any], branch: str
    ) -> str:
        """Commita o que o pi mudou e empurra o branch. Devolve o resumo git."""
        alterado = self._exec(["git", "status", "--porcelain"], destino).strip()
        if not alterado:
            raise BacklogJobError("o pi terminou sem alterar nenhum arquivo")
        arquivos = len([linha for linha in alterado.splitlines() if linha.strip()])
        self._exec(["git", "add", "-A"], destino)
        titulo = str(item.get("title") or "item do backlog")
        mensagem = (
            f"{titulo}\n\n"
            f"Backlog #{item.get('id')} ({item.get('project') or 'chat'}).\n"
            "Implementado pelo pi via Aya."
        )
        self._exec(["git", "commit", "-m", mensagem], destino)
        self._exec(["git", "push", "--set-upstream", "origin", branch], destino)
        return f"{arquivos} arquivo(s) alterado(s), branch {branch}"

    # -------------------------------------------------------------------- PR
    def _origin_owner(self, destino: Path) -> str:
        try:
            url = self._exec(
                ["git", "remote", "get-url", "origin"], destino
            ).strip()
        except BacklogJobError:
            return ""
        # git@github.com:owner/repo.git | https://github.com/owner/repo.git
        casado = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$", url)
        return casado.group(1) if casado else ""

    def ensure_pr(
        self, destino: Path, item: dict[str, Any], repo: str, branch: str
    ) -> tuple[str, int]:
        """Cria (ou reaproveita) o PR do branch. Devolve ``(url, numero)``."""
        base = self._base_de(item)
        existente = self._exec(
            [
                self.cfg.gh_binary,
                "pr",
                "list",
                "--repo",
                repo,
                "--head",
                branch,
                "--state",
                "all",
                "--json",
                "url,number,state",
            ],
            destino,
            aceitar=(0, 1),  # 1 = repo sem PR, nao e falha fatal
        ).strip()
        numero = 0
        url = ""
        if existente:
            achado = _parse_pr(existente)
            if achado:
                url, numero = achado
        if url:
            return url, numero
        corpo = (
            f"Item do backlog **{item.get('project') or 'chat'}** "
            f"#{item.get('id')}.\n\n{item.get('title') or ''}\n\n"
            "Gerado pelo pi via Aya."
        )
        dono_origem = self._origin_owner(destino)
        alvo_head = f"{dono_origem}:{branch}" if dono_origem else branch
        url = self._exec(
            [
                self.cfg.gh_binary,
                "pr",
                "create",
                "--repo",
                repo,
                "--base",
                base,
                "--head",
                alvo_head,
                "--title",
                str(item.get("title") or "item do backlog")[:120],
                "--body",
                corpo,
            ],
            destino,
        ).strip()
        if not url:
            raise BacklogJobError("o gh nao devolveu a URL do PR")
        numero = _numero_do_pr(url)
        return url, numero

    # --------------------------------------------------------- executor pasta
    def execute_pasta(
        self, item: dict[str, Any], projeto: Projeto, resultado: BacklogResult
    ) -> BacklogResult:
        """Roda o pi na pasta do projeto e recolhe o entregavel.

        Duas entregas: ``escrever`` manda o pi gravar direto na pasta de
        artefatos do item; ``copiar`` deixa o pi gravar no projeto e a Aya
        copia o que ele criou/alterou (preservando a estrutura relativa).
        """
        trabalho = Path(str(projeto.pasta or "")).expanduser()
        if not trabalho.is_dir():
            raise BacklogJobError(
                f"a pasta do projeto '{projeto.nome}' nao existe: {trabalho} "
                "(ajuste `pasta` no projeto do backlog)"
            )
        entrega = pasta_de_artefatos(self.cfg, item, projeto)
        entrega.mkdir(parents=True, exist_ok=True)
        runner = self._runner_para(trabalho)
        antes = _foto(trabalho)
        pi = self.run_pi_pasta(item, projeto, trabalho, entrega, runner)
        if not pi.ok:
            raise BacklogJobError(pi.error or pi.text or "o pi falhou sem mensagem")
        if projeto.entrega == "copiar":
            self._recolher(trabalho, antes, entrega)
        arquivos = self._entregaveis(entrega)
        if not arquivos:
            raise BacklogJobError(
                "o pi terminou sem produzir arquivo em "
                f"{entrega} (o entregavel deste projeto e um arquivo)"
            )
        resultado.artifact = str(entrega)
        resultado.files = arquivos
        resultado.detail = (
            f"{len(arquivos)} arquivo(s) em {entrega}; executor pasta"
        )
        return resultado

    def _recolher(self, trabalho: Path, antes: dict[str, float], entrega: Path) -> int:
        """Copia para ``entrega`` o que o pi criou/alterou na pasta do projeto."""
        copiados = 0
        for caminho, mtime in _foto(trabalho).items():
            destino = Path(caminho)
            if destino.suffix.lower() not in _ARTEFATOS:
                continue
            if antes.get(caminho) == mtime:
                continue
            relativo = destino.relative_to(trabalho)
            alvo = entrega / relativo
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destino, alvo)
            copiados += 1
        logger.info("backlog: %d arquivo(s) recolhidos para %s", copiados, entrega)
        return copiados

    def _entregaveis(self, entrega: Path) -> list[str]:
        return sorted(
            str(caminho)
            for caminho in entrega.rglob("*")
            if caminho.is_file() and caminho.name != ".DS_Store"
        )

    # ---------------------------------------------------------------- execucao
    def execute(self, item: dict[str, Any]) -> BacklogResult:
        """Caminho completo do item. Falha vira ``BacklogResult(ok=False)``."""
        executor = self.executor_of(item)
        branch = ""
        if executor == "pr":
            prefixo = self.cfg.branch_prefix
            branch = branch_name(prefixo, int(item.get("id") or 0), item.get("title", ""))
        resultado = BacklogResult(
            ok=False, repo=self.repo_of(item) if executor == "pr" else "",
            branch=branch, executor=executor,
        )
        try:
            if not item.get("title"):
                raise BacklogJobError("item sem titulo")
            if executor == "manual":
                raise BacklogJobError(
                    "projeto manual: este item nao e despachado; feche quando "
                    "ficar pronto (o .md ganha `- [x]`)"
                )
            if executor == "pasta":
                projeto = self.projeto_de(item)
                if projeto is None:
                    raise BacklogJobError(
                        "executor pasta sem projeto declarado: defina "
                        "`[[backlog.projetos]]` com `pasta` para este nome"
                    )
                return self.execute_pasta(item, projeto, resultado)
            self._executar_pr(item, resultado, branch)
        except BacklogJobError as exc:
            resultado.error = str(exc)
        except Exception as exc:  # nunca derrubar o worker por um item
            logger.warning("backlog: falha inesperada no item: %s", exc, exc_info=True)
            resultado.error = f"falha inesperada: {exc}"
        return resultado

    def _executar_pr(
        self, item: dict[str, Any], resultado: BacklogResult, branch: str
    ) -> None:
        repo = resultado.repo
        if not repo:
            raise BacklogJobError(
                f"projeto '{item.get('project') or 'chat'}' sem repositorio: "
                "defina em [[backlog.projetos]] (repo) ou [backlog.repos] do "
                "config.toml -- o card do backlog pede o repo do projeto"
            )
        if shutil.which(self.cfg.gh_binary) is None:
            raise BacklogJobError(
                f"`{self.cfg.gh_binary}` nao encontrado: o backlog precisa do "
                "gh autenticado (gh auth login) no mini"
            )
        destino = self.prepare_clone(item, branch)
        pi = self.run_pi(item, destino, repo, branch)
        if not pi.ok:
            raise BacklogJobError(pi.error or pi.text or "o pi falhou sem mensagem")
        detalhe_git = self.commit_and_push(destino, item, branch)
        url, numero = self.ensure_pr(destino, item, repo, branch)
        resultado.ok = True
        resultado.text = pi.text
        resultado.pr_url = url
        resultado.pr_number = numero
        resultado.detail = f"{detalhe_git}; PR #{numero}" if numero else detalhe_git


def _parse_pr(json_texto: str) -> tuple[str, int] | None:
    import json

    try:
        dados = json.loads(json_texto)
    except ValueError:
        return None
    if isinstance(dados, list):
        dados = dados[0] if dados else {}
    if not isinstance(dados, dict):
        return None
    url = str(dados.get("url") or "").strip()
    if not url:
        return None
    try:
        numero = int(dados.get("number") or 0)
    except (TypeError, ValueError):
        numero = 0
    return url, numero


def _numero_do_pr(url: str) -> int:
    casado = re.search(r"/pull/(\d+)", url or "")
    return int(casado.group(1)) if casado else 0


def _mtime(caminho: Path) -> float:
    try:
        return caminho.stat().st_mtime
    except OSError:
        return time.time()


__all__ = [
    "BacklogJob",
    "BacklogJobError",
    "BacklogResult",
    "branch_name",
    "clone_dir",
    "pasta_de_artefatos",
    "slugify",
]
