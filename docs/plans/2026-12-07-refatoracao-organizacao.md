# Refatoracao para forma profissional — proposta

> **Status:** proposta para decidir, nao cronograma. Medido em 2026-12-07 nos
> dois repos. O plano de contrato continua em
> [`2026-12-06-arquitetura-v2.md`](2026-12-06-arquitetura-v2.md) (E0-E9); este
> aqui responde a outra pergunta: **o que torna o projeto organizado de forma
> profissional**, e nao so com o contrato certo.
>
> Regra deste arquivo: numero escrito a mao envelhece. Quando a decisao for
> tomada, os itens viram parte do plano vivo e este vira ponteiro.
>
> **Status em 2026-12-09 (executado):** H1 `LICENSE` e H2 `CHANGELOG.md` nos
> dois repos; H3 tag `v0.1.0`; H4 lockfile so' no motor (o perfil nao tem
> `uv.lock` e instala por `-e`); H5 launcher do motor checa o venv; H6
> `.github/PULL_REQUEST_TEMPLATE.md`; H7 o `aya doctor` imprime o modo de
> dados; T3 a contagem do pytest vai para o `$GITHUB_STEP_SUMMARY`; W2
> `node --check` no job `lint`; G1–G3 ja' estavam no ar (`tests/test_docs.py`,
> `docs/README.md` nos dois repos); G4 `CONTRIBUTING.md`. **Aberto:** T1/T2
> (CI proprio do perfil e separacao dos testes dele), W1/W3 (teto do
> `index.html` e mapa do front), S1 (`~/pendencias/aya.md`) e R1–R3. Itens de
> forma restantes vivem no [`../refatoracao.md`](../refatoracao.md).

---

## 0. Doutrina (decidida em 2026-12-07)

> **Motor = mecanismo. Perfil = dado e configuracao pessoal.**

A decisao inverte o plano original da v2, que mandava mover dominio **para
fora** do motor. O problema real nao era dominio no motor: era **mecanismo no
perfil**. Todo codigo do perfil que nao e' dado nem config e' divida de
mecanismo que deveria morar no motor.

Consequencias:

- Pendencias ficam no motor (sao mecanismo, nao genero de usuario).
- Briefing, comandos, rotinas, automacoes e scoring de vagas saem do perfil
  para o motor, como **servicos genericos que executam declaracoes**.
- O perfil fica com `profile.toml`, personas em texto, schemas de secao,
  `register()` e as **funcoes de conteudo** (o que cada secao mostra), nunca o
  ciclo de vida.
- O motor fica **empacotavel** e o perfil vira **dado instalavel**, o que
  resolve deploy e desencontro de versoes por construcao.

A tabela do que ainda e' mecanismo no perfil esta em §3.0.

---

## 1. O retrato medido

### 1.1 O que ja esta bom

| Item | Estado |
|---|---|
| Suite do motor | 466 testes, verde, ~18 s |
| Suite do perfil | 540 testes, **1 vermelho** (ver 2.7) |
| Camadas | `checar_camadas.py`: `camadas ok` |
| Fronteira motor x perfil | regra da seta unica testada nos dois lados |
| Docs de agente | `AGENTS.md` (390 linhas) + `docs/README.md` que classifica tudo |
| Guardas | `checar_camadas.py`, `checar_tamanho.py` + baseline |
| CI | lint + mypy + pytest nos dois repos (o do perfil com bug, ver 2.7) |
| Deploy | `git reset --hard` + restart, sem rsync, com rollback em import quebrado |

O diagnostico do `refatoracao.md` continua valendo: **o problema nao e falta de
teste nem de disciplina, e forma.** 466 testes verdes num motor que ninguem
consegue navegar e o retrato de um projeto bem testado e mal organizado.

### 1.2 O que esta quebrado, por tema

