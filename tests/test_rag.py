"""O RAG dos agents (`scripts/rag.py`) acha, ranqueia e nao fica velho.

O script nao importa `aya.*` de proposito (so `ast` + `sqlite3`), entao o teste
roda contra um repo temporario pequeno e testa o mecanismo inteiro: colheita,
incremento por hash, remocao de orfao, corte de secao em Markdown e a busca
(nome antes de corpo, codigo antes de teste, doc pelo titulo).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "rag.py"


def _modulo():
    spec = importlib.util.spec_from_file_location("rag", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "aya" / "nucleo").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "aya" / "nucleo" / "briefing.py").write_text(
        '''"""Mecanismo do briefing."""


def compor(secoes: list[str]) -> str:
    """Junta abertura e secoes."""
    return "".join(secoes)


class Scheduler:
    """Agendador unico."""

    def claim_meta(self, chave: str) -> bool:
        """Reserva o slot uma vez por dia."""
        return True
''',
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_briefing.py").write_text(
        '''"""Testes do briefing."""


def test_claim_impede_entrega_dupla():
    assert True
''',
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        """# Aya

## Doutrina

Motor = mecanismo. Perfil = dado e configuracao.

## Comandos

```bash
# nao e cabecalho: esta dentro do bloco de codigo
pytest -q
```

## Receitas

### Nova ferramenta

