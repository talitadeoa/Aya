"""Executor plugavel das pendencias: pi ou harness injetado.

O que este arquivo prova:

* sem ``[pi] enabled`` e sem executor, ``execute`` falha **antes** de git/gh
  com a mensagem de acao (listar/editar continuam funcionando);
* executor fake injetado recebe o prompt e o workspace do item, e o resultado
  dele flui para o ``BacklogResult``;
* o nivel de raciocinio do item (``--thinking``) chega ao executor;
* o ``PiExecutor`` preserva o runner injetado em ``com_workspace`` e recusa a
  pasta em ``pi.protect``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aya.pendencias.executor import SEM_EXECUTOR, ExecutorError, PiExecutor
from aya.pendencias.job import BacklogJob, BacklogJobError
from aya.pi.config import PiConfig
from aya.pi.runner import PiResult

# --------------------------------------------------------------- auxiliares --


class FakeCommand:
    """Comandos de git/gh: registra a chamada e responde por prefixo."""

    def __init__(self, respostas=None):
        self.chamadas: list[list[str]] = []
        self.respostas = respostas or {}

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str, str]:
        self.chamadas.append(list(args))
        chave = " ".join(args[:3])
        for prefixo, resposta in self.respostas.items():
            if not chave.startswith(prefixo):
                continue
            # Lista = roteiro por chamada (o git status do prepare vem limpo e
            # o do commit sujo); tupla = resposta unica.
            if isinstance(resposta, list):
                return resposta.pop(0) if len(resposta) > 1 else resposta[0]
            return resposta
        return 0, "", ""

    def nomes(self) -> list[str]:
        return [" ".join(args[:3]) for args in self.chamadas]


class Trace:
    """Registro compartilhado entre um FakeExecutor e as copias dele."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.workspaces: list[Path] = []
        self.pensamentos: list[str] = []


class FakeExecutor:
    """Executor de mentira: guarda o que o job entregou e devolve um roteiro."""

    nome = "fake"

    def __init__(self, resultado: PiResult | None = None, trace: Trace | None = None):
        self.resultado = resultado or PiResult(ok=True, text="implementado")
        self.trace = trace or Trace()

    def disponivel(self) -> bool:
        return True

    def com_workspace(self, raiz: Path) -> FakeExecutor:
        # A copia divide o trace: o teste enxerga o que a copia recebeu.
        return FakeExecutor(self.resultado, self.trace)

    def executar(self, prompt: str, workspace: Path, *, thinking: str = ""):
        self.trace.prompts.append(prompt)
        self.trace.workspaces.append(Path(workspace))
        self.trace.pensamentos.append(thinking)
        return self.resultado


def _config(cfg, tmp_path):
    """Ajusta o ``[pendencias]`` do motor para um workspace de teste."""
    from aya.controller.pendencias import config_do_motor
    from tests.test_pendencias_motor import _mapa_de_teste

    secao = dict((getattr(cfg, "extras", {}) or {}).get("pendencias") or {})
    secao.update(
        workspace=str(tmp_path / "pr-workspace"),
        repos=_mapa_de_teste(),
        github_owner="dono",
        gh_binary="git",
    )
    cfg.extras = {**(cfg.extras or {}), "pendencias": secao}
    return config_do_motor(cfg)


# ------------------------------------------------------------------- testes --


def test_sem_pi_ligado_falha_antes_de_git_e_gh(cfg, tmp_path):
    """O despacho sem harness nao toca em git/gh: a mensagem diz o que ligar."""
    pend = _config(cfg, tmp_path)
    fake = FakeCommand()
    pi_cfg = PiConfig(enabled=False)
    job = BacklogJob(pend, pi_cfg, run=fake, workspace=tmp_path / "pr-workspace")

    assert job.executor.disponivel() is False
    resultado = job.execute({"id": 1, "title": "x", "project": "aya"})

    assert resultado.ok is False
    assert SEM_EXECUTOR in (resultado.error or "")
    assert "[pi] enabled" in (resultado.error or "")
    assert fake.chamadas == []


def test_executor_injetado_recebe_prompt_e_workspace(cfg, tmp_path):
    """Com executor injetado, o job entrega o prompt e o resultado flui."""
    pend = _config(cfg, tmp_path)
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand(
        {
            "git pr list": (0, "", ""),
            "git pr create": (0, "https://github.com/dono/aya/pull/9\n", ""),
            "git remote get-url": (0, "git@github.com:dono/aya.git\n", ""),
            "git status --porcelain": [
                (0, "", ""),
                (0, " M aya/x.py\n", ""),
            ],
        }
    )
    executor = FakeExecutor()
    job = BacklogJob(
        pend,
        PiConfig(enabled=False),
        run=fake,
        workspace=tmp_path / "pr-workspace",
        executor=executor,
    )

    resultado = job.execute({"id": 7, "title": "Arrumar README", "project": "aya"})

    assert resultado.ok is True, resultado.error
    assert resultado.pr_number == 9
    assert resultado.text == "implementado"
    # O prompt levou o item e o executor rodou no clone do projeto.
    assert len(executor.trace.prompts) == 1
    assert "Arrumar README" in executor.trace.prompts[0]
    assert executor.trace.workspaces == [clone]
    assert "git commit -m" in fake.nomes()