| # | Sintoma | Medida |
|---|---|---|
| A | Nomes misturam motor e produto | `Aya` (motor) x `aya-perfil`; `aya == "Aya"` em min, `Aya-perfil` no GitHub; pacotes `aya-assistant` x `aya-personal` |
| B | Arquivos sem teto | 24 arquivos `.py` acima de 500 linhas; maior `server.py` 1.534; `index.html` 3.569; `pendencias.js` 1.082 |
| C | Regra do "900 linhas de JS" nao existe | CSS (`themes`, `ui`) esta separado; o JS nao (`shared.js`, `pendencias.js`, `control.js`, `index.html`) |
| D | Vazamentos de dominio no motor | `agent/runtime.py` injeta `cfg.extras["agenda"|"estudos"|"x"]`; `cli_commands.py::_doctor` le `career/agenda/estudos`; Sprint 2 quer empurrar `pendencias/` (motor) para o perfil e isso nao e possivel |
| E | Suite do perfil substancialmente refem do motor | 21 de 30 arquivos de teste importam o motor; 4 nomes de arquivo em comum com o motor |
| F | Higiene de repositorio ausente | licenca declarada no `pyproject` sem arquivo `LICENSE`; 1 tag so (`pre-espelho`); sem `CHANGELOG`; `uv.lock` identico e sem `aya-personal` nos dois repos; `Abrir Aya.command` sem `uv pip install` |
| G | Documentacao envelhece em silencio | `AGENTS.md` repete `initiative.py` (l. 83/84); `docs/prompt-correcoes.md` diz schema v13 e o real e v14; guarda `checar_tamanho` **nao roda no CI** (so a de camadas) e esta vermelho agora (17 ERROs) |
| H | Refatoracao de forma que ainda nao comecou | `contract.py` 413 linhas / 53 abstracts; `app.py` 50 metodos; `server.py` 49 `if rota ==`; 268 `getattr`/`hasattr` |
| I | Deploy cobre um repositorio so | `aya-deploy.sh` assume `$HOME/aya` (o motor); o perfil nao tem deploy |

---

## 2. Achados que mudam a ordem das prioridades

### 2.1 A guarda de tamanho nao esta no CI

`scripts/checar_tamanho.py` existe, tem baseline e **nao e chamado por
`tests/` nem pelo workflow** (so `checar_camadas` tem `tests/test_camadas.py` e
o comentario no CI). Por isso o baseline esta vermelho com 17 ERROs
(`AgentClient._run_turn` 211 > 205; `build_parser` 157 > 145;
`Orchestrator.__init__` 119 > 109; `parse_pending_intent` 155 sem baseline; …).
Um guarda que ninguem roda e uma opiniao. **A primeira entrega de forma e religar
o guarda** (job de lint), e o vermelho atual e justamente a lista de divida.

### 2.2 `pendencias` e do motor, e o plano v2 quer empurra-la para o perfil

O cabecalho de `aya/pendencias/config.py` e honesto: *"mora no motor porque
todo usuario tem pendencias"*. Mas `aya/pendencias/job.py` importa
`aya.pi.runner`, ou seja, **a feature generica depende de um harness externo
(`pi`)** para despachar item. Sao dois produtos com o mesmo nome.

