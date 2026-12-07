"""Cliente MCP stdio: JSON-RPC 2.0 com uma linha JSON por mensagem.

O suficiente do protocolo para o que a Aya faz: `initialize`,
`notifications/initialized`, `tools/list` e `tools/call`. Nao implementa
resources, prompts, sampling nem o transporte HTTP — se um servidor so falar
HTTP, ele nao entra aqui (o caminho e o `mcp.json` do pi, que ja cobre isso).

Decisao de forma: **um processo por servidor, vivo enquanto o agente viver**.
O handshake de um servidor Node custa ~1s; refazer isso a cada turno seria
pior do que manter o filho de pe (`McpSession` fecha tudo no `aclose`).

Leitura por thread + `queue`: stdout do filho precisa de um leitor que nunca
bloqueie quem chamou a ferramenta, senao `timeout` nao vale nada (o
`readline` de um servidor travado seguraria o handler para sempre).
"""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any

from aya.mcp.config import McpServerConfig

# Versao do protocolo que o cliente anuncia. O servidor responde a dele, e a
# sessao segue com a devolvida: negociacao e do servidor, nao nossa.
PROTOCOL_VERSION = "2025-06-18"

_EOF = object()

logger = logging.getLogger("aya.mcp")


class McpError(RuntimeError):
    """Falha de transporte, handshake ou erro JSON-RPC devolvido pelo servidor."""


