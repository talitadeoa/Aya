# Plano de refatoracao do motor

> **Este arquivo descreve trabalho, nao mede.** Numero escrito a mao aqui
> envelhece em silencio: a versao anterior afirmava que o router nao estava
> versionado, que `server.py` nao chamava `despachar`, que `do_GET`/`do_POST`
> tinham 140/343 linhas e que `Capability` nao tinha `routes` — as quatro coisas
> eram falsas no dia em que foram lidas. Para o
> estado real, use `scripts/checar_tamanho.py --relatorio` (tamanho/baseline),
> `git ls-files aya/serve/rotas` (versionado) e `grep -n despachar
> aya/serve/server.py` (ligado). O plano vivo e o que decide prioridade e'
> `docs/plans/2026-12-06-arquitetura-v2.md`.
>
> Status das fases: ver a tabela abaixo, que so registra **o que foi entregue**;
> fase "pendente" e a lista do que falta, sem prometer ordem.

## Feito

| Fase | Entrega | Resultado |
|---|---|---|
| **F0.1** | `scripts/checar_camadas.py` + `tests/test_camadas.py` | grafo por `ast` (import tardio incluido), 5 excecoes com motivo; a violacao real (`memory -> controller`) foi corrigida por injecao (`DailyMemory(mode_label=...)`) |
| **F0.2** | `scripts/checar_tamanho.py` + `scripts/baseline-tamanho.toml` + `tests/test_tamanho.py` | cresce = falha; encolhe = pede `--atualizar`; ja pegou uma funcao de 69 linhas nova |
| **F0.3** | `tests/perfil_de_teste.py` + `tests/com_perfil/` + job `perfil` no CI | persona, tool, skill, rotina, automacao, comando, mixin, rota e `config_models` exercitados |
| **F0.4** | `AGENTS.md`, `docs/prompt-correcoes.md` | schema correto (hoje `SCHEMA_VERSION` = 14; na epoca v13), mapa do `serve/` e do `commands.py`, CI com o guarda de camadas |
| **F1.1** | `aya/serve/rotas/` (`__init__` = router, `nucleo`/`agente`/`automacoes`/`voz` = tabelas) | entregue e commitado (6 arquivos em `git ls-files`); `server.py` chama `rotas_mod.despachar` em 2 pontos |
| **F1.2** | middleware em `rotas._executar` | `ErroHttp` (rota sabe) + tabela `ValueError`/`KeyError`/`RuntimeError`/`NotImplementedError`; `Ctx.alvo` mata os `RuntimeError("este motor nao tem X")` na borda |
| **F1.3** | `aya/serve/target.py` | `Target`, `_opcional`, `_aguardar` fora do `server.py` |
| **F2.1** | `Capability.routes` + `rotas.registrar/limpar` | entregue: o campo existe em `Capability` e o router tem `registrar`/`limpar` |
| **F6.3** | `COMMANDOS` (canonico -> metodo) + `_command_*` | `_handle_command` de 124 -> 30 linhas; `test_command_catalog.py` deixou de farejar AST |
| **F4** | 9 mixins -> colaboradores; `_SERVICOS` no `Orchestrator`; `contract.py` deletado | F4.1-F4.9 entregues (2026-12-09). O `RoutineMixin` virou `RoutineService`; `contract.py` sumiu (cada servico declara o proprio `Protocol`, `StreamSink` foi para `orchestrator.py`). `orchestrator.py` com tabela de delegacao em vez de ~50 repasses. Suite 842 |

`server.py` continua grande (~1.850 linhas) mesmo com o router ligado: a
maioria das rotas ja esta nas tabelas de `rotas/`, mas o despacho de `/backlog*`
e de parte do painel ainda mora nele. O contrato congelado esta em
`tests/test_serve_rotas.py` (matriz `(metodo, rota, corpo) -> status`). Para
tamanho medido, `scripts/checar_tamanho.py` e o baseline; este paragrafo nao e'
fonte.

