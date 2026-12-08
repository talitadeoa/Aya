"""O RAG dos agents (`scripts/rag.py`) acha, ranqueia e nao fica velho.

O script nao importa `aya.*` de proposito (so `ast` + `sqlite3`), entao o teste
roda contra um repo temporario pequeno e testa o mecanismo inteiro: colheita,
incremento por hash, remocao de orfao e a ordenacao (assinatura acima de corpo).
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
    return tmp_path


def test_indexa_incrementa_e_remove_orfao(tmp_path):
    rag = _modulo()
    raiz = _repo(tmp_path)
    conn = rag._conectar(tmp_path / "rag.db")
    try:
        primeiro = rag.indexar(raiz, total=True, conn=conn)
        assert primeiro["arquivos"] == 2
        assert primeiro["novos"] == 2
        # Sem mudanca, nada e' reescrito.
        segundo = rag.indexar(raiz, conn=conn)
        assert segundo["iguais"] == 2 and segundo["chunks"] == primeiro["chunks"]
        # Mudanca no arquivo reindexa so ele.
        alvo = raiz / "aya" / "nucleo" / "briefing.py"
        alvo.write_text(alvo.read_text(encoding="utf-8") + "\n# mudou\n", encoding="utf-8")
        terceiro = rag.indexar(raiz, conn=conn)
        assert terceiro["atualizados"] == 1 and terceiro["iguais"] == 1
        # Arquivo apagado sai do indice.
        (raiz / "tests" / "test_briefing.py").unlink()
        quarto = rag.indexar(raiz, conn=conn)
        assert quarto["removidos"] == 1 and quarto["arquivos"] == 1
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
        assert "CODIGO (1 arquivos)" in texto and "TESTES (1 arquivos)" in texto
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
