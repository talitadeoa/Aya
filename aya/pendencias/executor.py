"""Executor do despacho das pendencias: o harness que implementa o item.

Pendencias sao do motor; **quem executa** o item e' plugavel. Hoje o unico
executor de verdade e' o ``pi`` (``PiExecutor``), mas o ``BacklogJob`` nao
conhece o binario, o modelo nem o ``--thinking``: ele monta o prompt, faz o
clone/commit/push (ou a pasta de artefatos) e entrega o texto a um
``Executor``.

Contrato (``Executor``):

* ``nome`` -- rotulo que aparece na mensagem de erro do card (``pi``);
* ``disponivel()`` -- ha' executor utilizavel nesta instalacao?
* ``com_workspace(raiz)`` -- a mesma execucao restrita a outra pasta;
* ``executar(prompt, workspace, thinking=...)`` -- roda e devolve um resultado
  compativel com ``PiResult`` (``ok``/``text``/``error``).

Sem executor instalado (``[pi] enabled = false`` e nenhum harness), listar,
sincronizar e editar pendencias continua funcionando; so' o despacho falha,
com ``SEM_EXECUTOR`` dizendo o que ligar.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from aya.config import normalizar_thinking
from aya.pi.config import PiConfig
from aya.pi.runner import PiRunner

# Mensagem unica do despacho sem harness: quem le' e' a pessoa no card, entao
# ela diz o caminho de acao (ligar o pi ou configurar outro executor).
SEM_EXECUTOR = (
    "nenhum executor instalado: ligue [pi] enabled no config.toml "
    "ou configure um harness (executor) para este projeto"
)


class ExecutorError(RuntimeError):
    """Falha do executor que vira mensagem no card (nunca stack)."""


class Executor(Protocol):
    """Quem o ``BacklogJob`` chama para implementar o item.

    O retorno e' ``Any`` de proposito: o job so' le' ``ok``/``text``/``error``,
    que e' o contrato de ``PiResult``. Um harness novo nao precisa importar o
    pacote do pi para cumprir isso.
    """

    nome: str

    def disponivel(self) -> bool: ...

    def com_workspace(self, raiz: Path) -> Executor: ...

    def executar(
        self, prompt: str, workspace: Path, *, thinking: str = ""
    ) -> Any: ...


def thinking_do_item(item: dict[str, Any]) -> str:
    """Nivel de raciocinio do item (``""`` = nenhum, o do motor).

    O vocabulario e' o de ``agent.thinking`` (``aya/config/models.py``): a
    mesma coluna ``size`` do banco e o mesmo ``[medio]`` do ``.md``. Valor fora
    da lista nao vira flag -- a tag antiga do ``.md`` (``[chato]``) nao pode
    viajar como ``--thinking chato`` para o pi, que so' conhece os niveis dele.
    """
    return normalizar_thinking(str(item.get("size") or ""))


class PiExecutor:
    """O harness ``pi`` como executor: binario, modelo e flags ficam aqui.

    O runner e' injetavel (os testes passam um fake) e o workspace e' o limite
    de seguranca: ``com_workspace`` reconstroi runtime e configuracao quando a
    pasta pedida difere da raiz, sem perder um runner injetado.
    """

    nome = "pi"

    def __init__(
        self,
        cfg: PiConfig,
        *,
        runner: Any = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.cfg = cfg
        self._runner = runner
        self._env = env if env is not None else getattr(runner, "_env", None)

    # ------------------------------------------------------------------ estado
    def disponivel(self) -> bool:
        """Runner injetado conta como disponivel; senao, vale `[pi] enabled`.

        O binario em si so' e' resolvido na execucao (pode estar no PATH ou em
        ``~/.pi/agent/bin``); aqui basta saber se a instalacao declarou o pi.
        """
        return self._runner is not None or bool(self.cfg.enabled)

    def _root(self) -> Path:
        try:
            return self.cfg.root()
        except OSError:
            return Path(self.cfg.workspace).expanduser()

    def _proteger(self, destino: Path) -> None:
        """Pasta de projeto nao pode ser o repo que o deploy reseta."""
        for proibido in self.cfg.protected():
            if destino == proibido or proibido in destino.parents:
                raise ExecutorError(
                    f"{destino} esta em pi.protect; aponte outra pasta no projeto"
                )

    def com_workspace(self, raiz: Path) -> PiExecutor:
        """Executor restrito a ``raiz`` (projeto ``pasta`` fora do workspace)."""
        try:
            permitida = Path(raiz).expanduser().resolve()
        except OSError:
            permitida = Path(raiz).expanduser()
        if permitida == self._root():
            return self
        self._proteger(permitida)
        config = self.cfg.model_copy(update={"workspace": str(permitida)})
        runner = self._runner
        # Runner de verdade carrega a raiz dele: reconstroi com a nova. Um fake
        # injetado fica como esta (ele nao valida caminho).
        if isinstance(getattr(runner, "cfg", None), PiConfig):
            runner = PiRunner(config, env=self._env)
        return PiExecutor(config, runner=runner, env=self._env)

    # --------------------------------------------------------------- execucao
    def runner_para(self, thinking: str = "") -> Any:
        """Runner do pi com o ``--thinking`` declarado (``""`` = o do motor).

        O nivel e' por item, nao global: no mesmo projeto um item pede
        ``[alto]`` (escrever o ensaio) e outro ``[leve]`` (trocar o titulo).
        Sem nivel, ``[pi] extra_args`` (``extra_args = ["--thinking", "high"]``)
        continua valendo e nao e' sobrescrito.
        """
        runner = self._runner if self._runner is not None else PiRunner(self.cfg)
        nivel = normalizar_thinking(thinking)
        if not nivel:
            return runner
        config = getattr(runner, "cfg", None)
        if not isinstance(config, PiConfig):
            return runner
        return PiRunner(
            config.model_copy(
                update={"extra_args": [*config.extra_args, "--thinking", nivel]}
            ),
            env=self._env,
        )

    def executar(
        self, prompt: str, workspace: Path, *, thinking: str = ""
    ) -> Any:
        """Roda o pi no ``workspace`` e devolve ``PiResult`` (falha vira erro)."""
        alvo = self.com_workspace(workspace)
        runner = alvo.runner_para(thinking)
        try:
            return runner.run(prompt, workspace)
        except Exception as exc:  # runner quebrado nao pode virar stack no card
            raise ExecutorError(str(exc)) from exc


__all__ = [
    "SEM_EXECUTOR",
    "Executor",
    "ExecutorError",
    "PiExecutor",
    "thinking_do_item",
]