def test_thinking_do_item_chega_ao_executor(cfg, tmp_path):
    """O `size` do item vira o ``thinking`` entregue ao executor."""
    pend = _config(cfg, tmp_path)
    executor = FakeExecutor()
    job = BacklogJob(
        pend,
        PiConfig(enabled=False),
        run=FakeCommand(),
        workspace=tmp_path / "pr-workspace",
        executor=executor,
    )
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)

    item = {"id": 3, "title": "x", "project": "aya", "size": "alto"}
    job.run_pi(item, clone, "dono/aya", "aya/pendencias/3-x")
    assert executor.trace.pensamentos == ["alto"]

    # Tag antiga (`[chato]`) não vira nível: o executor recebe vazio.
    executor.trace.pensamentos.clear()
    job.run_pi({**item, "size": "chato"}, clone, "dono/aya", "b")
    assert executor.trace.pensamentos == [""]


def test_pi_executor_preserva_runner_injetado_ao_reescopoar(tmp_path):
    """`com_workspace` mantém o runner fake (testes) e troca a raiz."""
    cfg = PiConfig(enabled=True, workspace=str(tmp_path))
    executor = PiExecutor(cfg, runner=FakeExecutor())
    outro = executor.com_workspace(tmp_path / "pasta-projeto")
    assert isinstance(outro, PiExecutor)
    assert outro is not executor
    assert Path(outro.cfg.workspace) == (tmp_path / "pasta-projeto").resolve()


def test_pi_executor_recusa_pasta_em_protect(tmp_path):
    """A pasta do projeto não pode ser o clone que o deploy reseta."""
    protegido = tmp_path / "repo-do-deploy"
    protegido.mkdir()
    executor = PiExecutor(
        PiConfig(enabled=True, workspace=str(tmp_path), protect=[str(protegido)]),
    )
    with pytest.raises(ExecutorError, match=r"pi\.protect"):
        executor.com_workspace(protegido)


def test_pi_executor_desligado_nao_esta_disponivel(tmp_path):
    assert PiExecutor(PiConfig(enabled=False)).disponivel() is False
    assert PiExecutor(PiConfig(enabled=True)).disponivel() is True
    # Runner injetado conta como disponível mesmo com o config desligado.
    assert PiExecutor(PiConfig(enabled=False), runner=object()).disponivel() is True


def test_servico_sem_pi_continua_listando_e_editando(cfg, tmp_path):
    """Sem `[pi] enabled`, o servico nao tem executor — mas o card funciona.

    `executor()` devolve ``None`` e o job do worker recusa o despacho; o que
    nao pode acontecer e' o snapshot/add/edicao dependerem do harness.
    """
    from aya.controller.pendencias import PendenciasService
    from aya.memory.store import MemoryStore

    cfg.pi.enabled = False
    cfg.extras = {
        **(cfg.extras or {}),
        "pendencias": {"fontes": [str(tmp_path / "fonte")]},
    }
    (tmp_path / "fonte").mkdir()
    store = MemoryStore(tmp_path / "aya.db")
    try:
        servico = PendenciasService(cfg, store, directory=tmp_path)
        assert servico.executor() is None

        item = servico.add("comprar leite")
        assert item["title"] == "comprar leite"
        assert servico.snapshot()["items"]

        # O worker monta o job do mesmo jeito e o despacho recusa sem harness.
        job = servico._novo_job(item)
        resultado = job.execute(item)
        assert resultado.ok is False
        assert SEM_EXECUTOR in (resultado.error or "")
    finally:
        store.close()


def test_servico_com_pi_ligado_entrega_o_executor(cfg, tmp_path):
    """`[pi] enabled` e' o que faz o servico montar o executor."""
    from aya.controller.pendencias import PendenciasService

    cfg.pi.enabled = True
    servico = PendenciasService(cfg, object(), directory=tmp_path)
    executor = servico.executor()
    assert isinstance(executor, PiExecutor)
    assert executor.disponivel() is True


def test_executor_que_explode_vira_erro_no_card(cfg, tmp_path):
    """Falha do executor vira `failed` com o nome dele, sem stack."""

    class Explode(FakeExecutor):
        def executar(self, prompt, workspace, *, thinking=""):
            raise ExecutorError("binario quebrado")

    pend = _config(cfg, tmp_path)
    clone = tmp_path / "pr-workspace" / "dono-aya"
    (clone / ".git").mkdir(parents=True)
    fake = FakeCommand({"git status --porcelain": (0, "", "")})
    job = BacklogJob(
        pend,
        PiConfig(enabled=False),
        run=fake,
        workspace=tmp_path / "pr-workspace",
        executor=Explode(),
    )
    with pytest.raises(BacklogJobError, match="fake: binario quebrado"):
        job.run_pi({"id": 1, "title": "x"}, clone, "dono/aya", "b")
