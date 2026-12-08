"""Contrato das ferramentas que o agente pode executar."""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aya.agent.errors import ToolError


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    content: str
    diff_name: str = ""
    diff: str = ""

    @classmethod
    def success(cls, content: str, *, diff_name: str = "", diff: str = "") -> ToolResult:
        return cls(True, content, diff_name, diff)

    @classmethod
    def failure(cls, content: str) -> ToolResult:
        return cls(False, content)


@dataclass
class ToolContext:
    """Diretorio de trabalho e politica de acesso das ferramentas."""

    directory: Path
    allow_outside_project: bool = True
    # Secoes de dominio cruas (`Config.extras`): o nucleo nao conhece nenhum
    # nome de secao. A ferramenta do perfil le o que lhe cabe por
    # ``secao(nome)`` e valida com o modelo que a capacidade declara.
    extras: dict[str, Any] = field(default_factory=dict)
    # Caminho do SecondBrain: habilita a ferramenta de planilhas.
    secondbrain: str = ""
    # Callback(tipo, dados) do canal: a ferramenta avisa que algo mudou e a
    # tela redesenha sem esperar o fim do turno. Sem ele (CLI/Telegram/teste)
    # nada acontece. Ver ``AgentClient.set_canal``.
    change_watch: Any = None
    # Motor dono da colecao de pendencias (``Orchestrator``): a ferramenta
    # ``anotar_pendencia`` chama ``pending_create`` nele. Injetado por
    # ``AgentClient.set_canal(orchestrator=...)`` — o agente nao conhece o motor, e o
    # motor nao conhece o agente.
    orchestrator: Any = None
    # AudiobookConfig: habilita a ferramenta `audiobook` (PDF/texto -> MP3).
    audiobook: Any = None
    # Callback(task, job) do canal: entrega o MP3 quando a narracao termina.
    audiobook_watch: Any = None
    # Callback(emoji) do canal: habilita `reagir` (hoje so o Telegram, que tem
    # mensagem para marcar). Sem ele a ferramenta nao entra no ToolSet.
    reaction_watch: Any = None
    # PiConfig | None: habilita a ferramenta `pi` (harness de codigo externo).
    pi: Any = None
    # McpSession | None: servidores MCP ja conectados (ver `aya/mcp/`).
    # Quem abre e fecha e o dono do contexto (`AgentClient`); aqui so chega
    # a sessao viva. Sem ela, nenhuma ferramenta `mcp` entra no ToolSet.
    mcp: Any = None
    # Config completa + MemoryStore: habilitam `criar_automacao` (a ferramenta
    # grava na tabela `automations`, entao sem banco ela nao existe).
    cfg: Any = None
    store: Any = None
    # SkillStore: habilita `criar_skill`/`ler_skill`/`listar_skills` (skills
    # que a pessoa ensina na conversa, em Markdown). Sem ele, nada aparece.
    skills: Any = None

    def secao(self, nome: str) -> Any:
        """Secao de dominio crua do ``Config.extras`` (``None`` se ausente).

        O nucleo nao conhece o nome de nenhuma secao: quem sabe e' a ferramenta
        do perfil, que valida o dicionario com o modelo da sua capacidade.
        """
        return self.extras.get(nome)

    def resolve(self, raw: str) -> Path:
        if not (raw or "").strip():
            raise ToolError("caminho vazio")
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.directory / path
        try:
            path = path.resolve()
        except OSError as exc:
            raise ToolError(f"caminho invalido: {raw}") from exc
        if not self.allow_outside_project:
            try:
                path.relative_to(self.directory.resolve())
            except ValueError as exc:
                raise ToolError(
                    f"acesso negado a {path}: fora de {self.directory} "
                    "(agent.allow_outside_project=false)"
                ) from exc
        return path

    def relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.directory.resolve()))
        except (ValueError, OSError):
            return str(path)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], ToolResult]
    requires_approval: bool = False

    def spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }

    def summary(self, arguments: dict[str, Any]) -> str:
        for key in ("command", "path", "pattern", "query", "url"):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""


def schema(
    properties: dict[str, Any], required: list[str] | None = None
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def string(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def integer(description: str, minimum: int = 0) -> dict[str, Any]:
    return {"type": "integer", "description": description, "minimum": minimum}


def boolean(description: str) -> dict[str, Any]:
    return {"type": "boolean", "description": description}


def unified_diff(old: str, new: str, name: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile=f"a/{name}",
            tofile=f"b/{name}",
            lineterm="",
        )
    )


@dataclass
class ToolSet:
    """Registro ordenado de ferramentas por nome."""

    tools: dict[str, Tool] = field(default_factory=dict)

    def add(self, *tools: Tool) -> None:
        for tool in tools:
            self.tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def specs(self) -> list[dict[str, Any]]:
        return [tool.spec() for tool in self.tools.values()]

    def __iter__(self):
        return iter(self.tools.values())

    def names(self) -> tuple[str, ...]:
        """Nomes das ferramentas na ordem de registro."""
        return tuple(self.tools)

    def __len__(self) -> int:
        return len(self.tools)
