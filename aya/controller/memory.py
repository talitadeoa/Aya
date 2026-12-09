"""Rotina de memoria diaria: consolida o dia e expõe o comando /consolidar.

Era um mixin do ``Orchestrator``. Virou colaborador (F4.3): a classe pura
``MemoryService`` recebe no ``__init__`` so' o que usa, declarado no
``Protocol`` abaixo. O ``Orchestrator`` cria o servico e delega os metodos com
o nome antigo, para os lacos e o agendador nao precisarem mudar.

O servico nao herda mais ``OrchestratorContract``: o que ele toca no motor
esta' em ``MemoriaDeps`` e o resto vem por ``self.deps``.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from aya.config import Config
from aya.control.automations import Automation
from aya.control.runs import record_run
from aya.controller.proactive import in_quiet_hours
from aya.memory.consolidation import DailyMemory, parse_day
from aya.memory.dream import Dreamer, dream_recap, dream_target_day, in_dream_window
from aya.memory.store import MemoryStore
from aya.secondbrain.index import SecondBrainIndex
from aya.secondbrain.notes import SecondBrain


class MemoriaDeps(Protocol):
    """O que o servico de memoria le do motor (nada alem disso).

    ``_dream_report_last_attempt`` continua **no Orchestrator**: o "rodar
    agora" das rotinas zera relogios por nome (``_ROUTINE_CLOCKS``), e o reset
    teria de achar o atributo no mesmo objeto. O servico le/grava por aqui.
    """

    cfg: Config
    store: MemoryStore
    brain: SecondBrain
    index: SecondBrainIndex
    # `Any`: importar TerminalUI aqui quebraria a direcao das camadas.
    ui: Any
    logger: Any
    directory: Any
    client: Any
    #: Estado no motor (outros mixins usam para pausar o laco).
    _busy: bool
    _recording: bool
    _listening: bool
    #: Relogio do aviso do sonho; resetado por string pelo disparo manual.
    _dream_report_last_attempt: float
    #: Tarefa do laco: continua no motor (contrato e `center.py` a observam);
    #: o servico cria e encerra, mas o dono do atributo e' o Orchestrator.
    _memory_task: asyncio.Task[None] | None

    async def _say_proactive(self, text: str, count: bool = True) -> None: ...

    # Chamados via motor (`self.deps.<x>`): preserva o override do perfil e o
    # `monkeypatch` dos testes no ponto de entrada, como antes da F4.3.
    async def consolidate_day(
        self,
        day: date | None = None,
        *,
        force: bool = False,
        timeout_seconds: float | None = None,
    ) -> str | None: ...

    async def dream_day(
        self,
        day: date | None = None,
        *,
        force: bool = False,
        timeout_seconds: float | None = None,
    ) -> str | None: ...

    async def discard_dream(self, day: date) -> str | None: ...

    async def _consolidate_previous_day(self) -> None: ...

    async def _dream_catch_up(self) -> None: ...

    async def _maybe_dream_report(self, now: datetime) -> None: ...

    def _routine_on(self, routine_id: str, overrides: dict[str, bool] | None = None) -> bool: ...

    async def _run_routine(
        self,
        routine_id: str,
        handler: Any,
        now: datetime,
        *,
        overrides: dict[str, bool] | None = None,
    ) -> None: ...


class MemoryService:
    """Consolidacao diaria, sonho e o aviso do sonho no dia seguinte."""

    def __init__(self, deps: MemoriaDeps) -> None:
        self.deps = deps
        # Caches: nascem aqui (F4.3); nenhum outro mixin os toca.
        self._daily_memory_cache: DailyMemory | None = None
        self._dreamer_cache: Dreamer | None = None

    def _daily_memory(self) -> DailyMemory:
        deps = self.deps
        if self._daily_memory_cache is None:
            self._daily_memory_cache = DailyMemory(
                deps.cfg,
                deps.store,
                deps.brain,
                deps.index,
                deps.client,
                deps.directory,
                deps.logger,
            )
        return self._daily_memory_cache

    async def consolidate_day(
        self,
        day: date | None = None,
        *,
        force: bool = False,
        timeout_seconds: float | None = None,
    ) -> str | None:
        return await self._daily_memory().consolidate(
            day, force=force, timeout_seconds=timeout_seconds
        )

    def _dreamer(self) -> Dreamer:
        deps = self.deps
        if self._dreamer_cache is None:
            self._dreamer_cache = Dreamer(
                deps.cfg,
                deps.store,
                deps.brain,
                deps.index,
                deps.client,
                deps.directory,
                deps.logger,
            )
        return self._dreamer_cache

    async def dream_day(
        self,
        day: date | None = None,
        *,
        force: bool = False,
        timeout_seconds: float | None = None,
    ) -> str | None:
        return await self._dreamer().dream(
            day, force=force, timeout_seconds=timeout_seconds
        )

    async def _maybe_consolidate(self, now: datetime, *, trigger: str = "schedule") -> None:
        """Consolida o dia (chamado pelo handler da automacao ``memory:daily``)."""
        deps = self.deps
        cfg = deps.cfg.memory
        if not cfg.enabled:
            return
        if now.strftime("%H:%M") < cfg.at:
            return
        day = now.date()
        async with record_run(
            deps.store,
            kind="memory",
            automation="memory:daily",
            trigger=trigger,
            delivery="local",
        ) as run:
            path = await self.deps.consolidate_day(day)
            run.detail = "memoria do dia consolidada" if path else "nada a consolidar"

    async def _maybe_dream(self, now: datetime, *, trigger: str = "schedule") -> None:
        """Sonha de madrugada, depois da consolidacao e quando ociosa.

        A janela e ``[dream_at, dream_until)`` e pode virar a meia-noite: o
        padrao (02:00 -> 08:00) sonha sobre o dia que acabou. Ficar fora da
        janela nao perde o sonho: ele entra na proxima madrugada, ainda sobre
        o mesmo dia, porque a guarda e por dia sonhado.
        """
        deps = self.deps
        cfg = deps.cfg.memory
        if not cfg.enabled or not cfg.dream_enabled:
            return
        if not in_dream_window(now, cfg.dream_at, cfg.dream_until):
            return
        day = dream_target_day(now)
        # O sonho costura o dia com o passado; garante a memoria do dia antes.
        await self.deps.consolidate_day(day)
        async with record_run(
            deps.store,
            kind="dream",
            automation="memory:dream",
            trigger=trigger,
            delivery="local",
        ) as run:
            path = await self.deps.dream_day(day)
            run.detail = "sonho escrito" if path else "nada a sonhar"

    async def _maybe_dream_report(self, now: datetime) -> None:
        """Avisa sobre o sonho da noite passada, uma vez, no dia seguinte.

        Sai pelo canal em uso (TUI fala, Telegram manda no chat) e nao conta
        como iniciativa: ``count=False`` mantem o ``daily_max`` da proatividade
        intacto, senao o sonho roubaria um dos avisos do dia. Respeita as quiet
        hours, entao um reboot as 3h nao acorda ninguem; o aviso espera.
        """
        deps = self.deps
        cfg = deps.cfg.memory
        if not cfg.enabled or not cfg.dream_enabled or not cfg.dream_notify:
            return
        # /proativo off e silencio total: o aviso nao fura a escolha dela.
        if not deps.cfg.proactive.enabled:
            return
        if now.strftime("%H:%M") < cfg.dream_notify_at:
            return
        if in_quiet_hours(now, deps.cfg.proactive.quiet_hours):
            return
        day = dream_target_day(now)
        path = deps.store.get_meta(f"memory_dreamed:{day.isoformat()}")
        if not path:
            return
        key = f"memory_dream_reported:{day.isoformat()}"
        # Se o envio falhar, nao adianta tentar a cada 60s: espera o mesmo
        # espaco do briefing entre tentativas. O 0.0 e "nunca tentou": compara-lo
        # com `monotonic()` sozinho suprime o primeiro aviso quando a maquina
        # acabou de ligar (uptime < retry_minutes), e o CI roda num runner novo.
        if (
            deps._dream_report_last_attempt
            and time.monotonic() - deps._dream_report_last_attempt
            < cfg.retry_minutes * 60
        ):
            return
        # Reserva antes de falar: TUI e servico do Telegram podem coexistir.
        if not deps.store.claim_meta(key, "sending"):
            return
        deps._dream_report_last_attempt = time.monotonic()
        try:
            note = await asyncio.to_thread(deps.brain.read_note, str(path))
            aviso = dream_recap(day, note)
        except Exception as exc:
            deps.logger.warning("sonho: nao consegui ler a nota para avisar: %s", exc)
            deps.store.delete_meta(key)
            return
        if not aviso:
            deps.logger.warning(
                "sonho de %s sem frase nem pergunta: aviso nao enviado", day.isoformat()
            )
            deps.store.delete_meta(key)
            return
        try:
            await deps._say_proactive(aviso, count=False)
        except Exception as exc:  # pragma: no cover - depende da interface
            deps.logger.warning("sonho: falha ao avisar: %s", exc)
            deps.store.delete_meta(key)
            return
        deps.store.set_meta(key, now.isoformat(timespec="seconds"))
        deps.logger.info("sonho: aviso de %s enviado", day.isoformat())

    async def _dream_catch_up(self) -> None:
        """Sonha o dia que ficou sem sonho se a Aya estava desligada as 2h.

        So vale de manha (antes do meio-dia): depois disso, sonhar com a noite
        que passou seria escrever a madrugada no meio da tarde. Dentro da janela
        normal o laco cuida sozinho, entao aqui nao se faz nada.
        """
        deps = self.deps
        cfg = deps.cfg.memory
        if not cfg.enabled or not cfg.dream_enabled:
            return
        now = datetime.now().astimezone()
        if now.hour >= 12:
            return
        if in_dream_window(now, cfg.dream_at, cfg.dream_until):
            return
        day = dream_target_day(now)
        if deps.store.get_meta(f"memory_dreamed:{day.isoformat()}"):
            return
        await self.deps.consolidate_day(day)
        await self.deps.dream_day(day)

    async def _consolidate_previous_day(self) -> None:
        """Recupera o dia anterior se a Aya nao estava aberta na hora certa."""
        if not self.deps.cfg.memory.enabled:
            return
        yesterday = datetime.now().astimezone().date() - timedelta(days=1)
        await self.deps.consolidate_day(yesterday)

    # ------------------------------------------------------- handlers (fase C)
    async def _automation_memory(
        self,
        item: Automation,
        now: datetime,
        *,
        trigger: str = "schedule",
        attempt: int = 1,
    ) -> bool:
        deps = self.deps
        if not deps.cfg.memory.enabled:
            return False
        antes = deps.store.get_meta(f"memory_consolidated:{now.date().isoformat()}")
        await self._maybe_consolidate(now, trigger=trigger)
        depois = deps.store.get_meta(f"memory_consolidated:{now.date().isoformat()}")
        # Nada a consolidar nao e falha: a conclusao (ou a ausencia de turnos)
        # ja foi registrada no run. O que importa e nao marcar retry.
        return bool(depois) or bool(antes)

    async def _automation_dream(
        self,
        item: Automation,
        now: datetime,
        *,
        trigger: str = "schedule",
        attempt: int = 1,
    ) -> bool:
        deps = self.deps
        if not deps.cfg.memory.enabled or not deps.cfg.memory.dream_enabled:
            return False
        day = dream_target_day(now)
        antes = deps.store.get_meta(f"memory_dreamed:{day.isoformat()}")
        await self._maybe_dream(now, trigger=trigger)
        depois = deps.store.get_meta(f"memory_dreamed:{day.isoformat()}")
        return bool(depois) or bool(antes)

    # ------------------------------------------------------------ ciclo de vida
    def start(self) -> None:
        """Liga o laco de memoria (idempotente)."""
        deps = self.deps
        if not deps.cfg.memory.enabled:
            return
        if deps._memory_task is not None and not deps._memory_task.done():
            return
        # O atributo mora no motor (o `_shutdown` e o painel o observam).
        deps._memory_task = asyncio.create_task(self._memory_loop())

    def _start_memory_worker(self) -> None:
        """Liga a rotina de memoria (catch-up + aviso do sonho).

        A consolidacao e o sonho sao automacoes governaveis (fase C): quem
        decide a hora e o ``_scheduler_loop``. Este worker fica com o que nao
        tem horario declarado: recuperar o dia anterior e o sonho perdido no
        boot, e o aviso do sonho no dia seguinte.
        """
        self.start()

    @property
    def task(self) -> asyncio.Task[None] | None:
        """A tarefa do laco (atalho para quem le pelo servico)."""
        return self.deps._memory_task

    async def stop(self, timeout: float = 15.0) -> None:
        """Encerra o laco como o ``_shutdown`` do motor fazia.

        Espera o ``asyncio.shield`` ate' ``timeout`` e so' entao cancela.
        Oferecido ao motor; hoje o ``_shutdown`` ainda opera direto em
        ``_memory_task`` (mesmo objeto), entao o resultado e' identico.
        """
        deps = self.deps
        tarefa = deps._memory_task
        if tarefa is None:
            return
        if not tarefa.done():
            try:
                await asyncio.wait_for(asyncio.shield(tarefa), timeout=timeout)
            except Exception:
                tarefa.cancel()
                try:
                    await tarefa
                except (asyncio.CancelledError, Exception):
                    pass
        deps._memory_task = None

    async def _memory_loop(self) -> None:
        deps = self.deps
        try:
            if deps._routine_on("memory:previous_day"):
                await self.deps._consolidate_previous_day()
        except Exception as exc:  # pragma: no cover - depende do provedor
            deps.logger.warning("consolidação do dia anterior falhou: %s", exc)
        try:
            if deps._routine_on("memory:dream_catch_up"):
                await self.deps._dream_catch_up()
        except Exception as exc:  # pragma: no cover - depende do provedor
            deps.logger.warning("sonho atrasado falhou: %s", exc)
        while True:
            await asyncio.sleep(60.0)
            if not deps.cfg.memory.enabled:
                continue
            if deps._busy or deps._recording or deps._listening:
                continue
            try:
                now = datetime.now().astimezone()
                # Consolidacao, sonho e briefings saem pelo agendador unico;
                # aqui so o aviso do sonho (sem horario declarado na tabela).
                await deps._run_routine(
                    "memory:dream_report", self.deps._maybe_dream_report, now
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - depende do provedor
                deps.logger.warning("falha na memória diária: %s", exc)

    # ---------------------------------------------------------------- comandos
    async def _handle_consolidate(self, argument: str) -> None:
        deps = self.deps
        day, force = parse_day(argument)
        deps.ui.info(f"consolidando a memória de {day.isoformat()}…")
        try:
            path = await self.deps.consolidate_day(
                day, force=force, timeout_seconds=deps.cfg.memory.llm_timeout_seconds
            )
        except Exception as exc:
            deps.ui.error(f"falha ao consolidar: {exc}")
            return
        if path:
            deps.ui.success(f"memória do dia salva em {path}")
        else:
            deps.ui.info("nada novo para consolidar (ou já consolidado)")

    async def discard_dream(self, day: date) -> str | None:
        """Esquece o sonho de um dia: nota para a lixeira e dia marcado.

        E o equivalente ao "descarta" da revisao de fatos. A marca
        ``memory_dream_forgotten:<dia>`` impede que o catch-up da manha sonhe o
        mesmo dia outra vez, o que tornaria o descarte inutil.
        """
        deps = self.deps
        path = deps.store.get_meta(f"memory_dreamed:{day.isoformat()}")
        if not path:
            return None
        moved = await asyncio.to_thread(
            deps.brain.delete_note, str(path), confirm=True
        )
        deps.store.delete_meta(f"memory_dreamed:{day.isoformat()}")
        deps.store.delete_meta(f"memory_dream_reported:{day.isoformat()}")
        deps.store.set_meta(
            f"memory_dream_forgotten:{day.isoformat()}",
            datetime.now().astimezone().isoformat(timespec="seconds"),
        )
        deps.logger.info("sonho de %s descartado em %s", day.isoformat(), moved)
        return str(moved)

    async def _handle_dream(self, argument: str) -> None:
        deps = self.deps
        if "descart" in (argument or "").lower():
            limpo = re.sub(r"\bdescart\w*", " ", argument or "", flags=re.IGNORECASE)
            day, _force = parse_day(limpo)
            try:
                moved = await self.deps.discard_dream(day)
            except Exception as exc:
                deps.ui.error(f"falha ao descartar o sonho: {exc}")
                return
            if moved:
                deps.ui.success(f"sonho de {day.isoformat()} descartado (lixeira: {moved})")
            else:
                deps.ui.info(f"não há sonho de {day.isoformat()} para descartar")
            return
        day, force = parse_day(argument)
        deps.ui.info(f"sonhando sobre {day.isoformat()}…")
        try:
            await self.deps.consolidate_day(day)
            path = await self.deps.dream_day(
                day, force=force, timeout_seconds=deps.cfg.memory.llm_timeout_seconds
            )
        except Exception as exc:
            deps.ui.error(f"falha ao sonhar: {exc}")
            return
        if path:
            deps.ui.success(f"sonho salvo em {path}")
            # Pedido na mao conta como ja visto: sem isso o laco de memoria
            # mandaria o mesmo aviso no chat logo depois, em duplicidade.
            deps.store.set_meta(
                f"memory_dream_reported:{day.isoformat()}",
                datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            try:
                note = deps.brain.read_note(path)
                aviso = dream_recap(day, note)
            except Exception:
                aviso = ""
            if aviso:
                deps.ui.print_markdown(aviso, "Sonho")
        else:
            deps.ui.info("nada para sonhar (ou já sonhado)")


__all__ = ["MemoriaDeps", "MemoryService"]