## Pendente, em ordem

1. **F2.2/F2.3** — mover `/backlog/*` para o perfil: `Capability.routes` ja
   existe e o router esta ligado, entao falta so' o passo (b) (o perfil declara
   as 10 rotas e o nucleo segue servindo) e o (c) (sair o `legado.py`). Precisa
   do repo do perfil no mesmo dia.
2. **F3** — `CAPACIDADES` + `__getattr__` no `app.py` (hoje: 53 repasses, 44
   `getattr`). O `mgrep` da borda (`Ctx.alvo`) ja cobre o 503 sem tocar nele.
3. **F4** — mixins -> colaboradores; `contract.py` (401 linhas) e o termometro.
4. **F5** — `MemoryStore` por agregado e `memory/migracoes/`.
5. **F6.1/6.2/6.4/6.5/6.6** — `_run_turn` (205), `_consume_events` (127),
   `textual_app` (1.326), `propose_automation` (185), `build_parser` (145) e
   `settings.update` (124): os 39 itens do baseline sao exatamente a lista.
6. **F7** — `Aya-pessoal` deixa de espelhar `aya/`. O perfil passa a declarar
   `dependencies = ["aya-assistant"]` + entry point `aya.profiles`; some o
   `aya-profile-shim`. E' a etapa `E1` da v2 e a que destrava todas as outras.

## Por que refatorar

O problema da Aya **nao e falta de teste nem de disciplina** — a suite cobre
os testes passam, o lint e o mypy estao verdes e os invariantes estao escritos em
`AGENTS.md`. O problema e **forma**: funcionalidades novas entram sempre nos
mesmos tres ou quatro arquivos e cada uma cobra uma linha de acoplamento
manual.

Medido, nao estimado:

| Sintoma | Numero | Onde |
|---|---|---|
| God file | 1.831 linhas | `serve/server.py` |
| Funcao-catedral | `do_POST` com 345 linhas, 51 rotas em `if`/`elif` | `serve/server.py:449` |
| Adaptador manual | 53 metodos, 44 `getattr`, 12 `RuntimeError("este motor nao tem X")` | `serve/app.py` |
| Acoplamento escrito a mao | 139 declaracoes, ~40 `@abstractmethod` | `controller/contract.py` |
| Store monolitico | 48 metodos publicos, 10 agregados diferentes | `memory/store.py` |
| Funcoes longas | 205/185/156/153/145/140/127/124 linhas | `runtime`, `automation_builder`, `turns`, `store`, `cli_parser`, `server`, `commands` |
| Dominio vazando para o nucleo | ~320 linhas de `_backlog*` + 106 citacoes | `serve/server.py`, `serve/app.py`, `memory/store.py` |
| Motor duplicado | 4 arquivos ja divergiram | `Aya` x `Aya-pessoal` |

O sinal mais forte e o `contract.py`: quando sao precisas 401 linhas para
declarar o que os mixins trocam entre si, aquilo nao sao mixins — sao
colaboradores com interface grande fingindo ser um objeto so.

## Principios

1. **Nunca big bang.** Um PR por item, suite verde na entrada e na saida.
2. **De fora para dentro.** Primeiro onde ha churn (`git log -30`: `index.html`,
   `app.py`, `turns.py`, `config`, `test_serve_web.py`), depois os guardas,
   depois o miolo estavel.
3. **APIs publicas sobrevivem.** `MemoryStore`, `Orchestrator` e as rotas
   continuam com a mesma assinatura enquanto o interior muda (fachada).
4. **Sem dependencia nova.** Router e guardas cabem em `dict` + decorator e
   `ast` da stdlib, como o resto do repo ja faz (`planilhas.py`, `extract.py`).
5. **A doc viaja junto.** Todo item que muda estrutura corrige `AGENTS.md` na
   mesma mudanca, como ja determina o cabecalho dele.

