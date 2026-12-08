"""RAG do repo para agents: indice FTS5 de simbolos Python e secoes de doc.

O `SecondBrainIndex` (`aya/secondbrain/index.py`) indexa notas `.md` e nao entra
no codigo. Este script e o indice de *desenvolvimento*, para quem escreve a
Aya: chunk por simbolo (AST) e por secao de Markdown, busca lexical com tier +
bm25, offline e sem dependencia nova.

Todo agent consegue usar so com bash -- nao precisa de MCP nem servidor:

    python scripts/rag.py indexar                 # incrementa (so o que mudou)
    python scripts/rag.py indexar --total         # reconstroi do zero
    python scripts/rag.py buscar "claim_meta"
    python scripts/rag.py buscar "permissao telegram" --tipo teste -n 3
    python scripts/rag.py buscar "doutrina" --tipo doc
    python scripts/rag.py buscar "briefing" --full   # com o trecho do corpo
    python scripts/rag.py arquivo aya/control/briefing.py
    python scripts/rag.py mapa
    python scripts/rag.py status

O banco fica em `<raiz>/.aya/rag.db` (ignorado pelo git). O indice e derivado:
apagar o arquivo e rodar `indexar --total` devolve o mesmo resultado. `--raiz`
aponta outro repo (ex.: `--raiz ~/GitHub/aya-perfil`): o pacote e' descoberto
pela pasta de nivel superior com `*.py`, e o banco e' local a essa raiz.

Como a nota e calculada: a consulta e' primeiro `AND` (todos os termos), com
`OR` como reserva; depois vem o tier e, dentro dele, o `bm25` do FTS5 com peso
por coluna (simbolo 12, titulo 4, tags 1.5, corpo 1). O tier e' **onde casou**
-- metade dos termos no titulo/nome vale 0, metade no corpo vale 3 -- e so'
entao o tipo (codigo > doc > teste). Chunk curto nao vence por ser curto; um
titulo de secao que cobre a pergunta vence o codigo que so' a cita no corpo.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BANCO = RAIZ / ".aya" / "rag.db"
ESQUEMA = 1

CODIGO = ("aya", "scripts")
TESTES = ("tests",)
IGNORAR_DIR = {
    "__pycache__", ".venv", ".git", "node_modules", ".mypy_cache",
    ".ruff_cache", ".pytest_cache", ".aya", "data", "dist", "build",
}
DOCS = ("AGENTS.md", "README.md", "docs")


@dataclass(frozen=True)
class Corpus:
    """O que o indice varre. `aya` e `scripts/` tem nomes fixos; o resto e'
    convencao -- um repo de perfil tambem tem um pacote e uma pasta de testes.

    Fora do motor, os caminhos sao descobertos: qualquer pasta de nivel superior
    que tenha `*.py` vira codigo, `tests/` continua sendo teste, e os `.md` da
    raiz/doc viram doc. Assim `--raiz ~/GitHub/aya-perfil` funciona sem
    configurar nada, e `--corpus` cobre o resto.
    """

    raiz: Path
    codigo: tuple[str, ...] = CODIGO
    testes: tuple[str, ...] = TESTES
    docs: tuple[str, ...] = DOCS

    @classmethod
    def descobrir(cls, raiz: Path) -> Corpus:
        raiz = raiz.expanduser().resolve()
        codigo = [p for p in CODIGO if (raiz / p).is_dir()]
        for filho in sorted(raiz.iterdir()):
            if (
                filho.is_dir()
                and filho.name not in IGNORAR_DIR
                and filho.name not in TESTES
                and not filho.name.startswith(".")
                and any(filho.rglob("*.py"))
            ):
                codigo.append(filho.name)
        docs = [
            p for p in DOCS
            if (raiz / p).exists()
        ] or [p.name for p in sorted(raiz.glob("*.md"))]
        return cls(raiz, tuple(codigo), TESTES, tuple(docs))

    def banco(self) -> Path:
        return self.raiz / ".aya" / "rag.db"


# Pesos das colunas do FTS, na ordem em que foram declaradas (`id` nao conta:
# e UNINDEXED). Nome de simbolo ranqueia acima de tudo dentro do tier.
_COLUNAS_FTS = "4.0, 12.0, 1.0, 1.5"  # titulo, simbolo, texto, tags
_LEGENDA = {"codigo": "codigo", "teste": "teste", "doc": "doc"}
_RECURSOS = {"codigo": "codigo", "teste": "teste", "doc": "docs"}

_CORPO_MAX = 4000
_RESUMO_MAX = 200


@dataclass(frozen=True)
class Chunk:
    tipo: str  # codigo | teste | doc
    classe: str  # assinatura | corpo | modulo | secao
    rel: str
    titulo: str
    linha: int
    texto: str
    simbolo: str = ""
    resumo: str = ""
    tags: str = ""


# ------------------------------------------------------------------ conexao


def _conectar(caminho: Path) -> sqlite3.Connection:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(caminho))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _garantir_esquema(conn)
    return conn


def _garantir_esquema(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS arquivos (
                rel TEXT PRIMARY KEY,
                tipo TEXT NOT NULL,
                hash TEXT NOT NULL,
                linhas INTEGER NOT NULL,
                indexado_em TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL,
                classe TEXT NOT NULL,
                rel TEXT NOT NULL,
                titulo TEXT NOT NULL,
                linha INTEGER NOT NULL,
                texto TEXT NOT NULL,
                simbolo TEXT NOT NULL DEFAULT '',
                resumo TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_rel ON chunks(rel)")
        # `id` UNINDEXED: o join com `chunks` ja carrega o que a busca precisa.
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                id UNINDEXED,
                titulo,
                simbolo,
                texto,
                tags,
                tokenize='unicode61 remove_diacritics 2'
            )
            """
        )
        conn.execute(
            "INSERT INTO meta (chave, valor) VALUES ('esquema', ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (str(ESQUEMA),),
        )


