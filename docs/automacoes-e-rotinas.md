# Automações, rotinas contínuas e proatividade — referência

Este documento descreve **o que a Aya faz sozinha** e **por onde se governa
isso**. Três famílias, com drivers diferentes, aparecem juntas na mesma tela:

| | Automação (`Automation`) | Rotina contínua (`Routine`) | Proatividade |
|---|---|---|---|
| O que é | janela de horário (`at`/`until`/`days`) | roda dentro de um laço que já existe, no boot, por evento ou por varredura | iniciativa sem horário: saudação, lembretes, check-in |
| Quem decide | `_scheduler_tick` a cada 30 s | o laço dono (`_proactive_loop`, `_memory_loop`, watchers) via gate `_routine_on` | `_proactive_loop` |
| Estado | tabela `automations` (agenda inteira, semeada do config) | tabela `routines` (só override: linha ausente = ligada) | `[proactive] enabled` no TOML |
| Estados possíveis | `scheduled`, `running`, `completed`, `failed`, `missed`, `paused`, `disabled` | `active`, `paused`, `disabled`, `error` | ligada/desligada |
| Reserva por dia | `claim_meta` por janela | não tem (não há janela) | — |
| Retry | backoff por `error_kind` | não tem (o laço tenta no próximo ciclo) | — |
| Roda à mão? | todas | só as `runnable=True` | não |

Fonte da verdade: `aya/control/automations.py`, `aya/control/routines.py`,
`aya/controller/scheduler.py`. Se a doc divergir do código, o código vence.

---

## 1. Automações com horário

Semente em `automations.describe(cfg)`, gravada na tabela `automations`
(schema v7) uma única vez por `seed()`. Depois do seed a tabela é a verdade: o
config só é consultado quando a tabela está vazia.

| id | skill | Padrão | O que faz | Entrega |
|---|---|---|---|---|
| `briefing:morning` | `briefing` | diário 08:00–12:00 | tarefas do dia, sem rotinas | telegram |
| `briefing:noon` | `briefing` | diário 12:00–18:00 | feito vs. pendente | telegram |
| `briefing:evening` | `briefing` | diário 18:00–23:00 | feito, não feito, rotina matinal + insight (modelo) | telegram |
| `market:watchlist` | `market` | seg/qua/sex 12:00 | cotações da carteira (determinístico) | local (painel) |
| `career:weekly` | `career` | segunda 09:00–18:00 | busca, filtra, deduplica e pontua vagas | telegram |
| `memory:daily` | `memory` | diário 23:00–23:59 | consolida o dia numa nota de memória | local |
| `memory:dream` | `dream` | 02:00–08:00 | sonho noturno; oportunista (`opportunistic=True`: só roda se ociosa, nunca fica `missed`) | local |

### Estados e o que eles significam

- `paused` — decisão da pessoa (checkbox, `enabled = 0` na tabela).
- `disabled` — a config desligou a skill (`enabled_path`, ex. `briefing.enabled`)
  ou `days` está vazio ("nunca").
- `running` — existe run aberto para a skill/id.
- `missed` — a janela fechou há mais de `MISSED_TOLERANCE_MINUTES` (20 min) e
  não houve reserva nem execução no dia.
- `completed`/`failed` — resultado do run de hoje.

`paused` e `enabled` são coisas diferentes no JSON do painel: `paused` é o
clique da pessoa, `enabled` é o resultado final (pausada **ou** config
desligada), `config_enabled` é só o gate do TOML. A tela mostra o aviso
"ligada aqui, mas desligada no config" quando os dois divergem.

### Execução, reserva e retry

1. `_scheduler_loop` chama `_scheduler_tick` a cada 30 s.
2. `_run_due_retries` primeiro; depois `automations.load(cfg, store)` e, para
   cada item, `due()` = janela aberta **e** janela ainda não reservada.
3. `claim()` grava a chave `scheduler:<id>:<dia>:<slot>` em `meta` (impede
   disparo duplo entre ticks); a rotina real grava a claim dela
   (`claim_prefix`) e, quando termina, a chave de conclusão (`done_prefix`).
4. `_run_automation` compara o id do run antes/depois: se nada executou (skill
   desligada, nada a fazer), a janela é liberada, sem retry e sem aviso.
