"""Skills que a Aya aprende na conversa: arquivo em disco, catalogo e ferramentas.

O que este arquivo protege:

* a skill e um `.md` com frontmatter, e o arquivo e a fonte;
* o catalogo curto (nome + descricao + quando) entra no prompt, sem o corpo;
* `criar_skill` nao sobrescreve sozinha e recusa conteudo vazio;
* `ler_skill` devolve o procedimento completo; `listar_skills`, o catalogo;
* nada disso existe com `[skills] enabled = false`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aya.agent import runtime as runtime_mod
from aya.agent.runtime import AgentClient
from aya.agent.tools import ToolContext, build_tools
from aya.config import Config
from aya.controller.commands import CommandsMixin
from aya.controller.modes import get_persona
from aya.controller.prompt import compose_system
from aya.skills import SkillStore
from aya.skills.store import SkillError, SkillExists, SkillNotFound, slugify


@pytest.fixture
def cfg_skills(tmp_path):
    cfg = Config.load(
        config_path=tmp_path / "config.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.skills.enabled = True
    cfg.skills.dir = str(tmp_path / "skills")
    return cfg


@pytest.fixture
def store(cfg_skills):
    return SkillStore(cfg_skills.skills_path())


# --------------------------------------------------------------------- slug
def test_slug_sem_acento_e_sem_caminho():
    assert slugify("Compilar CV em PDF") == "compilar-cv-em-pdf"
    assert slugify("  Não mexa /../ aqui  ") == "nao-mexa-aqui"
    assert slugify("///") == ""


def test_nome_sem_letra_nao_vira_arquivo(store):
    with pytest.raises(SkillError):
        store.save("///", "passo 1")


# ------------------------------------------------------------------- arquivo
def test_save_grava_md_com_frontmatter(store):
    skill = store.save(
        "Organizar referências",
        "# Organizar referências\n\n1. rode o export\n2. confira as pastas",
        description="arruma as referencias do projeto",
        when="quando pedirem para organizar referencias",
        tags=["referencias", "projeto"],
    )
    texto = skill.path.read_text(encoding="utf-8")
    assert texto.startswith("---")
    assert "description: arruma as referencias do projeto" in texto
    assert "when: quando pedirem para organizar referencias" in texto
    assert "- referencias" in texto
    # O H1 repetido do corpo nao aparece duas vezes.
    assert texto.count("# Organizar referências") == 0
    assert skill.body.startswith("1. rode o export")


def test_save_sem_descricao_usa_primeira_linha(store):
    skill = store.save("Exportar notas", "Exporta as notas do dia")
    assert skill.description == "Exporta as notas do dia"


def test_save_sem_procedimento_falha(store):
    with pytest.raises(SkillError):
        store.save("Vazia", "   ")


def test_save_nao_sobrescreve_sem_overwrite(store):
    store.save("Duplicada", "primeira versao")
    with pytest.raises(SkillExists):
        store.save("Duplicada", "segunda versao")
    atualizada = store.save("Duplicada", "segunda versao", overwrite=True)
    assert "segunda versao" in atualizada.body
    assert len(store.all()) == 1


def test_overwrite_preserva_created(store):
    primeira = store.save("Historico", "versao 1")
    segunda = store.save("Historico", "versao 2", overwrite=True)
    assert segunda.created == primeira.created
    assert segunda.updated >= primeira.updated


# ------------------------------------------------------------------ consulta
def test_get_aceita_slug_nome_e_nome_sem_acento(store):
    store.save("Compilar CV", "passo a passo")
    assert store.get("compilar-cv").name == "Compilar CV"
    assert store.get("Compilar CV").slug == "compilar-cv"
    assert store.get("COMPILAR CV").slug == "compilar-cv"
    with pytest.raises(SkillNotFound):
        store.get("nao existe")


def test_catalogo_so_tem_uma_linha_por_skill(store):
    store.save(
        "A primeira",
        "passo secreto um\npasso secreto dois",
        description="faz a primeira coisa",
        when="quando pedirem A",
    )
    store.save("B segunda", "faz a segunda coisa", description="outra coisa")
    linhas = [item.catalog_line() for item in store.summaries()]
    assert len(linhas) == 2
    assert any("A primeira" in linha and "quando pedirem A" in linha for linha in linhas)
    # O corpo nao entra no catalogo (economia de prompt).
    assert not any("passo secreto" in linha for linha in linhas)


def test_catalogo_respeita_o_limite(store):
    for numero in range(5):
        store.save(f"Skill {numero}", "faz algo")
    assert len(store.summaries(limit=2)) == 2
    # limit=0 = todas (o "nenhuma" e decidido por quem chama, com o config).
    assert len(store.summaries(limit=0)) == 5


def test_catalogo_acompanha_o_disco(store):
    assert store.summaries() == []
    store.save("Nova", "conteudo")
    assert [item.slug for item in store.summaries()] == ["nova"]
    store.delete("Nova")
    assert store.summaries() == []


def test_arquivo_ilegivel_nao_derruba_o_catalogo(store):
    store.save("Boa", "conteudo")
    quebrada = store.root / "quebrada.md"
    quebrada.write_bytes(b"\xff\xfe\x00nao e utf-8 \x00")
    # Le com errors=replace: a skill vira uma entrada, nao um erro.
    assert {item.slug for item in store.summaries()} >= {"boa"}


# ----------------------------------------------------------------- ferramentas
def _ctx(tmp_path, cfg_skills, store):
    return ToolContext(tmp_path, cfg=cfg_skills, skills=store)


def test_ferramentas_so_existem_com_store(tmp_path, cfg_skills, store):
    sem = build_tools(ToolContext(tmp_path))
    assert "criar_skill" not in sem.names()
    com = build_tools(_ctx(tmp_path, cfg_skills, store))
    assert {"criar_skill", "ler_skill", "listar_skills"} <= set(com.names())
    assert com.get("criar_skill").requires_approval is True
    assert com.get("ler_skill").requires_approval is False


def test_criar_skill_pede_apresentacao(tmp_path, cfg_skills, store):
    tool = build_tools(_ctx(tmp_path, cfg_skills, store)).get("criar_skill")
    assert tool is not None
    resultado = tool.handler(
        {
            "nome": "Salvar nota do dia",
            "descricao": "consolida o dia no Second Brain",
            "procedimento": "1. rode /consolidar\n2. confira a nota",
            "quando": "quando pedirem para fechar o dia",
        },
        _ctx(tmp_path, cfg_skills, store),
    )
    assert resultado.ok
    assert "Skill salva" in resultado.content
    assert "Apresente a skill para a pessoa" in resultado.content
    assert store.get("Salvar nota do dia").description == "consolida o dia no Second Brain"


def test_criar_skill_duplicada_devolve_instrucao(tmp_path, cfg_skills, store):
    ctx = _ctx(tmp_path, cfg_skills, store)
    tool = build_tools(ctx).get("criar_skill")
    assert tool is not None
    assert tool.handler({"nome": "Igual", "procedimento": "um"}, ctx).ok
    segundo = tool.handler({"nome": "Igual", "procedimento": "dois"}, ctx)
    assert segundo.ok is False
    assert "overwrite=true" in segundo.content
    terceiro = tool.handler(
        {"nome": "Igual", "procedimento": "dois", "overwrite": True}, ctx
    )
    assert terceiro.ok
    assert "dois" in store.get("Igual").body


def test_criar_skill_sem_nome_ou_sem_procedimento_falha(tmp_path, cfg_skills, store):
    ctx = _ctx(tmp_path, cfg_skills, store)
    tool = build_tools(ctx).get("criar_skill")
    assert tool is not None
    assert tool.handler({"nome": "", "procedimento": "x"}, ctx).ok is False
    assert tool.handler({"nome": "X", "procedimento": ""}, ctx).ok is False


def test_ler_e_listar(tmp_path, cfg_skills, store):
    store.save("Leitura", "1. leia isto\n2. siga aquilo", description="teste")
    ctx = _ctx(tmp_path, cfg_skills, store)
    tools = build_tools(ctx)

    lida = tools.get("ler_skill").handler({"nome": "leitura"}, ctx)
    assert lida.ok
    assert "1. leia isto" in lida.content

    lista = tools.get("listar_skills").handler({}, ctx)
    assert lista.ok
    assert "Leitura" in lista.content
    assert "1 skill(s)" in lista.content


def test_listar_sem_skills_explica_como_criar(tmp_path, cfg_skills, store):
    ctx = _ctx(tmp_path, cfg_skills, store)
    resultado = build_tools(ctx).get("listar_skills").handler({}, ctx)
    assert resultado.ok
    assert "criar_skill" in resultado.content


def test_ferramenta_sem_store_falha(tmp_path):
    ctx = ToolContext(tmp_path)
    from aya.agent.tools.skills import criar_skill

    assert criar_skill({"nome": "x", "procedimento": "y"}, ctx).ok is False


# --------------------------------------------------------------- prompt/config
def test_catalogo_entra_no_prompt_estavel():
    persona = get_persona("assistente")
    sem = compose_system(persona)
    com = compose_system(persona, skills="- Salvar nota (`salvar-nota`): fecha o dia")
    assert "Salvar nota" not in sem.static
    assert "Salvar nota" in com.static
    # O catalogo fica no prefixo estavel: muda quando a pessoa ensina algo novo,
    # nao a cada turno (o cache do provedor continua valendo entre turnos).
    assert "ler_skill" in com.static
    assert "Salvar nota" in compose_system(persona, skills=com.static).static
    # Sem skills, nada do bloco aparece no prompt.
    assert "ler_skill" not in sem.static


def test_agent_client_monta_o_store_do_config(cfg_skills, tmp_path):
    client = AgentClient(cfg_skills, tmp_path)
    assert isinstance(client.skills, SkillStore)
    assert client.skills.root == Path(cfg_skills.skills.dir)


def test_agent_client_sem_skills_nao_tem_ferramenta(tmp_path):
    cfg = Config.load(
        config_path=tmp_path / "config.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.skills.enabled = False
    client = AgentClient(cfg, tmp_path)
    assert client.skills is None
    assert "criar_skill" not in client.tools.names()
    assert client.skill_catalog() == ""


def test_catalogo_do_client_respeita_teto(cfg_skills, tmp_path):
    client = AgentClient(cfg_skills, tmp_path)
    assert client.skills is not None
    for numero in range(3):
        client.skills.save(f"Skill {numero}", "faz algo")
    assert client.skill_catalog().count("\n") == 2
    cfg_skills.skills.catalog_max = 1
    assert client.skill_catalog().count("\n") == 0
    cfg_skills.skills.catalog_max = 0
    assert client.skill_catalog() == ""


# ------------------------------------------------------------- comandos de barra
class _UI:
    def __init__(self) -> None:
        self.markdown: list[tuple[str, str | None]] = []
        self.infos: list[str] = []
        self.warnings: list[str] = []

    def print_markdown(self, text: str, title: str | None = None) -> None:
        self.markdown.append((text, title))

    def info(self, text: str) -> None:
        self.infos.append(text)

    def warning(self, text: str) -> None:
        self.warnings.append(text)


class _Fake:
    """Objeto minimo: `_show_skills` so usa `ui` e `client.skills`."""

    def __init__(self, ui, store) -> None:
        self.ui = ui
        self.client = type("C", (), {"skills": store})()


async def _comando_skill(orq, texto: str) -> None:
    """Chama o handler de `/skill` sem instanciar o orquestrador (abstrato)."""
    _comando, _, argumento = texto.partition(" ")
    await CommandsMixin._show_skills(orq, argumento.strip())


@pytest.mark.asyncio
async def test_comando_skill_lista_e_mostra(store):
    store.save(
        "Rotina da manha",
        "1. abrir agenda\n2. checar lembretes",
        description="abre o dia",
    )
    ui = _UI()
    orq = _Fake(ui, store)

    await _comando_skill(orq, "/skill")
    texto, titulo = ui.markdown[-1]
    assert "Rotina da manha" in texto
    assert titulo and "1" in titulo

    await _comando_skill(orq, "/skill rotina da manha")
    texto, titulo = ui.markdown[-1]
    assert "1. abrir agenda" in texto
    assert titulo == "Skill: Rotina da manha"


@pytest.mark.asyncio
async def test_comando_skill_sem_nada_e_com_nome_errado(store):
    ui = _UI()
    orq = _Fake(ui, store)
    await _comando_skill(orq, "/skills")
    assert ui.infos and "nenhuma skill" in ui.infos[0]

    await _comando_skill(orq, "/skill nao-existe")
    assert ui.warnings and "nao encontrada" in ui.warnings[0]


@pytest.mark.asyncio
async def test_comando_skill_desligado():
    ui = _UI()
    orq = _Fake(ui, None)
    await _comando_skill(orq, "/skill")
    assert ui.infos and "desligadas" in ui.infos[0]


def test_runtime_nao_depende_do_pacote_pessoal():
    """O nucleo (repo publico) nao importa skill de perfil."""
    fonte = Path(runtime_mod.__file__).read_text(encoding="utf-8")
    assert "aya_personal" not in fonte