def _meta_ler(conn: sqlite3.Connection, chave: str) -> str:
    row = conn.execute("SELECT valor FROM meta WHERE chave = ?", (chave,)).fetchone()
    return row["valor"] if row else ""


# ---------------------------------------------------------------- colheita


TipoSimbolo = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


@dataclass(frozen=True)
class Simbolo:
    nome: str
    node: TipoSimbolo
    titulo: str


def _simbolos(arvore: ast.Module) -> list[Simbolo]:
    """Classes e funcoes (inclusive metodos), com nome qualificado."""
    encontrados: list[Simbolo] = []

    def visitar(node: ast.AST, prefixo: str) -> None:
        for filho in ast.iter_child_nodes(node):
            if isinstance(filho, ast.ClassDef):
                nome = f"{prefixo}{filho.name}"
                encontrados.append(Simbolo(nome, filho, f"class {nome}"))
                visitar(filho, f"{nome}.")
            elif isinstance(filho, ast.FunctionDef | ast.AsyncFunctionDef):
                nome = f"{prefixo}{filho.name}"
                encontrados.append(Simbolo(nome, filho, _assinatura(filho)))
                visitar(filho, f"{nome}.")
            else:
                visitar(filho, prefixo)

    visitar(arvore, "")
    return encontrados


def _assinatura(node: TipoSimbolo) -> str:
    """A linha `def`/`class` sem o corpo: o que o agent le primeiro."""
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(base) for base in node.bases)
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    prefixo = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    retorno = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{prefixo} {node.name}({ast.unparse(node.args)}){retorno}"


def _resumo(texto: str, limite: int = _RESUMO_MAX) -> str:
    linha = re.sub(r"\s+", " ", texto or "").strip()
    return linha[:limite].rstrip() + "..." if len(linha) > limite else linha


def _truncar(texto: str, limite: int = _CORPO_MAX) -> str:
    return texto if len(texto) <= limite else texto[:limite].rstrip() + "\n..."