5. Falha com `error_kind` em `RETRYABLE_ERRORS` (`network`, `unknown`) agenda
   retry com backoff (`retry_backoff_minutes`, padrão 10, teto 720) até
   `retry_max` (padrão 2, teto 10). `auth` e `config` nunca repetem (o problema
   é humano) — nesses casos a falha é notificada na hora.

### Regras de validação (`validate_payload`)

Aceita `at`, `until`, `enabled`, `days`, `delivery`, `retry_max` e
`retry_backoff_minutes`. Recusa HH:MM inválido, dia fora de 0..6, `delivery`
fora de `telegram|local|none`, `retry_max` fora de 0..10 e backoff fora de
0..720. `days` é gravado como CSV ordenado. As rotinas contínuas recusam
qualquer campo que não seja `enabled` (ver `routines.validate_payload`).

### Automações criadas pelo chat (`user:*`)

Frase como "toda sexta às 9h me lembre de estudar" vira linha nova na tabela
pela ferramenta `criar_automacao` (aprovação obrigatória). Quem interpreta é
`aya/controller/automation_builder.py`, com confiança medida **por regras**:

- ≥7 → cria **ativada**;
- 4–6 → cria **pausada** e pede conferência no painel;
- <4 → não cria nada e pede para reformular.

Skills alvo (lista fechada, `SKILL_NAMES`/`SKILL_REQUIRES`):

| skill | nome | gate |
|---|---|---|
| `reminder` | Lembrete | `proactive.reminders` |
| `agenda_summary` | Resumo da agenda | `agenda.enabled` |
| `estudos_summary` | Resumo de estudos | `estudos.enabled` |

Guardas: a skill precisa estar ligada na config, o horário tem de ser HH:MM
válido, no máximo **10 criações automáticas por dia**, e a ferramenta **nunca**
edita nem apaga automação existente (pedido repetido devolve a que já existe).
O despacho dessas linhas é pela coluna `skill`
(`USER_SKILL_METHODS` em `scheduler.py`), não por id.

---

## 2. Rotinas contínuas

`Routine` não tem horário: o estado possível é `active`, `paused`, `disabled`
ou `error`, e o motivo vem no campo `reason` (pausa no painel, gate do config,
worker parado ou última execução falhou).

| id | Nome | Gatilho | Gates (`requires`) | Rodar à mão |
|---|---|---|---|---|
| `initiative:greeting` | Saudação de abertura | boot | `proactive.enabled`, `proactive.startup_greeting` | sim |
| `initiative:reminders` | Lembretes vencidos | laço | `proactive.enabled`, `proactive.reminders` | sim |
| `initiative:agenda` | Tarefas novas da Agenda | laço | `proactive.enabled`, `agenda.enabled` | sim |
| `initiative:estudos` | Cobrança de estudo | laço | `proactive.enabled`, `estudos.remind_when_late` | sim |
| `initiative:tasks` | Sincronização da página de tarefas | laço | `proactive.enabled`, `agenda.tasks_poll_seconds` | sim |
| `initiative:focus` | Foco e fase da lua | laço | `focus.enabled` (fora de `proactive.enabled`) | sim |
| `initiative:idle` | Check-in de ociosidade | laço | `proactive.enabled`, `proactive.idle_checkin` | **não** |
| `memory:previous_day` | Consolidação do dia anterior | boot | `memory.enabled` | sim |
| `memory:dream_catch_up` | Sonho atrasado | boot | `memory.enabled`, `memory.dream_enabled` | sim |
| `memory:dream_report` | Aviso do sonho | laço | `memory.enabled`, `memory.dream_notify` | sim |
| `backlog:notify` | Aviso de PR do backlog | evento | `backlog.enabled` | **não** |
| `audiobook:watch` | Varredura de audiobooks | varredura | `audiobook.enabled`, `audiobook.watch_minutes` | **não** |

- Estado da pessoa na tabela `routines` (schema v9) é **override**: linha
  ausente = ligada. Não existe seed nem sincronização com o registry, então
  boot novo não desfaz uma pausa.
- `worker` amarra a rotina ao worker do motor (`iniciativa`, `memoria`, …):
  worker morto ⇒ `status=error` em vez de mentir "ativa".
- Só o disparo **manual** grava em `runs`; o laço não instrumenta (senão a
  tabela inunda). Por isso "última (manual)" na tela.
- `runnable=False` = não existe handler seguro para disparo manual; a tela
  simplesmente não mostra o botão.
- Ids são contrato de teste (`tests/test_control_routines.py`,
  `tests/test_routines_gate.py`): não renomeie sem atualizar os testes e o
  registry `aya/control/routines.py`.

