"""Sessao MCP do processo: os servidores vivos enquanto o agente viver.

Um `McpSession` guarda um `McpClient` por servidor configurado, sobe cada um
uma vez (handshake de Node custa ~1s) e fecha tudo no `aclose`. Quem manda
abrir/fechar e o `ToolContext` — a ferramenta so chama.

Por que a sessao e do processo e nao de cada turno: o toolset da Aya e montado
uma vez em `AgentClient.__init__` e as ferramentas existem por referencia. Um
handshake por turno pagaria o spawn a cada mensagem sem ganho nenhum.

Servidor que nao sobe **nao derruba nada**: ele fica fora, com o motivo
guardado em `falhas`, e as ferramentas dos outros continuam valendo. Um
`mcp: false` no TOML tem de ser a unica coisa capaz de silenciar a Agenda.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from aya.mcp.client import McpClient, McpError
from aya.mcp.config import McpConfig, McpServerConfig

logger = logging.getLogger("aya.mcp")


class McpSession:
    """Servidores MCP declarados no config, subidos sob demanda."""

    def __init__(self, config: McpConfig, directory: Any):
        self.config = config
        self.directory = directory
        self._clients: dict[str, McpClient] = {}
        self._ferramentas: dict[str, list[dict[str, Any]]] = {}
        self._falhas: dict[str, str] = {}
        self._lock = threading.Lock()
        self._iniciada = False

    # ------------------------------------------------------------------- estado
    @property
    def falhas(self) -> dict[str, str]:
        """Servidor -> motivo de ele estar fora (vazio quando tudo subiu)."""
        return dict(self._falhas)

    def client(self, nome: str) -> McpClient | None:
        return self._clients.get(nome)

    def tools_of(self, nome: str) -> list[dict[str, Any]]:
        return list(self._ferramentas.get(nome, []))

    def servidores(self) -> list[McpServerConfig]:
        return self.config.ativos()

    def start(self) -> None:
        """Sobe todos os servidores ativos. Idempotente e a prova de falha."""
        with self._lock:
            if self._iniciada:
                return
            self._iniciada = True
            for servidor in self.config.ativos():
                try:
                    cliente = McpClient(servidor, self.directory)
                    cliente.start(self.config.startup_timeout)
                    self._ferramentas[servidor.name] = cliente.list_tools(
                        self.config.startup_timeout
                    )
                    self._clients[servidor.name] = cliente
                except McpError as exc:
                    self._falhas[servidor.name] = str(exc)
                    logger.warning("mcp %s indisponivel: %s", servidor.name, exc)

    def stop(self) -> None:
        with self._lock:
            for nome, cliente in self._clients.items():
                try:
                    cliente.stop()
                except Exception:  # pragma: no cover - melhor esforco
                    logger.debug("mcp %s: falha ao encerrar", nome, exc_info=True)
            self._clients.clear()
            self._ferramentas.clear()
            self._iniciada = False

    # ------------------------------------------------------------------ chamadas
    def call(
        self, servidor: str, ferramenta: str, argumentos: dict[str, Any]
    ) -> tuple[str, bool]:
        """Executa a tool no servidor. `McpError` sobe para a ferramenta tratar."""
        cliente = self._clients.get(servidor)
        if cliente is None:
            motivo = self._falhas.get(servidor, "servidor nao iniciado")
            raise McpError(f"servidor mcp '{servidor}' fora: {motivo}")
        return cliente.call_tool(ferramenta, argumentos, self.config.startup_timeout)


__all__ = ["McpSession"]