def _texto_do_node(origem: str, node: ast.AST) -> str:
    inicio = max(getattr(node, "lineno", 1) - 1, 0)
    fim = getattr(node, "end_lineno", None) or inicio + 1
    return "\n".join(origem.splitlines()[inicio:fim])


def _chunks_do_arquivo(arquivo: Path, rel: str, tipo: str) -> list[Chunk]:
    try:
        origem = arquivo.read_text(encoding="utf-8", errors="replace")
        arvore = ast.parse(origem)
    except (OSError, SyntaxError, ValueError):
        return _chunks_textuais(arquivo, rel, tipo)
    simbolos = _simbolos(arvore)
    modulo = Path(rel).stem
    tokens = f"{rel} {modulo} {' '.join(_tokens(modulo))}"
    chunks: list[Chunk] = []
    doc_modulo = ast.get_docstring(arvore, clean=True) or ""
    if doc_modulo.strip():
        chunks.append(
            Chunk(tipo, "modulo", rel, modulo, 1, doc_modulo,
                  resumo=_resumo(doc_modulo), tags=tokens)
        )
    for simbolo in simbolos:
        corpo = _texto_do_node(origem, simbolo.node)
        doc = ast.get_docstring(simbolo.node, clean=True) or ""
        resumo = _resumo(doc) or _resumo(corpo)
        linha = max(getattr(simbolo.node, "lineno", 1), 1)
        assinatura = _assinatura(simbolo.node)
        chunks.append(
            Chunk(tipo, "assinatura", rel, simbolo.titulo, linha,
                  f"{assinatura}\n{_resumo(doc, 400)}".strip(),
                  simbolo=simbolo.nome, resumo=resumo, tags=tokens)
        )
        chunks.append(
            Chunk(tipo, "corpo", rel, simbolo.titulo, linha, _truncar(corpo),
                  simbolo=simbolo.nome, resumo=resumo, tags=tokens)
        )
    return chunks


def _chunks_textuais(arquivo: Path, rel: str, tipo: str) -> list[Chunk]:
    """Arquivo que nao parseia (fixture quebrada de proposito): entra textual."""
    try:
        origem = arquivo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [Chunk(tipo, "corpo", rel, Path(rel).stem, 1, _truncar(origem),
                  resumo=_resumo(origem), tags=rel)]


# Cabecalho ATX (`## Titulo`), pulando o que esta dentro de bloco ```.
_CABECALHO = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SECOES_GENERICAS = {"introducao", "introdução", "conteudo", "conteúdo"}


def _chunks_de_doc(arquivo: Path, rel: str) -> list[Chunk]:
    """Um chunk por secao de Markdown: `AGENTS.md` inteiro nao cabe no resultado.

    Bloco de codigo nao abre secao (o `#` de shell nao e cabecalho), mas o
    conteudo dele fica no texto da secao -- e onde moram os comandos.
    """
    try:
        origem = arquivo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    modulo = arquivo.stem
    tags = f"{rel} {modulo} {' '.join(_tokens(modulo))}"
    pai = ""
    secao = ""  # titulo atual, com o pai ("Comandos > Testes")
    buffer: list[str] = []
    inicio = 1
    chunks: list[Chunk] = []

    def fechar() -> None:
        texto = "\n".join(buffer).strip()
        if texto:
            chunks.append(
                Chunk("doc", "secao", rel, secao or modulo, inicio, _truncar(texto),
                      resumo=_resumo(texto), tags=tags)
            )

    dentro_de_bloco = False
    for numero, linha in enumerate(origem.splitlines(), start=1):
        if linha.lstrip().startswith("```"):
            dentro_de_bloco = not dentro_de_bloco
        cabecalho = None if dentro_de_bloco else _CABECALHO.match(linha)
        if cabecalho:
            fechar()
            nivel = len(cabecalho.group(1))
            titulo = cabecalho.group(2).strip()
            if nivel == 1:
                pai = ""
                secao = titulo
            elif nivel == 2:
                pai = titulo
                secao = titulo
            else:
                secao = f"{pai} > {titulo}" if pai else titulo
            buffer = [linha]
            inicio = numero
        else:
            buffer.append(linha)
    fechar()
    return chunks if chunks else _chunks_textuais(arquivo, rel, "doc")