class McpClient:
    """Um servidor stdio, do `spawn` ao `stop`."""

    def __init__(self, server: McpServerConfig, directory: Path):
        self.server = server
        self.directory = Path(directory)
        self.name = server.name
        self._proc: subprocess.Popen[bytes] | None = None
        self._fila: queue.Queue[Any] = queue.Queue()
        self._leitor: threading.Thread | None = None
        self._erros: deque[str] = deque(maxlen=200)
        self._lock = threading.Lock()
        self._id = 0
        self.server_info: dict[str, Any] = {}
        self.instructions = ""

    # ------------------------------------------------------------- ciclo de vida
    @property
    def vivo(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, timeout: float = 20.0) -> None:
        """Sobe o processo e faz o handshake (`initialize`)."""
        if self.vivo:
            return
        cwd = self.server.diretorio(self.directory)
        try:
            self._proc = subprocess.Popen(
                [self.server.command, *self.server.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(cwd),
                env=self.server.ambiente(),
                bufsize=0,
            )
        except FileNotFoundError as exc:
            raise McpError(
                f"servidor mcp '{self.name}': comando nao encontrado: "
                f"{self.server.command}"
            ) from exc
        except OSError as exc:
            raise McpError(f"servidor mcp '{self.name}': {exc}") from exc
        self._iniciar_threads()
        try:
            resposta = self._request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "aya", "version": "1"},
                },
                timeout,
            )
        except McpError:
            self.stop()
            raise
        self.server_info = dict(resposta or {})
        self.instructions = str((resposta or {}).get("instructions") or "")
        # Notificacao: so se escreve, o servidor nao responde a ela.
        self._notify("notifications/initialized", {})

    def stop(self) -> None:
        """Fecha stdin, espera, e mata se preciso (o padrao de um stdio MCP)."""
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass

    # ------------------------------------------------------------------ threads
    def _iniciar_threads(self) -> None:
        assert self._proc is not None
        proc = self._proc

        def ler_stdout() -> None:
            assert proc.stdout is not None
            try:
                while True:
                    linha = proc.stdout.readline()
                    if not linha:
                        break
                    texto = linha.decode("utf-8", "replace").strip()
                    if not texto:
                        continue
                    try:
                        self._fila.put(json.loads(texto))
                    except json.JSONDecodeError:
                        # Servidor que loga no stdout (errado, mas acontece):
                        # guarda para a mensagem de erro e segue.
                        self._erros.append(texto[:400])
            except (OSError, ValueError):
                pass
            finally:
                self._fila.put(_EOF)

        def ler_stderr() -> None:
            assert proc.stderr is not None
            try:
                for linha in proc.stderr:
                    texto = linha.decode("utf-8", "replace").strip()
                    if texto:
                        self._erros.append(texto[:400])
                        logger.debug("[mcp %s] %s", self.name, texto[:200])
            except (OSError, ValueError):
                pass

        self._leitor = threading.Thread(target=ler_stdout, name=f"mcp-{self.name}", daemon=True)
        self._leitor.start()
        threading.Thread(target=ler_stderr, name=f"mcp-{self.name}-err", daemon=True).start()

    def tail(self) -> str:
        """Mensagem util do stderr do servidor (para a mensagem de erro).

        Servidor Node que morre no boot cospe uma pilha inteira: a causa esta na
        PRIMEIRA linha util ("Error: VITE_SUPABASE_URL ausente...") e o resto e'
        `at ModuleJob.run (...)` — por isso o filtro, e nao `ultimas 5 linhas`
        (era o que mostrava so a pilha, escondendo o motivo).
        """
        uteis = [
            linha
            for linha in self._erros
            if not linha.lstrip().startswith("at ")
            and not linha.startswith("Node.js v")
            and "node:internal" not in linha
        ]
        if not uteis:
            uteis = list(self._erros)[-3:]
        escolhidas = uteis[:3] if len(uteis) <= 3 else [*uteis[:2], uteis[-1]]
        return " | ".join(escolhidas)[:600]

    # ------------------------------------------------------------------ JSON-RPC
    def _enviar(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise McpError(f"servidor mcp '{self.name}' nao esta rodando")
        dados = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            with self._lock:
                proc.stdin.write(dados)
                proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise McpError(
                f"servidor mcp '{self.name}' caiu: {exc}"
                + (f" ({self.tail()})" if self._erros else "")
            ) from exc

    def _notify(self, metodo: str, params: dict[str, Any]) -> None:
        self._enviar({"jsonrpc": "2.0", "method": metodo, "params": params})

    def _proximo_id(self) -> int:
        with self._lock:
            self._id += 1
            return self._id

    def _request(
        self, metodo: str, params: dict[str, Any], timeout: float
    ) -> dict[str, Any]:
        """Envia e espera a resposta de mesmo `id`, descartando notificacoes."""
        pedido = self._proximo_id()
        self._enviar(
            {"jsonrpc": "2.0", "id": pedido, "method": metodo, "params": params}
        )
        while True:
            try:
                mensagem = self._fila.get(timeout=timeout)
            except queue.Empty:
                raise McpError(
                    f"servidor mcp '{self.name}': sem resposta para {metodo} "
                    f"em {timeout:.0f}s"
                    + (f" ({self.tail()})" if self._erros else "")
                ) from None
            if mensagem is _EOF:
                # Devolve o sentinela: a proxima chamada falha igual, mas quem
                # chegou depois nao fica esperando um EOF que ja passou.
                self._fila.put(_EOF)
                raise McpError(
                    f"servidor mcp '{self.name}' encerrou"
                    + (f": {self.tail()}" if self._erros else "")
                )
            if not isinstance(mensagem, dict):
                continue
            if mensagem.get("id") != pedido:
                # Notificacao do servidor (log/notifications): nao e a resposta.
                continue
            erro = mensagem.get("error")
            if isinstance(erro, dict):
                raise McpError(
                    f"servidor mcp '{self.name}': {erro.get('message') or erro}"
                )
            resultado = mensagem.get("result")
            return resultado if isinstance(resultado, dict) else {}

    # ------------------------------------------------------------------ operacoes
    def list_tools(self, timeout: float = 20.0) -> list[dict[str, Any]]:
        ferramentas: list[dict[str, Any]] = []
        cursor = ""
        while True:
            params: dict[str, Any] = {"cursor": cursor} if cursor else {}
            resultado = self._request("tools/list", params, timeout)
            itens = resultado.get("tools")
            if isinstance(itens, list):
                ferramentas.extend(item for item in itens if isinstance(item, dict))
            proximo = resultado.get("nextCursor")
            if not isinstance(proximo, str) or not proximo:
                return ferramentas
            cursor = proximo

    def call_tool(
        self, nome: str, argumentos: dict[str, Any], timeout: float
    ) -> tuple[str, bool]:
        """`tools/call` -> (texto, deu_erro).

        O resultado MCP e uma lista de blocos; so o texto interessa ao modelo.
        Imagem/audio viram uma linha de aviso em vez de sumirem calados: o
        agente precisa saber que a resposta existiu e o que era.
        """
        resultado = self._request(
            "tools/call", {"name": nome, "arguments": argumentos}, timeout
        )
        partes: list[str] = []
        conteudo = resultado.get("content")
        if isinstance(conteudo, list):
            for bloco in conteudo:
                if not isinstance(bloco, dict):
                    continue
                tipo = str(bloco.get("type") or "")
                if tipo == "text":
                    partes.append(str(bloco.get("text") or ""))
                elif tipo in {"image", "audio"}:
                    mime = bloco.get("mimeType") or tipo
                    partes.append(f"[{tipo} {mime} nao exibido]")
                elif tipo == "resource":
                    recurso = bloco.get("resource")
                    if isinstance(recurso, dict) and recurso.get("text"):
                        partes.append(str(recurso.get("text")))
                    else:
                        partes.append("[resource nao exibido]")
        texto = "\n".join(parte for parte in partes if parte).strip()
        estruturado = resultado.get("structuredContent")
        if not texto and isinstance(estruturado, (dict, list)):
            texto = json.dumps(estruturado, ensure_ascii=False)
        if not texto:
            texto = "(sem conteudo)"
        return texto, bool(resultado.get("isError"))


__all__ = ["PROTOCOL_VERSION", "McpClient", "McpError"]