O v2 (E6) propoe mover o banco de `pendencias` para o perfil. Pela medicao,
isso e o **oposto** da regra que a propria v2 defende ("sem perfil, o app sobe
generico"): a tela, a rota, a tabela e o servico sao do motor; o perfil so tem o
rotulo (`pending_label`). **Recomendacao: manter pendencias no motor e extrair
o "despachante" `pi` como um alvo de execucao plugavel** (`Capability.executors`
ou similar), de modo que o item sem perfil continue listavel e o despacho so
exista com alvo instalado. Isso alinha o produto e mata a duvida sem mover o
banco.

### 2.3 A fachada do `pendencias` mudou de nome, mas o arquivo continua `backlog`

`aya/pendencias/facade.py` tem a classe `BacklogFacade` e o repo tem alias
`/backlog/*`. Foi renomeado o rotulo ("Pendências") e nao a chave tecnica. A
sugestao e um renomeio por **compatibilidade**: manter rota/alias e tabela (dado
salvo), renomear `BacklogFacade -> PendenciasFacade`, `backlog_config ->
pendencias_config` no codigo novo, e marcar o legado com `.. deprecated::`. E a
mesma receita que o motor ja usa para `[backlog]`.

### 2.4 O vazamento de dominio em `runtime.py` e o de maior retorno

Quatro linhas em `aya/agent/runtime.py:106-111` injetam secoes de dominio no
`ToolContext` (`agenda`, `estudos`, `x`). Isso fura a seta unica: **o nucleo
sabe que esses dominios existem.** O fix e o padrao que o perfil ja usa para
tools: o `ToolContext` carrega `extras`/`servicos` genericos e a ferramenta do
dominio le `ctx.extras("agenda")`. Muda 1 arquivo, nao quebra nenhum teste do
perfil (os 4 dominios ja leem `cfg.extras`), e libera o motor de saber o nome de
qualquer secao. **Esse item paga sozinho o "profissionalismo da fronteira".**

### 2.5 `index.html`: o que decidir

3.569 linhas com o JS do chat inteiro embutido (o CSS ja esta separado; o JS
nao). Nao vale extrair tudo agora. O caminho de melhor retorno e incremental:
**extrair os handlers de tela que ja nasceram separados** — `pendencias.js` foi
extraido e a View ja usa `import()` —, com um teto no arquivo e a regra
documentada. O padrao concreto que o projeto ja tem:

```js
// /static/<tela>.js: exporta `montar(container, obs)` e nao toca no chat.
// index.html so faz: await import(...) e passa o container.
```

Aplicar primeiro em uma tela, depois medir; nao abrir 4 PRs de extracao de DOM.

### 2.6 O contrato de perfil v2 (E2) esta desenhado, nao implementado

Nao existe `aya/profile_sdk/`, nao existe `PROTOCOL`. O que existe e o
`Capability` de 18 campos `Any` (com `pending_label` novo) e o entry point
funcionando. Ou seja: **a parte "profissional" do contrato ainda nao foi
construida**, e o `capabilities.py` atual ja e o adaptador fino que a E2
descreve? Nao — ele e a fonte. A E2 continua valendo, mas ela e uma obra de
contrato (v2), nao de organizacao; nao deve bloquear os itens B/C/D/G.

### 2.7 O CI do perfil esta quebrado — e ninguem viu

`.github/workflows/ci.yml` do perfil roda `ruff check aya tests` e `mypy`, mas o
pacote ali e `aya_personal`: **o caminho `aya` nao existe no repo**, entao o job
`lint` falha antes de qualquer coisa. E a suite local tem 1 erro real:

```
tests/test_automation_builder.py::test_ferramenta_so_existe_com_config_e_banco
assert ferramenta.requires_approval is True  ->  False
```

Um CI que nunca passou e pior do que CI nenhum, porque parece que existe. Fix:
`ruff check aya_personal tests`, `files = ["aya_personal"]`, e decidir se
`criar_automacao` pede aprovacao (o teste antigo diz sim; codigo atual diz nao).
Isso vira o **bug #1**.

### 2.8 O lockfile dos dois repos e o mesmo, e esta errado no perfil

`uv.lock` e identico (mesmo hash) e **sem `aya-personal`**: e o lock do motor
copiado. No perfil ele deveria resolver a dependencia de `aya-assistant`. Hoje
nao quebra porque a instalacao e `-e`; um `uv sync` limpo no perfil nao
reproduz o ambiente. Decisao: **lock por repo** (`uv lock` no perfil gera o
dele), ou nenhum lock commitado no perfil. Nao deixar um lock que mente.

---

## 3. A proposta, por camadas

Cada item: **o que, onde, aceite, por que agora.** Marcados os que ja existem em
plano alheio (referencia) para nao duplicar.

### 3.0 — O que ainda e mecanismo no perfil (medido em 2026-12-07)

| Bloco no perfil | Linhas | Vira no motor |
|---|---|---|
| `mixin_briefing.py` + `briefing/compose.py` + `market.py` | ~830 | `control/briefing.py`: `BriefingSpec` declarado pelo perfil; motor compoe, envia e registra |
| `mixin_commands.py` | 215 | handlers de modulo; o `Command` ja e declarativo, o corpo vira funcao |
| `mixin_initiative.py` + `routines.py` | ~278 | `Routine` com corpo declarado (tool/script) |
| `mixin_automations.py` | 94 | `automation_methods` do motor aceita callable, nao so nome de metodo |
| `career/score.py` + `career/service.py` | ~970 | scorer generico por `[career.profile]` (dados do usuario) |
| `agenda/`, `estudos/`, `x/`, `finance/` clients | ~1.100 | `Provider` HTTP generico (`url`, `auth`, `parse`) |
| `focus.py` | 247 | mecanismo de foco; o perfil so declara metas |
| `personas.py`, `models.py`, `env.py`, `config.py`, `__init__.py`, `ROLES` | ~900 | **fica**: e dado/configuracao |

A execucao e' por fatia, de fora para dentro: cada fatia entrega um servico
generico no motor com teste em `tests/com_perfil/`, e o PR do perfil **remove**
o mixin correspondente. O perfil termina com ~1.500 linhas de dado, schema e
conteudo.

**M1 + M2 entregues em 2026-12-07.** Medido:

| Fase | Antes | Depois |
|---|---|---|
| Briefing | `mixin_briefing.py` (411) no perfil | motor executa `BriefingSpec` (`aya/control/briefing.py`); perfil guarda só `briefing/secoes.py` (185) + `automations.py` declara |
| Comandos | `mixin_commands.py` (215) | `commands_bodies.py` (229) como funções `(motor, argumento)` |
| Testes | — | motor 495, perfil 561, ambos verdes; guardas de camada e tamanho verdes |

O perfil caiu de 6.246 para 6.089 linhas `.py` **e** de 7 para 4 mixins na
composição do `Orchestrator` — a métrica que importa não é total de linhas (o
conteúdo continua sendo conteúdo), e sim **quantos mixins o perfil ainda
injeta na classe do motor**: `PersonalServicesMixin`, `PersonalAutomationsMixin`,
`PersonalInitiativeMixin` e `CareerMixin` são os próximos.

**M3** (a seguir): os 4 mixins restantes viram `Routine`/`Automation` com corpo
callable — `mixin_initiative.py` (200) + `mixin_automations.py` (94) saem.
**M4:** provider HTTP genérico (agenda/estudos/x/finance, ~1.100).
**M5:** scorer de vagas genérico (`career/score.py` 617 + `service.py` 351).
**M6:** foco genérico (`focus.py` 247).

---

## 3.0-bis — Revisão da ordem do M3–M6 (medida em 2026-12-08)

O M1–M3 entregaram o que a doutrina pede (briefing, comandos e os 3 mixins de
corpo saíram; `Capability.mixins` caiu de 7 para **1**). Antes de seguir para
M4, a medição mudou duas conclusões:

**1. M4 encolheu.** O plano diz "~1.100 linhas"; o medido é **727**:
`agenda/client.py` 279, `estudos/client.py` 123, `x/client.py` 137,
`finance/` 188. E os quatro repetem o mesmo plumbing (`_get` de arquivo de
segredo, `_headers`, `_query` com `httpx`, wrapper de erro) — o provider
genérico extrai **~150 linhas de duplicação**, não uma camada nova. A doutrina
("HTTP é mecanismo") está certa, mas o retorno caiu: os clients já estão
finos e dirigidos por config. **M4 deixa de ser a próxima fatia.**

**2. O maior acoplamento do perfil não é código de domínio: é teste de motor.**
Dos 27 arquivos de teste, 17 importam o motor e somam **7.979 linhas**; destes,
**~4.000 são testes do próprio motor** que ficaram neste repo:

| arquivo | linhas | o que prova |
|---|---|---|
| `test_orchestrator.py` | 1.980 | composição e turno do `Orchestrator` |
| `test_serve_web.py` | 1.348 | rotas e assets do `serve/web` |
| `test_config.py` | 699 | `Config`, `SaveAgentModel` |
| `test_control_automations.py` | 448 | agenda declarada (`control/automations`) |
| `test_automation_builder.py` | 469 | construtor de automação |
| `test_control_settings/health/routines/center` | ~540 | Control Center |

Nenhum desses módulos tem teste próprio no motor (`aya/config.py`,
`aya/control/automations.py`, `aya/serve/web.py`, `aya/controller/orchestrator.py`,
`aya/controller/scheduler.py`, `aya/controller/automation_builder.py` → **0**
arquivos de teste no motor). O motor foi podado (`0767732 test: poda a suite`),
mas o `test` dele **não importa `aya_personal`** — ele está verde porque nunca
exercita o caso "perfil instalado", que é onde o perfil diverge.

O sintoma já apareceu: `test_automation_builder.py` **só existe no perfil**;
em 2026-12-07 o `test` do motor ficou verde enquanto o `lint` do perfil estava
vermelho. É a mesma classe de drift da 2.7 original, do outro lado.

**Conclusão da ordem:** *teste que prova módulo do motor sai do perfil e vai
para o motor*, com a fixture de perfil como caso separado. Isso é barato,
mecânico, e é o que o plano já pede em **T2** — só que a medição mostra que T2
vale mais que M4 para a fronteira. A ordem revisada:

```
M3 (entregue) -> T2 (entregue 2026-12-08) -> M5 (entregue 2026-12-08)
  -> M6 (entregue 2026-12-08, so' o estado) -> M4 (entregue 2026-12-08)
```

**T2 entregue e commitado em 2026-12-08** (`8617866` no motor, `b871d19` no
perfil — ver `2026-12-08-handoff-t2.md`). Resultado medido: motor de ~500 para
**784 testes**;
perfil de 540 para **247**; os 9 arquivos que provavam `aya.*` saíram do perfil
(2 deles sobrevivem como `test_config_perfil.py` + os 14 testes de perfil que
ficam em `test_orchestrator.py`). O `isolated_env` do motor passou a isolar
`AYA_PROFILE_DIR` (antes o `profile.toml` real da máquina vazava para `extras`),
e o motor ganhou `config_models_de_perfil` + modelos de teste para o painel. A
fatia do `test_orchestrator` achou um bug latente do núcleo: `_local_greeting`
lia `_agenda_pending_names`, que só o mixin do perfil criava — corrigido com
default na `InitiativeMixin` (sem crescer o `__init__`).

**M5 entregue em 2026-12-08.** O scorer deixou de ser serviço do perfil: o motor
ganhou `aya/control/scoring.py` (o mesmo molde declarativo do
`aya/control/briefing.py`) e o perfil publica `Capability.scoring_specs`.
Medido: `career/service.py` (351) **saiu** do perfil; `career/score.py` ficou
como **vocabulário** (cargos, requisitos, filtros, pesos e a mensagem) mais os
adaptadores da spec; `career_handler.py` (141 → 55) é só a ponte. O motor ganhou
`tests/test_scoring_contrato.py` (8 testes do mecanismo: gate, reserva, estado,
dedupe, falha do canal e `deve_enviar`) e a suíte do motor foi a **792 testes**;
perfil segue em 247 (os testes de career foram adaptados ao serviço do motor).
O `scheduler` passou a resolver qualquer spec declarada (`_spec_declarada`: o
briefing ou a triagem) antes do registry de métodos.

**M6 entregue em 2026-12-08, com desenho reduzido por decisão do usuário.** O
plano previa levar foco **e** astronomia ao motor, com o perfil só publicando
vocabulário. A decisão foi manter a astronomia no perfil (é dado/opinião dele) e
levar **só o estado**: `aya/focus.py` tem `Focus`, `FocusStore`, `period_label` e
`focus_path(cfg)`; `aya_personal/focus.py` mantém `PHASES`/`RITUALS`/signos/
`moon_details`/`principal_phase_today` e **reexporta** o estado do motor.
`self.focus` deixou de nascer no `PersonalServicesMixin` e nasce no
`Orchestrator.__init__` — o atributo existe sem perfil, como o perfil espera.
O `focus_path` segue a ordem do `secao()` do perfil (atributo → `extras` →
default); ler só `extras` teria trocado o arquivo de quem declara `path` no
`profile.toml`. Motor: 14 testes novos em `tests/test_focus.py`; perfil perdeu
as cópias (sem teste novo — os existentes cobrem o reexport).

**M4 entregue em 2026-12-08.** O HTTP/JSON e a resolução de credenciais
repetidos pelos clients saíram para `aya/net.py` (`load_env_file`,
`EnvSource`, `HttpJsonError`, `JsonClient`). Agenda (279 → 251), estudos
(123 → 99) e X (137 → 143, com o adaptador de mensagem) passaram a usá-lo; o
que ficou é vocabulário (tabelas, colunas, URLs, mensagens de domínio).
`finance/quotes.py` **não** foi convertido: o ganho não pagava o risco de mudar
uma assinatura pública que já recebe `http` injetável. 20 testes do mecanismo
em `tests/test_net.py`. Medido: motor **826 testes**, perfil **247**; os três
comandos e os dois guardas verdes nos dois repos.

T2 não muda comportamento: muda onde o teste mora. Cada arquivo vai com a
fixture de perfil que ele já usa (`tests/agenda_de_teste.py`,
`tests/rotinas_de_teste.py`, `tests/perfil_de_teste.py` já existem no motor).
Critério de aceite: `grep -L aya_personal tests/test_*.py` no perfil vazio ou
com motivo; `test` do motor rodando os arquivos devolvidos com `aya_personal`
instalado e sem ele.

**Correção de 2026-12-08 (depois de medir o primeiro arquivo).** "Mover o
arquivo inteiro" não é a receita para os grandes: `test_orchestrator.py` (1.980)
e `test_serve_web.py` (1.348) usam o perfil de **produção** como fixture
(`career_handler`, `Watchlist`, `TaskStore`, `ajustar`, os testes de vagas em
`test_orchestrator`). Movê-los inteiros criaria no motor uma dependência de
`aya_personal` que ele não tem hoje. O que se move, por arquivo:

| arquivo | ação | motivo |
|---|---|---|
| `test_config.py` (699) | **move inteiro** | 2 testes (linhas 446-530) importam `aya_personal.config`; viram um bloco pequeno que fica no perfil (`test_config_perfil.py`) |
| `test_serve_web.py` (1.348) | **move inteiro** | só cita `aya_personal` num comentário; zero import |
| `test_control_settings/health/routines/center` (~540) | **move inteiro** | só `ajustar` (3 linhas de helpers no conftest; ver abaixo) |
| `test_control_automations.py` (448) | **move**, com adaptação | `ajustar`/`briefing_config` → literais no TOML do teste (o motor já tem `tests/agenda_de_teste.py`) |
| `test_automation_builder.py` (469) | **move**, com adaptação | idem; os `automation_targets` viram fixture do motor |
| `test_orchestrator.py` (1.980) | **parte**: o que prova o `Orchestrator` genérico sai; career/briefing/Watchlist/TaskStore ficam | 45 referências ao perfil de produção |
| `test_scheduler.py` (552) | **fica** | importa `handlers` e `ajustar` do perfil; já é teste do caminho "perfil instalado" |

O que o motor precisa ganhar para receber os movidos: uma fixture `ajustar`
(vale 15 linhas: `MODELOS[nome]` não existe no motor — trocar por
`cfg.extras[nome] = {**atual, **campos}` validado pelo modelo da seção), e a
variável `AYA_PROFILE` apontando para `tests.perfil_de_teste` nos arquivos que
exercitam o caminho com perfil (o job `com_perfil` já faz isso).

O motivo de valer a pena mesmo assim: hoje **um teste que prova o motor só
roda no repo do perfil**. Se o CI do perfil estiver vermelho por outro motivo,
a regressão do motor passa; e o motor pode mudar `serve/web`, `config` ou
`control/automations` sem nenhum teste seu falhar.



### Camada 1 — Nomes e fronteiras (primeiro porque destrava todo o resto)

Nomes ruins custam tempo todo dia; fronteira furada custa retrabalho a cada
feature. Nenhum dos dois precisa de refatoracao grande.

**N1. Nomes canonicos** (`Aya` x `aya-perfil`):

| Hoje | Vira | Onde |
|---|---|---|
| `~/GitHub/Aya` <-> `~/GitHub/aya-perfil` | `~/GitHub/aya` <-> `~/GitHub/aya-perfil` | symlink local + README e scripts |
| `Aya-perfil` (GitHub) | `aya-perfil` (ou manter, mas documentar o par) | GitHub |
| `aya-assistant` x `aya-personal` | motivado: motor generico x perfil pessoal | ja e o melhor par; adotar como o vocabulario oficial nos docs |
| `BacklogFacade`, `/backlog` | `PendenciasFacade`, alias mantido | codigo (2.3) |

Aceite: `aya doctor` e os dois AGENTS falam o mesmo par de nomes; `git remote`
documentado no README. **Nao renomeie repo no GitHub** sem decisao — o custo e
link quebrado; o symlink local resolve o dia a dia.

**N2. Vazamento de dominio no `runtime.py`** (2.4): `ToolContext` recebe
`extras` generico; fim das 4 linhas de dominio no nucleo. Aceite:
`grep -rn '"agenda"\|"estudos"\|"x"' aya/agent/runtime.py` vazio;
suite do perfil verde.

**N3. Contrato do perfil — deixar o v2 entrar** sem parar o mundo: nao
implementar o `profile_sdk` aqui; tratar E2 como o **outro** plano. Este aqui
so garante que o `capabilities.py` atual nao importe perfil e que a seta teste.

### Camada 2 — Forma de codigo (a refatoracao que ja esta desenhada)

Nao reinventar: `docs/refatoracao.md` F3/F4/F6 tem a ordem e o aceite. O que
falta e **ordem de execucao por custo-beneficio**, medida:

| Ordem | Item | Fonte | Retorno |
|---|---|---|---|
| 1 | Religar `checar_tamanho` no CI e **zerar o vermelho** (17 ERROs) | 2.1 | vira pressao permanente; sem isso o resto regride |
| 2 | F3 — `app.py` 53 repasses -> `CAPACIDADES` + `__getattr__` | refatoracao | -450 linhas, -50 metodos |
| 3 | F6.3 — `_handle_command`/`commands.py` (915) | refatoracao | tira o ultimo `elif` do nucleo |
| 4 | F4 — mixins -> servicos, **um por PR**, `contract.py` como termometro | refatoracao | mata 413 linhas/53 abstracts |
| 5 | F5 — `MemoryStore` por agregado + `migracoes/` | refatoracao | 1.124 linhas -> fachada |
| 6 | F6 — catedrais restantes (runtime, textual_app, automation_builder) | refatoracao | leitura |

Aceite de cada um: o do `refatoracao.md` (mesmo arquivo, nao copiar). A
**unica mudanca de ordem** que este documento propoe e o item 1 antes de todos:
hoje o CI nao barraria nenhuma regressao de forma.

### Camada 3 — Web e front-end (o que o plano antigo nao cobre)

**W1. Regra de separacao e teto** (2.5):
- O JS de cada tela e um modulo ES `static/<tela>.js` com `export function
  montar(container)`; `index.html` so importa e delega.
- Teto: **400 linhas por `.js` novo**; `index.html` congela no baseline (como o
  `baseline-tamanho.toml` faz com Python) e so pode encolher.
- Extrair **uma tela por PR**, com teste de contrato do modulo (o
  `tests/harness_pendencias.mjs` ja e o padrao).

**W2. Testar o que existe** sem bundler: `node --check` no CI para cada `.js` e o
harness `.mjs` que ja existe. Aceite: os 4 arquivos passam `node --check`;
`pendencias.js`/`control.js` tem harness.

**W3. `theme`/`ui` ja separados**: documentar no `AGENTS.md` o mapa do front
(`shared.js` = comum; `<tela>.js` = tela; `index.html` = casca) — o mapa do
codigo hoje so cita `pendencias.js`.

### Camada 4 — Higiene de repositorio (barato, visivel, feito em um dia)

**H1. `LICENSE`** — o `pyproject` diz MIT nos dois repos e o arquivo nao existe.
Adicionar `LICENSE` (MIT, "Talita Araujo/contributors") nos dois. Aceite: `gh
repo view` mostra e o wheel embute.

**H2. `CHANGELOG.md`** — `Keep a Changelog` + SemVer; comecar em `0.1.0` e
registrar a partir de agora. Nao reescrever historico. Aceite: release tag
aponta para a secao.

**H3. Versao e tag** — `aya.__version__` ja e `0.1.0`; definir quando vira
`0.2`/`1.0` (v2 = `2.0` com `PROTOCOL=2`, como o plano v2 diz). Tag unica
`pre-espelho` hoje nao e release; criar tag `v0.1.0` no commit atual.

**H4. Lockfile por repo** (2.8): `uv lock` no perfil, ou remover `uv.lock` de
la; no motor manter. Aceite: um `uv sync` limpo cria ambiente nos dois.

**H5. `Abrir Aya.command` do motor** (launcher versionado) faz `exec .venv/bin/aya`
sem checar se o venv existe. Ou ele (a) so existe no perfil (que e onde o venv
e o ambiente de uso), ou (b) checa e instrui. Aceite: rodar num clone limpo
mostra mensagem, nao `no such file`.

**H6. `.github/`** — o motor tem so `ci.yml`; adicionar (a) `dependabot`/`uv`?
(evitar ruido), (b) template de PR com checklist dos tres comandos, (c)
`CODEOWNERS` se o perfil e privado. Minimo: (b). Aceite: todo PR nasce com o
checklist.

**H7. Dados fora de repo** — ja e invariante e ja esta no `.gitignore`; so
documentar `aya doctor` cobrindo os dois "modos" (`./data` do launcher x
`~/.config/aya`).

### Camada 5 — Testes (onde o perfil esta fraco)

**T1. CI do perfil que roda** (2.7): `ruff`/`mypy` no pacote certo; job `perfil`
do motor instala `-e ../Aya` + `-e .` e roda os dois (F0.3/E9). Aceite: os dois
CIs verdes pela primeira vez.

**T2. Separar teste de motor x de perfil no repo do perfil**: 21 de 30 arquivos
importam o motor diretamente; 4 nomes sao identicos aos do motor
(`test_control_*`, `test_routines_gate`). Decisao: teste que exercita so o motor
**sai do perfil** (vira do motor) e o perfil fica com testes de `aya_personal`.
Aceite: `grep -L aya_personal tests/test_*.py` vazio (ou cada excecao com
motivo).

**T3. Numero de testes no CI**, nunca na prosa (hoje `~/pendencias/aya.md`
guarda "995 testes", numero... — ver S1). Aceite: badge/step com a contagem.

### Camada 6 — Processo e documentacao

**G1. Guarda de doc como teste**: `AGENTS.md`+`docs/*.md` citam `schema v13`,
`initiative.py` duplicado, contagens antigas. Transformar o que e mecanico em
teste: (a) `tests/test_docs.py` checa que todo caminho `aya/...` citado em
`AGENTS.md` existe; (b) o numero de schema vem de `SCHEMA_VERSION`, nunca
escrito a mao na doc (docstring/prosa sem numero; o `doctor` imprime). Aceite:
`test_docs` verde e doc sem "vN" a mao.

**G2. Fim do drift de "verificacao"**: os dois AGENTS dizem "rode a suite uma
vez no fim"; esta otimo. O `docs/README.md` ja classifica vivo x plano x
historico; manter e mover `refatoracao.md`/este para o mesmo regime quando a
decisao for tomada (o proprio header manda).

**G3. `docs/README.md` do perfil** nao existe? Hoje existe `docs/README.md` no
motor; confirmar o do perfil e o mesmo contrato. Aceite: `docs/README.md` nos
dois.

**G4. Onboarding em 10 minutos**: `README` (786 linhas) e otimo manual, mas nao
tem "comece aqui" para dev. Uma secao `Desenvolvimento` (ou `CONTRIBUTING.md`
de 1 pagina) com: venv, os tres comandos, onde mora o mapa (`AGENTS.md`),
arquitetura em 5 linhas, e o par de repos. Aceite: alguem clona e roda em <10
min sem ler 786 linhas.

**S1. Absorver pendencias soltas**: `~/pendencias/aya.md` existe fora do repo;
se for backlog de produto, vira `docs/` do repo (vivo) ou `historico/`; nao
morar em pasta pessoal. Aceite: nenhum item de projeto fora do repo.

### Camada 7 — Runtime e produto (depois da forma)

**R1. `pendencias` + `pi`** (2.2): o alvo de execucao vira plugavel; sem `pi`
instalado, o item e' listado e o despacho diz "sem executor". Aceite: sem perfil
e sem `pi`, a tela funciona; com `pi`, despacha.

**R2. Deploy dos dois repos** (2.9): `aya-deploy.sh` atualiza o motor; o perfil
tambem e' codigo que roda no mini. Ou o deploy passa a `git fetch` os dois e
reinstala (o venv e um so), ou o perfil e' instalado como dependencia e o reset
do motor ja o carrega. Aceite: `--dry-run` mostra os dois SHAs; restart so com
os dois importando.

**R3. Seguranca pendente** (ja registrada no AGENTS): `bash` herda `.env`
inteiro; `always` de permissao e global ao processo. Sao as duas que mais
importam para "profissional"; nao inventar outras.

---

## 4. Ordem recomendada (o que fazer nesta semana, e o que nao fazer)

```
Semana 1 (barato, visivel, destrava):
  H1 LICENSE -> H2 CHANGELOG -> H3 tag v0.1.0 -> H4 lock -> T1 CI do perfil
  -> N2 vazamento do runtime -> G1 test_docs

Semana 2-3 (guarda antes da obra):
  religionar checar_tamanho no CI -> zerar os 17 ERROs -> F3 app.py
  -> F6.3 commands.py -> W1/W2 web (uma tela por PR) -> T2 separar testes
  -> H5 launcher -> G4 onboarding

Depois (por indicacao do plano v2/refatoracao):
  F4 mixins -> F5 store -> F6 catedrais -> R1 pendencias/pi -> R2 deploy
  E2 profile_sdk (v2) quando a forma estiver estavel; nao antes.
```

**Por que essa ordem:**

1. **Higiene antes de refatoracao** porque e barata, e o "profissional" que a
   pessoa ve primeiro (LICENSE, changelog, CI verde) e o que mais barato se
   corrige.
2. **Guarda antes da obra** porque hoje o CI nao impede regressao de forma;
   refatorar sem guarda e escrever na areia.
3. **Refatoracao de codigo antes de contrato v2** porque construi-lo sobre
   `app.py`/`contract.py` como estao replica o acoplamento no SDK.
4. **Web depois do codigo** porque o `index.html` tem o maior volume e o menor
   retorno de design (o proprio `refatoracao.md` ja diz).
5. **Pendencias/pi e deploy por ultimo** porque sao mudanca de produto e de
   operacao, nao de forma; e o v2 tem uma opiniao contraria (2.2) que precisa
   ser decidida antes.

**O que nao fazer nesta empreitada** (soma-se ao "nao fazer" dos dois planos):

- Nao reescrever `index.html` inteiro (3.569 linhas) nem o `control.js`.
- Nao mover o banco de `pendencias` para o perfil antes de decidir R1.
- Nao implementar o `profile_sdk` no mesmo PR de refatoracao de forma.
- Nao renomear o repo no GitHub sem plano de links (o symlink local basta).
- Nao trocar `http.server`/`sqlite3`/`tomllib`/`ast` por dependencia.
- Nao criar CI "informativo" (que falha e ninguem olha) — so o que bloqueia.

---

## 5. Metricas de sucesso (medir com o mesmo script)

| Metrica | Hoje | Meta |
|---|---|---|
| CI verde nos dois repos | 1 quebrado (perfil), 1 sem guarda de tamanho | 2 verdes, com os 3 guardas |
| Arquivos `.py` > 500 linhas | 24 | < 8 (e nenhum > 900) |
| `index.html` | 3.569 | < 2.000 (teto congelado enquanto isso) |
| Arquivos `.js` > 400 linhas | 2 (`pendencias.js` 1.082, `control.js` 945) | 0 novos; os 2 congelados no baseline |
| `contract.py` | 413 / 53 abstracts | 0 |
| `app.py` | 733 / 50 metodos | < 250 / 0 repasse |
| `getattr`/`hasattr` na borda | 268 | < 80 |
| Dominio (`agenda`/`estudos`/`x`) no nucleo | 4 linhas no `runtime.py` + `_doctor` | 0 no `runtime.py`; `_doctor` via `Capability.roles` |
| Testes do perfil que importam o motor | 21 de 30 | < 5 (com motivo) |
| `LICENSE`/`CHANGELOG`/tag | 0/0/1 (`pre-espelho`) | 2/1/`v0.1.0` |
| `uv.lock` correto | identico e sem `aya-personal` | 1 por repo e resolvendo |

> Os numeros "hoje" foram medidos em 2026-12-07; cada item do texto que corre
> contra um numero deve sair daqui e virar `checar_tamanho`/teste, nao prosa.