def _arquivos_da_raiz(corpus: Corpus) -> list[Path]:
    raiz = corpus.raiz
    arquivos: list[Path] = []
    for nome in corpus.codigo + corpus.testes:
        base = raiz / nome
        if base.is_dir():
            arquivos.extend(
                arquivo
                for arquivo in base.rglob("*.py")
                if arquivo.is_file() and not (set(arquivo.parts) & IGNORAR_DIR)
            )
    docs: list[Path] = []
    for nome in corpus.docs:
        alvo = raiz / nome
        if alvo.is_file():
            docs.append(alvo)
        elif alvo.is_dir():
            docs.extend(alvo.rglob("*.md"))
    arquivos.extend(arquivo for arquivo in docs if arquivo.is_file())
    return sorted(set(arquivos))


def _tipo_do_rel(corpus: Corpus, rel: str) -> str:
    partes = Path(rel).parts
    if partes and partes[0] in corpus.testes:
        return "teste"
    if rel in corpus.docs or any(rel.startswith(f"{doc}/") for doc in corpus.docs):
        return "doc"
    return "codigo"


# ------------------------------------------------------------------ escrita


def _hash(arquivo: Path) -> str:
    return hashlib.sha1(arquivo.read_bytes()).hexdigest()


def _remover_rel(conn: sqlite3.Connection, rel: str) -> None:
    conn.execute(
        "DELETE FROM chunks_fts WHERE id IN (SELECT id FROM chunks WHERE rel = ?)", (rel,)
    )
    conn.execute("DELETE FROM chunks WHERE rel = ?", (rel,))


def _inserir(conn: sqlite3.Connection, chunk: Chunk) -> None:
    # O FTS recebe o nome qualificado no campo `simbolo`: buscar `claim_meta`
    # acha `Scheduler.claim_meta`, e o titulo (assinatura ou modulo) da o resto.
    qualificado = f"{chunk.simbolo} {chunk.titulo}" if chunk.simbolo else chunk.titulo
    cursor = conn.execute(
        "INSERT INTO chunks (tipo, classe, rel, titulo, linha, texto, simbolo, resumo, "
        "tags) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (chunk.tipo, chunk.classe, chunk.rel, chunk.titulo, chunk.linha, chunk.texto,
         chunk.simbolo, chunk.resumo, chunk.tags),
    )
    conn.execute(
        "INSERT INTO chunks_fts (id, titulo, simbolo, texto, tags) VALUES (?, ?, ?, ?, ?)",
        (cursor.lastrowid, chunk.titulo, qualificado, chunk.texto, chunk.tags),
    )


