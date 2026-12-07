# MCP — servidores Model Context Protocol

A Aya fala com servidores [MCP](https://modelcontextprotocol.io) locais por
**stdio** e transforma as tools deles em ferramentas do agente.

Desligado por padrão (`[mcp] enabled = false`), como o `[pi]`: sem alguém
declarar um servidor, nenhum processo filho sobe e nenhuma ferramenta aparece.

## Configuração

```toml
[mcp]
enabled = true
startup_timeout = 20.0          # handshake: spawn + initialize + tools/list

[[mcp.servers]]
name = "exemplo"                # vira prefixo das ferramentas
command = "node"                # executável — não é shell
args = ["mcp/server.js"]
cwd = "/caminho/do/servidor"    # diretório de trabalho (o .env do servidor sai daqui)
env = { TOKEN = "${TOKEN}" }    # opcional; ${VAR} vem do ambiente do processo
timeout = 60.0                  # teto de uma chamada
```

Os campos são os do `mcp.json` que pi/Claude Code/Cursor usam (`command`,
`args`, `env`, `cwd`), com `name` no lugar da chave do objeto. `env` aceita
`${VAR}` expandida do ambiente do processo (variável ausente vira string
vazia: o servidor recusa na hora, com a mensagem dele, em vez de falhar longe
da causa).

A credencial **não vai no TOML**: ela mora no `.env` de cada projeto, que o
próprio servidor carrega.

## Ferramentas

Cada tool vira `"<prefixo>_<nome>"`, com `prefix` vazio = nome do servidor:

| Tool do servidor | Ferramenta na Aya | Aprovação |
|---|---|---|
| `listar` | `exemplo_listar` | conforme o hint |
| `criar` | `exemplo_criar` | **sim** |

A regra de aprovação vem do `readOnlyHint` que o servidor declara na tool; sem
hint, exige confirmação. Para um servidor inteiro que só lê e não anota as
tools, use `read_only = true` na entrada — é o mesmo gate do
`write`/`edit`/`bash`, inclusive `agent.auto_approve`.

Resultado: o texto que o servidor devolver vai para o modelo, cortado em
12 000 caracteres com aviso. Imagem/áudio viram uma linha `[image ...]` — o
modelo sabe que veio e o que era.

## Diagnóstico

```bash
aya mcp list                          # conecta, lista servidores/tools e falhas
aya mcp call exemplo listar           # chama uma tool e imprime o texto
aya mcp call exemplo buscar --args '{"q":"termo"}'
aya doctor                            # inclui os servidores MCP do config
```

`aya mcp list` usa o mesmo caminho do turno (`McpSession`): se ele conecta
aqui, a ferramenta funciona no chat. Servidor que não sobe **não derruba
nada** — fica fora, com o motivo, e as ferramentas dos outros continuam.

## Por que cliente próprio

O transporte que os servidores stdio precisam (JSON-RPC 2.0, uma linha JSON
por mensagem, `initialize` + `tools/list` + `tools/call`) cabe em ~300 linhas
(`aya/mcp/client.py`) e evita dependência nova no motor. O que **não** está
implementado, de propósito: transporte HTTP, resources, prompts e sampling. Se
um servidor só falar HTTP, o caminho é o `mcp.json` do pi, que já cobre isso.

Ciclo de vida: um processo por servidor, vivo enquanto o `AgentClient` viver
(o handshake de um servidor Node custa ~1 s). `AgentClient.aclose` fecha stdin,
manda SIGTERM e, se preciso, SIGKILL — senão cada `aya ask` deixaria um Node
órfão.

## Ressalva: resposta crua

O texto vai para o modelo exatamente como o servidor respondeu. Servidor que
devolve JSON indentado entope o contexto e a conversa fica ruim de ler. Antes
de ligar um servidor em uso diário, prefira tools que já devolvem resumo (uma
tool `resumo` em vez de `listar` com 200 linhas) — ou resuma do lado do
servidor.