---

## 3. Proatividade

Não é automação nem rotina: é a iniciativa do `_proactive_loop`.

```toml
[proactive]
enabled = true
startup_greeting = true
greeting_via_llm = false
idle_checkin = true
idle_minutes = 45.0
min_interval_minutes = 60.0
daily_max = 4
quiet_hours = "23:00-08:00"
check_interval_seconds = 30.0
reminders = true
```

Cobre lembretes vencidos, check-in de ociosidade (≥45 min sem fala, no máximo
4 falas/dia, silêncio 23:00–08:00), foco e saudação de abertura. O card da tela
`#automacoes` mostra o mesmo checkbox de `enabled`; `POST /proactive` grava no
TOML e liga/desliga o laço na hora (se o valor vier de
`AYA_PROACTIVE_ENABLED` no `.env`, a rota responde 422 explicando em vez de
divergir do arquivo).

---

## 4. Onde aparece na web

### Tela `#automacoes` (token do chat)

O botão **automações** do header abre uma tela própria (URL `#automacoes`,
sobrevive a F5 e ao voltar do navegador). Ela desenha um `GET /automations`:

1. **Proatividade** — checkbox e o que ela cobre.
2. **Automações** — cartões com nome, checkbox ativa/pausada, janela, dias,
   entrega, próxima execução, status, última execução (com tentativa e erro) e
   **rodar agora**.
3. **Rotinas contínuas** — mesmo cartão, com gatilho no lugar da janela;
   "rodar agora" só quando `runnable`.

O card do header saiu de cena; quem abre a tela e o card **automações** do
aside (clique no card, que tambem mostra as próximas 3 execuções).

### Criar pelo chat x criar pelo campo (mesmo parser, custos diferentes)

Ha **dois caminhos**, e os dois terminam no mesmo `propose_automation`:

| Caminho | Token | Quando |
|---|---|---|
| conversa (ferramenta `criar_automacao`) | paga um turno do modelo | a pessoa escreve para a Aya (qualquer canal) |
| campo **criar pelo pedido** (`POST /automations/create`) | **zero** | a pessoa ja sabe o que quer, na tela de automacoes |

O parser e o mesmo de proposito: a confianca medida por regra (alta cria
ativa, media cria pausada, baixa pede para reformular) e' identica nos dois.

### O card atualiza sozinho (evento `automation`)

Criar uma automacao **pelo chat** antes exigia F5 (ou esperar o fim do turno):

* a ferramenta `criar_automacao` nao avisava ninguem — so' gravava na tabela;
* o card mostra as **3 proximas**, entao uma automacao para sexta criada num
  domingo caia fora da janela e parecia nao ter sido criada;
* e `RemoteUI.emit("backlog", type="backlog_added")` sobrescrevia o `type` do
  evento, entao nem o canal do backlog funcionava (ver `interface/remote.py`).

Agora o caminho e' um so:

1. a ferramenta (ou a rota) chama `change_watch` — registrado pelo canal em
   `AgentClient.set_canal(change_watch=...)`;
2. o `serve` traduz para SSE `type=automation` com o `id` da recem-criada;
3. o web guarda esse `id` em `estado.automacaoRecem` e **ancora** a linha no
   card, mesmo que ela nao esteja entre as 3 proximas;
4. `carregarAutomacoes()` e' uma por vez (`estado.automacoesCarregando`): N
   eventos no mesmo turno custam **uma** requisicao, nao N.

Sem `change_watch` (CLI, Telegram, teste) nada quebra: a chamada e' opcional.

### Rotas (token do chat `AYA_SERVE_TOKEN`)

| Rota | Efeito |
|---|---|
| `GET /automations` | `{automations, routines, routines_summary, proactive}`; 503 se o motor não subiu com Control Center (`AYA_CONTROL_TOKEN` ausente) |
| `POST /automations/create` | `{pedido}` → `ProposalResult` em JSON (`action`, `status`, `confidence`, `automation_id`, `message`). **Não chama o modelo**: quem interpreta é `controller/automation_builder.py` (regras). É a criação barata; 400 sem pedido |
| `POST /automations/set` | `{id, enabled}` (+ `at`/`until`/`days`/`delivery`/`retry_*` só para automações); despacha por id: `routines.find(id)` primeiro, senão automação |
| `POST /automations/run` | executa de verdade (`trigger=manual`), devolve `{run}`; 404 id desconhecido ou rotina sem handler, 409 motor em turno, 503 sem Control Center |
| `POST /proactive` | `{enabled}` no TOML e no processo |

