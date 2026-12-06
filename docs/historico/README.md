# Historico — NAO siga nada daqui

Pasta para plano de sessao que ja cumpriu o papel: handoff, "retomada",
"continuar", design ja decidido. Fica preservado como memoria do projeto, mas
**nada aqui e' instrucao**:

- cita arquivo que nao existe mais;
- descreve topologia que nao existe mais (duas maquinas, `mini`, `deploy/`,
  perfil espelhado dentro do motor);
- numero de linha, "schema vN" e "fase X" sao do dia da escrita.

Vazio hoje: os 35 planos dessa natureza saem do motor e vivem no repo do perfil,
em `Aya-pessoal/docs/historico/`. Este arquivo existe para que o proximo plano
aposentado tenha onde cair sem virar referencia falsa em `docs/README.md`.

## Onde esta a verdade

| Precisa de | Leia |
|---|---|
| o motor (este repo) | [`../../AGENTS.md`](../../AGENTS.md), [`../README.md`](../README.md) |
| o contrato de perfil e o plano vivo | [`../plans/2026-12-06-arquitetura-v2.md`](../plans/2026-12-06-arquitetura-v2.md) |
| o codigo do perfil | repo `Aya-pessoal` |

## O que virou decisao (e nao se reabre)

| Assunto | Decisao | Onde |
|---|---|---|
| Reescrever o motor do zero | **nao** — evoluir com contrato versionado | [v2, §2](../plans/2026-12-06-arquitetura-v2.md) |
| Perfil espelhado dentro do motor | **nao** — perfil depende de `aya-assistant` | [v2, §4](../plans/2026-12-06-arquitetura-v2.md) |
| 3 repos (`aya`, `aya-base`, `aya-personal`) | 2 repos + template publico | [v2, §4](../plans/2026-12-06-arquitetura-v2.md) |
| TUI Textual | **fica** (aposentar foi discutido e abandonado) | [`../../AGENTS.md`](../../AGENTS.md) |
| Backlog como dominio do motor | sai — vira capacidade do perfil | [v2, E4](../plans/2026-12-06-arquitetura-v2.md) |

Se um destes assuntos voltar, a resposta esta acima antes de qualquer plano
antigo.
