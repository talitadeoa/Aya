"""Fila serial do backlog: um item por vez, no loop do motor.

O estado da fila e o proprio banco (``status='queued'``): reiniciar o
``aya serve`` nao perde o pedido nem dispara duas vezes. O worker acorda por
evento (quando alguem despacha) e por tempo (a cada ``POLL_SECONDS``), e roda o
``BacklogJob`` em thread (git/gh/pi sao subprocessos bloqueantes).

Duas garantias:

* **serial** - ``max_running`` (padrao 1): dois itens no mesmo clone brigariam
  pelo branch. O segundo espera na fila.
* **notifica uma vez** - o aviso de PR pronto sai no fim da execucao do item;
  falha avisa com o motivo. ``notify`` e injetado pelo ``Orchestrator`` (que
  sabe se o Telegram esta ligado).

A limpeza de 7 dias roda uma vez por dia aqui (``prune``), nao na leitura do
card: a rota nao paga o custo e o item de chat concluido nao volta.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from aya.pendencias.job import BacklogJob, BacklogResult
from aya.pendencias.service import BacklogService

logger = logging.getLogger("aya.pendencias")

# Intervalo do tique: item despachado pelo chat e pego em ate ~5s.
POLL_SECONDS = 5.0
# Uma limpeza por dia e suficiente para "some depois de 7 dias".
PRUNE_INTERVAL_SECONDS = 6 * 60 * 60

Notifier = Callable[[str, dict[str, Any], BacklogResult], Any]


class BacklogWorker:
    """Consome ``queued`` do banco e leva cada item ate o PR."""

    def __init__(
        self,
        service: BacklogService,
        job_factory: Callable[[dict[str, Any]], BacklogJob],
        *,
        notify: Notifier | None = None,
        enabled: bool = True,
        on_change: Callable[[dict[str, Any]], None] | None = None,
        mark_file: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self.service = service
        self.job_factory = job_factory
        self.notify = notify
        self.enabled = enabled
        self.on_change = on_change
        # Gancho do arquivo (o `.md` e a fonte): o worker nao conhece caminho
        # de markdown -- quem sabe e a fachada, que injeta esta funcao.
        self.mark_file = mark_file
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._ultima_limpeza = 0.0
        self.processando: int | None = None

    # ------------------------------------------------------------------ ciclo
    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Liga o laco (idempotente; precisa estar no loop do motor).

        Sem loop rodando (CLI de turno unico, teste sincrono) nao cria a task:
        `asyncio.create_task` levanta e a coroutine ficaria "never awaited".
        Quem chama de dentro do loop (boot do motor, `kick` do card) liga de
        verdade.
        """
        if self.running:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        tarefa = self._task
        self._task = None
        if tarefa is not None:
            tarefa.cancel()
            try:
                await tarefa
            except (asyncio.CancelledError, Exception):
                pass

    def kick(self) -> None:
        """Acorda o laco agora (item novo na fila). Seguro fora do loop."""
        try:
            self._wake.set()
        except RuntimeError:  # pragma: no cover - loop diferente
            pass

    async def _loop(self) -> None:
        # Espera o motor terminar de subir (o clone pode nem existir ainda).
        await asyncio.sleep(2.0)
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=POLL_SECONDS)
            except TimeoutError:
                pass
            self._wake.clear()
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensivo
                logger.warning("backlog: falha no tique: %s", exc, exc_info=True)

    async def _tick(self) -> None:
        if not self.enabled:
            return
        await self._maybe_prune()
        # So `running` conta para o limite: contar `queued` travava a fila (o
        # primeiro item enfileirado nunca era pego).
        if self.service.running_count() >= self._max_running():
            return
        item = self.service.next_queued()
        if item is None:
            return
        await self.run_item(item)

    def _max_running(self) -> int:
        # Um por vez e o padrao; mais de um exigiria clones separados por item.
        return 1

    async def _maybe_prune(self) -> None:
        import time

        agora = time.monotonic()
        if agora - self._ultima_limpeza < PRUNE_INTERVAL_SECONDS:
            return
        self._ultima_limpeza = agora
        removidos = await asyncio.to_thread(self.service.prune)
        if removidos:
            logger.info("backlog: %d item(ns) de chat antigos removidos", removidos)

    # -------------------------------------------------------------- execucao
    async def run_item(self, item: dict[str, Any]) -> BacklogResult:
        """Executa um item ja enfileirado (marca running -> pr|failed)."""
        item_id = int(item.get("id") or 0)
        self.processando = item_id
        self.service.mark_running(
            item_id,
            branch=str(item.get("branch") or ""),
            repo=str(item.get("repo") or ""),
        )
        self._avisar("backlog_started", item_id)
        try:
            job = self.job_factory(item)
            resultado = await asyncio.to_thread(job.execute, item)
        except Exception as exc:  # job_factory quebrado nao pode travar a fila
            logger.warning("backlog: item %s quebrou: %s", item_id, exc, exc_info=True)
            resultado = BacklogResult(ok=False, error=f"falha ao montar o job: {exc}")
        finally:
            self.processando = None

        if resultado.ok:
            if resultado.executor == "pasta" or (not resultado.pr_url and resultado.artifact):
                self.service.mark_artifact(
                    item_id, resultado.artifact, detail=resultado.detail
                )
            else:
                self.service.mark_pr(
                    item_id,
                    pr_url=resultado.pr_url,
                    pr_number=resultado.pr_number,
                    detail=resultado.detail,
                )
        else:
            self.service.mark_failed(
                item_id, resultado.error or "falhou sem mensagem", detail=resultado.detail
            )
        atual = self.service.get(item_id) or item
        if resultado.ok:
            # O `.md` e a fonte: item entregue vira `- [x]` no arquivo (com o
            # `[id:N]` que o sync escreveu). Vale para os tres executores.
            self.marcar_no_md(atual)
        self._avisar("backlog_finished", item_id, atual, resultado)
        await self._notificar(item_id, atual, resultado)
        return resultado

    def _avisar(
        self,
        tipo: str,
        item_id: int,
        item: dict[str, Any] | None = None,
        resultado: BacklogResult | None = None,
    ) -> None:
        """Gancho para a UI emitir evento (o web escuta por SSE)."""
        if self.on_change is None:
            return
        try:
            self.on_change(
                {
                    "type": tipo,
                    "id": item_id,
                    "item": item or {},
                    "ok": bool(resultado.ok) if resultado else False,
                }
            )
        except Exception as exc:  # notificacao nao derruba a execucao
            logger.debug("backlog: on_change falhou: %s", exc)

    async def _notificar(
        self, item_id: int, item: dict[str, Any], resultado: BacklogResult
    ) -> None:
        if self.notify is None:
            return
        try:
            retorno = self.notify(str(item.get("status") or ""), item, resultado)
            if asyncio.iscoroutine(retorno):
                await retorno
        except Exception as exc:  # aviso nunca derruba o worker
            logger.warning("backlog: falha ao avisar sobre o item %s: %s", item_id, exc)

    def marcar_no_md(self, item: dict[str, Any]) -> bool:
        """Escreve ``- [x]`` no `.md` do projeto (o arquivo e a fonte).

        Fica no worker (e nao na fachada) porque o fim da execucao e o unico
        momento em que o item esta garantidamente concluido. Falha de escrita
        so vira log: o banco ja tem o estado e o card nao depende do arquivo.
        """
        if self.mark_file is None:
            return False
        try:
            return bool(self.mark_file(item))
        except Exception as exc:  # arquivo sem permissao nao derruba o item
            logger.warning("backlog: nao consegui marcar o item no .md: %s", exc)
            return False

    # --------------------------------------------------------------- despacho
    def enqueue(self, item_id: int) -> dict[str, Any]:
        """Marca o item como ``queued`` e acorda o worker (levanta KeyError)."""
        if not self.enabled:
            raise RuntimeError("backlog desligado (backlog.enabled = false)")
        item = self.service.mark_queued(item_id)
        self.kick()
        return item

    def describe(self) -> dict[str, Any]:
        """Estado do worker para o cabecalho do card."""
        return {
            "enabled": bool(self.enabled),
            "running": self.running,
            "processing": self.processando,
            "prune_days": self.service.prune_days,
            "as_of": datetime.now().astimezone().isoformat(timespec="seconds"),
        }


__all__ = ["POLL_SECONDS", "PRUNE_INTERVAL_SECONDS", "BacklogWorker"]
