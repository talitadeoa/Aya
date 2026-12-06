"""A documentacao afirma o que o codigo faz — ou nao afirma nada.

O `AGENTS.md` e o `docs/refatoracao.md` ja mentiram para um agente: o primeiro
dizia que o nucleo nao tinha backlog (tem: tabela, 10 rotas, 235 refs) e omitia
metade das ferramentas do `build_tools()`; o segundo dizia que o router estava
untracked e desconectado (ja estava commitado e ligado). Os dois foram escritos
como prosa sobre o estado *desejado*, verificados por ninguem.

A regra aqui e uma so: **o que o doc lista tem de existir no codigo.** O que
nao estiver listado e permitido (doc pode resumir); o que estiver tem de ser
verdade. Nao e' teste de estilo de prosa — e' teste de inventario.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AGENTS = RAIZ / "AGENTS.md"
REFATORACAO = RAIZ / "docs" / "refatoracao.md"


def _texto(caminho: Path) -> str:
    assert caminho.is_file(), f"documento ausente: {caminho}"
    return caminho.read_text(encoding="utf-8")


def _store_fonte() -> str:
    return (RAIZ / "aya" / "memory" / "store.py").read_text(encoding="utf-8")


# --------------------------------------------------------------- AGENTS.md
def test_agents_md_cita_toda_tabela_do_schema():
    """O mapa do codigo do AGENTS.md tem de listar toda tabela que o banco cria.

    A versao anterior listava oito e omitia `backlog_items` — o doc dizia que
    dominio nao vive no nucleo enquanto o schema tinha a tabela dele.
    """
    tabelas = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", _store_fonte()))
    assert tabelas, "nao achei CREATE TABLE no store"
    doc = _texto(AGENTS)
    faltando = sorted(t for t in tabelas if t not in doc)
    assert not faltando, f"AGENTS.md nao cita a(s) tabela(s) {faltando}"


def test_agents_md_schema_version_bate_com_o_codigo():
    """`schema vN` no doc == `SCHEMA_VERSION` no store."""
    versao = re.search(r"SCHEMA_VERSION\s*=\s*(\d+)", _store_fonte())
    assert versao is not None
    doc = _texto(AGENTS)
    assert f"v{versao.group(1)}" in doc, f"AGENTS.md nao cita o schema v{versao.group(1)}"


def test_agents_md_cita_toda_ferramenta_do_build_tools():
    """Toda `build_<nome>_tools` chamada em `build_tools` aparece no doc.

    A versao anterior omitia `pendencias`, `reacoes` e `skills`: quem lesse o
    mapa nao saberia que a ferramenta `anotar_pendencia` existe.
    """
    origem = (RAIZ / "aya" / "agent" / "tools" / "__init__.py").read_text(encoding="utf-8")
    arvore = ast.parse(origem)
    nomes: set[str] = set()
    for node in ast.walk(arvore):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        nome = getattr(func, "id", None) or getattr(func, "attr", None)
        if not nome:
            continue
        achado = re.fullmatch(r"build_(\w+)_tools", nome)
        if achado:
            nomes.add(achado.group(1))
    assert nomes, "nao achei build_*_tools no build_tools"
    doc = _texto(AGENTS)
    faltando = sorted(n for n in nomes if n not in doc)
    assert not faltando, f"AGENTS.md nao cita a(s) ferramenta(s) {faltando}"


def test_agents_md_nao_promete_um_nucleo_sem_dominio_que_nao_existe():
    """Se o nucleo tem backend de dominio, o doc tem de dizer que tem.

    O invariante real e' a seta unica (o nucleo nunca importa o perfil) — nao
    "dominio nao vive aqui". Enquanto `backlog_items` existir no motor, a frase
    "o nucleo e generico" sozinha e' meia verdade; o doc precisa da ressalva.
    """
    doc = _texto(AGENTS)
    tem_backlog = "CREATE TABLE IF NOT EXISTS backlog_items" in _store_fonte()
    if not tem_backlog:
        return
    assert "backlog_items" in doc, "o schema tem backlog_items e o doc nao avisa"
    assert re.search(r"passivo|pendente|exce[cç][aã]o|E4", doc, re.IGNORECASE), (
        "o doc cita o backlog de dominio mas nao registra que e' passivo/pendente"
    )


# ------------------------------------------------------- docs/refatoracao.md
def test_refatoracao_nao_afirma_estado_sem_medir():
    """Plano nao carrega numero de tamanho/estado: isso e' do script.

    A versao anterior afirmava "rotas untracked", "server nao chama despachar"
    e "do_GET 140 linhas". As tres eram falsas. `scripts/checar_tamanho.py`
    mede tamanho; `git ls-files` e `grep` medem estado.
    """
    doc = _texto(REFATORACAO)
    proibidos = (
        r"untracked",
        r"do_GET\s+\d+\s+linhas?",
        r"do_POST\s+\d+\s+linhas?",
        r"\d+\s+linhas\s+em\s+`?aya/`?",
    )
    achados = [p for p in proibidos if re.search(p, doc)]
    assert not achados, f"refatoracao.md afirma estado medivel a mao: {achados}"


def test_refatoracao_aponta_para_os_medidores():
    """Se o doc nao pode medir, ele tem de dizer quem mede."""
    doc = _texto(REFATORACAO)
    for ferramenta in ("checar_tamanho.py", "checar_camadas.py", "git ls-files"):
        assert ferramenta in doc, f"refatoracao.md nao aponta para {ferramenta}"