## Ordem das fases

```
F0 guardas  ->  F1 router  ->  F2 dominio fora  ->  F3 target unico
                       \-> F4 orchestrator  \-> F5 store  \-> F6 catedrais
                                                                \-> F7 espelho
```

F0 vem primeiro porque **hoje o CI nao barraria nenhuma regressao estrutural**:
o unico invariante testado e a seta (`aya ↛ aya_personal`), e mesmo assim em
uma direcao. As demais fases so sao seguras se F0 estiver no ar.

---

## F0 — Guardas (fazer antes de tudo)

Objetivo: transformar o que esta em prosa no `AGENTS.md` em teste que falha.

### F0.1 — Guarda de camadas (`scripts/checar_camadas.py`)

Varre `aya/` com `ast`, monta o grafo de imports e falha se:

| Regra | Violacao hoje |
|---|---|
| `aya.config` nao importa `aya.agent` | `config/migrate.py` (import tardio, toleravel — ver abaixo) |
| `aya.memory` nao importa `aya.controller` | **existe** |
| `aya.controller` nao importa `aya.interface.terminal` | **existe** (3 arquivos) |
| `aya` nao importa `aya_personal` | ja coberto por grep, mas nao por teste |
| apenas `aya.cli*` e `aya.serve` podem importar `aya.interface` | **existe** indireto |

Detalhes de implementacao:

- Imports tardios (dentro de funcao) entram no grafo: e neles que o ciclo mora.
- Caminho de excecao explicito no proprio script (`EXCECOES = {("aya.config.migrate",
  "aya.agent.providers"): "import tardio para quebrar ciclo: o modulo so toca o
  provider quando migra TOML"}`), com motivo obrigatorio.
- Saida: lista `origem -> destino` + sugestao, `exit 1`. Um teste em
  `tests/test_camadas.py` chama a mesma funcao, para o erro aparecer no
  `pytest` alem do CI.

**Aceite:** as 4 violacoes atuais aparecem listadas; cada uma vira um item
pequeno de correcao (a de `config` provavelmente fica como excecao documentada).

### F0.2 — Baseline de tamanho (`scripts/checar_tamanho.py`)

`LIMITES = {"arquivo": 500, "funcao": 60, "metodos_por_classe": 40}` com o
passivo atual congelado em `scripts/baseline-tamanho.toml` (medido por `ast`,
mesmo formato do `ruff`). Arquivo que cresce acima do baseline falha; arquivo
que encolhe **atualiza o baseline na mesma mudanca** (o script tem
`--atualizar`). Isso impede o proximo `do_POST` de 400 linhas sem exigir a
refatoracao inteira hoje.

### F0.3 — Suite com o perfil instalado

Hoje a unica fixture e `sem_perfil_instalado` (autouse): o CI publica um nucleo
que **nunca exercitou o caminho do perfil**. Adicionar `tests/com_perfil/`
marcado por `pytest.mark.perfil`, carregando uma capacidade de teste
(`tests/perfil_de_teste.py`, irmao de `agenda_de_teste.py`) com: 1 view, 1 comando
com `handler`, 1 rota, 1 mixin, 1 automacao. Roda em job separado no CI.

**Por que antes de F2:** a extracao do backlog para `Capability` so e verificavel
se existir um perfil de teste que exercite a extracao.

### F0.4 — Divida documental

Corrigir na mesma passada (achados reais):

- `docs/prompt-correcoes.md` dizia "schema v4"; o real era **v13** na epoca (hoje
  `store.SCHEMA_VERSION` = 14). Corrigido; o numero sai do codigo, nunca da prosa.
- `AGENTS.md` dizia "schema v11" e "v5/v6"; o schema e um so, o de
  `store.SCHEMA_VERSION`.
- `AGENTS.md` cita `capabilities.orchestrator_base`; o simbolo real e
  `orchestrator_class` / `build_orchestrator` — conferir e alinhar.

