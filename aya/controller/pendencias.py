"""Servico de pendencias do motor: o que o card e o chat chamam.

Antes isto era um mixin do perfil (`aya_personal/mixin_backlog.py`, 446 linhas)
composto no `Orchestrator` por MRO. Pendencia **nao** e' dominio de um perfil:
toda instalacao tem a colecao, vazia ate a pessoa criar o primeiro projeto.
Entao o corpo mora aqui, num servico que o motor instancia, e o perfil nao
participa.

O servico e' a borda entre o motor (config + banco + loop + TOML) e o pacote
`aya/pendencias/` (fachada, worker, despacho ao `pi`). A regra de negocio esta'
la'; aqui so' o ciclo de vida e os ganchos que tocam o motor.
"""

from __future__ import annotations

import logging
from typing import Any

from aya.pendencias.config import PendingConfig
from aya.pendencias.facade import BacklogFacade as PendenciasFacade
from aya.pendencias.job import BacklogJob as PendenciasJob
from aya.pendencias.worker import BacklogWorker as PendenciasWorker

logger = logging.getLogger("aya.pendencias")


def config_do_motor(cfg: Any) -> PendingConfig:
    """`PendingConfig` a partir do `Config` do motor.

    Le' ``[pendencias]`` e cai em ``[backlog]`` (o nome anterior): um TOML
    escrito antes do rename continua valendo, sem migracao de arquivo. O que
    estiver nas duas vale o que veio depois (`[pendencias]` ganha campo por
    campo), e `extra=ignore` descarta o que o motor ainda nao conhece.
    """
    extras = getattr(cfg, "extras", {}) or {}
    dados: dict[str, Any] = {}
    if isinstance(extras, dict):
        antigo = extras.get("backlog")
        if isinstance(antigo, dict):
            dados.update(antigo)
        novo = extras.get("pendencias")
        if isinstance(novo, dict):
            dados.update(novo)
    return PendingConfig.model_validate(dados)


