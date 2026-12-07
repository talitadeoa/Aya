"""UI sem tela: captura o texto em vez de desenhar.

Canal remoto (Telegram) nao tem terminal. Os comandos de barra produzem a
resposta com ``ui.info``/``ui.success``/``ui.reminders`` em vez de devolver
texto; com ``TerminalUI(quiet=True)`` essa saida era descartada e o chat
recebia "Concluído.". Aqui cada chamada vira texto numa fila, e quem chama
decide para onde mandar (``drain()``).

O que e visual e nao cabe num chat (banner, status ao vivo, barras de
progresso, painel ASCII) continua sendo engolido: ``quiet=True`` desliga o
desenho, e so os metodos abaixo trocam a tabela Rich por linhas de texto.
"""

from __future__ import annotations

import io
import re

from rich.console import Console

from aya.interface.terminal import TerminalUI

# Largura de render das tabelas que sobram (o Telegram usa fonte proporcional,
# mas 60 quebra menos que os 80 do terminal).
WIDTH = 60

# Espaco no fim da linha e linha em branco sobrando nao contam como mensagem.
_BLANK = re.compile(r"[ \t]+$", re.MULTILINE)


def _clean(text: str) -> str:
    return _BLANK.sub("", text).strip("\n").strip()


class PlainTextUI(TerminalUI):
    """``TerminalUI`` que acumula a saida em texto puro (drenavel)."""

    def __init__(self) -> None:
        self._buffer = io.StringIO()
        console = Console(
            file=self._buffer,
            width=WIDTH,
            force_terminal=False,
            color_system=None,
            highlight=False,
            soft_wrap=False,
        )
        super().__init__(console=console, quiet=True)
        self._outbox: list[str] = []

    # ------------------------------------------------------------- captura
    def _print(self, *args, **kwargs) -> None:
        with self._lock:
            start = self._buffer.tell()
            self.console.print(*args, **kwargs)
            rendered = self._buffer.getvalue()[start:]
            self._buffer.seek(start)
            self._buffer.truncate()
        text = _clean(rendered)
        if text:
            self._outbox.append(text)

    def drain(self) -> str:
        """Devolve tudo o que foi escrito desde o ultimo ``drain``."""
        with self._lock:
            chunks = self._outbox
            self._outbox = []
        return "\n\n".join(chunks).strip()

    # ------------------------------------------------- o que nao e tabela
    def help(self) -> None:
        from aya.controller.command_catalog import as_rows

        linhas = [f"{uso} — {descricao}" for uso, descricao in as_rows()]
        self._print("\n".join(linhas))

    def reminders(self, rows) -> None:
        if not rows:
            self.info("nenhum lembrete pendente")
            return
        linhas = []
        for row in rows:
            when = str(row["due_at"])
            try:
                from datetime import datetime

                when = datetime.fromisoformat(when).strftime("%d/%m %H:%M")
            except ValueError:
                pass
            linhas.append(f"#{row['id']} {when} — {row['text']}")
        self.info("\n".join(linhas))

    def print_markdown(self, text: str, title: str | None = None) -> None:
        # Renderizar Markdown num chat de fonte proporcional so atrapalha:
        # o texto cru (ja legivel) e o que a pessoa quer ler.
        body = (text or "").strip()
        if not body:
            return
        self._print(f"{title}\n\n{body}" if title else body)

    def print_note(self, note) -> None:
        body = (note.body or "").strip()
        self._print(f"{note.title} ({note.rel_path})\n\n{body}")

    def note_preview(self, title, tags, links, content, folder) -> None:
        linhas = [
            f"pasta: {folder}",
            f"tags: {', '.join(tags) or '-'}",
        ]
        if links:
            linhas.append("links: " + ", ".join("[[" + link + "]]" for link in links))
        linhas.extend(( "", content))
        self._print("\n".join(linhas))

    def search_results(self, hits) -> None:
        if not hits:
            self.info("nenhuma nota encontrada")
            return
        linhas = []
        for hit in hits:
            label = f"{hit.title} — {hit.section}" if getattr(hit, "section", "") else hit.title
            linhas.append(f"{label} ({hit.rel_path})")
            if hit.snippet:
                linhas.append(f"  {hit.snippet}")
        self._print("\n".join(linhas))

    def dashboard(self, dados: dict) -> None:
        """Painel do perfil: arte ASCII nao cabe no chat, so os dados."""
        if not dados:
            return
        linhas = []
        titulo = str(dados.get("focus_title") or "")
        if titulo:
            linhas.append(titulo)
        if dados.get("focus_label"):
            linhas.append(str(dados["focus_label"]))
        for goal in dados.get("focus_goals") or []:
            linhas.append(f"• {goal}")
        if dados.get("focus_range"):
            linhas.append(str(dados["focus_range"]))
        metas = dados.get("goals") or []
        if metas:
            linhas.append("")
            linhas.append("Metas:")
            for meta in metas:
                passo = meta.get("next_step") if isinstance(meta, dict) else None
                label = meta.get("label") if isinstance(meta, dict) else meta
                linhas.append(f"• {label}" + (f" — próximo: {passo}" if passo else ""))
        self._print("\n".join(linhas))

    def watchlist(self, rows: list[dict]) -> None:
        if not rows:
            self.info("carteira vazia")
            return
        linhas = [
            f"{row.get('label')} ({row.get('ticker')}): "
            f"{row.get('price')} {row.get('change')}"
            for row in rows
        ]
        self._print("\n".join(linhas))

    # ------------------------------------------------- desenho puro: nada
    def banner(self, *args, **kwargs) -> None:
        return None

    def status(self, *args, **kwargs) -> None:
        return None

    def context_hits(self, hits) -> None:
        return None

    def diff(self, filename: str, patch: str) -> None:
        return None

    def tool(self, name: str, detail: str = "") -> None:
        return None

    def reasoning(self, text: str) -> None:
        return None

    def primary(self) -> None:  # pragma: no cover - compatibilidade
        return None