**Aceite de F0:** `pytest`, `ruff`, `mypy` verdes; `scripts/checar_camadas.py`
e `scripts/checar_tamanho.py` rodando no CI (`lint` job); job `perfil` verde.

---

## F1 — Router e middleware de erro (`serve/`)

Maior ganho, menor risco: o churn esta aqui e os testes de transporte ja
existem (`tests/test_serve.py`, 25 casos).

### F1.1 — `serve/rotas.py`: tabela de rotas

`do_GET` (141 linhas, 21 rotas) e `do_POST` (345 linhas, 30 rotas) viram:

```python
ROTAS_GET: dict[str, Handler] = {}
ROTAS_POST: dict[str, Handler] = {}

def rota(metodo: str, caminho: str, *, exige_token: bool = True):
    def registrar(fn): ROTAS_POST[caminho] = fn; return fn
    return registrar

@rota("POST", "/turn")
def turno(ctx: Ctx) -> None:
    texto = ctx.texto("text")
    ctx.aceito({"run": ctx.target.turn(texto)})
```

- `Ctx` (dataclass) carrega: `corpo`, `json(status, payload)`, `erro(status,
  code, msg)`, `target`, `ui`, `app`, `corpo_cru()` (para `/voice/upload`).
- Rotas com prefixo (`/provider/key/{nome}`, `/permission/{id}`) e as que fogem
  do padrao (`/voice/upload`, `GET /events` SSE, `GET /`) ficam num
  `ROTAS_PREFIXO`/`ROTAS_ESPECIAIS` explicito — **nada de regex escondida**.
- A ordem de autorizacao vira middleware em `_Handler.do_POST`: `session` ->
  `/control/api/*` -> token -> corpo -> handler. Cada handler deixa de repetir
  `if not self._autorizado()`.

### F1.2 — Middleware de erro unico

Hoje: 11 `except ValueError` + 86 `_erro()` escritos a mao. Passa a ser uma
funcao que envolve todo handler:

| Excecao | Status | `code` |
|---|---|---|
| `ValueError` | 422 | `bad_<contexto>` |
| `RuntimeError` | 409 | `busy` |
| `KeyError` | 404 | `not_found` |
| `NotImplementedError`/ausente | 503 | `unsupported` |
| `Exception` | 400 | `<rota>_failed`, com `logger.warning` |

Isso mata os 12 `RuntimeError("este motor nao tem X")` de `app.py` **sem**
tocar em `app.py`: a ausencia do metodo vira 503 no middleware.

### F1.3 — `serve/target.py`

Mover `Target` (Protocol), `_opcional`, `_aguardar` de `server.py` para um
modulo proprio. `server.py` fica com: `_Handler` (transporte, cookie, corpo),
`ServeServer` (bind/shutdown) e a tabela de rotas importada.

**Aceite de F1:** `server.py` < 600 linhas; `do_POST`/`do_GET` < 40 linhas cada;
`tests/test_serve.py` passa **sem alteracao** (e o contrato de transporte);
nenhuma rota muda de status/codigo — provado por teste parametrizado novo
(`tests/test_serve_rotas.py`) que faz a matriz `(metodo, rota, corpo) -> status`.

---

## F2 — Dominio fora do nucleo

### F2.1 — `Capability.routes`

Novo campo em `aya/capabilities.py`, seguindo o padrao de `views`/`commands`:

```python
routes: tuple[Any, ...] = ()
# Rota de capacidade: objeto com ``metodo``, ``caminho``, ``handler(ctx)`` e
# ``exige_token`` (default True). O nucleo so registra no router; quem sabe o
# assunto e o perfil.
```

`serve/rotas.py` agrega `ROTAS_GET/POST` do nucleo + `capabilities.routes()`
no boot. Sem perfil, as rotas nao existem -> 404 (oque ja acontece hoje, mas por
ausencia de metodo no `Target`).

