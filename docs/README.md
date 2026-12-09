# Documentacao — indice e status

Fonte de verdade para quem mexe no codigo: [`../AGENTS.md`](../AGENTS.md).
Manual do usuario: [`../README.md`](../README.md). Regra geral: **se a doc
divergir do codigo, o codigo vence** — corrige a doc na mesma mudanca.

**Leia so esta tabela.** Papel e' papel: nada abaixo e' instrucao, e citacao de
"fase", "schema vN" ou numero de linha em arquivo de plano envelhece rapido.

## Referencia viva (confie)

| Arquivo | O que e |
|---|---|
| [`../README.md`](../README.md) | manual do usuario: instalacao, uso, CLI, modos, config, privacidade |
| [`../AGENTS.md`](../AGENTS.md) | manual do agente: comandos, mapa do codigo, invariantes, receitas, armadilhas |
| [`../.env.example`](../.env.example) | todas as variaveis `AYA_*` do nucleo, comentadas |
| [`perfil.md`](perfil.md) | perfil: `profile.toml`, pacote `Capability`, secoes de config do dominio |
| [`automacoes-e-rotinas.md`](automacoes-e-rotinas.md) | automacoes com horario, rotinas continuas e proatividade |
| [`mcp.md`](mcp.md) | servidores MCP: config, ferramentas, diagnostico |
| [`prompt-correcoes.md`](prompt-correcoes.md) | **executado em 2026-12-09** — registro das três correções (lembretes perdidos, `always` por sessão, truncamento do `bash`); não é backlog ativo |

## Planos

| Arquivo | Estado |
|---|---|
| [`plans/2026-12-06-arquitetura-v2.md`](plans/2026-12-06-arquitetura-v2.md) | **plano vivo.** Contrato de perfil (`Perfil`/`api`/`PROTOCOL=2`), fim do espelho, E0-E9 |
| [`plans/2026-12-07-refatoracao-organizacao.md`](plans/2026-12-07-refatoracao-organizacao.md) | **plano vivo** — doutrina motor=mecanismo/perfil=dado; M1+M2 entregues 2026-12-07 |
| [`plans/2026-12-07-prompt-proxima-sessao.md`](plans/2026-12-07-prompt-proxima-sessao.md) | **handoff anterior** — estado até 2026-12-07; SÓ a doutrina e as regras da casa valem |
| [`plans/2026-12-08-prompt-proxima-sessao.md`](plans/2026-12-08-prompt-proxima-sessao.md) | **handoff anterior** (2026-12-08, RAG) — SÓ o estado do RAG e a doutrina valem |
| [`plans/2026-12-08-handoff-t2.md`](plans/2026-12-08-handoff-t2.md) | **handoff anterior** — T2 commitado nos dois repos; SÓ o bloco do M5 e a doutrina valem |
| [`plans/2026-12-08-handoff-m5.md`](plans/2026-12-08-handoff-m5.md) | **handoff anterior** — SÓ a doutrina e as regras da casa valem; T2/M5 já entregues |
| [`plans/2026-12-08-handoff-m6-m4.md`](plans/2026-12-08-handoff-m6-m4.md) | **handoff anterior** — M6/M4 entregues; SÓ a doutrina e as regras da casa valem |
| [`plans/2026-12-09-handoff-f3.md`](plans/2026-12-09-handoff-f3.md) | **handoff anterior** — Segurança + F3; F4.1 era o próximo |
| [`plans/2026-12-09-handoff-f4.md`](plans/2026-12-09-handoff-f4.md) | **handoff atual.** F4 fechada (9 mixins → colaboradores, `contract.py` deletado); próximo é F2.2 (`/backlog` no perfil) ou F5 |
| [`plans/2026-12-07-pendencias-tela-no-nucleo.md`](plans/2026-12-07-pendencias-tela-no-nucleo.md) | **executado.** A tela de Pendencias passou do perfil para o nucleo (`serve/static/pendencias.js`, view `#pendencias`) |
| [`refatoracao.md`](refatoracao.md) | fases tecnicas F0-F7 do motor. Referencia, nao cronograma — leia o cabecalho de status primeiro |
| [`plans/2026-12-05-recriar-do-zero.md`](plans/2026-12-05-recriar-do-zero.md) | spec de reconstrucao. **Nao seguir como instrucao**: a decisao foi evoluir, nao reescrever (ver §2 da v2) |
| [`plans/2026-12-05-enxugar-testes.md`](plans/2026-12-05-enxugar-testes.md) | proposta de forma da suite (parcialmente executada na branch `poda-testes`) |

## Onde foi parar o resto

Removido em 2026-12-06 por ser historico de um produto que nao existe mais neste
repo (duas maquinas, `mini`, SSH, deploy por timer) ou comparativo datado:
`docs/acesso-mini.md`, `docs/limpeza-plano.md`, `docs/memoria-plano.md`,
`docs/memoria-checkin-18h.md`, `docs/readme-antigo.md`,
`docs/comparacao-agentes-chat.md`.

O historico de sessoes do produto (35 planos de 2026-11/12) vive no repo
aposentado `aya-0.1`, em `docs/historico/` — com o mesmo contrato do
[`historico/README.md`](historico/README.md) daqui: papel, nao instrucao. Plano
aposentado **deste** repo vai para `historico/`, nunca fica em `plans/` com cara
de ativo.

O que ja virou decisao e nao se reabre (motor do zero, perfil espelhado, 3
repos, TUI, backlog no motor) esta na tabela de
[`historico/README.md`](historico/README.md).

O nucleo e generico de proposito: Agenda, backlog, estudos, carteira e
vocabulario de uma pessoa **nao** estao neste repositorio — entram pelo perfil
(ver [`perfil.md`](perfil.md)).