Pausar/rodar usa o **token do chat** de propósito: é operação, não
administração de credencial. O `/control` continua separado.

Executar à mão vale mesmo com a automação pausada ou a rotina desativada — o
clique é explícito. Nas automações, `trigger=manual` zera o relógio de retry e
apaga a reserva do dia (`claim_key`) para o handler rodar de fato; nas rotinas,
zera os relógios de throttle (`_ROUTINE_CLOCKS`). "Rodar agora" não é
simulação: faz rede e pode mandar mensagem no Telegram (a tela confirma antes).

### Control Center (`/control`, token `AYA_CONTROL_TOKEN`)

Aba **Automations** (somente leitura): cartões "Ativas", "Não executaram",
"Próxima"; tabela de automações (dias, janela, entrega, status, próxima,
última) e tabela de rotinas (gatilho, status, motivo, última manual). Detalhes
de acesso em [`perfil.md`](perfil.md).

---

## 5. Modos (personas) — não confundir

Modo é **persona/conversa**, não automação. Trocar de modo não liga nem
desliga nada. O núcleo traz **um** modo, `assistente`, com a sua diretriz em
`aya/controller/modes.py` (`PERSONAS`); `/modo <nome>`, `Tab` e `F3` trocam e
`[interface] default_mode` decide o de boot.

Os outros modos não vêm no código: são texto de prompt e entram por
`[interface].personas`/`persona_aliases` no TOML ou por
`Capability.personas`/`aliases` no perfil (ver
[`perfil.md`](perfil.md#2-personas-e-nome--sem-código)). Sem perfil,
`all_personas()` devolve só `assistente` e um `default_mode` desconhecido cai
no default sem avisar.

Sinônimos falados do núcleo (`ALIASES` em `modes.py`): `conversa`, `conversar`
e `informal`, todos para `assistente`.

---

## 6. Como adicionar

### Nova automação com horário

1. Descreva a janela em `aya/control/automations.py::describe` (vira semente
   da tabela; um `enabled_path` novo só precisa existir no `Config`).
2. Registre o handler em `aya/controller/scheduler.py::_AUTOMATION_METHODS`.
3. Instrumente com `runs` (`kind`/`status`/`detail`) — sem run, o painel mostra
   "nunca" e não há retry.
4. Atualize `tests/test_control_routines.py` (a tabela do painel). O teste do
   agendador saiu na poda de 2026-12-06: escreva o par novo junto.
5. Confira a seção do README que descreve horários.

### Nova rotina contínua

1. Uma entrada `Routine(...)` em `aya/control/routines.py` (id, gatilho,
   `requires`, `module`, `worker`, `runnable`).
2. Chame o gate `_routine_on` no laço dono (nada de `if` local por rotina).
3. Se houver handler manual, implemente em `aya/controller/routines.py`
   (`_ROUTINE_HANDLERS`, e `_ROUTINE_CLOCKS` se o laço tiver throttle) e marque
   `runnable=True` no registry.
4. Testes em `tests/test_control_routines.py` e `tests/test_routines_gate.py`.

### Novo alvo do `criar_automacao`

A lista é fechada: `SKILL_REQUIRES`/`SKILL_NAMES` em
`controller/automation_builder.py` e `USER_SKILL_METHODS`/`_user_automation_*`
em `controller/scheduler.py`. Sem os dois lados, a automação é criada e nunca
executa. O par era coberto por `tests/test_automation_builder.py` e
`tests/test_scheduler.py`, os dois podados em 2026-12-06: hoje nada cobre esse
par, então confira os dois lados à mão e teste o alvo novo.

---

## 7. Testes

```bash
.venv/bin/python -m pytest -q tests/test_control_routines.py tests/test_routines_gate.py
```

Verificação completa antes de commit: `.venv/bin/python -m pytest -q &&
.venv/bin/ruff check aya tests && .venv/bin/mypy`.

## 8. História

As três peças chegaram juntas e moram no código: agendador único
(`aya/controller/scheduler.py`, tabela `automations`), rotinas contínuas
(`aya/control/routines.py`, tabela `routines`) e `criar_automacao` com
confiança por regras (`aya/controller/automation_builder.py`). Os planos de
sessão que as desenharam ficam no repositório do perfil.