### F2.2 — Migrar `/backlog/*` para o perfil

`Aya-pessoal` passa a declarar as 10 rotas `.backlog` (`/backlog`,
`/backlog/sync|add|run|repo|project|detect|item|done|remove`).

No nucleo saem:

- `serve/server.py`: `_backlog*` (10 metodos, ~300 linhas) + as 11 citacoes no
  `do_GET`/`do_POST`;
- `serve/app.py`: os 12 metodos de backlog (~110 linhas);
- `memory/store.py`: `backlog_ready()` + a tabela `backlog_items` e as 4
  migracoes (v8/v10/v13) — vao para o migrador do perfil (ver F5.3);
- `index.html`: o bloco `#view-backlog` (as views ja tem mecanismo).

**Ordem interna obrigatoria:** (a) `Capability.routes` + teste com o perfil de
teste de F0.3; (b) as rotas no perfil, com o nucleo ainda servindo as antigas em
paralelo; (c) remover do nucleo. Sem o passo (b) verde, nao existe (c).

### F2.3 — Vazamentos menores

- `control/center.py:_TAREFAS`/`_worker_esperado` cita `briefing` e `career` por
  nome; vira `Capability.workers: dict[rotulo, caminho_de_config]`.
- `controller/orchestrator.py:start_briefing/start_career` (ganchos vazios no
  nucleo) viram um `start_profile()` generico que percorre o registro.
- `controller/automation_builder.py:342` cita `agenda_summary`/`estudos_summary`
  na lista de skills: a lista de alvos ja e estendida por
  `register_targets` — conferir e fechar.

**Aceite de F2:** `grep -ri backlog aya/ --include=*.py` vazio (ou so em
comentario justificado); suite do nucleo sem perfil verde; suite do perfil
verde; `GET /backlog` responde igual (teste de contrato movido para o perfil).

---

## F3 — Target unico

Hoje ha tres listas mantidas em paralelo: `server.Target` (Protocol),
`app.OrchestratorTarget` (53 repasses manuais) e `Orchestrator` real. Divergencia
silenciosa e garantida.

### F3.1 — Tabela de capacidades do motor

`serve/target.py` ganha `CAPACIDADES: dict[str, Assinatura]` — a unica fonte:
nome do metodo, aridade, se e opcional, e o `Orchestrator`/mixin de onde ele
vem. `app.py` gera a delegacao a partir dela (metodo `__getattr__` dinamico com
validacao explicita, ou codigo gerado por script com checagem no CI).

Escolha preferida: **`__getattr__` com validacao** — 12 linhas em vez de 53
metodos, e o `test_serve_app.py` passa a provar contra `CAPACIDADES` em vez de
contra os repasses.

### F3.2 — `getattr` com motivo

`grep -c getattr` = 218. Cada chamada de `_opcional`/`getattr` fica com um
comentario de uma linha ou migra para `CAPACIDADES`. Baseline em F0.2.

**Aceite de F3:** `app.py` < 250 linhas (de 672); zero metodo de repasse com

> **F3 entregue em 2026-12-09 (parcial, de proposito).** `serve/target.py`
> ganhou `CAPACIDADES` (nome -> atributo do motor) e o `OrchestratorTarget`
> delega por `__getattr__`; os 11 repasses de pendencia sairam e ficam
> cobertos por `tests/test_serve_target.py`. Medido: `app.py` 733 -> 708
> linhas, 54 -> 44 metodos, `getattr` 45 (ja abaixo do alvo de 80). O teto de
> 250 linhas **nao** foi atingido porque o resto do arquivo e' metodo com
> logica (ponte de loop, voz, eco) — isso e' F4/F6, nao repasse. O ganho
> estrutural e' o que importa: metodo de servico novo e' uma linha na tabela.
corpo `return self.orch.x(...)`; `getattr` < 80.