def _indexar_arquivo(conn: sqlite3.Connection, corpus: Corpus, arquivo: Path,
                     agora: str) -> str:
    """'novo' | 'atualizado' | 'igual'; indexa e devolve o que aconteceu."""
    rel = arquivo.relative_to(corpus.raiz).as_posix()
    digest = _hash(arquivo)
    row = conn.execute("SELECT hash FROM arquivos WHERE rel = ?", (rel,)).fetchone()
    if row and row["hash"] == digest:
        return "igual"
    try:
        linhas = len(arquivo.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return "igual"
    tipo = _tipo_do_rel(corpus, rel)
    if arquivo.suffix == ".md":
        chunks = _chunks_de_doc(arquivo, rel)
    elif arquivo.suffix == ".py":
        chunks = _chunks_do_arquivo(arquivo, rel, tipo)
    else:
        chunks = []
    with conn:
        _remover_rel(conn, rel)
        for chunk in chunks:
            _inserir(conn, chunk)
        conn.execute(
            "INSERT INTO arquivos (rel, tipo, hash, linhas, indexado_em) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(rel) DO UPDATE SET tipo=excluded.tipo, hash=excluded.hash, "
            "linhas=excluded.linhas, indexado_em=excluded.indexado_em",
            (rel, tipo, digest, linhas, agora),
        )
    return "atualizado" if row else "novo"


def indexar(corpus: Corpus | Path | None = None, total: bool = False,
            conn: sqlite3.Connection | None = None) -> dict:
    if not isinstance(corpus, Corpus):
        corpus = Corpus.descobrir(corpus or RAIZ)
    conn = conn or _conectar(corpus.banco())
    agora = datetime.now(UTC).isoformat(timespec="seconds")
    if total:
        with conn:
            conn.execute("DELETE FROM chunks")
            conn.execute("DELETE FROM chunks_fts")
            conn.execute("DELETE FROM arquivos")
    contagem = {"novo": 0, "atualizado": 0, "igual": 0}
    vistos: set[str] = set()
    for arquivo in _arquivos_da_raiz(corpus):
        try:
            rel = arquivo.relative_to(corpus.raiz).as_posix()
        except ValueError:
            continue
        vistos.add(rel)
        contagem[_indexar_arquivo(conn, corpus, arquivo, agora)] += 1
    removidos = _remover_orfaos(conn, vistos)
    with conn:
        conn.execute(
            "INSERT INTO meta (chave, valor) VALUES ('ultima_indexacao', ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (agora,),
        )
    return {
        "novos": contagem["novo"],
        "atualizados": contagem["atualizado"],
        "iguais": contagem["igual"],
        "removidos": removidos,
        "chunks": _contar(conn, "chunks"),
        "arquivos": len(vistos),
    }


def _remover_orfaos(conn: sqlite3.Connection, vistos: set[str]) -> int:
    orfaos = [row["rel"] for row in conn.execute("SELECT rel FROM arquivos").fetchall()]
    removidos = 0
    with conn:
        for rel in orfaos:
            if rel not in vistos:
                _remover_rel(conn, rel)
                conn.execute("DELETE FROM arquivos WHERE rel = ?", (rel,))
                removidos += 1
    return removidos


def _contar(conn: sqlite3.Connection, tabela: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0])


# ------------------------------------------------------------------- busca


def _tokens(consulta: str) -> list[str]:
    """Palavras da consulta, com `claim_meta` e `AgentSession` separados."""
    vistos: set[str] = set()
    tokens: list[str] = []
    for bruto in re.findall(r"\w+", consulta, flags=re.UNICODE):
        for parte in re.split(r"_|(?<=[a-z0-9])(?=[A-Z])", bruto):
            chave = parte.casefold()
            if len(chave) >= 2 and chave not in vistos:
                vistos.add(chave)
                tokens.append(parte)
    return tokens


