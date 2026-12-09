"""Comandos de barra (/status, /nota, /foco, /carteira, ...).

Era um mixin do ``Orchestrator`` (``CommandsMixin``). Virou colaborador
(F4.6): recebe no ``__init__`` o motor e le so' o que usa, declarado no
``Protocol`` abaixo. O ``Orchestrator`` cria o servico e delega os metodos
com o nome antigo, para os outros mixins, o perfil e as UIs nao precisarem
mudar.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Protocol

from aya.agent.providers.factory import normalize_provider
from aya.config import ECHO_LANGUAGES, ECHO_NAMES
from aya.controller.modes import all_personas, get_persona
from aya.controller.proactive import ReminderSpec, parse_reminder
from aya.controller.registration import RegistrationService


def escape_user(text: str) -> str:
    from rich.markup import escape

    return escape(str(text))


# Instrucao de traducao, system prompt e titulo da sessao por idioma do eco.
# O chines mantem o formato antigo (``中文 | pinyin``); ingles e frances saem
# so a traducao, que e o que cabe embaixo da bolha no web.
ECHO_PROMPTS: dict[str, tuple[str, str, str]] = {
    "zh": (
        "Traduza o texto abaixo para chinês simplificado e escreva também "
        "o pinyin. Responda APENAS no formato: 中文 | pinyin",
        "Você é um tradutor português-chinês. Seja fiel e conciso.",
        "Aya — 中文",
    ),
    "en": (
        "Translate the text below into natural English. Reply with ONLY the "
        "translation, no quotes and no notes.",
        "You are a Portuguese-to-English translator. Stay faithful and concise.",
        "Aya — English",
    ),
    "fr": (
        "Traduisez le texte ci-dessous en français naturel. Répondez UNIQUEMENT "
        "avec la traduction, sans guillemets ni commentaires.",
        "Vous êtes un traducteur portugais-français. Soyez fidèle et concis.",
        "Aya — Français",
    ),
}


def capabilities_logger():
    import logging

    return logging.getLogger("aya.capabilities")


class ComandoDeps(Protocol):
    """O que o servico de comandos le do motor (nada alem disso).

    Nada de ``self.cfg`` implicito: tudo vem por aqui. Os metodos declarados
    abaixo continuam no motor (outros mixins) e seguem sem mudar de lugar.
    """

    cfg: Any
    logger: logging.Logger
    #: UI do canal. `Any` de proposito: importar `TerminalUI` aqui quebraria a
    #: direcao das camadas (so' o CLI e o serve montam a interface).
    ui: Any
    store: Any
    index: Any
    brain: Any
    tts: Any
    client: Any
    directory: Path
    persona: Any
    channel: str
    conversation_id: int | None
    session_id: str
    #: Servico de pendencias; ``None`` so' num motor montado pela metade.
    pendencias: Any
    #: Servico de registro (F4.1): o atalho de preferencias passa por ele.
    _registration: RegistrationService
    _restart_requested: bool
    _echo_sessions: dict[str, str]
    _echo_cache: dict[str, dict[str, str]]
    _transition_lock: asyncio.Lock
    _resume_context: str
    _last_assistant_message_id: str | None

    def _mode_meta_key(self) -> str: ...

    async def select_mode(self, key: str) -> None: ...

    async def _handle_reminder(self, spec: ReminderSpec) -> None: ...

    async def _handle_consolidate(self, argument: str) -> None: ...

    async def _handle_dream(self, argument: str) -> None: ...

    def _toggle_continuous(self, argument: str) -> None: ...

    def _toggle_proactive(self, argument: str) -> None: ...


class CommandService:
    """Roteia os comandos de barra e executa os handlers do nucleo."""

    def __init__(self, deps: ComandoDeps) -> None:
        self.deps = deps

    async def _handle_pendencias(self, argumento: str) -> None:
        """Comando ``/pendencias`` (alias ``/backlog``): a colecao do motor.

        O despacho dos subcomandos mora em `_pendencias_*` (um por verbo): o
        corpo aqui so' escolhe qual. Sem subcomando, lista.
        """
        partes = argumento.strip().split(maxsplit=1)
        sub = partes[0].lower() if partes else ""
        resto = partes[1].strip() if len(partes) > 1 else ""
        servico = self._pendencias_servico()
        if servico is None:
            return
        if sub in {"sync", "sincronizar", "atualizar"}:
            await self._pendencias_sync(servico)
        elif sub in {"add", "novo", "adicionar"}:
            self._pendencias_add(servico, resto)
        elif sub in {"run", "executar", "enviar"}:
            self._pendencias_run(servico, resto)
        elif sub in {"remover", "remove", "apagar"}:
            self._pendencias_remover(servico, resto)
        elif sub in {"repo", "repositorio", "repositório"}:
            self._pendencias_repo(servico, resto)
        else:
            self._pendencias_listar(servico)

    def _pendencias_servico(self) -> Any:
        """Servico pronto para uso, ou `None` (ja avisou a pessoa)."""
        deps = self.deps
        servico = getattr(deps, "pendencias", None)
        if servico is None:
            deps.ui.warning("pendencias indisponiveis neste motor")
            return None
        if not servico.enabled:
            deps.ui.warning("pendencias desligadas (pendencias.enabled = false)")
            return None
        return servico

    async def _pendencias_sync(self, servico: Any) -> None:
        deps = self.deps
        try:
            resultado = await servico.sync_async()
        except RuntimeError as exc:
            deps.ui.error(str(exc))
            return
        deps.ui.success(
            f"pendencias: {resultado.get('pages', 0)} fonte(s), "
            f"{resultado.get('inserted', 0)} novo(s), "
            f"{resultado.get('updated', 0)} atualizado(s)"
        )

    def _pendencias_add(self, servico: Any, resto: str) -> None:
        deps = self.deps
        if not resto:
            deps.ui.warning("uso: /pendencias add [projeto:] texto")
            return
        projeto, texto = "", resto
        cabeca, _, corpo = resto.partition(":")
        if corpo and " " not in cabeca.strip():
            projeto, texto = cabeca.strip(), corpo.strip()
        try:
            item = servico.add(texto, projeto)
        except (ValueError, RuntimeError) as exc:
            deps.ui.error(str(exc))
            return
        deps.ui.success(
            f"pendencia #{item.get('id')} ({item.get('project') or 'chat'}): "
            f"{item.get('title')}"
        )

    def _pendencias_run(self, servico: Any, resto: str) -> None:
        deps = self.deps
        try:
            item = servico.run(int(resto))
        except (ValueError, KeyError, RuntimeError):
            deps.ui.warning("uso: /pendencias run <id>")
            return
        deps.ui.success(f"pendencia #{item.get('id')} na fila")

    def _pendencias_remover(self, servico: Any, resto: str) -> None:
        deps = self.deps
        try:
            removido = servico.remove(int(resto))
        except (ValueError, RuntimeError):
            deps.ui.warning("uso: /pendencias remover <id>")
            return
        deps.ui.info("removido" if removido else "item nao encontrado")

    def _pendencias_repo(self, servico: Any, resto: str) -> None:
        deps = self.deps
        partes = resto.split(maxsplit=1)
        if len(partes) < 2:
            deps.ui.warning("uso: /pendencias repo <projeto> <dono/repo>")
            return
        try:
            salvo = servico.set_repo(partes[0], partes[1])
        except (ValueError, RuntimeError) as exc:
            deps.ui.error(str(exc))
            return
        deps.ui.success(f"pendencias: {salvo.get('project')} = {salvo.get('repo')}")

    def _pendencias_listar(self, servico: Any) -> None:
        deps = self.deps
        grupos = servico.snapshot().get("groups") or []
        if not grupos:
            deps.ui.info("pendencias vazias; use /pendencias sync ou /pendencias add <texto>")
            return
        linhas = ["Pendencias:"]
        for grupo in grupos:
            linhas.append(f"[{grupo.get('project')}] ({grupo.get('repo')})")
            for item in grupo["items"]:
                linhas.append(
                    f"  #{item.get('id')} [{item.get('status')}] {item.get('title')}"
                )
        deps.ui.info("\n".join(linhas))

    async def _handle_command(self, text: str) -> bool:
        command, _, argument = text.partition(" ")
        command = command.lower().strip()
        argument = argument.strip()
        if command in {"/sair", "/quit", "/exit"}:
            self.deps.ui.info("até logo.")
            return True
        if command in {"/reiniciar", "/restart"}:
            self.deps._restart_requested = True
            self.deps.ui.info("reiniciando…")
            return True
        if command in {"/pendencias", "/pendências", "/backlog"}:
            await self._handle_pendencias(argument)
            return True
        if command in {"/", "/ajuda", "/help"}:
            self.deps.ui.help()
        elif command == "/status":
            await self._show_status()
        elif command in {"/tokens", "/consumo"}:
            await self._show_tokens()
        elif command in {"/novo", "/nova"}:
            await self._new_session()
        elif command == "/sessao":
            self.deps.ui.info(f"sessão do agente: {self.deps.session_id}")
        elif command == "/buscar":
            if not argument:
                self.deps.ui.warning("uso: /buscar <termo>")
            else:
                hits = await asyncio.to_thread(
                    self.deps.index.search,
                    argument,
                    max(5, self.deps.cfg.secondbrain.context_results),
                )
                self.deps.ui.search_results(hits)
        elif command == "/nota":
            if not argument:
                self.deps.ui.warning("uso: /nota <título>")
            else:
                try:
                    note = await asyncio.to_thread(self.deps.brain.read_note, argument)
                    self.deps.ui.print_note(note)
                except FileNotFoundError as exc:
                    self.deps.ui.warning(str(exc))
        elif command == "/indexar":
            self.deps.ui.info("reindexando Second Brain...")
            try:
                stats = await asyncio.to_thread(self.deps.index.reindex, True)
                self.deps.ui.success(
                    f"{stats['indexed']} nota(s) indexada(s), {stats['total']} no total"
                )
            except Exception as exc:
                self.deps.ui.error(f"falha ao indexar: {exc}")
        elif command in {"/modelo", "/modelos", "/model"}:
            await self._switch_model(argument)
        elif command in {"/modo", "/perfil", "/persona"}:
            await self._switch_mode(argument)
        elif command == "/voz":
            self._switch_voice(argument)
        elif command in {"/audiobook", "/audiolivro"}:
            await self._handle_audiobook(argument)
        elif command in {"/audiobooks", "/audiolivros"}:
            await self._handle_audiobooks_inbox()
        elif command == "/interromper":
            await self.deps.client.abort(self.deps.session_id)
            self.deps.tts.stop()
            self.deps.ui.info("interrupção enviada.")
        elif command in {"/lembrar", "/lembrete"}:
            if not argument:
                self.deps.ui.warning("uso: /lembrar <texto> em 30 minutos")
            else:
                spec = parse_reminder(argument, require_prefix=False)
                if spec is None:
                    self.deps.ui.warning("não entendi o horário. Ex.: /lembrar beber água em 30 minutos")
                else:
                    await self.deps._handle_reminder(spec)
        elif command == "/lembretes":
            self.deps.ui.reminders(self.deps.store.pending_reminders())
        elif command == "/cancelar":
            try:
                reminder_id = int(argument)
            except ValueError:
                self.deps.ui.warning("uso: /cancelar <id>")
            else:
                if self.deps.store.cancel_reminder(reminder_id):
                    self.deps.ui.success(f"lembrete #{reminder_id} cancelado")
                else:
                    self.deps.ui.warning(f"lembrete #{reminder_id} não encontrado")
        elif command == "/proativo":
            self.deps._toggle_proactive(argument)
        elif command in {"/continuo", "/contínuo"}:
            self.deps._toggle_continuous(argument)
        elif command in {"/fala", "/ouvir"}:
            self.deps._toggle_continuous("on")
        elif command in {"/texto", "/digitar"}:
            self.deps._toggle_continuous("off")
        elif command == "/contexto":
            self._toggle_context(argument)
        elif command in {"/rapido", "/rápido", "/fast"}:
            self._toggle_fast(argument)
        elif command in {"/chines", "/chinês", "/中文"}:
            self._toggle_chinese(argument)
        elif command in {"/pensando", "/pensar", "/thinking", "/raciocinio", "/raciocínio"}:
            self._toggle_reasoning(argument)
        elif command in {"/consolidar", "/memoria", "/memória"}:
            await self.deps._handle_consolidate(argument)
        elif command in {"/sonhar", "/sonho"}:
            await self.deps._handle_dream(argument)
        elif command in {"/preferencia", "/preferência"}:
            if not argument:
                self.deps.ui.warning("uso: /preferencia <texto>")
            else:
                await self.deps._registration.handle_preference(argument)
        elif command in {"/preferencias", "/preferências"}:
            text = self.deps.brain.load_preferences()
            self.deps.ui.print_markdown(text or "(sem preferências registradas)", "Preferências")
        elif command in {"/skill", "/skills", "/habilidade", "/habilidades"}:
            await self._show_skills(argument)
        elif command == "/confirmar":
            self._toggle_create_confirmation(argument)
        elif command in {"/autoaprovar", "/autoapprove"}:
            self._toggle_auto_approve(argument)
        elif command == "/historico":
            self._show_history()
        else:
            if await self._handle_profile_command(text):
                return True
            self.deps.ui.warning(f"comando desconhecido: {command} (use /ajuda)")
        return False

    async def _show_skills(self, argument: str) -> None:
        """`/skill [nome]`: lista as skills aprendidas ou mostra uma delas.

        A fonte e o disco (``SkillStore``): nada de cache aqui, senao a skill
        recem-salva nao apareceria. Sem skills ligadas ou sem nenhuma salva, a
        resposta diz o que fazer para criar a proxima.
        """
        deps = self.deps
        store = getattr(deps.client, "skills", None)
        if store is None:
            deps.ui.info("skills desligadas ([skills] enabled = false no config.toml)")
            return
        pedido = argument.strip()
        if pedido:
            try:
                skill = await asyncio.to_thread(store.get, pedido)
            except Exception as exc:
                deps.ui.warning(str(exc))
                return
            deps.ui.print_markdown(skill.render(), f"Skill: {skill.name}")
            return
        itens = await asyncio.to_thread(store.all)
        if not itens:
            deps.ui.info(
                "nenhuma skill aprendida ainda. Na conversa, peça \"guarde isso "
                "como skill\" depois de um procedimento que funcionou."
            )
            return
        linhas = [
            f"- **{item.name}** (`{item.slug}`): {item.description}" for item in itens
        ]
        deps.ui.print_markdown(
            "\n".join(linhas) + "\n\nUse `/skill <nome>` para ver o passo a passo.",
            f"Skills aprendidas ({len(itens)})",
        )

    async def _show_status(self) -> None:
        deps = self.deps
        health = await deps.client.health()
        sb_stats = deps.index.stats()
        mem = deps.store.stats()
        deps.ui.status(
            deps.directory,
            deps.session_id,
            deps.cfg.agent.model_slug(),
            sb_stats["notes"],
            deps.tts.provider,
        )
        deps.ui.info(f"provedor: {deps.client.endpoint} · saudável={bool(health)}")
        deps.ui.info(
            f"memória operacional: {mem['conversations']} conversa(s), "
            f"{mem['turns']} turno(s), {mem['records']} registro(s)"
        )
        pending = deps.store.reminder_stats()["pending"]
        deps.ui.info(
            f"proativo: {'ativo' if deps.cfg.proactive.enabled else 'desativado'} · "
            f"{pending} lembrete(s) pendente(s)"
        )
        deps.ui.info(f"second brain: {deps.brain.root} · {sb_stats}")
        deps.ui.info(f"modo ativo: {deps.persona.name} ({deps.persona.key})")
        fast_model = deps.cfg.agent.fast_model or "desligado"
        deps.ui.info(
            "economia: "
            f"contexto={deps.cfg.secondbrain.context_results}x"
            f"{deps.cfg.secondbrain.context_chars} chars · "
            f"histórico≤{deps.cfg.agent.max_history_messages} msgs/"
            f"{deps.cfg.agent.max_history_chars} chars · "
            f"ferramentas={'todas' if deps.cfg.agent.tools else 'desligadas'} · "
            f"resultado≤{deps.cfg.agent.tool_result_chars} chars · "
            f"resumo={deps.cfg.agent.history_summary} · "
            f"cache={'on' if deps.cfg.agent.cache_prompt else 'off'} · "
            f"modelo rápido={fast_model}"
        )
        usage_fn = getattr(deps.client, "usage", None)
        usage = usage_fn(deps.session_id) if callable(usage_fn) and deps.session_id else {}
        last = usage.get("last") or {}
        total = usage.get("total") or {}
        if last or total:
            last_in = int(last.get("input_tokens", 0))
            last_cached = int(last.get("cached_tokens", 0))
            share = f", {round(100 * last_cached / last_in)}% do input" if last_in else ""
            deps.ui.info(
                f"tokens: último turno {last_in} in "
                f"({last_cached} em cache{share}) / "
                f"{last.get('output_tokens', 0)} out · sessão "
                f"{total.get('input_tokens', 0)} in / "
                f"{total.get('output_tokens', 0)} out"
            )
        else:
            deps.ui.info("tokens: sem medição neste provedor/turno")

    async def _show_tokens(self) -> None:
        deps = self.deps
        usage_fn = getattr(deps.client, "usage", None)
        usage = (
            usage_fn(deps.session_id)
            if callable(usage_fn) and deps.session_id
            else {}
        )
        history = usage.get("history") or []
        total = usage.get("total") or {}
        if not history and not total:
            deps.ui.info("sem medição de tokens nesta sessão/provedor")
            return
        deps.ui.info(f"tokens da sessão {deps.session_id} (últimos turnos):")
        start = max(1, len(history) - 9)
        for number, item in enumerate(history[-10:], start=start):
            cached = int(item.get("cached_tokens", 0))
            deps.ui.info(
                f"  #{number}: {item.get('input_tokens', 0)} in "
                f"({cached} em cache) / {item.get('output_tokens', 0)} out"
            )
        deps.ui.info(
            f"total: {total.get('input_tokens', 0)} in / "
            f"{total.get('output_tokens', 0)} out · "
            f"{total.get('cached_tokens', 0)} vieram de cache"
        )

    async def _new_session(self) -> None:
        deps = self.deps
        async with deps._transition_lock:
            conv = deps.store.create_conversation(
                str(deps.directory),
                title="Nova sessão",
                mode=deps.persona.key,
                channel=deps.channel,
            )
            conversation_id = int(conv["id"])
            session = await deps.client.create_session(
                title=f"Aya — {deps.directory.name} · {deps.persona.name}",
                model=deps.client.model,
            )
            deps.store.set_session(conversation_id, session.id)
            deps.conversation_id = conversation_id
            deps.session_id = session.id
            deps._last_assistant_message_id = None
            deps._resume_context = ""
            deps.store.set_meta(deps._mode_meta_key(), deps.persona.key)
        deps.ui.success(f"nova sessão: {session.id}")

    async def _switch_model(self, argument: str) -> None:
        deps = self.deps
        for kind, text in await self.model_messages(argument):
            getattr(deps.ui, kind)(text)

    async def switch_provider(
        self, provider: str, model: str = ""
    ) -> list[tuple[str, str]]:
        """Entra num provedor (e modelo) pelo MESMO caminho do `/modelo`.

        Serve a tela do web (chat e painel), que precisa trocar provedor sem
        digitar comando. Sem `model`, o modelo vem de: ultimo usado naquele
        provedor -> padrao do preset -> o modelo atual.
        """
        from aya.agent.providers import PRESETS

        deps = self.deps
        nome = normalize_provider(provider)
        if nome not in PRESETS:
            raise ValueError(f"provedor desconhecido: {provider!r}")
        escolhido = (model or "").strip()
        if not escolhido:
            lembrado = str(deps.store.get_meta(f"model:{nome}") or "").strip()
            preset = PRESETS[nome]
            escolhido = lembrado or preset.default_model.strip() or deps.cfg.agent.model
        if not escolhido:
            raise ValueError("escolha um modelo para o provedor novo")
        return await self.model_messages(f"{nome}/{escolhido}")

    async def select_thinking(self, level: str) -> list[tuple[str, str]]:
        """Troca o nivel de raciocinio do modelo (estrategia do proximo turno).

        Grava em `agent.thinking` (TOML, com backup) e vale no proximo turno:
        o `ChatRequest` le o valor a cada passo. O valor `""` limpa o ajuste e
        devolve a decisao ao provedor.
        """
        from aya.config import (
            THINKING_LABELS,
            THINKING_LEVELS,
            model_env_override,
            save_agent_thinking,
        )

        deps = self.deps
        chave = str(level or "").strip().lower()
        if chave and chave not in THINKING_LEVELS:
            raise ValueError(f"nivel de raciocinio invalido: {level!r}")
        deps.cfg.agent.thinking = chave
        config_file = (
            Path(deps.cfg.config_file).expanduser() if deps.cfg.config_file else None
        )
        messages: list[tuple[str, str]] = []
        try:
            path = save_agent_thinking(chave, config_file)
            messages.append(("info", f"salvo em {path}"))
        except (OSError, ValueError) as exc:
            messages.append(("warning", f"não consegui salvar em config.toml: {exc}"))
        if model_env_override().count("AYA_AGENT_THINKING"):
            messages.append(
                (
                    "warning",
                    "atenção: AYA_AGENT_THINKING no ambiente/.env sobrescreve o "
                    "config ao iniciar",
                )
            )
        rotulo = THINKING_LABELS.get(chave, "padrão do provedor")
        return [("success", f"raciocínio da próxima mensagem: {rotulo}"), *messages]

    async def model_messages(self, argument: str) -> list[tuple[str, str]]:
        """Resposta do /modelo em pares (nível, texto).

        O terminal imprime cada par com ``ui.info``/``success``/``warning``; o
        Telegram junta o texto, porque a UI de lá é ``quiet``.
        """
        from aya.agent.providers import SHORTCUTS, resolve_shortcut
        from aya.agent.types import ModelRef

        value = (argument or "").strip()
        if not value:
            messages, _options = await self.show_model_options()
            return messages
        # Atalho (cc, ds, glm, turbo, zen): vem de tabela, sem consultar provedor.
        shortcut = resolve_shortcut(value, self._last_models())
        if shortcut is not None:
            provider, model = shortcut
            return await self._model_switch_messages(ModelRef(provider, model))
        if value.lower() in SHORTCUTS:
            # Atalho conhecido sem destino: o provedor nao tem padrao nem uso
            # anterior. Dizer isso e melhor do que tentar ``zen`` como modelo.
            return [
                (
                    "warning",
                    f"atalho '{value}' sem modelo definido; "
                    "use /modelo provider/model uma vez para memorizar",
                )
            ]
        if value.isdigit():
            messages, options = await self.show_model_options()
            index = int(value) - 1
            if not 0 <= index < len(options):
                return [("warning", f"número fora da lista (1-{len(options)})")]
            return await self._model_switch_messages(options[index].as_ref())
        if "/" in value:
            try:
                reference = ModelRef.parse(value)
            except ValueError as exc:
                return [("error", str(exc))]
            return await self._model_switch_messages(reference)
        # Sem barra: id do modelo. A lista ao vivo decide o provedor quando o
        # id existe em apenas um deles; senão vale o provedor atual.
        _messages, options = await self.show_model_options()
        matches = [item for item in options if item.model == value]
        if len(matches) == 1:
            reference = matches[0].as_ref()
        else:
            reference = ModelRef(
                provider_id=normalize_provider(self.deps.cfg.agent.provider),
                model_id=value,
            )
        return await self._model_switch_messages(reference)

    def _last_models(self) -> dict[str, str]:
        """Ultimo modelo usado em cada provedor (memoria por canal, sem rede)."""
        from aya.agent.providers import PRESETS

        deps = self.deps
        current = normalize_provider(deps.cfg.agent.provider)
        last = {current: deps.cfg.agent.model}
        for provider in PRESETS:
            remembered = deps.store.get_meta(f"model:{provider}")
            if remembered:
                last.setdefault(provider, remembered)
        return last

    async def show_model_options(self) -> tuple[list[tuple[str, str]], list]:
        """Lista numerada dos modelos e as opções cruas (para o seletor)."""
        from aya.agent.catalog import MAX_CHOICES, collect_models, render_choices
        from aya.agent.providers import SHORTCUTS

        deps = self.deps
        catalog = await collect_models(deps.cfg, client=deps.client)
        messages: list[tuple[str, str]] = []
        messages.append(
            (
                "info",
                "atalhos: "
                + " · ".join(f"/modelo {nome}" for nome in SHORTCUTS)
                + " (sem consultar a rede)",
            )
        )
        if catalog.options:
            messages.extend(("info", line) for line in render_choices(catalog.options))
            if len(catalog.options) > MAX_CHOICES:
                messages.append(
                    (
                        "info",
                        f"… e mais {len(catalog.options) - MAX_CHOICES}; "
                        "use o slug completo para escolher qualquer um",
                    )
                )
        messages.extend(("warning", f"{name}: {error}") for name, error in catalog.errors)
        if not catalog.options:
            messages.append(
                ("warning", "nenhum modelo listado; use /modelo provider/model")
            )
        current = (
            catalog.options[0].slug
            if catalog.options
            else deps.cfg.agent.model_slug()
        )
        messages.append(
            (
                "info",
                f"use /modelo <número> ou /modelo provider/model · atual: {current}",
            )
        )
        return messages, catalog.options

    async def _model_switch_messages(self, reference) -> list[tuple[str, str]]:
        deps = self.deps
        provider = normalize_provider(reference.provider_id)
        slug = f"{provider}/{reference.model_id}"
        previous = f"{normalize_provider(deps.cfg.agent.provider)}/{deps.cfg.agent.model}"
        previous_fast = deps.cfg.agent.fast_model
        deps.cfg.agent.apply_model(provider, reference.model_id)
        # O modelo rapido pertence ao provedor anterior: sem isso o id da
        # Command Code iria no request da DeepSeek (400 em pedido curto).
        deps.cfg.agent.fast_model = self._fast_model_for(provider)
        deps.store.set_meta("model", slug)
        deps.store.set_meta(f"model:{provider}", reference.model_id)
        messages: list[tuple[str, str]] = [
            ("success", f"modelo da próxima mensagem: {slug}")
        ]
        if previous == slug and previous_fast == deps.cfg.agent.fast_model:
            return messages
        # O AgentClient guarda o provedor pronto; sem descartar, endpoint e
        # chave antigos continuariam valendo ate reiniciar.
        reset = getattr(deps.client, "reset_provider", None)
        if callable(reset):
            await reset()
        messages.extend(
            self._save_model_choice(
                provider, reference.model_id, fast_model=deps.cfg.agent.fast_model
            )
        )
        return messages

    @staticmethod
    def _fast_model_for(provider: str) -> str:
        """Modelo rapido declarado no preset do provedor (vazio = nao roteia)."""
        from aya.agent.providers import PRESETS

        preset = PRESETS.get(provider)
        return preset.fast_model if preset else ""

    def _save_model_choice(
        self, provider: str, model: str, *, fast_model: str | None = None
    ) -> list[tuple[str, str]]:
        """Persiste a escolha no config.toml (nunca segredo, nunca meta)."""
        from aya.config import model_env_override, save_agent_model

        deps = self.deps
        messages: list[tuple[str, str]] = []
        config_file = (
            Path(deps.cfg.config_file).expanduser() if deps.cfg.config_file else None
        )
        try:
            path = save_agent_model(provider, model, config_file, fast_model=fast_model)
        except (OSError, ValueError) as exc:
            messages.append(("warning", f"não consegui salvar em config.toml: {exc}"))
            return messages
        messages.append(("info", f"salvo em {path}"))
        overrides = model_env_override()
        if overrides:
            messages.append(
                (
                    "warning",
                    "atenção: "
                    + ", ".join(overrides)
                    + " no ambiente/.env sobrescreve o config ao iniciar",
                )
            )
        return messages

    async def _show_dashboard(self) -> None:
        """Painel de abertura: foco, metas e lua.

        O nucleo nao sabe o que e "foco" nem "meta": pergunta ao perfil
        (`Capability.dashboard`) e entrega o dicionario de texto para a
        interface desenhar. Sem perfil, nao existe painel.
        """
        from aya import capabilities

        deps = self.deps
        dados = await capabilities.dashboard_payload(deps)
        if dados:
            deps.ui.dashboard(dados)

    async def _handle_profile_command(self, text: str) -> bool:
        """Executa comando instalado pelo perfil (``Capability.commands``).

        O nucleo nao conhece o assunto: procura o nome no registro e chama o
        handler do perfil com ``(self, argumento)``. Sem perfil, sempre False.
        """
        from aya.controller.command_catalog import find_command

        deps = self.deps
        comando, _, argumento = text.partition(" ")
        item = find_command(comando.lower().strip())
        if item is None or item.handler is None:
            return False
        try:
            await item.handler(deps, argumento.strip())
        except Exception as exc:  # comando do perfil quebrado nao derruba o chat
            capabilities_logger().warning(
                "comando do perfil falhou: %s", comando, exc_info=True
            )
            deps.ui.error(f"{comando} falhou: {exc}")
        return True

    async def _switch_mode(self, argument: str) -> None:
        deps = self.deps
        if not argument:
            deps.ui.info(f"modo atual: {deps.persona.name} ({deps.persona.key})")
            for item in all_personas(deps.cfg).values():
                deps.ui.info(f"  {item.key}: {item.name} — {item.summary}")
            return
        persona = get_persona(argument, deps.cfg)
        if persona is None:
            options = ", ".join(all_personas(deps.cfg))
            deps.ui.warning(f"modo desconhecido: {argument} (opções: {options})")
            return
        await deps.select_mode(persona.key)
        deps.ui.success(f"modo ativo: {persona.name} — {persona.summary}")

    async def _handle_audiobook(self, argument: str) -> None:
        """`/audiobook <arquivo> [titulo]`: narra um PDF/TXT da pasta de entrada."""
        deps = self.deps
        cfg = deps.cfg.audiobook
        if not cfg.enabled:
            deps.ui.warning("audiobook desligado (audiobook.enabled=false)")
            return
        if not argument:
            deps.ui.info(
                f"pasta de entrada: {deps.cfg.audiobook_inbox()}\n"
                f"saída: {deps.cfg.audiobook_outbox()}\n"
                "uso: /audiobook <arquivo.pdf> [título] · /audiobooks gera a pasta inteira"
            )
            return
        name, _, title = argument.partition(" ")
        inbox = deps.cfg.audiobook_inbox()
        source = Path(name).expanduser()
        if not source.is_file():
            source = inbox / name
        if not source.is_file():
            deps.ui.warning(f"não achei {name} (procurei também em {inbox})")
            return
        from aya.audiobook.jobs import AudiobookError, AudiobookJob, build_audiobook

        job = AudiobookJob(
            source=source,
            outbox=deps.cfg.audiobook_outbox(),
            cfg=cfg,
            tmp_dir=cfg.tmp_path(deps.cfg.resolved_data_dir()),
            title=title.strip(),
        )
        deps.ui.info(f"narrando {source.name} ({job.title})…")
        try:
            output = await build_audiobook(job)
        except AudiobookError as exc:
            deps.ui.error(f"audiobook falhou: {exc}")
            return
        deps.ui.success(f"audiobook pronto: {output}")

    async def _handle_audiobooks_inbox(self) -> None:
        from aya.audiobook.service import process_inbox

        deps = self.deps
        cfg = deps.cfg.audiobook
        inbox = deps.cfg.audiobook_inbox()
        deps.ui.info(f"conferindo {inbox}…")
        result = await process_inbox(
            cfg,
            inbox,
            deps.cfg.audiobook_outbox(),
            cfg.tmp_path(deps.cfg.resolved_data_dir()),
            logging.getLogger("aya.audiobook"),
        )
        if result.empty:
            deps.ui.info("nada novo na pasta de entrada.")
            return
        for path in result.done:
            deps.ui.success(str(path))
        for source, error in result.failed:
            deps.ui.error(f"{source.name}: {error}")

    def _switch_voice(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "ligar"}:
            deps.tts.enabled = True
            deps.ui.success("voz ativada")
        elif arg in {"off", "desligar"}:
            deps.tts.enabled = False
            deps.ui.success("voz desativada")
        elif arg in {"edge", "say", "none"}:
            deps.tts.set_provider(arg)
            deps.ui.success(f"provedor de voz: {arg}")
        elif not arg:
            deps.ui.info(
                f"voz={'ligada' if deps.tts.enabled else 'desligada'} · "
                f"provedor={deps.tts.provider}"
            )
        else:
            deps.ui.warning("uso: /voz on|off|edge|say|none")

    def _toggle_chinese(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        # `/chines en|fr` troca o idioma do eco sem sair do comando (o padrao
        # continua sendo o chines).
        if arg in ECHO_LANGUAGES:
            deps.cfg.interface.echo_language = arg
            deps.cfg.interface.chinese_echo = True
            deps.ui.success(f"eco em {self._echo_nome(arg)} ativado")
            return
        if arg in {"on", "off"}:
            deps.cfg.interface.chinese_echo = arg == "on"
        else:
            deps.cfg.interface.chinese_echo = not deps.cfg.interface.chinese_echo
        state = "ativado" if deps.cfg.interface.chinese_echo else "desativado"
        idioma = self._echo_nome(deps.cfg.interface.echo_language)
        deps.ui.success(f"eco em {idioma} {state}")

    @staticmethod
    def _echo_nome(chave: str) -> str:
        return ECHO_NAMES.get(str(chave or "zh").lower(), "chinês")

    @property
    def _echo_key(self) -> str:
        """Idioma do eco escolhido (zh | en | fr)."""
        chave = str(
            getattr(self.deps.cfg.interface, "echo_language", "zh") or "zh"
        ).lower()
        return chave if chave in ECHO_LANGUAGES else "zh"

    async def translate_zh(self, text: str) -> str:
        """Traduz para o idioma do eco (padrao chines, com pinyin)."""
        return await self.translate_echo(text, "zh")

    async def translate_echo(self, text: str, lang: str | None = None) -> str:
        """Traduz para o idioma do eco e devolve a linha pronta.

        Chines sai ``中文 | pinyin`` (comportamento antigo); ingles e frances
        saem so a traducao. O resultado fica em cache por idioma e a falha do
        modelo (rede, timeout) devolve string vazia — o eco e opcional.
        """
        deps = self.deps
        source = (text or "").strip()
        if not source:
            return ""
        codigo = str(lang or self._echo_key).lower()
        if codigo not in ECHO_LANGUAGES:
            codigo = "zh"
        cache = deps._echo_cache.setdefault(codigo, {})
        cached = cache.get(source)
        if cached:
            return cached
        instrucao, system, titulo = ECHO_PROMPTS[codigo]
        prompt = f"{instrucao}\n\nTexto: {source}"
        session_id = deps._echo_sessions.get(codigo)
        try:
            if not session_id:
                session = await deps.client.create_session(
                    title=titulo, model=deps.client.model
                )
                session_id = session.id
                deps._echo_sessions[codigo] = session_id
            response = await asyncio.wait_for(
                deps.client.prompt_sync(session_id, prompt, system=system),
                timeout=20.0,
            )
            output = " ".join(response.text.split()).strip()
            if output:
                cache[source] = output
                return output
        except Exception as exc:  # pragma: no cover - depende do modelo/rede
            deps.logger.warning("tradução %s falhou: %s", codigo, exc)
        return ""

    def _toggle_reasoning(self, argument: str) -> None:
        """Liga/desliga o raciocinio do modelo na tela (nao muda o do Telegram)."""
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "ligar", "ligado"}:
            deps.cfg.interface.show_reasoning = True
        elif arg in {"off", "desligar", "desligado"}:
            deps.cfg.interface.show_reasoning = False
        else:
            deps.cfg.interface.show_reasoning = not deps.cfg.interface.show_reasoning
        state = "ativado" if deps.cfg.interface.show_reasoning else "desativado"
        deps.ui.success(f"raciocínio na tela {state}")
        if not deps.cfg.interface.show_reasoning:
            deps.ui.hint("o Telegram tem interruptor próprio: /pensando no chat")

    def _toggle_fast(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.interface.fast = arg == "on"
        else:
            deps.cfg.interface.fast = not deps.cfg.interface.fast
        state = "ativado" if deps.cfg.interface.fast else "desativado"
        deps.ui.success(f"modo rápido {state}")

    def _toggle_context(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.secondbrain.auto_context = arg == "on"
        else:
            deps.cfg.secondbrain.auto_context = (
                not deps.cfg.secondbrain.auto_context
            )
        state = "ativado" if deps.cfg.secondbrain.auto_context else "desativado"
        deps.ui.success(f"contexto automático do Second Brain {state}")

    def _toggle_create_confirmation(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.secondbrain.confirm_create = arg == "on"
        else:
            deps.cfg.secondbrain.confirm_create = (
                not deps.cfg.secondbrain.confirm_create
            )
        state = (
            "pedindo confirmação"
            if deps.cfg.secondbrain.confirm_create
            else "sem confirmação"
        )
        deps.ui.success(f"criação de nota: {state}")

    def _toggle_auto_approve(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.agent.auto_approve = arg == "on"
        else:
            deps.cfg.agent.auto_approve = not deps.cfg.agent.auto_approve
        if deps.cfg.agent.auto_approve:
            deps.ui.warning(
                "auto-aprovação de ferramentas ATIVA: o agente pode executar "
                "comandos e editar arquivos sem perguntar."
            )
        else:
            deps.ui.success("auto-aprovação de ferramentas desativada")

    def _show_history(self) -> None:
        deps = self.deps
        assert deps.conversation_id is not None
        turns = deps.store.turns(deps.conversation_id, limit=10)
        if not turns:
            deps.ui.info("sem histórico nesta conversa.")
            return
        for turn in turns:
            text = str(turn["text"])
            if len(text) > 300:
                text = text[:300] + "..."
            deps.ui.console.print(
                f"[bold]{escape_user(turn['role'])}[/]: {escape_user(text)}"
            )