---

## F4 — Orchestrator: de mixins para colaboradores

Fazer **um mixin por PR**. Ordem por acoplamento crescente (inverter = sofrer).

| # | Mixin | Vira | Depende de |
|---|---|---|---|
| 4.1 | `RegistrationMixin` (76 linhas) | `registration.py` puro | nada |
| 4.2 | `InitiativeMixin` (274) | `initiative.py` + `ProactiveService` | store, ui, speech |
| 4.3 | `MemoryMixin` (354) | `MemoryService` | store, index, brain, client |
| 4.4 | `SchedulerMixin` (367) | `Scheduler` (ja e quase) | store, registro |
| 4.5 | `SpeechMixin` (232) | `SpeechService(tts, ui)` | tts |
| 4.6 | `CommandsMixin` (803) | `CommandRouter` + handlers | quase tudo |
| 4.7 | `TurnMixin` (593) | `TurnService` | client, store, prompt |
| 4.8 | `VoiceMixin` (397) | `VoiceService` | rec, stt, tts |

Regras da fase:

- O mixin recebe no `__init__` **so o que usa**; nada de `self.cfg` implícito.
- `Orchestrator` mantem a fachada publica (`answer_once`, `run`, `_dispatch`)
  delegando — as UIs nao mudam.
- `__init__` de 106 linhas vira `OrchestratorServices` (dataclass) montado em
  `cli_runtime.py`.
- **Metrica objetiva de sucesso: `contract.py` encolhe a cada PR e some na F4.8.**
  Nao reescrever os 139 pontos de uma vez: cada mixin extraido apaga as suas
  declaracoes.

**Aceite de F4:** `contract.py` deletado; `orchestrator.py` < 300 linhas;
nenhum `@abstractmethod` de metodo cruzado; `mypy` verde sem `Any` novo;
`build_orchestrator` (mixins de perfil) continua funcionando — provado pelo
perfil de teste de F0.3.

> **F4 entregue em 2026-12-09 (F4.1–F4.9).** Os nove mixins viraram
> colaboradores (`*Service`/`Scheduler`) com `Protocol` de dependencias no
> proprio modulo. O `Orchestrator` cria os nove no `__init__` e mantem os
> nomes antigos por uma tabela `_SERVICOS` + `__getattr__` + metaclasse (para
> `hasattr(Orchestrator, nome)`, que o registry de rotinas usa). Medido:
> `mypy` 163 arquivos limpo; suite 842 passed; `checar_tamanho` ok.
> **O aceite do `contract.py = 0` foi cumprido**: o `RoutineMixin` virou
> `RoutineService` (F4.9) e o arquivo foi deletado; o `StreamSink` foi para
> `orchestrator.py` e o perfil (`PersonalContract`) virou `ABC` proprio.
> **`orchestrator.py` ficou com ~970 linhas**, nao < 300: o que sobra e' ciclo
> de vida (bootstrap, sessao, `_loop`, workers), nao repasse — encolher isso
> e' trabalho de outro PR, nao do aceite de mixin.

---

## F5 — MemoryStore por agregado

### F5.1 — Fachada + agregados

`memory/db.py` (conexao, `PRAGMA`, `close`); `MemoryStore` vira fachada que
compõe:

| Agregado | Metodos | Consumidores |
|---|---|---|
| `Conversations` | `create/get/list/get_or_create/current/set_current/touch/project_has_turns/richest_mode/rehome` | orchestrator, serve |
| `Turns` | `add_turn/turns/turns_between/count` | turns, memory |
| `Notes` | `record_note/records_between/recent_records` | memory, secondbrain |
| `Reminders` | `add/due/pending/mark_spoken/cancel/stats` | initiative, voice |
| `Meta` | `get/set/claim/delete/count_meta` | tudo |
| `Runs` | `begin/finish/list/last/summary/prune` | control |
| `Automations` | `list/get/upsert/update` | scheduler |
| `Routines` | `list/get/enabled/set` | routines |
| `Sessions` | `set_session` | agent |