def _tier(tipo: str, classe: str, simbolo: str, titulo: str, texto: str,
          tokens: list[str]) -> int:
    """Onde o termo casou define o tier; o bm25 so' ordena dentro dele.

    O bm25 premia chunk curto, o que faria um teste de 5 linhas vencer o codigo
    que ele testa. A prioridade e' **onde casou** -- nome/titulo antes do corpo
    --, e so' depois o tipo (codigo > doc > teste). Cobertura conta: um titulo
    que casa metade da consulta vence o corpo que casa uma palavra solta.
    """
    alvo = f"{simbolo} {titulo}".casefold()
    corpo = (texto or "").casefold()
    no_titulo = sum(1 for token in tokens if token.casefold() in alvo)
    no_corpo = sum(1 for token in tokens if token.casefold() in corpo)
    # Metade para cima: 3 tokens exigem 2 no titulo, nao 1 (uma palavra solta
    # no nome nao e' o assunto da pergunta).
    corte = max(1, (len(tokens) + 1) // 2)
    if no_titulo >= corte:
        local = 0
    elif no_corpo >= corte:
        local = 3
    elif no_titulo or no_corpo:
        # Casou metade ou menos: entra, mas depois de quem cobre a consulta.
        local = 5
    else:
        # Casou so' pelas tags (caminho/modulo): importa, mas depois do corpo.
        local = 7
    return local * 10 + {"codigo": 0, "doc": 1, "teste": 2}.get(tipo, 3)


def _consultar(conn: sqlite3.Connection, match: str, filtro: str,
               parametros: list[object], limite: int) -> list[dict]:
    sql = f"""
        SELECT c.tipo, c.classe, c.rel, c.titulo, c.linha, c.texto, c.simbolo, c.resumo,
               bm25(chunks_fts, {_COLUNAS_FTS}) AS bruto
        FROM chunks_fts
        JOIN chunks c ON c.id = chunks_fts.id
        WHERE chunks_fts MATCH ?{filtro}
        ORDER BY bruto ASC
        LIMIT ?
    """
    return [dict(row) for row in conn.execute(sql, [match, *parametros, limite]).fetchall()]


def _abrir(corpus: Corpus | None = None) -> sqlite3.Connection:
    return _conectar((corpus or Corpus.descobrir(RAIZ)).banco())


def buscar(
    consulta: str,
    *,
    limite: int = 8,
    tipo: str = "",
    preferir_corpo: bool = False,
    conn: sqlite3.Connection | None = None,
) -> list[dict]:
    conn = conn or _abrir()
    tokens = _tokens(consulta)
    if not tokens:
        return []
    # AND primeiro: quem casa todos os termos e' o resultado que a pessoa
    # procura. So' se faltar (ou faltar doc) cai para OR -- uma consulta em
    # linguagem natural ("onde fica a doutrina") nao pode sumir por ter uma
    # palavra que nao existe no codigo.
    termos = sorted(set(tokens), key=lambda token: token.casefold())
    and_match = " AND ".join(f'"{token}"' for token in termos)
    or_match = " OR ".join(f'"{token}"' for token in termos)
    filtro = ""
    parametros: list[object] = []
    if tipo in _RECURSOS:
        filtro = " AND c.tipo = ?"
        parametros.append(tipo)
    hits = _consultar(conn, and_match, filtro, parametros, 200)
    if len(hits) < limite:
        vistos = {(hit["rel"], hit["linha"]) for hit in hits}
        for hit in _consultar(conn, or_match, filtro, parametros, 200):
            if (hit["rel"], hit["linha"]) not in vistos:
                hits.append(hit)
    for hit in hits:
        hit["_tier"] = _tier(hit["tipo"], hit["classe"], hit["simbolo"],
                             hit["titulo"], hit["texto"], tokens)
    hits.sort(key=lambda hit: (hit["_tier"], hit["bruto"]))
    return _deduplicar(hits, limite, preferir_corpo)


def _ordenar(hits: list[dict], tokens: list[str], limite: int) -> list[dict]:
    for hit in hits:
        hit["_tier"] = _tier(hit["tipo"], hit["classe"], hit["simbolo"],
                             hit["titulo"], hit["texto"], tokens)
    hits.sort(key=lambda hit: (hit["_tier"], hit["bruto"]))
    return hits[:limite]


def _deduplicar(hits: list[dict], limite: int, preferir_corpo: bool) -> list[dict]:
    """Uma entrada por simbolo: assinatura e corpo tem o mesmo `rel:linha`."""
    escolhidos: dict[tuple[str, int, str], dict] = {}
    for hit in hits:
        chave = (hit["rel"], hit["linha"], hit["simbolo"])
        atual = escolhidos.get(chave)
        if atual is None:
            escolhidos[chave] = hit
        elif preferir_corpo and atual["classe"] != "corpo" and hit["classe"] == "corpo":
            escolhidos[chave] = hit
    resultado: list[dict] = []
    for hit in escolhidos.values():
        hit.pop("_tier", None)
        hit.pop("bruto", None)
        resultado.append(hit)
    return resultado[:limite]


def arquivo(rel: str, conn: sqlite3.Connection | None = None) -> dict:
    conn = conn or _abrir()
    alvo = rel.strip().removeprefix("./")
    candidatos = [alvo, f"aya/{alvo}", f"tests/{alvo}", f"scripts/{alvo}"]
    row = None
    for candidato in candidatos:
        row = conn.execute("SELECT * FROM arquivos WHERE rel = ?", (candidato,)).fetchone()
        if row:
            break
    if not row:
        row = conn.execute(
            "SELECT * FROM arquivos WHERE rel = ? OR rel LIKE ? ORDER BY linhas ASC LIMIT 1",
            (alvo, f"%/{alvo}"),
        ).fetchone()
    if not row:
        return {"rel": rel, "encontrado": False, "chunks": []}
    chunks = conn.execute(
        "SELECT classe, titulo, linha, simbolo, resumo FROM chunks "
        "WHERE rel = ? ORDER BY linha ASC, id ASC",
        (row["rel"],),
    ).fetchall()
    return {
        "rel": row["rel"],
        "tipo": row["tipo"],
        "linhas": row["linhas"],
        "indexado_em": row["indexado_em"],
        "encontrado": True,
        "chunks": [dict(chunk) for chunk in chunks],
    }


def mapa(conn: sqlite3.Connection | None = None) -> str:
    conn = conn or _abrir()
    linhas = conn.execute(
        "SELECT a.rel, a.tipo, a.linhas, COUNT(c.id) AS itens FROM arquivos a "
        "LEFT JOIN chunks c ON c.rel = a.rel AND c.classe IN ('assinatura', 'secao') "
        "GROUP BY a.rel ORDER BY a.tipo ASC, a.linhas DESC"
    ).fetchall()
    partes: list[str] = []
    for tipo, titulo, unidade in (
        ("codigo", "CODIGO", "simbolos"),
        ("teste", "TESTES", "testes"),
        ("doc", "DOCS", "secoes"),
    ):
        grupo = [row for row in linhas if row["tipo"] == tipo]
        if not grupo:
            continue
        partes.append(f"## {titulo} ({len(grupo)} arquivos)")
        partes.extend(
            f"- `{row['rel']}` ({row['linhas']} linhas, {row['itens']} {unidade})"
            for row in grupo
        )
        partes.append("")
    if not linhas:
        partes.insert(0, "(indice vazio: rode `python scripts/rag.py indexar`)\n")
    return "\n".join(partes)


# ----------------------------------------------------------------- formato


def formatar_hits(hits: list[dict], texto_completo: bool = False) -> str:
    if not hits:
        return "(nada encontrado: tente menos palavras; se o codigo mudou, rode `indexar`)"
    blocos: list[str] = []
    for hit in hits:
        origem = f"[{_LEGENDA.get(hit['tipo'], hit['tipo'])}] `{hit['rel']}:{hit['linha']}`"
        if hit["simbolo"]:
            origem += f" — `{hit['simbolo']}`"
        bloco = f"{origem}\n  {hit['resumo']}" if hit["resumo"] else origem
        if texto_completo and hit["classe"] != "assinatura":
            corpo = re.sub(r"\n{3,}", "\n\n", hit["texto"]).strip()
            if len(corpo) > 900:
                corpo = corpo[:900].rstrip() + "..."
            bloco += f"\n\n{corpo}"
        elif texto_completo:
            bloco += f"\n  {hit['titulo']}"
        blocos.append(bloco)
    return "\n\n".join(blocos)


# --------------------------------------------------------------------- CLI


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rag", description="RAG do repo: indice de simbolos Python para agents."
    )
    # `--raiz` no pai vale para qualquer subcomando: o indice de um repo e'
    # outro banco (`.aya/rag.db` dentro da raiz), e o perfil usa o mesmo script.
    parser.add_argument(
        "--raiz", default="",
        help="repo a indexar (padrao: o de scripts/rag.py). O banco fica em <raiz>/.aya",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    indexar_p = sub.add_parser("indexar", help="atualiza o indice (so o que mudou)")
    indexar_p.add_argument("--total", action="store_true", help="reconstroi do zero")
    indexar_p.add_argument(
        "--quiet", "-q", action="store_true",
        help="sem saida quando nada mudou (para hook de sessao)",
    )

    buscar_p = sub.add_parser("buscar", help="busca simbolos, assinaturas e corpos")
    buscar_p.add_argument("consulta", nargs="+", help="termos (AND, OR como reserva)")
    buscar_p.add_argument("-n", "--limite", type=int, default=8)
    buscar_p.add_argument("--tipo", choices=("codigo", "teste", "doc"), default="",
                          help="so codigo, so testes ou so docs")
    buscar_p.add_argument("--full", action="store_true", help="inclui o trecho do corpo")
    buscar_p.add_argument("--json", action="store_true", help="saida estruturada")

    mapa_p = sub.add_parser("mapa", help="modulos, tamanhos e contagem de simbolos")
    mapa_p.add_argument("--json", action="store_true", help="saida estruturada")

    arquivo_p = sub.add_parser("arquivo", help="simbolos de um arquivo do repo")
    arquivo_p.add_argument("caminho", help="ex.: aya/control/briefing.py")

    sub.add_parser("status", help="estado do indice")
    return parser


def _cmd_arquivo(caminho: str, conn: sqlite3.Connection) -> int:
    info = arquivo(caminho, conn=conn)
    if not info["encontrado"]:
        print(f"(arquivo nao indexado: {info['rel']})", file=sys.stderr)
        return 1
    print(f"{info['rel']} ({info['linhas']} linhas, indexado em {info['indexado_em']})")
    for chunk in info["chunks"]:
        simbolo = f" `{chunk['simbolo']}`" if chunk["simbolo"] else ""
        resumo = f" — {chunk['resumo']}" if chunk["resumo"] else ""
        print(f"  L{chunk['linha']:<5} [{chunk['classe']}]{simbolo}{resumo}")
    return 0


def _cmd_status(conn: sqlite3.Connection, corpus: Corpus) -> str:
    arquivos = _contar(conn, "arquivos")
    if not arquivos:
        return f"indice vazio ({corpus.banco()}). Rode: python scripts/rag.py indexar"
    ultima = _meta_ler(conn, "ultima_indexacao") or "nunca"
    return f"{_contar(conn, 'chunks')} chunks de {arquivos} arquivos; ultima indexacao: {ultima}"


def _corpus_do_cli(args: argparse.Namespace) -> Corpus:
    return Corpus.descobrir(Path(args.raiz) if args.raiz else RAIZ)


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    corpus = _corpus_do_cli(args)
    if args.comando == "indexar":
        resultado = indexar(corpus, total=args.total)
        mudou = any(
            resultado[chave] for chave in ("novos", "atualizados", "removidos")
        )
        if not args.quiet or mudou:
            print(
                f"indexado: {resultado['chunks']} chunks de {resultado['arquivos']} arquivos "
                f"(novos={resultado['novos']} atualizados={resultado['atualizados']} "
                f"iguais={resultado['iguais']} removidos={resultado['removidos']})"
            )
        return 0
    if args.comando == "buscar":
        hits = buscar(" ".join(args.consulta), limite=args.limite, tipo=args.tipo,
                      preferir_corpo=args.full, conn=_abrir(corpus))
        if args.json:
            print(json.dumps(hits, ensure_ascii=False, indent=2))
        else:
            print(formatar_hits(hits, texto_completo=args.full))
        return 0 if hits else 1
    if args.comando == "mapa":
        conn = _abrir(corpus)
        if args.json:
            linhas = conn.execute("SELECT rel, tipo, linhas FROM arquivos").fetchall()
            print(json.dumps({"chunks": _contar(conn, "chunks"),
                              "arquivos": [dict(row) for row in linhas]},
                             ensure_ascii=False, indent=2))
        else:
            print(mapa(conn))
        return 0
    if args.comando == "arquivo":
        return _cmd_arquivo(args.caminho, _abrir(corpus))
    print(_cmd_status(_abrir(corpus), corpus))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