class PendenciasService:
    """Pendencias: config, banco, a fachada e a fila do `pi`."""

    def __init__(self, cfg: Any, store: Any, *, directory: Any = None) -> None:
        # `cfg` e' o `Config` do motor (o `PendingConfig` fica em `self.pending`).
        self.motor_cfg = cfg
        self.pending = config_do_motor(cfg)
        self.store = store
        self.directory = directory
        self._facade: PendenciasFacade | None = None
        self._worker: PendenciasWorker | None = None

    # ------------------------------------------------------------- ciclo de vida
    @property
    def enabled(self) -> bool:
        return bool(self.pending.enabled)

    @property
    def worker(self) -> PendenciasWorker | None:
        return self._worker

    def facade(self) -> PendenciasFacade:
        if self._facade is None:
            self._facade = PendenciasFacade(
                self.pending,
                self.store,
                kick=(self._worker.kick if self._worker is not None else None),
                on_set_repo=self._gravar_repo,
                on_save_project=self._gravar_projeto,
                base=self.directory,
            )
        return self._facade

    def start(self) -> Any:
        """Sobe o worker da fila (um item por vez, retomado apos restart)."""
        if not self.enabled:
            return None
        if not self.store.pendencias_ready():
            logger.warning("pendencias: banco sem a tabela pending_items")
            return None
        if self._worker is not None and self._worker.running:
            return self._worker
        self._worker = PendenciasWorker(
            self.facade().service(),
            self._novo_job,
            notify=None,
            enabled=True,
            on_change=self._mudou,
            mark_file=self._marcar_no_md,
        )
        # O worker ignora o pedido quando nao ha loop rodando (CLI de turno
        # unico, teste): `start()` e' idempotente e o `kick` do card liga ele
        # de dentro do loop.
        self._worker.start()
        return self._worker

    def stop(self) -> None:
        """Para o worker. ``stop()`` do worker e' async; aqui e' o pedido."""
        if self._worker is not None:
            self._worker.enabled = False

    # ---------------------------------------------------------------- ganchos
    def _novo_job(self, item: dict[str, Any]) -> PendenciasJob:
        return PendenciasJob(self.pending, self.pi_config())

    def pi_config(self) -> Any:
        """`PiConfig` do motor (o `[pi]` do TOML). Sem ele, `pr` recusa."""
        return getattr(self.motor_cfg, "pi", None)

    def _marcar_no_md(self, item: dict[str, Any]) -> bool:
        """Gancho do worker: fecha a linha do `.md` quando o item entrega."""
        try:
            return self.facade().marcar_no_md(item)
        except Exception as exc:  # arquivo e' acessorio: nunca derruba a fila
            logger.debug("pendencias: marcar no .md falhou: %s", exc)
            return False

    def _mudou(self, item: dict[str, Any]) -> None:
        """Aviso de tela (o card redesenha sem esperar o turno)."""
        logger.debug("pendencias: item mudou: %s", item.get("id"))

    def _gravar_repo(self, projeto: str, repo: str) -> dict[str, Any]:
        """`[pendencias.repos]` no TOML (ou no legado `[backlog.repos]`)."""
        self.pending.repos[projeto.strip().lower()] = repo.strip()
        return {"ok": True, "project": projeto, "repo": repo}

    def _gravar_projeto(self, projeto: str, dados: dict[str, Any]) -> dict[str, Any]:
        """Registro de projetos em memoria + o `.md` correspondente."""
        from aya.pendencias.config import ProjetoConfig

        entrada = ProjetoConfig.model_validate({**dados, "nome": projeto})
        atual = self.pending.projeto(projeto)
        if atual is None:
            self.pending.projetos.append(entrada)
        else:
            self.pending.projetos = [
                entrada if str(p.nome).strip().lower() == projeto.strip().lower() else p
                for p in self.pending.projetos
            ]
        return entrada.model_dump()

    # ------------------------------------------------------------------ leitura
    def snapshot(self) -> dict[str, Any]:
        return self.facade().snapshot()

    def list_items(self, include_concluded: bool = True) -> list[dict[str, Any]]:
        return self.facade().list_items(include_concluded=include_concluded)

    # ------------------------------------------------------------------ escrita
    def add(self, texto: str, projeto: str = "") -> dict[str, Any]:
        """Item novo pelo chat/voz. ``projeto`` vazio = item solto."""
        return self.facade().add(texto, projeto)

    def run(self, item_id: int) -> dict[str, Any]:
        return self.facade().run(int(item_id))

    def remove(self, item_id: int) -> bool:
        return self.facade().remover(int(item_id))

    def concluir(self, item_id: int) -> dict[str, Any]:
        return self.facade().concluir(int(item_id))

    def set_item(self, item_id: int, campos: dict[str, Any]) -> dict[str, Any]:
        return self.facade().set_item(int(item_id), dict(campos or {}))

    def set_repo(self, projeto: str, repo: str) -> dict[str, Any]:
        """Projeto sem repositorio: o TOML e' a fonte (o card pede)."""
        from aya.pendencias.repos import validate_repo

        validate_repo(repo)
        return self.facade().set_repo(projeto, repo)

    def salvar_projeto(self, projeto: dict[str, Any]) -> dict[str, Any]:
        """Cria/atualiza um projeto (valida tipo+executor antes de gravar)."""
        return self.facade().salvar_projeto(dict(projeto or {}))

    def sync(self) -> dict[str, Any]:
        """Le' os `.md` das fontes e grava os itens (offline, sem rede)."""
        return self.facade().sync()

    async def sync_async(self) -> dict[str, Any]:
        # A leitura e' de arquivo: nao vale um thread pool so' para isso.
        return self.facade().sync()

    # ------------------------------------------------------- contrato do agente
    def pending_create(self, texto: str, projeto: str = "") -> dict[str, Any]:
        """Corpo da ferramenta ``anotar_pendencia`` (chamada pelo agente).

        Diferenca de contrato em relacao a ``add``: projeto desconhecido vira
        ``ValueError`` com a lista de projetos, porque quem le' e' o modelo —
        mensagem generica faria ele tentar de novo igual.
        """
        nome = " ".join(str(projeto or "").split())
        if nome:
            conhecidos = {
                str(grupo.get("project") or "").strip()
                for grupo in (self.snapshot().get("groups") or [])
            }
            if nome not in conhecidos:
                disponiveis = ", ".join(sorted(c for c in conhecidos if c)) or "nenhum"
                raise ValueError(
                    f"projeto desconhecido: {nome} (existem: {disponiveis}). "
                    "Use um deles ou omita o projeto."
                )
        return self.add(texto, nome)


__all__ = ["PendenciasService", "config_do_motor"]