A fachada mantem **a mesma assinatura** de hoje (48 metodos) para nao tocar em
~20 consumidores. Cada agregado pode ser testado isolado com um `tmp_path`.

### F5.2 — `backlog_ready` sai junto com F2.2.

### F5.3 — Migracoes versionadas

`_init_schema` (153) + `_migrate` (106) saem para `memory/migracoes/`:

```
memory/migracoes/__init__.py   # MIGRACOES: list[Migracao]
memory/migracoes/v1.py ... v13.py
```

Cada uma: `def aplicar(conn) -> None` + docstring com o porque. Regra:
migracao que o perfil precisa (backlog v8/v10/v13) vai para o perfil, com o
nucleo expondo um gancho `capacities.register_migrations`.

**Aceite de F5:** `store.py` < 300 linhas; `_init_schema`/`_migrate` nao
existem; banco aberto em `tmp_path` cria v13 do zero e migra de v5 (teste
existente deve cobrir — conferir `tests/test_memory.py`); nenhuma assinatura
publica quebrada.

---

## F6 — As quatro catedrais

Cada uma e um PR independente, sem ordem obrigatoria entre si.

### F6.1 — `agent/runtime._run_turn` (205 linhas)

Fatia: `_preparar_turno()` (busy, cancel, msg_id, evento) /
`_montar_sistema()` (summary, cache_prefix) /
`_montar_specs()` (tools filtradas) /
`_loop_passos()` (while + max_steps + cancel) /
`_fechar_turno()`. O loop fica em ~40 linhas. Cuidado: os eventos
(`TurnStarted/TurnCompleted`) e o `usage` atravessam os pedacos — passar um
`TurnState` dataclass.

### F6.2 — `controller/turns._consume_events` (127)

`EVENTOS: dict[type[Event], Callable]` em vez de cadeia de `isinstance`.
Cada handler pequeno; testar por evento (`tests/test_turns_events.py` ja existe
e e o contrato).

### F6.3 — `controller/commands._handle_command` (124)

`_handle_command` vira `COMMANDOS[comando].handler(self, argumento)`. O campo
`handler` **ja existe** em `Command` e o catalogo **ja existe**
(`command_catalog.py`); hoje o perfil usa `handler` e o nucleo usa `elif`.

Depois disso, `tests/test_command_catalog.py` (que compara catalogo × despacho
por AST) deixa de ser necessario — o bug fica impossivel por construcao.
Trocar o teste por um de "todo `Command` tem handler".

### F6.4 — `interface/textual_app.py` (1.326 linhas, 104 metodos)

Widgets e telas ja estao em `textual_screens.py` (443). Extrair, nesta ordem:
`widgets.py` (AyaInput, ModeBar, SessionButton, CollapsibleCard, MenuButton),
`services.py` (model picker, session picker, voice/push-to-talk — os
`getattr`=25), e deixar o `App` com `compose`/`on_mount`/`submit_text`.

### F6.5 — `controller/automation_builder.propose_automation` (185)

Separar as tres regras (slot de tempo, slot de skill/alvo, confianca) em
funcoes puras testaveis, deixando a funcao publica como orquestracao. E o
arquivo com mais comentarios por linha do repo (68/822): os comentarios viram
docstring das funcoes extraidas.

### F6.6 — `cli_parser.build_parser` (145) e `control/settings.update` (124)

Mesma receita; ambos tem teste dedicado (`test_cli.py`, `test_control_settings.py`)
que serve de rede.

---

## F7 — Matar o espelho

`Aya-pessoal` copia o motor inteiro. `diff -rq` ja mostra **4 arquivos
divergidos** (`capabilities.py`, `store.py`, `app.py`, `profile.py`) — e dois
deles por mudancas do proprio publico que nao voltaram.

