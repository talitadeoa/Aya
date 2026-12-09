"""Registro de notas e preferencias no Second Brain.

Era um mixin do ``Orchestrator``. Virou colaborador (F4.1): recebe no
``__init__`` so' o que usa, declarado no ``Protocol`` abaixo. O
``Orchestrator`` cria o servico e delega os metodos com o nome antigo, para
os outros mixins e o perfil nao precisarem mudar.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from aya.config import Config
from aya.controller.intents import PendingIntent, RegisterIntent
from aya.memory.store import MemoryStore
from aya.secondbrain.notes import NoteConflict, SecondBrain


class RegistroDeps(Protocol):
    """O que o servico de registro le do motor (nada alem disso)."""

    cfg: Config
    store: MemoryStore
    brain: SecondBrain
    #: UI do canal. `Any` de proposito: importar `TerminalUI` aqui quebraria a
    #: direcao das camadas (so' o CLI e o serve montam a interface).
    ui: Any
    #: Servico de pendencias; ``None`` so' num motor montado pela metade.
    pendencias: Any
    conversation_id: int | None

    async def _speak(self, text: str) -> None: ...


def _resumo_do_pedido(pedido: PendingIntent, resultado: object) -> str:
    """Uma linha para a pessoa: o que mudou, sem JSON."""
    dados = resultado if isinstance(resultado, dict) else {}
    verbo = {
        "add": "anotada",
        "done": "concluída",
        "remove": "apagada",
        "edit": "editada",
        "move": "movida",
        "project_add": "projeto salvo",
        "project_edit": "projeto renomeado",
        "project_remove": "projeto apagado",
    }.get(pedido.action, pedido.action)
    partes = [verbo]
    item = dados.get("item") if isinstance(dados.get("item"), dict) else {}
    # O `#N` so' faz sentido para o que **e'** item (ou ja' foi). Projeto
    # renomeado/criado nao tem numero, e um "#0" na resposta confundiria.
    identificador: Any = ""
    if pedido.action in {"add", "done", "remove", "edit", "move"}:
        identificador = dados.get("id") or (item or {}).get("id") or pedido.id or ""
    if identificador:
        partes.append(f"#{identificador}")
    projeto = dados.get("project") or (item or {}).get("project") or pedido.projeto
    if projeto:
        partes.append(f"em {projeto}")
    titulo = ""
    if pedido.action in {"add", "done", "remove", "edit", "move"}:
        titulo = str((item or {}).get("title") or pedido.texto or "")
    if titulo:
        partes.append(f"“{titulo}”")
    if pedido.action == "project_remove":
        resultado_do_apagar = dados.get("result") or {}
        removidos = resultado_do_apagar.get("items")
        if removidos:
            partes.append(f"({removidos} item(ns) removido(s))")
    return " ".join(parte for parte in partes if str(parte).strip())


class RegistrationService:
    """Notas, preferencias e o atalho das pendencias no turno."""

    def __init__(self, deps: RegistroDeps) -> None:
        self.deps = deps
        # Cache do bloco de preferencias do prompt: mtime do arquivo e texto.
        # Mora aqui porque so' este servico le.
        self._prefs_cache = ""
        self._prefs_mtime: float = -1.0

    # ------------------------------------------------------------ pendencias
    async def handle_pending(self, pedido: PendingIntent) -> str:
        """Aplica o pedido de pendencia no motor e responde em uma linha.

        Este e' o atalho que dispensa o provedor: o parser de
        ``controller/intents.py`` ja' disse *o que* fazer, o
        ``PendenciasService`` (o mesmo que as rotas do card usam) faz, e o
        aviso de tela sai **antes** da resposta -- a tela muda no meio do
        turno, nao no fim. O texto volta para o canal (serve/Telegram) e some
        do chat quando e' vazio.
        """
        deps = self.deps
        servico = getattr(deps, "pendencias", None)
        if servico is None or not getattr(servico, "enabled", False):
            # Sem servico o pedido volta para o agente: la' o modelo tenta a
            # ferramenta (e falha com mensagem propria), em vez de ficarmos
            # mudos num pedido destrutivo.
            return ""
        try:
            resultado = await asyncio.to_thread(
                servico.pending_edit,
                pedido.action,
                **self.pending_kwargs(pedido),
            )
        except KeyError as exc:
            deps.ui.warning(f"não achei {exc.args[0] if exc.args else 'esse item'}.")
            return ""
        except (ValueError, RuntimeError) as exc:
            deps.ui.warning(str(exc))
            return ""
        mensagem = _resumo_do_pedido(pedido, resultado)
        deps.ui.success(mensagem)
        await deps._speak(mensagem)
        return mensagem

    @staticmethod
    def pending_kwargs(pedido: PendingIntent) -> dict[str, object]:
        """Campos que a acao usa (os outros nem aparecem no UPDATE)."""
        if pedido.action in {"remove", "done", "edit"}:
            return {"id": pedido.id, "texto": pedido.texto, "projeto": pedido.escopo}
        if pedido.action == "move":
            # `projeto` e' o destino; `escopo` diz de onde o item sai (quando o
            # pedido citou o projeto de origem).
            return {"id": pedido.id, "texto": pedido.texto, "projeto": pedido.projeto,
                    "escopo": pedido.escopo}
        if pedido.action == "add":
            return {"texto": pedido.texto, "projeto": pedido.projeto}
        if pedido.action == "project_remove":
            return {"projeto": pedido.projeto, "projetos": list(pedido.projetos)}
        return {
            "projeto": pedido.projeto,
            "texto": pedido.texto,
            "descricao": pedido.descricao,
            "executor": pedido.executor,
            "repo": pedido.repo,
            "novo": pedido.novo,
        }

    # ------------------------------------------------------------ preferencias
    def preferences_block(self) -> str:
        """Bloco de preferencias do prompt, com cache por mtime."""
        deps = self.deps
        path = deps.brain.preferences_path
        try:
            mtime = path.stat().st_mtime if path.is_file() else -1.0
        except OSError:
            mtime = -1.0
        if mtime != self._prefs_mtime:
            self._prefs_cache = deps.brain.load_preferences()
            self._prefs_mtime = mtime
        return self._prefs_cache

    async def handle_preference(self, text: str) -> None:
        deps = self.deps
        added = await asyncio.to_thread(deps.brain.append_preference, text, False)
        if added:
            self._prefs_mtime = -1.0
            deps.ui.success(f"preferência aprendida: {text}")
        else:
            deps.ui.info("essa preferência já estava registrada.")

    # ------------------------------------------------------------ notas
    async def handle_register(self, intent: RegisterIntent, original: str) -> None:
        deps = self.deps
        assert deps.conversation_id is not None
        content = intent.content.strip()
        if not content:
            content = await self._fallback_register_content()
            if not content:
                deps.ui.warning("não encontrei conteúdo para registrar.")
                return
            intent.content = content
        title = intent.title or "Nota sem titulo"
        links = await asyncio.to_thread(deps.brain.suggest_links, title, content, 3)
        folder = intent.folder or deps.cfg.secondbrain.default_folder
        deps.ui.note_preview(title, intent.tags, links, content, folder)
        if deps.cfg.secondbrain.confirm_create:
            ok = await asyncio.to_thread(deps.ui.confirm, "Criar esta nota no Second Brain?", False)
            if not ok:
                deps.ui.info("operação cancelada; nenhuma nota foi criada.")
                return
        try:
            note = await asyncio.to_thread(
                deps.brain.create_note,
                title,
                content,
                folder,
                intent.tags,
                links,
                True,
            )
        except NoteConflict as exc:
            deps.ui.warning(str(exc))
            return
        except Exception as exc:
            deps.ui.error(f"falha ao criar nota: {exc}")
            return

        deps.store.record_note(
            deps.conversation_id, intent.kind, str(note.path), note.title
        )
        deps.ui.success(f"nota criada: {note.rel_path}")
        await deps._speak(f"Nota criada: {note.title}")

    async def _fallback_register_content(self) -> str:
        deps = self.deps
        assert deps.conversation_id is not None
        for turn in reversed(deps.store.turns(deps.conversation_id, limit=6)):
            if turn["role"] == "assistant":
                return str(turn["text"])
        return ""


__all__ = ["RegistrationService", "RegistroDeps"]
