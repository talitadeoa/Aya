"""Skills que a Aya aprende na conversa: playbooks em Markdown.

Diferente de ``aya/control/skills.py`` (descritores do codigo que ja existe, para
o painel), uma skill daqui e **conteudo que a pessoa ensinou**: um procedimento
com passos, salvo em disco, que a Aya consulta quando o pedido combina.

O arquivo e a fonte (uma skill por `.md`, com frontmatter), igual ao backlog:

* ``<skills.dir>/<slug>.md`` (padrao ``<AYA_DATA_DIR>/skills``);
* ``name``/``description``/``when`` no frontmatter alimentam o catalogo curto que
  entra no prompt; o corpo e o procedimento completo;
* o catalogo e lido por ``summaries()`` a cada turno, com cache por mtime, e o
  corpo so e carregado na hora (ferramenta ``ler_skill``).

Nada aqui executa codigo: uma skill e texto. Quem decide quando usar e o modelo,
a partir do catalogo; quem escreve e a ferramenta ``criar_skill``.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aya.secondbrain.frontmatter import (
    dump_frontmatter,
    extract_title,
    normalize_tags,
    parse_frontmatter,
)

if TYPE_CHECKING:
    from aya.config import Config

SUFFIX = ".md"
SLUG_MAX = 60
# Teto da descricao curta: e ela que aparece no prompt, nao o procedimento.
DESCRIPTION_MAX = 200
# Teto do catalogo no prompt (o resto continua existindo, so nao e listado).
CATALOG_MAX = 40
CATALOG_LINE_MAX = 160


class SkillError(RuntimeError):
    """Erro de skill com mensagem para a pessoa (nao e bug)."""


class SkillExists(SkillError):
    pass


class SkillNotFound(SkillError):
    pass


def slugify(value: str) -> str:
    """Slug do arquivo: sem acento, minusculo, so ``[a-z0-9-]``.

    O nome do arquivo vem do modelo, entao ele nunca vira caminho: qualquer
    coisa fora dessa faixa e descartada (nao existe ``../`` possivel).
    """
    texto = unicodedata.normalize("NFKD", str(value or ""))
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = re.sub(r"[^a-z0-9]+", "-", texto.casefold()).strip("-")
    return texto[:SLUG_MAX].strip("-")


@dataclass(frozen=True)
class SkillSummary:
    """O que vai para o prompt: nome, descricao e quando usar."""

    slug: str
    name: str
    description: str
    when: str = ""
    tags: tuple[str, ...] = ()

    def catalog_line(self) -> str:
        linha = f"- {self.name} (`{self.slug}`): {self.description}"
        if self.when:
            linha += f" — quando: {self.when}"
        if len(linha) > CATALOG_LINE_MAX:
            linha = linha[: CATALOG_LINE_MAX - 3].rstrip() + "..."
        return linha


@dataclass
class Skill:
    """Skill carregada do disco."""

    slug: str
    name: str
    description: str
    body: str
    when: str = ""
    tags: list[str] = field(default_factory=list)
    created: str = ""
    updated: str = ""
    path: Path = Path()

    def summary(self) -> SkillSummary:
        return SkillSummary(
            slug=self.slug,
            name=self.name,
            description=self.description,
            when=self.when,
            tags=tuple(self.tags),
        )

    def render(self) -> str:
        """Markdown pronto para a tela (sem frontmatter)."""
        linhas = [f"# {self.name}", ""]
        if self.description:
            linhas += [f"> {self.description}", ""]
        if self.when:
            linhas += [f"**Quando usar:** {self.when}", ""]
        if self.tags:
            linhas += [" ".join(f"`{tag}`" for tag in self.tags), ""]
        linhas.append(self.body.strip())
        return "\n".join(linhas).strip() + "\n"


def _strip_title(body: str, name: str) -> str:
    """Remove um H1 inicial: o titulo ja vem do frontmatter."""
    linhas = body.strip().splitlines()
    if linhas and linhas[0].lstrip().startswith("# "):
        titulo = linhas[0].lstrip()[2:].strip()
        # So remove se for o proprio titulo (ou parecido): um H1 de secao no
        # comeco do procedimento nao pode sumir.
        if titulo.casefold() == name.casefold():
            return "\n".join(linhas[1:]).strip()
    return body.strip()


def _first_line(body: str, limit: int = DESCRIPTION_MAX) -> str:
    for linha in body.splitlines():
        texto = linha.strip().lstrip("#>-* ").strip()
        if texto:
            return texto[:limit]
    return ""


class SkillStore:
    """Pasta de skills: lista, le, grava e apaga arquivos ``.md``."""

    def __init__(self, root: Path):
        self.root = Path(root).expanduser()
        # As ferramentas rodam em thread (``asyncio.to_thread``) enquanto o
        # prompt le o catalogo no loop: o lock protege o cache e as escritas.
        self._lock = threading.RLock()
        self._cache_key: tuple[tuple[str, float], ...] | None = None
        self._cache: list[SkillSummary] = []

    # ------------------------------------------------------------------ boot
    @classmethod
    def from_config(cls, cfg: Config) -> SkillStore | None:
        """Store do config, ou ``None`` quando as skills estao desligadas."""
        if not getattr(cfg.skills, "enabled", False):
            return None
        return cls(cfg.skills_path())

    # ----------------------------------------------------------------- paths
    def _paths(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return [path for path in self.root.glob(f"*{SUFFIX}") if path.is_file()]

    def _key(self) -> tuple[tuple[str, float], ...]:
        chaves: list[tuple[str, float]] = []
        for path in self._paths():
            try:
                chaves.append((str(path), path.stat().st_mtime))
            except OSError:
                continue
        return tuple(sorted(chaves))

    def path_for(self, name: str) -> Path:
        slug = slugify(name)
        if not slug:
            raise SkillError("nome da skill precisa ter letra ou numero")
        return self.root / f"{slug}{SUFFIX}"

    # ------------------------------------------------------------------ read
    def summaries(self, limit: int = CATALOG_MAX) -> list[SkillSummary]:
        """Catalogo curto (nome + descricao) para o prompt, em cache por mtime.

        ``limit <= 0`` devolve todas: quem quer nenhuma nao chama o metodo.
        """
        with self._lock:
            chave = self._key()
            if chave != self._cache_key:
                itens: list[SkillSummary] = []
                for path in self._paths():
                    try:
                        itens.append(self._read(path).summary())
                    except (OSError, SkillError):
                        continue
                itens.sort(key=lambda item: item.name.casefold())
                self._cache = itens
                self._cache_key = chave
            return self._cache[:limit] if limit > 0 else list(self._cache)

    def all(self) -> list[Skill]:
        """Skills completas, por nome (a tela de comandos usa isto).

        O nome e ``all`` (e nao ``list``) porque um metodo ``list`` no escopo da
        classe sombreia o tipo ``list`` nas anotacoes do proprio arquivo.
        """
        itens: list[Skill] = []
        for path in self._paths():
            try:
                itens.append(self._read(path))
            except (OSError, SkillError):
                continue
        itens.sort(key=lambda item: item.name.casefold())
        return itens

    def get(self, name: str) -> Skill:
        """Skill por slug, nome ou nome sem acento."""
        pedido = str(name or "").strip().strip("[]")
        if not pedido:
            raise SkillNotFound("informe o nome da skill")
        slug = slugify(pedido)
        direto = self.root / f"{slug}{SUFFIX}"
        if slug and direto.is_file():
            return self._read(direto)
        alvo = unicodedata.normalize("NFKD", pedido).casefold()
        alvo = "".join(ch for ch in alvo if not unicodedata.combining(ch)).strip()
        for path in self._paths():
            try:
                skill = self._read(path)
            except (OSError, SkillError):
                continue
            nomes = {skill.slug.casefold(), skill.name.casefold(), path.stem.casefold()}
            if alvo in nomes:
                return skill
        raise SkillNotFound(f"skill nao encontrada: {name}")

    def _read(self, path: Path) -> Skill:
        texto = path.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_frontmatter(texto)
        name = str(meta.get("name") or "").strip() or extract_title(meta, body, path.name)
        description = str(meta.get("description") or "").strip() or _first_line(body)
        return Skill(
            slug=path.stem,
            name=name,
            description=description,
            body=body.strip(),
            when=str(meta.get("when") or "").strip(),
            tags=normalize_tags(meta),
            created=str(meta.get("created") or ""),
            updated=str(meta.get("updated") or ""),
            path=path,
        )

    # ----------------------------------------------------------------- write
    def save(
        self,
        name: str,
        body: str,
        description: str = "",
        when: str = "",
        tags: list[str] | tuple[str, ...] | None = None,
        overwrite: bool = False,
    ) -> Skill:
        """Cria (ou atualiza, com ``overwrite``) o arquivo da skill."""
        limpo = re.sub(r"\s+", " ", str(name or "")).strip()
        if not limpo:
            raise SkillError("nome da skill vazio")
        conteudo = _strip_title(str(body or ""), limpo)
        if not conteudo:
            raise SkillError(
                "conteudo da skill vazio: descreva o passo a passo do que foi feito"
            )
        target = self.path_for(limpo)
        existe = target.is_file()
        if existe and not overwrite:
            raise SkillExists(
                f"ja existe uma skill com esse nome ({target.stem}); "
                "use nome diferente ou overwrite=true para substituir"
            )
        agora = datetime.now().astimezone().isoformat(timespec="seconds")
        criado = agora
        if existe:
            try:
                meta_antigo, _ = parse_frontmatter(
                    target.read_text(encoding="utf-8", errors="replace")
                )
                criado = str(meta_antigo.get("created") or agora)
            except OSError:
                pass
        descricao = re.sub(r"\s+", " ", str(description or "")).strip()
        if not descricao:
            descricao = _first_line(conteudo)
        descricao = descricao[:DESCRIPTION_MAX]
        meta: dict[str, Any] = {
            "name": limpo,
            "description": descricao,
            "created": criado,
            "updated": agora,
            "source": "aya",
        }
        if when.strip():
            meta["when"] = re.sub(r"\s+", " ", when).strip()[:DESCRIPTION_MAX]
        lista_tags = [str(tag).lstrip("#").strip() for tag in (tags or []) if str(tag).strip()]
        if lista_tags:
            meta["tags"] = lista_tags
        self.root.mkdir(parents=True, exist_ok=True)
        texto = dump_frontmatter(meta) + "\n" + conteudo.strip() + "\n"
        tmp = target.with_name(target.name + ".aya-tmp")
        tmp.write_text(texto, encoding="utf-8")
        tmp.replace(target)
        with self._lock:
            self._cache_key = None
        return self._read(target)

    def delete(self, name: str) -> Path:
        """Apaga o arquivo da skill (sem lixeira: o conteudo e recriavel)."""
        skill = self.get(name)
        skill.path.unlink(missing_ok=True)
        with self._lock:
            self._cache_key = None
        return skill.path


def presentation(skill: Skill) -> str:
    """Texto que a ferramenta devolve ao modelo depois de salvar.

    O modelo nao repassa este bloco cru: a ultima linha manda ele apresentar a
    skill na conversa (nome, quando usar e passos).
    """
    return (
        f"Skill salva: **{skill.name}** (`{skill.slug}`) em {skill.path}\n\n"
        "---\n\n"
        f"{skill.render()}\n"
        "---\n\n"
        "[Apresente a skill para a pessoa agora: diga o nome, quando ela deve "
        "usar e resuma os passos. Pergunte se ela quer ajustar algum passo.]"
    )


__all__ = [
    "CATALOG_MAX",
    "DESCRIPTION_MAX",
    "SLUG_MAX",
    "SUFFIX",
    "Skill",
    "SkillError",
    "SkillExists",
    "SkillNotFound",
    "SkillStore",
    "SkillSummary",
    "presentation",
    "slugify",
]