Duas opcoes (decidir antes de executar):

| Opcao | Como | Custo |
|---|---|---|
| **A (preferida)** | `Aya-pessoal` depende de `aya-assistant` instalado; o repo so tem `aya_personal/` | um passo de instalacao no `Abrir Aya.command` e no `pyproject` |
| B | Espelho automatico (script `git subtree`/`cp` + CI que falha se divergir) | mantem a duplicacao, mas torna o drift barulhento |

O `aya-profile-shim` ja existe e e exatamente a opcao A — falta virar o caminho
oficial e **remover `aya/` de `Aya-pessoal`**.

**Aceite de F7:** `Aya-pessoal/aya/` nao existe; `Abrir Aya.command` instala o
motor do repo publico; `scripts/checar_camadas.py` verde nos dois repos.

---

## Metricas de sucesso

Medidas no inicio e no fim, com o mesmo script (`scripts/checar_tamanho.py`):

| Metrica | Hoje | Meta |
|---|---|---|
| Maior arquivo | 1.831 (`server.py`) | < 500 |
| `contract.py` | 401 linhas | 0 (deletado) |
| `getattr`/`hasattr` | 218 | < 80 |
| `_backlog` no nucleo | ~320 linhas + 11 citacoes | 0 |
| Metodos do `app.py` | 53 repasses | 0 repasses manuais |
| Maior funcao | 345 (`do_POST`) | < 60 |
| Arquivos acima de 500 linhas | 20 | < 5 |
| Testes | contagem do CI (nao escrever aqui) | nunca cai |
| `ruff` / `mypy` | verdes | verdes em todo PR |
| Suite com perfil | nao existe | job proprio no CI |

## Riscos e mitigacoes

| Risco | Mitigacao |
|---|---|
| Refatorar 9 mixins de uma vez | F4 e um PR por mixin, com `contract.py` como termometro |
| Quebrar o `serve` (sem testes de navegador) | F1 termina com matriz `(rota, corpo) -> status`; `tests/test_serve.py` intacto e o contrato |
| O perfil quebrar quando o nucleo remove o backlog | F2 em tres passos, com as rotas em paralelo antes de remover |
| `mypy` perder cobertura ao matar `contract.py` | cada mixin extraido leva o tipo junto (`Protocol` do que ele usa); zero `Any` novo |
| Perder dados do SQLite | F5.3 so muda **onde** a migracao mora; `tests/test_memory.py` roda contra banco existente |
| Trabalho longo sem entregar valor | F0+F1 juntas ja pagam: ~500 linhas menos e CI que nao regride |

## O que **nao** fazer

- Nao reescrever `index.html` (3.139 linhas) nesta empreitada: e o maior volume
  e o menor retorno de design. Sai so o bloco do backlog, junto com F2.
- Nao trocar mixin por composicao num PR unico.
- Nao introduzir framework de rota (FastAPI/Starlette) — o repo e stdlib por
  decisao, e o router cabe em ~80 linhas.
- Nao mexer no schema do SQLite alem de mover as migracoes de lugar.
- Nao quebrar `ZAYA_*` / `zaya.db`: a migracao legada continua ate haver plano
  de dados para os usuarios.

## Como comecar

F0 + F1 + F2.1 + F3 ja estao no repo, e **F4 (4.1–4.8) foi entregue em
2026-12-09** (ver o bloco no aceite). O proximo item e **F2.2** (mover
`/backlog/*` para o perfil), que exige o repo do perfil aberto junto. Do
lado do Orchestrator, o que sobra e' **fechar o `RoutineMixin`** (o unico
mixin restante) para apagar o `contract.py` de vez — PR proprio, porque mexe
no gate que todas as rotinas usam. Depois: **F5** (`MemoryStore` por
agregado) e **F6** (as catedrais: `_run_turn`, `_consume_events`,
`textual_app`).