Crie a spec e registre em `build_tools()`.
""",
        encoding="utf-8",
    )
    return tmp_path


def test_indexa_incrementa_e_remove_orfao(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        primeiro = rag.indexar(raiz, total=True, conn=conn)
        assert primeiro["arquivos"] == 3
        assert primeiro["novos"] == 3
        # Sem mudanca, nada e' reescrito.
        segundo = rag.indexar(raiz, conn=conn)
        assert segundo["iguais"] == 3 and segundo["chunks"] == primeiro["chunks"]
        # Mudanca no arquivo reindexa so ele.
        alvo = raiz / "aya" / "nucleo" / "briefing.py"
        alvo.write_text(alvo.read_text(encoding="utf-8") + "\n# mudou\n", encoding="utf-8")
        terceiro = rag.indexar(raiz, conn=conn)
        assert terceiro["atualizados"] == 1 and terceiro["iguais"] == 2
        # Arquivo apagado sai do indice.
        (raiz / "tests" / "test_briefing.py").unlink()
        quarto = rag.indexar(raiz, conn=conn)
        assert quarto["removidos"] == 1 and quarto["arquivos"] == 2
    finally:
        conn.close()


def test_busca_encontra_simbolo_e_separa_camel_e_snake(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        hits = rag.buscar("claim_meta", conn=conn)
        assert hits, "a busca por claim_meta devia achar o metodo"
        assert hits[0]["simbolo"] == "Scheduler.claim_meta"
        # `claim_meta` tambem casa com `test_claim_impede`, mas o nome
        # qualificado do codigo vem antes do teste.
        assert hits[0]["tipo"] == "codigo"
        # `--tipo teste` filtra.
        so_teste = rag.buscar("claim_meta", tipo="teste", conn=conn)
        assert {hit["tipo"] for hit in so_teste} == {"teste"}
        # CamelCase tambem: `Scheduler` acha a classe, nao o teste.
        classe = rag.buscar("scheduler", conn=conn)
        assert any(hit["classe"] == "assinatura" and hit["tipo"] == "codigo" for hit in classe)
    finally:
        conn.close()


def test_doc_vira_secao_e_bloco_de_codigo_nao_abre_secao(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        info = rag.arquivo("AGENTS.md", conn=conn)
        assert info["encontrado"] and info["tipo"] == "doc"
        titulos = [chunk["titulo"] for chunk in info["chunks"]]
        assert "Doutrina" in titulos and "Receitas > Nova ferramenta" in titulos
        # O `# nao e cabecalho` dentro do bloco nao virou chunk.
        assert not any("nao e cabecalho" in titulo for titulo in titulos)
        # `--tipo doc` so' devolve doc; a doutrina acha pelo titulo.
        hits = rag.buscar("doutrina", tipo="doc", conn=conn)
        assert hits and all(hit["tipo"] == "doc" for hit in hits)
        assert "Doutrina" in hits[0]["titulo"]
    finally:
        conn.close()


def test_ranking_nome_vence_corpo_e_codigo_vence_teste(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        # "briefing" e' corpo em todo arquivo; o modulo/docstring de briefing.py
        # e' o que responde. Nada de teste no topo.
        hits = rag.buscar("briefing", conn=conn)
        assert hits[0]["rel"] == "aya/nucleo/briefing.py"
        assert hits[0]["tipo"] == "codigo"
        # Consulta de duas palavras que casam a mesma assinatura: `claim_meta`
        # vem antes da classe que so' a contem.
        dois = rag.buscar("claim_meta reserva", conn=conn)
        assert dois and dois[0]["simbolo"] == "Scheduler.claim_meta"
    finally:
        conn.close()


def test_corpus_descobre_pacote_de_fora_do_motor(tmp_path):
    """Um repo de perfil nao tem `aya/`: a descoberta acha o pacote pelo conteudo."""
    rag = _modulo()
    pacote = tmp_path / "aya_personal"
    (pacote / "career").mkdir(parents=True)
    (pacote / "career" / "score.py").write_text(
        '''"""Rubrica de score do perfil."""


def score_job(texto: str) -> int:
    """Pontua pela rubrica."""
    return len(texto)
''',
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_score.py").write_text(
        "def test_score():\n    assert True\n", encoding="utf-8"
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "perfil.md").write_text(
        "# Perfil\n\n## O que e\n\nDado e configuracao.\n", encoding="utf-8"
    )
    corpus = rag.Corpus.descobrir(tmp_path)
    assert "aya_personal" in corpus.codigo and "tests" not in corpus.codigo
    assert corpus.docs == ("docs",) or "docs" in corpus.docs
    assert corpus.banco() == (tmp_path / ".aya" / "rag.db").resolve()

    conn = rag._conectar(corpus.banco())
    try:
        resultado = rag.indexar(corpus, total=True, conn=conn)
        assert resultado["arquivos"] == 3
        tipos = {
            row["rel"]: row["tipo"]
            for row in conn.execute("SELECT rel, tipo FROM arquivos").fetchall()
        }
        assert tipos["aya_personal/career/score.py"] == "codigo"
        assert tipos["tests/test_score.py"] == "teste"
        assert tipos["docs/perfil.md"] == "doc"
        hits = rag.buscar("score_job", conn=conn)
        assert hits[0]["simbolo"] == "score_job"
    finally:
        conn.close()


def test_ranking_doc_por_titulo(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        # "motor mecanismo perfil" tambem aparece no corpo do doc, mas a secao
        # "Doutrina" cobre as tres no titulo: ela vem primeiro.
        hits = rag.buscar("motor mecanismo perfil", conn=conn)
        assert hits[0]["tipo"] == "doc"
        assert "Doutrina" in hits[0]["titulo"]
    finally:
        conn.close()


def test_arquivo_lista_simbolos_e_mapa_conta(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        info = rag.arquivo("aya/nucleo/briefing.py", conn=conn)
        assert info["encontrado"]
        simbolos = {chunk["simbolo"] for chunk in info["chunks"] if chunk["simbolo"]}
        assert {"compor", "Scheduler", "Scheduler.claim_meta"} <= simbolos
        texto = rag.mapa(conn=conn)
        assert "CODIGO (1 arquivos)" in texto
        assert "TESTES (1 arquivos)" in texto
        assert "DOCS (1 arquivos" in texto and "AGENTS.md" in texto
    finally:
        conn.close()


def test_arquivo_inexistente_nao_mente(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        rag.indexar(raiz, total=True, conn=conn)
        assert rag.arquivo("aya/nao/existe.py", conn=conn)["encontrado"] is False
    finally:
        conn.close()
