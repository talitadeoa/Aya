# Documentacao — indice e status

Fonte de verdade para quem mexe no codigo: [`../AGENTS.md`](../AGENTS.md).
Manual do usuario: [`../README.md`](../README.md). Regra geral: **se a doc
divergir do codigo, o codigo vence** — corrige a doc na mesma mudanca.

## Referencia viva (confie)

| Arquivo | O que e |
|---|---|
| [`../README.md`](../README.md) | manual do usuario: instalacao, uso, CLI, modos, config, privacidade |
| [`../AGENTS.md`](../AGENTS.md) | manual do agente: comandos, mapa do codigo, invariantes, receitas, armadilhas |
| [`../.env.example`](../.env.example) | todas as variaveis `GAIA_*` do nucleo, comentadas |
| [`perfil.md`](perfil.md) | perfil: `profile.toml`, pacote `Capability`, secoes de config do dominio |
| [`automacoes-e-rotinas.md`](automacoes-e-rotinas.md) | automacoes com horario, rotinas continuas e proatividade |
| [`prompt-correcoes.md`](prompt-correcoes.md) | spec ativa (nao aplicada): lembretes perdidos, `always` por sessao, truncamento do `bash` |
| [`comparacao-agentes-chat.md`](comparacao-agentes-chat.md) | o que a Gaia faz que um chat comum nao faz |

O nucleo e generico de proposito: Agenda, backlog, estudos, carteira e
vocabulario de uma pessoa **nao** estao neste repositorio — entram pelo perfil
(ver [`perfil.md`](perfil.md)).
