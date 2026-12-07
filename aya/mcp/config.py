"""Secao `[mcp]` do config: servidores MCP que a Aya pode chamar.

Mesmo espirito de `[pi]`: desligado por padrao, e nada acontece sem alguem
declarar um servidor. O formato de cada entrada e o do `mcp.json` que pi,
Claude Code e Cursor usam (`command` + `args` + `env` + `cwd`), porque a
pessoa ja tem esse arquivo escrito em outro lugar e copiar e o caminho curto.

Por que TOML e nao `~/.pi/agent/mcp.json`: a config da Aya tem uma fonte so
(`~/.config/aya/config.toml` + perfil), e ler o arquivo de outro cliente faria
a ferramenta aparecer sem ninguem ter ligado nada aqui.

Segredo fica no `.env` do servidor (cada projeto carrega o seu), nao no TOML:
`env` aceita `${VARIAVEL}` expandida do ambiente do processo, como no
`mcp.json` do pi.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Nome do servidor vira prefixo da ferramenta (`agenda_agenda_today`), entao
# vale a mesma regra do pi: letras, digitos, `_` e `-`.
_NOME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class McpServerConfig(BaseModel):
    """Um servidor MCP stdio declarado em `[[mcp.servers]]`."""

    model_config = ConfigDict(extra="ignore")

    # Nome curto e estavel: entra no nome da ferramenta e no log.
    name: str
    # Liga/desliga sem apagar a entrada (o padrao do `[mcp] enabled` vence).
    enabled: bool = True
    # Executavel (node, uvx, npx, python...). Nao e shell: sem `|`, `&&`, `$()`.
    command: str
    args: list[str] = Field(default_factory=list)
    # Variaveis do processo filho. `chave = "valor"` ou `chave = "${VAR}"`.
    # `os.environ` continua herdado por baixo, como num subprocesso comum.
    env: dict[str, str] = Field(default_factory=dict)
    # Diretorio de trabalho do servidor. Vazio => diretorio do agente.
    # `~/` e expandido. Caminho relativo resolve contra o diretorio do agente,
    # nao contra a pasta de quem chamou.
    cwd: str = ""
    # Tempo maximo de uma chamada de ferramenta (segundos).
    timeout: float = 60.0
    # Prefixo das ferramentas. Vazio => `<name>_` (`exemplo_listar`).
    # Nao da para desligar: nome nu colidiria com `read`, `bash`, `write`...
    prefix: str = ""
    # Servidor inteiro e' de leitura: nenhuma tool pede aprovacao. Existe porque
    # nem todo servidor declara `readOnlyHint` nas tools, mesmo sendo somente
    # leitura por desenho. Mentir aqui e' burlar a fronteira de seguranca: so
    # ligue para servidor que le de verdade.
    read_only: bool = False

    @field_validator("name")
    @classmethod
    def _nome_valido(cls, valor: str) -> str:
        escolhido = str(valor or "").strip()
        if not _NOME.match(escolhido):
            raise ValueError(
                "name usa letras, digitos, '_' e '-' (ex.: agenda, notas)"
            )
        return escolhido

    @field_validator("command")
    @classmethod
    def _comando_valido(cls, valor: str) -> str:
        escolhido = str(valor or "").strip()
        if not escolhido:
            raise ValueError("command vazio")
        return escolhido

    def ambiente(self) -> dict[str, str]:
        """Ambiente do processo filho: o do agente + `env` expandido."""
        dados = dict(os.environ)
        for chave, valor in self.env.items():
            dados[str(chave)] = expandir(str(valor), dados)
        return dados

    def diretorio(self, padrao: Path) -> Path:
        raw = str(self.cwd or "").strip()
        if not raw:
            return padrao
        return Path(raw).expanduser()

    def tool_prefix(self) -> str:
        """Prefixo dos nomes de ferramenta: `agenda` para o servidor agenda."""
        return str(self.prefix or self.name).strip()


def expandir(valor: str, ambiente: dict[str, str]) -> str:
    """Troca `${VAR}` pelo valor do ambiente; desconhecida vira string vazia.

    Mesma regra do `mcp.json` do pi. Variavel ausente nao vira `${VAR}` literal:
    o servidor receberia uma string que parece credencial e falharia longe da
    causa — vazio faz o servidor recusar na hora, com a mensagem dele.
    """
    return re.sub(
        r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda m: ambiente.get(m.group(1), ""), valor
    )


class McpConfig(BaseModel):
    """`[mcp]` do config: o interruptor geral e a lista de servidores."""

    model_config = ConfigDict(extra="ignore")

    # Desligado por padrao, como `[pi]`: sem `enabled = true` nenhum processo
    # filho sobe e nenhuma ferramenta aparece.
    enabled: bool = False
    # Teto de segundos para o handshake (spawn + initialize + tools/list).
    startup_timeout: float = 20.0
    servers: list[McpServerConfig] = Field(default_factory=list)

    def ativos(self) -> list[McpServerConfig]:
        if not self.enabled:
            return []
        return [servidor for servidor in self.servers if servidor.enabled]


__all__ = ["McpConfig", "McpServerConfig", "expandir"]
