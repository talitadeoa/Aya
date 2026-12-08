"""Backlog do painel: extracao, estado no banco, despacho ao pi e limpeza.

Nada aqui toca rede de verdade: a Agenda e o ``gh`` sao fakes e o pi e um
callable. O que este arquivo prova:

* a extracao do HTML da pagina (``<div>``/``<li>``) vira itens, com ``[x]`` e
  ``~~riscado~~`` contando como concluido;
* a sincronizacao preserva o estado de um item que ja foi despachado (PR nao
  volta para ``pending``) e atualiza os demais;
* a limpeza de 7 dias some da tela e, no item de chat, sai do banco;
* o ``BacklogJob`` faz clone/branch/commit/push/PR na ordem certa, recusa
  clone sujo e falha quando o pi nao muda nada (nada de PR vazio);
* o worker serializa, marca ``running`` -> ``pr`` e notifica uma vez;
* as rotas do card devolvem o JSON certo e recusam o que nao da para executar.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aya.pendencias import markdown
from aya.pendencias.extract import items_from_content, lines_from_html, normalize_item
from aya.pendencias.facade import BacklogFacade
from aya.pendencias.job import (
    BacklogJob,
    BacklogJobError,
    branch_name,
    clone_dir,
    slugify,
)
from aya.pendencias.service import BacklogService, fingerprint
from aya.pendencias.worker import BacklogWorker
from aya.pi.runner import PiResult


def pend_config(cfg):
    """`PendingConfig` do motor, como o `PendenciasService` monta."""
    from aya.controller.pendencias import config_do_motor

    return config_do_motor(cfg)


def _ajustar(cfg, **campos):
    """Seta campos de ``[pendencias]`` no ``Config.extras`` do motor.

    Antes isto vinha de ``aya_personal.config.ajustar`` — o motor importando o
    pacote do perfil, contra a seta unica. O dono do schema agora e' o motor
    (``PendingConfig``), entao o teste escreve no ``extras`` e valida com ele.
    """
    secao = dict((getattr(cfg, "extras", {}) or {}).get("pendencias") or {})
    secao.update(campos)
    cfg.extras = {**(cfg.extras or {}), "pendencias": secao}
    return pend_config(cfg)


# ---------------------------------------------------------------- extracao ---


def test_lines_from_html_respeita_blocos_e_ignora_script():
    html = (
        "<div>primeira linha</div>"
        "<div>segunda <b>com negrito</b></div>"
        "<script>alert('x')</script>"
        "<ul><li>item a</li><li>[x] item b</li></ul>"
        "<div><br></div>"
    )
    assert lines_from_html(html) == [
        "primeira linha",
        "segunda com negrito",
        "item a",
        "[x] item b",
    ]


def test_pagina_em_texto_puro_tambem_vale():
    assert lines_from_html("a\n\n  b  \nc") == ["a", "b", "c"]


def test_normalize_remove_marcadores_e_detecta_concluido():
    assert normalize_item("- comprar cafe") == ("comprar cafe", False)
    assert normalize_item("1. revisar PR") == ("revisar PR", False)
    assert normalize_item("[ ] escrever teste") == ("escrever teste", False)
    assert normalize_item("[x] escrever teste") == ("escrever teste", True)
    assert normalize_item("✅ deploy") == ("deploy", True)
    assert normalize_item("~~antigo~~") == ("antigo", True)
    assert normalize_item("   ") == ("", False)


def test_items_from_content_na_ordem_sem_vazios():
    html = "<div>um</div><div></div><div>[x] dois</div>"
    assert items_from_content(html) == [("um", False), ("dois", True)]


def test_markdown_um_arquivo_por_projeto(tmp_path):
    """O projeto e o titulo `# ...`; sem titulo, o nome do arquivo."""
    pasta = tmp_path / "b"
    pasta.mkdir()
    (pasta / "aya.md").write_text("# aya\n\n- um\n", encoding="utf-8")
    (pasta / "site.md").write_text("- banner\n", encoding="utf-8")
    docs = {d.projeto: d for d in markdown.ler_fontes([str(pasta)])}
    assert set(docs) == {"aya", "site"}
    assert docs["site"].itens == [("banner", False)]


def test_fingerprint_ignora_caixa_acento_e_pontuacao():
    assert fingerprint("Revisar o PR do Aya!") == fingerprint("revisar o pr do aya")
    assert fingerprint("a") != fingerprint("b")


# ------------------------------------------------- nivel de raciocinio ---


def test_tag_do_item_e_o_nivel_de_raciocinio(tmp_path):
    """`[medio]`/`[alto]` saem do texto e viram o nivel — vocabulario do motor.

    Os valores sao os de `THINKING_LEVELS` (`aya/config/models.py`), os mesmos
    do seletor "raciocinio" do card do motor: um vocabulario so' na instalacao.
    """
    from aya.config import THINKING_LEVELS

    assert set(markdown._NIVEIS) == set(THINKING_LEVELS)
    pasta = tmp_path / "b"
    pasta.mkdir()
    arquivo = pasta / "aya.md"
    arquivo.write_text(
        "# aya\n\n- [ ] escrever ensaio [alto]\n- [ ] trocar titulo [tamanho:leve]\n",
        encoding="utf-8",
    )
    documento = markdown.interpretar(arquivo)
    assert documento.itens == [("escrever ensaio", False), ("trocar titulo", False)]
    assert documento.tamanhos == ["alto", "leve"]


def test_tag_antiga_de_esforco_sai_do_titulo_e_nao_vira_nivel(tmp_path):
    """`[chato]` num `.md` antigo nao vira `--thinking chato` para o pi."""
    pasta = tmp_path / "b"
    pasta.mkdir()
    arquivo = pasta / "aya.md"
    arquivo.write_text("# aya\n\n- [ ] roteiro [chato]\n", encoding="utf-8")
    documento = markdown.interpretar(arquivo)
    assert documento.itens == [("roteiro", False)]
    assert documento.tamanhos == [""]


def test_gravar_tamanho_troca_acrescenta_e_remove_a_tag(tmp_path):
    arquivo = tmp_path / "aya.md"
    arquivo.write_text("# aya\n\n- [ ] item <!-- aya:7 -->\n", encoding="utf-8")
    assert markdown.gravar_tamanho(arquivo, 7, "alto") is True
    assert "[alto]" in arquivo.read_text(encoding="utf-8")
    assert markdown.gravar_tamanho(arquivo, 7, "leve") is True
    texto = arquivo.read_text(encoding="utf-8")
    assert "[leve]" in texto and "[alto]" not in texto
    assert "<!-- aya:7 -->" in texto  # o vinculo com o banco sobrevive
    # Vazio e' um valor ("o nivel do motor"): limpa a tag.
    assert markdown.gravar_tamanho(arquivo, 7, "") is True
    assert "[leve]" not in arquivo.read_text(encoding="utf-8")
    # Nivel que o motor nao conhece nao e' gravado.
    assert markdown.gravar_tamanho(arquivo, 7, "chato") is False


# ------------------------------------------------------------------- banco ---


@pytest.fixture
def service(store):
    return BacklogService(store, prune_days=7)


def test_schema_tem_a_tabela_das_pendencias(store):
    assert store.schema_version() >= 8
    assert store.pendencias_ready() is True
    colunas = {
        row["name"]
        for row in store._conn.execute("PRAGMA table_info(pending_items)").fetchall()
    }
    assert {
        "id",
        "source",
        "page_id",
        "project",
        "title",
        "status",
        "source_done",
        "fingerprint",
        "repo",
        "branch",
        "pr_url",
        "finished_at",
    } <= colunas


def test_schema_v10_indexa_por_projeto(store):
    """A identidade do item e (project, fingerprint); o indice acompanha."""
    assert store.schema_version() >= 10
    indices = {
        row["name"]
        for row in store._conn.execute("PRAGMA index_list(pending_items)").fetchall()
    }
    assert "idx_pending_page" in indices
    colunas = [
        row["name"]
        for row in store._conn.execute("PRAGMA index_info(idx_pending_page)").fetchall()
    ]
    assert colunas == ["source", "project", "fingerprint"]


def test_sync_grava_itens_e_nao_duplica(service):
    itens = [("fazer a", False), ("fazer b", True)]
    primeiro = service.sync_page(page_id="p1", project="aya", title="aya backlog", items=itens)
    assert primeiro == {"inserted": 2, "updated": 0, "removed": 0, "total": 2}
    segundo = service.sync_page(page_id="p1", project="aya", title="aya backlog", items=itens)
    assert segundo == {"inserted": 0, "updated": 2, "removed": 0, "total": 2}
    itens_pagina = service.list_items(page_id="p1")
    assert [i["title"] for i in itens_pagina] == ["fazer a", "fazer b"]
    # Concluido na pagina nasce "done" (a limpeza pode agir).
    estados = {i["title"]: i["status"] for i in itens_pagina}
    assert estados == {"fazer a": "pending", "fazer b": "done"}


def test_sync_nao_volta_pr_para_pendente(service):
    service.sync_page(page_id="p1", project="aya", title="aya backlog", items=[("x", False)])
    item = service.list_items(page_id="p1")[0]
    service.mark_pr(int(item["id"]), pr_url="https://github.com/o/r/pull/9", pr_number=9)

    # Desmarcar na pagina NAO pode apagar o PR ja aberto.
    service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("x", True)]
    )
    atual = service.get(int(item["id"]))
    assert atual is not None
    assert atual["status"] == "pr"
    assert atual["pr_url"].endswith("/pull/9")


def test_desmarcar_na_pagina_volta_de_done_para_pending(service):
    service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("item", True)]
    )
    item = service.list_items(page_id="p1")[0]
    assert item["status"] == "done"
    service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("item", False)]
    )
    atual = service.get(int(item["id"]))
    assert atual is not None and atual["status"] == "pending"


def test_linha_apagada_da_pagina_sai_do_backlog(service):
    """Espelhar o item, nao so o grupo: editar/apagar linha tambem reflete.

    Era o outro lado do 'zaya': 19 linhas na pagina e 64 no banco, porque a
    sincronizacao so sabia somar.
    """
    service.sync_page(
        page_id="p1",
        project="aya",
        title="aya backlog",
        items=[("um", False), ("dois", False), ("tres", False)],
    )
    resultado = service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("um", False), ("tres", False)]
    )
    assert resultado["removed"] == 1
    assert [i["title"] for i in service.list_items()] == ["um", "tres"]


def test_pr_aberto_sobrevive_a_linha_apagada(service):
    """Historico do despacho nao some quando a pessoa limpa a pagina."""
    service.sync_page(page_id="p1", project="aya", title="aya backlog", items=[("x", False)])
    item = service.list_items()[0]
    service.mark_pr(int(item["id"]), pr_url="https://github.com/o/r/pull/1", pr_number=1)
    resultado = service.sync_page(page_id="p1", project="aya", title="aya backlog", items=[])
    assert resultado["removed"] == 0
    assert service.get(int(item["id"]))["status"] == "pr"


def test_pagina_truncada_nao_remove_o_que_foi_cortado(service):
    """Corte por `max_items` nao e remocao: o item nao pode sumir do card."""
    service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("a", False), ("b", False)]
    )
    resultado = service.sync_page(
        page_id="p1", project="aya", title="aya backlog", items=[("a", False)], prune=False
    )
    assert resultado["removed"] == 0
    assert len(service.list_items()) == 2


def test_item_de_chat_nao_duplica(service):
    primeiro = service.add_chat_item("  Arrumar o README  ", project="aya")
    segundo = service.add_chat_item("arrumar o readme", project="aya")
    assert primeiro["id"] == segundo["id"]
    assert len(service.list_items()) == 1
    with pytest.raises(ValueError):
        service.add_chat_item("   ")


def test_limpeza_de_7_dias_esconde_e_apaga_item_de_chat(service):
    antigo = datetime.now().astimezone() - timedelta(days=9)
    recente = datetime.now().astimezone() - timedelta(days=2)
    velho = service.add_chat_item("concluido ha 9 dias")
    novo = service.add_chat_item("concluido ha 2 dias")
    service.mark_pr(int(velho["id"]), pr_url="u", pr_number=1)
    service.mark_pr(int(novo["id"]), pr_url="u", pr_number=2)
    # Grava o finished_at no passado para exercitar o corte.
    with service.store._lock, service.store._conn as conn:
        conn.execute(
            "UPDATE pending_items SET finished_at = ? WHERE id = ?",
            (antigo.isoformat(timespec="seconds"), velho["id"]),
        )
        conn.execute(
            "UPDATE pending_items SET finished_at = ? WHERE id = ?",
            (recente.isoformat(timespec="seconds"), novo["id"]),
        )

    visiveis = {i["id"] for i in service.list_items()}
    assert velho["id"] not in visiveis
    assert novo["id"] in visiveis

    removidos = service.prune()
    assert removidos == 1
    assert service.get(int(velho["id"])) is None
    assert service.get(int(novo["id"])) is not None


def test_pendente_antigo_nao_some(service):
    item = service.add_chat_item("nunca despachado")
    antigo = (datetime.now().astimezone() - timedelta(days=30)).isoformat(
        timespec="seconds"
    )
    with service.store._lock, service.store._conn as conn:
        conn.execute(
            "UPDATE pending_items SET finished_at = ? WHERE id = ?",
            (antigo, item["id"]),
        )
    # Continua pendente: sem conclusao, o corte de 7 dias nao se aplica.
    assert [i["id"] for i in service.list_items()] == [item["id"]]


def test_paginas_agrupam_por_projeto_e_abrem_os_com_pendencia(service):
    service.sync_page(page_id="p1", project="aya", title="aya backlog", items=[("a", False)])
    service.sync_page(
        page_id="p2", project="agenda", title="agenda backlog", items=[("b", True)]
    )
    grupos = service.pages()
    assert [g["project"] for g in grupos] == ["aya", "agenda"]
    assert grupos[0]["open"] is True
    assert grupos[1]["open"] is False
    assert grupos[0]["title"] == "aya"
    assert grupos[1]["counts"]["done"] == 1


def test_counts_e_next_queued(service):
    a = service.add_chat_item("a")
    service.add_chat_item("b")
    service.mark_queued(int(a["id"]))
    assert service.active_count() == 1
    assert service.running_count() == 0
    fila = service.next_queued()
    assert fila is not None and fila["id"] == a["id"]
    contadores = service.counts()
    assert contadores["queued"] == 1 and contadores["pending"] == 1
    assert contadores["total"] == 2


def test_mark_failed_guarda_o_motivo(service):
    item = service.add_chat_item("x")
    service.mark_failed(int(item["id"]), "gh: 401", detail="tentativa 1")
    atual = service.get(int(item["id"]))
    assert atual is not None
    assert atual["status"] == "failed" and "401" in atual["error"]


# ------------------------------------------------------------------- job -----


class FakeCommand:
    """Roteiro de comandos: registra as chamadas e responde por prefixo.

    ``respostas`` aceita uma resposta ou uma lista delas; a lista e consumida
    em ordem (o ``git status`` do prepare precisa vir limpo e o do commit
    sujo, por exemplo).
    """

    def __init__(
        self,
        respostas: dict[str, tuple[int, str, str] | list[tuple[int, str, str]]] | None = None,
    ):
        self.chamadas: list[list[str]] = []
        self.respostas = respostas or {}

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str, str]:
        self.chamadas.append(list(args))
        chave = " ".join(args[:3])
        for prefixo, resposta in self.respostas.items():
            if not chave.startswith(prefixo):
                continue
            if isinstance(resposta, list):
                return resposta.pop(0) if len(resposta) > 1 else resposta[0]
            return resposta
        return 0, "", ""

    def nomes(self) -> list[str]:
        return [" ".join(args[:3]) for args in self.chamadas]


class FakePi:
    def __init__(self, resultado: PiResult | None = None, erro: Exception | None = None):
        self.resultado = resultado or PiResult(ok=True, text="implementado", tokens=10)
        self.erro = erro
        self.prompts: list[tuple[str, Path]] = []

    def run(self, prompt: str, workspace: Path | None = None):
        self.prompts.append((prompt, workspace or Path(".")))
        if self.erro is not None:
            raise self.erro
        return self.resultado


def _mapa_de_teste() -> dict[str, str]:
    """Repos de mentira para os testes: o default do repo e vazio."""
    return {
        "aya": "dono/aya",
        "agenda": "dono/agenda",
        "suite": "dono/suite",
    }


def _job(tmp_path, cfg, fake: FakeCommand, pi: FakePi | None = None, **kwargs):
    _ajustar(cfg, workspace=str(tmp_path / "pr-workspace"),
        repos=_mapa_de_teste(),
        github_owner="dono",
        gh_binary="git",
    )
    job = BacklogJob(
        pend_config(cfg),
        cfg.pi,
        run=fake,
        pi_runner=pi or FakePi(),
        workspace=tmp_path / "pr-workspace",
    )
    return job


def test_slugify_e_branch_name():
    assert slugify("Arrumar o README do Aya!") == "arrumar-o-readme-do-aya"
    assert slugify("") == "item"
    assert branch_name("aya/pendencias", 7, "Arrumar README") == "aya/pendencias/7-arrumar-readme"


def test_clone_dir_por_owner_e_repo():
    assert clone_dir(Path("/w"), "dono/aya") == Path("/w/dono-aya")


def test_repo_mapeado_por_projeto(cfg, tmp_path):
    fake = FakeCommand()
    job = _job(tmp_path, cfg, fake)
    assert job.repo_of({"project": "aya"}) == "dono/aya"
    assert job.repo_of({"project": "Agenda"}) == "dono/agenda"
    assert job.repo_of({"project": "suite"}) == "dono/suite"
    # Projeto sem mapeamento NAO chuta owner/<projeto>: o despacho recusa.
    assert job.repo_of({"project": "estudos"}) == ""
    assert job.repo_of({"project": ""}) == ""


def test_default_do_repo_nao_tem_repositorio_de_ninguem():
    """O repo e publico: sem TOML, nada e mapeado e nada despacha."""
    from aya.pendencias.config import PendingConfig
    from aya.pendencias.repos import DEFAULT_REPOS

    assert DEFAULT_REPOS == {}
    assert PendingConfig().repos == {}
    assert PendingConfig().repo_for("qualquer") == ""


def test_execute_sem_repo_recusa_antes_de_gh_e_pi(cfg, tmp_path):
    fake = FakeCommand()
    job = _job(tmp_path, cfg, fake)
    rodou: list[str] = []
    job._pi = type(  # type: ignore[assignment]
        "Pi", (), {"run": staticmethod(lambda *a, **k: rodou.append("pi"))}
    )()
    resultado = job.execute({"id": 1, "title": "x", "project": "estudos"})
    assert resultado.ok is False
    assert "sem repositorio" in (resultado.error or "")
    assert "[backlog.repos]" in (resultado.error or "")
    assert rodou == [] and fake.chamadas == []


def test_execute_caminho_feliz_clone_branch_pi_commit_push_pr(cfg, tmp_path):
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand(
        {
            "git repo clone": (0, "", ""),
            "git pr list": (0, "", ""),
            "git pr create": (0, "https://github.com/dono/aya/pull/42\n", ""),
            "git remote get-url": (0, "git@github.com:fork/aya.git\n", ""),
            "git status --porcelain": [(0, "", ""), (0, " M aya/x.py\n", "")],
        }
    )
    pi = FakePi()
    job = _job(tmp_path, cfg, fake, pi)
    item = {"id": 7, "title": "Arrumar README", "project": "aya", "page_id": "p1"}

    resultado = job.execute(item)

    assert resultado.ok is True, resultado.error
    assert resultado.pr_url.endswith("/pull/42")
    assert resultado.pr_number == 42
    nomes = fake.nomes()
    # Ordem obrigatoria: fetch -> checkout -> pi -> add -> commit -> push -> PR.
    assert "git fetch origin" in nomes
    assert "git checkout -B" in nomes
    assert "git add -A" in nomes
    assert "git commit -m" in nomes
    assert "git push --set-upstream" in nomes
    assert nomes.index("git checkout -B") < nomes.index("git add -A")
    # O PR sai do fork com --head owner:branch (origin = fork).
    criar = next(args for args in fake.chamadas if args[:3] == ["git", "pr", "create"])
    assert "--repo" in criar and criar[criar.index("--repo") + 1] == "dono/aya"
    assert "--head" in criar
    assert criar[criar.index("--head") + 1] == "fork:aya/pendencias/7-arrumar-readme"
    # O prompt leva o item e proibe commit/push dentro do pi.
    prompt, destino = pi.prompts[0]
    assert "Arrumar README" in prompt
    assert "nao faca commit, push nem abra PR" in prompt
    assert destino == clone


def test_nivel_do_item_vira_flags_thinking_do_pi(cfg, tmp_path):
    """O nivel do item vai como `--thinking <nivel>` para o pi.

    Sem nivel, o runner e' o do motor (o `[pi] extra_args` de quem configurou
    continua valendo); com nivel, a flag e' a do item — sem sobrescrever o
    resto da configuracao do pi.
    """
    from aya.pendencias.executor import PiExecutor
    from aya.pi.config import PiConfig
    from aya.pi.runner import PiRunner

    fake = FakeCommand()
    job = _job(tmp_path, cfg, fake)
    # O runner de verdade (o `FakePi` dos outros testes nao tem config do pi).
    job.executor = PiExecutor(job.pi_cfg)

    def argumentos(item):
        runner = job.executor.runner_para(job.thinking_of(item))
        assert isinstance(runner, PiRunner)
        return runner._argumentos("faca algo")

    # Sem nivel: o pi do motor, sem flag de raciocinio nenhuma.
    assert "--thinking" not in argumentos({"title": "x"})
    # Com nivel: a flag sai com o valor do vocabulario de `agent.thinking`.
    assert argumentos({"size": "alto"})[-4:] == ["--thinking", "alto", "--", "faca algo"]
    # O resto do config do pi sobrevive (modelo, args extras de quem configurou).
    job.pi_cfg = PiConfig(model="m", extra_args=["--no-skills"])
    job.executor = PiExecutor(job.pi_cfg)
    args = argumentos({"size": "leve"})
    assert "--model" in args and "m" in args and "--no-skills" in args
    assert args[-4:] == ["--thinking", "leve", "--", "faca algo"]
    # Tag antiga do `.md` nao vira flag: o pi nao conhece "chato".
    runner = job.executor.runner_para(job.thinking_of({"size": "chato"}))
    assert "--thinking" not in runner._argumentos("p")


def test_execute_falha_sem_clone_sujo(cfg, tmp_path):
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand({"git status --porcelain": (0, " M sujo.py\n", "")})
    job = _job(tmp_path, cfg, fake)
    resultado = job.execute({"id": 1, "title": "x", "project": "aya"})
    assert resultado.ok is False
    assert "alteracoes nao commitadas" in resultado.error
    assert not any(args[:2] == ["git", "fetch"] for args in fake.chamadas)


def test_execute_falha_quando_pi_nao_muda_nada(cfg, tmp_path):
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand({"git status --porcelain": (0, "", "")})
    job = _job(tmp_path, cfg, fake)
    resultado = job.execute({"id": 2, "title": "x", "project": "aya"})
    assert resultado.ok is False
    assert "sem alterar nenhum arquivo" in resultado.error
    assert not any(args[:3] == ["git", "pr", "create"] for args in fake.chamadas)


def test_execute_falha_quando_pi_falha(cfg, tmp_path):
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand()
    pi = FakePi(PiResult(ok=False, text="", error="modelo sem saldo"))
    job = _job(tmp_path, cfg, fake, pi)
    resultado = job.execute({"id": 3, "title": "x", "project": "aya"})
    assert resultado.ok is False
    assert "modelo sem saldo" in resultado.error


def test_pr_existente_e_reaproveitado(cfg, tmp_path):
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand(
        {
            "git pr list": (
                0,
                '[{"url": "https://github.com/dono/aya/pull/5", "number": 5, "state": "OPEN"}]',
                "",
            ),
            "git status --porcelain": [(0, "", ""), (0, " M a.py\n", "")],
        }
    )
    job = _job(tmp_path, cfg, fake)
    resultado = job.execute({"id": 4, "title": "x", "project": "aya"})
    assert resultado.ok is True
    assert resultado.pr_number == 5
    assert not any(args[:3] == ["git", "pr", "create"] for args in fake.chamadas)


def test_workspace_protegido_e_recusado(cfg, tmp_path):
    protegido = tmp_path / "repo-do-deploy"
    protegido.mkdir()
    cfg.pi.protect = [str(protegido)]
    _ajustar(cfg, workspace=str(protegido))
    job = BacklogJob(pend_config(cfg), cfg.pi, run=FakeCommand(), pi_runner=FakePi())
    with pytest.raises(BacklogJobError, match=r"pi\.protect"):
        job.workspace_guard(protegido / "dono-aya")


def test_prompt_trunca_contexto_gigante(cfg, tmp_path):
    _ajustar(cfg, max_prompt_chars=500)
    job = _job(tmp_path, cfg, FakeCommand())
    texto = job.prompt(
        {"id": 1, "title": "x", "project": "aya", "context": "a" * 5000},
        "dono/aya",
        "aya/pendencias/1-x",
    )
    assert "[contexto truncado]" in texto
    assert len(texto) < 900


# ------------------------------------------------------------------ worker ---


class JobFake:
    def __init__(self, resultado):
        self.resultado = resultado
        self.itens: list[dict[str, Any]] = []

    def execute(self, item):
        self.itens.append(item)
        return self.resultado


@pytest.mark.asyncio
async def test_worker_executa_e_marca_pr(store):
    service = BacklogService(store)
    item = service.add_chat_item("implementar", project="aya")
    service.mark_queued(int(item["id"]))
    from aya.pendencias.job import BacklogResult

    resultado = BacklogResult(
        ok=True, pr_url="https://github.com/o/r/pull/1", pr_number=1, detail="ok"
    )
    notificados: list[tuple[str, dict, BacklogResult]] = []

    async def notify(status, alvo, res):
        notificados.append((status, alvo, res))

    eventos: list[dict] = []
    worker = BacklogWorker(
        service,
        lambda alvo: JobFake(resultado),
        notify=notify,
        on_change=eventos.append,
    )
    await worker.run_item(service.get(int(item["id"])) or item)

    atual = service.get(int(item["id"]))
    assert atual is not None
    assert atual["status"] == "pr" and atual["pr_number"] == 1
    assert [e["type"] for e in eventos] == ["backlog_started", "backlog_finished"]
    assert notificados and notificados[0][2].ok is True


@pytest.mark.asyncio
async def test_worker_marca_failed_e_avisa(store):
    service = BacklogService(store)
    item = service.add_chat_item("quebrar", project="aya")
    service.mark_queued(int(item["id"]))
    from aya.pendencias.job import BacklogResult

    avisos: list[str] = []

    async def notify(status, alvo, res):
        avisos.append(res.error)

    worker = BacklogWorker(
        service,
        lambda alvo: JobFake(BacklogResult(ok=False, error="gh caiu")),
        notify=notify,
    )
    await worker.run_item(service.get(int(item["id"])) or item)
    atual = service.get(int(item["id"]))
    assert atual is not None and atual["status"] == "failed"
    assert avisos == ["gh caiu"]


@pytest.mark.asyncio
async def test_worker_pega_o_item_que_esta_apenas_queued(store):
    """Regressao: `queued` contava como "em voo" e a fila nunca andava.

    O item #65 do mini ficou `queued` por horas porque `active_count()`
    (queued + running) era comparado com ``max_running=1``.
    """
    service = BacklogService(store)
    item = service.add_chat_item("fila travada", project="aya")
    service.mark_queued(int(item["id"]))
    from aya.pendencias.job import BacklogResult

    executados: list[int] = []

    class Job:
        def execute(self, alvo):
            executados.append(int(alvo["id"]))
            return BacklogResult(ok=True, pr_url="https://github.com/o/r/pull/2", pr_number=2)

    worker = BacklogWorker(service, lambda alvo: Job())
    await worker._tick()
    assert executados == [int(item["id"])]
    assert service.get(int(item["id"]))["status"] == "pr"


@pytest.mark.asyncio
async def test_worker_nao_roda_dois_itens_de_uma_vez(store):
    service = BacklogService(store)
    primeiro = service.add_chat_item("um", project="aya")
    service.add_chat_item("dois", project="aya")
    service.mark_queued(int(primeiro["id"]))
    service.mark_running(int(primeiro["id"]))
    executados: list[int] = []

    class Job:
        def execute(self, alvo):
            executados.append(int(alvo["id"]))
            raise AssertionError("nao deveria executar")

    worker = BacklogWorker(service, lambda alvo: Job())
    await worker._tick()
    assert executados == []


def test_enqueue_recusa_com_backlog_desligado(store):
    service = BacklogService(store)
    item = service.add_chat_item("x")
    worker = BacklogWorker(service, lambda alvo: JobFake(None), enabled=False)
    with pytest.raises(RuntimeError, match="desligado"):
        worker.enqueue(int(item["id"]))


@pytest.mark.asyncio
async def test_enqueue_marca_queued_e_acorda(store):
    service = BacklogService(store)
    item = service.add_chat_item("x")
    worker = BacklogWorker(service, lambda alvo: JobFake(None))
    atual = worker.enqueue(int(item["id"]))
    assert atual["status"] == "queued"
    assert atual["attempts"] == 1


# ----------------------------------------------------------------- fachada ---
#
# A fonte e o `.md` de cada projeto (`backlog.markdown`): estes testes escrevem
# arquivo de verdade em `tmp_path` e conferem o que o banco e o card veem.

def _fontes(tmp_path, *arquivos: tuple[str, str]) -> dict[str, Any]:
    """Cria os `.md` numa pasta e devolve o ajuste de config para ela."""
    pasta = tmp_path / "backlog"
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, texto in arquivos:
        (pasta / nome).write_text(texto, encoding="utf-8")
    return {"fontes": [str(pasta)]}


@pytest.mark.asyncio
async def test_fachada_sincroniza_um_arquivo_por_projeto(store, cfg, tmp_path):
    _ajustar(cfg, repos=_mapa_de_teste(),
        **_fontes(
            tmp_path,
            ("aya.md", "# aya\n\n- um\n- [x] dois\n"),
            ("agenda.md", "# agenda\n\n* tres\n"),
            ("notas.txt", "- ignorar\n"),
        ),
    )
    fachada = BacklogFacade(pend_config(cfg), store)
    resultado = await fachada.sync_async()
    assert resultado["pages"] == 2
    assert resultado["inserted"] == 3
    assert resultado["fontes"] == [str(tmp_path / "backlog")]
    snapshot = fachada.snapshot()
    # Os dois projetos tem pendencia: a ordem e alfabetica entre eles.
    assert [g["project"] for g in snapshot["groups"]] == ["agenda", "aya"]
    repos = {g["project"]: g["repo"] for g in snapshot["groups"]}
    assert repos == {"aya": "dono/aya", "agenda": "dono/agenda"}
    # Concluido no `.md` chega como "done" (a limpeza de 7 dias pode agir).
    assert any(item["status"] == "done" for item in snapshot["items"])


def test_fachada_sync_e_offline(store, cfg, tmp_path):
    """Sem arquivo de fonte o sync nao explode nem inventa nada."""
    _ajustar(cfg, **{"fontes": [str(tmp_path / "nao-existe")]})
    fachada = BacklogFacade(pend_config(cfg), store)
    assert fachada.sync()["pages"] == 0
    assert fachada.snapshot()["groups"] == []


# ------------------------------------- arquivo como fonte (purga/move) ---


@pytest.mark.asyncio
async def test_arquivo_apagado_apaga_o_grupo(store, cfg, tmp_path):
    """O caso do 'zaya': arquivo que nao existe mais nao fica pendente no card."""
    fonte = _fontes(
        tmp_path,
        ("aya.md", "# aya\n\n- um\n- dois\n"),
        ("zaya.md", "# zaya\n\n- velho\n"),
    )
    _ajustar(cfg, **fonte)
    fachada = BacklogFacade(pend_config(cfg), store)
    await fachada.sync_async()
    assert {g["project"] for g in fachada.snapshot()["groups"]} == {"aya", "zaya"}

    (tmp_path / "backlog" / "zaya.md").unlink()
    resultado = await fachada.sync_async()
    assert resultado["purged"] == 1
    assert {g["project"] for g in fachada.snapshot()["groups"]} == {"aya"}
    assert store._conn.execute(
        "SELECT COUNT(*) AS n FROM pending_items WHERE project = 'zaya'"
    ).fetchone()["n"] == 0


@pytest.mark.asyncio
async def test_arquivo_renomeado_move_os_itens_sem_duplicar(store, cfg, tmp_path):
    fonte = _fontes(tmp_path, ("aya.md", "# aya\n\n- um\n- dois\n"))
    _ajustar(cfg, **fonte)
    fachada = BacklogFacade(pend_config(cfg), store)
    await fachada.sync_async()
    antes = {i["title"]: i["id"] for i in fachada.snapshot()["items"]}
    # Mudar o `# titulo` mantem o caminho: o grupo muda, os itens nao.
    (tmp_path / "backlog" / "aya.md").write_text(
        "# aya2\n\n- um\n- dois\n", encoding="utf-8"
    )
    resultado = await fachada.sync_async()
    assert resultado["moved"] == 1
    assert resultado["purged"] == 0
    depois = {i["title"]: i["id"] for i in fachada.snapshot()["items"]}
    assert depois == antes  # mesmo id, mesmo texto, grupo novo
    assert {g["project"] for g in fachada.snapshot()["groups"]} == {"aya2"}


@pytest.mark.asyncio
async def test_arquivo_movido_casa_pelo_texto(store, cfg, tmp_path):
    fonte = _fontes(tmp_path, ("aya.md", "# aya\n\n- um\n- dois\n"))
    _ajustar(cfg, **fonte)
    fachada = BacklogFacade(pend_config(cfg), store)
    await fachada.sync_async()
    # Arquivo novo (caminho novo) com o mesmo conteudo e outro titulo.
    (tmp_path / "backlog" / "aya.md").rename(tmp_path / "backlog" / "aya3.md")
    (tmp_path / "backlog" / "aya3.md").write_text(
        "# aya3\n\n- um\n- dois\n", encoding="utf-8"
    )
    resultado = await fachada.sync_async()
    assert resultado["moved"] == 1
    assert {g["project"] for g in fachada.snapshot()["groups"]} == {"aya3"}


@pytest.mark.asyncio
async def test_arquivo_ilegivel_nao_apaga_nada(store, cfg, tmp_path):
    fonte = _fontes(tmp_path, ("aya.md", "# aya\n\n- um\n"))
    _ajustar(cfg, **fonte)
    fachada = BacklogFacade(pend_config(cfg), store)
    await fachada.sync_async()

    import aya.pendencias.markdown as markdown_mod

    original = markdown_mod.ler_fontes
    markdown_mod.ler_fontes = lambda *a, **k: (_ for _ in ()).throw(OSError("disco"))
    try:
        with pytest.raises(OSError):
            await fachada.sync_async()
    finally:
        markdown_mod.ler_fontes = original
    assert {g["project"] for g in fachada.snapshot()["groups"]} == {"aya"}


@pytest.mark.asyncio
async def test_projeto_sem_repo_aparece_com_needs_repo(store, cfg, tmp_path):
    _ajustar(cfg, **_fontes(tmp_path, ("youtube.md", "# youtube\n\n- editar video\n")))
    fachada = BacklogFacade(pend_config(cfg), store)
    await fachada.sync_async()
    grupo = fachada.snapshot()["groups"][0]
    assert grupo["project"] == "youtube"
    assert grupo["repo"] == "" and grupo["needs_repo"] is True


def test_add_escreve_no_md_e_no_banco(store, cfg, tmp_path):
    """`/backlog add aya: …` grava no arquivo (fonte) e no banco (estado)."""
    _ajustar(cfg, **_fontes(tmp_path, ("aya.md", "# aya\n\n- um\n")))
    fachada = BacklogFacade(pend_config(cfg), store, base=tmp_path)
    item = fachada.add("corrigir o login", "aya")
    assert item["project"] == "aya"
    arquivo = (tmp_path / "backlog" / "aya.md").read_text(encoding="utf-8")
    # A linha leva o vinculo com o banco (invisivel no Markdown renderizado).
    assert arquivo.endswith(f"- [ ] corrigir o login <!-- aya:{item['id']} -->\n")
    assert "- um\n" in arquivo  # o que ja estava continua
    # O arquivo e a fonte: a proxima sincronizacao ve o item no mesmo grupo.
    fachada.sync()
    titulos = [i["title"] for i in fachada.snapshot()["items"]]
    assert "corrigir o login" in titulos


def test_add_cria_o_arquivo_do_projeto_que_nao_existe(store, cfg, tmp_path):
    _ajustar(cfg, **{"fontes": [str(tmp_path / "backlog")]})
    fachada = BacklogFacade(pend_config(cfg), store, base=tmp_path)
    fachada.add("primeiro item", "projeto novo")
    caminho = tmp_path / "backlog" / "projeto-novo.md"
    assert caminho.is_file()
    texto = caminho.read_text(encoding="utf-8")
    assert texto.startswith("# projeto novo\n")
    assert "- [ ] primeiro item" in texto


def test_add_sem_fonte_recusa_antes_do_banco(store, cfg):
    _ajustar(cfg, **{"fontes": []})
    fachada = BacklogFacade(pend_config(cfg), store)
    with pytest.raises(RuntimeError, match="fontes"):
        fachada.add("x", "aya")
    assert fachada.snapshot()["items"] == []


def test_set_repo_valida_e_persiste_pelo_gancho(store, cfg):
    gravados: list[tuple[str, str]] = []
    backlog = pend_config(cfg)
    fachada = BacklogFacade(
        backlog,
        store,
        on_set_repo=lambda projeto, repo: gravados.append((projeto, repo))
        or {"saved": True, "path": "config.toml"},
    )
    salvo = fachada.set_repo("youtube", "https://github.com/dono/youtube.git")
    assert gravados == [("youtube", "dono/youtube")]
    assert salvo["repo"] == "dono/youtube"
    assert backlog.repo_for("youtube") == "dono/youtube"
    with pytest.raises(ValueError, match="invalido"):
        fachada.set_repo("youtube", "sem barra")
    with pytest.raises(ValueError, match="vazio"):
        fachada.set_repo("", "dono/aya")


def test_set_repo_sem_config_gravavel_nao_finge(store, cfg):
    fachada = BacklogFacade(
        pend_config(cfg),
        store,
        on_set_repo=lambda projeto, repo: {"saved": False, "path": ""},
    )
    assert fachada.set_repo("youtube", "dono/youtube")["saved"] is False


def test_set_repo_sem_gancho_recusa(store, cfg):
    fachada = BacklogFacade(pend_config(cfg), store)
    with pytest.raises(RuntimeError, match="config gravavel"):
        fachada.set_repo("youtube", "dono/youtube")


def test_fachada_add_e_run_chamam_o_worker(store, cfg):
    chamadas: list[int] = []
    fachada = BacklogFacade(pend_config(cfg), store, kick=lambda: chamadas.append(1))
    item = fachada.add("melhorar isso", "aya")
    atual = fachada.run(int(item["id"]))
    assert atual["status"] == "queued"
    assert chamadas == [1]
    assert fachada.remove(int(item["id"])) is True


def test_fachada_desligada_recusa(store, cfg):
    _ajustar(cfg, enabled=False)
    fachada = BacklogFacade(pend_config(cfg), store)
    with pytest.raises(RuntimeError, match="desligado"):
        fachada.add("x")
    assert fachada.snapshot()["enabled"] is False


# ------------------------------------------------- rotas do card (servidor) --


def test_rotas_das_pendencias_no_servidor(tmp_path, isolated_env):
    import http.client
    import json

    from aya.interface.remote import RemoteUI
    from aya.serve.server import ServeServer

    class Target:
        def __init__(self) -> None:
            self.pedidos: list[tuple[str, Any]] = []

        def health(self):
            return {"model": "fake"}

        def sessions(self):
            return []

        def models(self):
            return []

        def switch_model(self, slug):
            return []

        def search(self, query, limit=8):
            return []

        def turn(self, text):
            return "r1"

        def decide(self, request_id, decision):
            return None

        def abort(self):
            return None

        def run_awaitable(self, aguardavel, timeout=60.0):
            return asyncio.run(aguardavel) if asyncio.iscoroutine(aguardavel) else aguardavel

        def pendencias_snapshot(self):
            self.pedidos.append(("snapshot", None))
            return {"enabled": True, "groups": [], "counts": {"total": 0}, "labels": {}}

        async def pendencias_sync(self):
            self.pedidos.append(("sync", None))
            return {"ok": True, "pages": 1, "inserted": 2, "updated": 0, "items": 2}

        def pendencias_add(self, text, project=""):
            self.pedidos.append(("add", (text, project)))
            return {"id": 1, "title": text, "project": project, "status": "pending"}

        def pendencias_enqueue(self, item_id):
            self.pedidos.append(("run", item_id))
            if item_id == 99:
                raise KeyError(item_id)
            return {"id": item_id, "status": "queued", "status_label": "Enviado ao Mini PC"}

        def pendencias_set_repo(self, project, repo):
            self.pedidos.append(("repo", (project, repo)))
            if project == "youtube" and repo == "sem-barra":
                raise ValueError("repositorio invalido: 'sem-barra' (esperado dono/repo)")
            return {"saved": True, "project": project, "repo": repo,
                    "path": "config.toml", "backup": "config.toml.bak"}

    alvo = Target()
    servidor = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    base = servidor.start()

    def pedir(metodo, caminho, corpo=None):
        host, porta = base.removeprefix("http://").split(":")
        conexao = http.client.HTTPConnection(host, int(porta), timeout=10)
        dados = json.dumps(corpo).encode() if corpo is not None else None
        cabecalhos = {"Content-Type": "application/json"} if dados else {}
        conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
        resposta = conexao.getresponse()
        bruto = resposta.read()
        conexao.close()
        try:
            return resposta.status, json.loads(bruto)
        except ValueError:
            return resposta.status, bruto

    try:
        status, corpo = pedir("GET", "/pendencias")
        assert status == 200 and corpo["groups"] == []

        status, corpo = pedir("POST", "/pendencias/sync", {})
        assert status == 200 and corpo["inserted"] == 2

        status, corpo = pedir("POST", "/pendencias/add", {"text": "novo", "project": "aya"})
        assert status == 200 and corpo["item"]["id"] == 1
        assert ("add", ("novo", "aya")) in alvo.pedidos

        status, corpo = pedir("POST", "/pendencias/add", {})
        assert status == 400 and corpo["error"] == "empty_text"

        status, corpo = pedir("POST", "/pendencias/run", {"id": 1})
        assert status == 202 and corpo["item"]["status"] == "queued"

        status, corpo = pedir("POST", "/pendencias/run", {"id": 99})
        assert status == 404 and corpo["error"] == "unknown_item"

        status, corpo = pedir("POST", "/pendencias/run", {})
        assert status == 400 and corpo["error"] == "missing_id"

        status, corpo = pedir("POST", "/pendencias/repo", {"project": "youtube", "repo": "dono/youtube"})
        assert status == 200 and corpo["repo"] == "dono/youtube"
        assert ("repo", ("youtube", "dono/youtube")) in alvo.pedidos

        status, corpo = pedir("POST", "/pendencias/repo", {"repo": "dono/youtube"})
        assert status == 400 and corpo["error"] == "missing_project"

        status, corpo = pedir("POST", "/pendencias/repo", {"project": "youtube"})
        assert status == 400 and corpo["error"] == "missing_repo"

        status, corpo = pedir("POST", "/pendencias/repo", {"project": "youtube", "repo": "sem-barra"})
        assert status == 400 and corpo["error"] == "bad_repo"
    finally:
        servidor.shutdown()


def test_o_alias_backlog_responde_pelo_mesmo_handler():
    """Link salvo, `[backlog]` do TOML antigo e cliente aberto continuam valendo.

    O nome novo e' `/pendencias/*`; `/backlog/*` e' alias de leitura e escrita,
    servido pela mesma tabela (`ROTAS_ALIAS`), nao uma segunda implementacao.
    """
    from aya.serve.rotas import pendencias

    novos = {r.caminho for r in pendencias.ROTAS}
    antigos = {r.caminho for r in pendencias.ROTAS_ALIAS}
    assert antigos == set(pendencias.ALIASES)
    assert novos & antigos == set()
    # Mesmo handler: o alias nao pode divergir do nome novo.
    por_caminho = {r.caminho: r for r in pendencias.ROTAS}
    for rota in pendencias.ROTAS_ALIAS:
        original = por_caminho[pendencias.ALIASES[rota.caminho]]
        assert rota.handler is original.handler
        assert rota.metodo == original.metodo
