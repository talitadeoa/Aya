# AGENTS.md — manual do agente que trabalha neste repo

Fonte de verdade para agentes de código (humanos ou IA) que mexem na Aya. Se o
código e a documentação divergirem, **o código vence** — e a doc deve ser
corrigida na mesma mudança. `README.md` é o manual do usuário; `docs/README.md`
classifica o resto da documentação.

## O que é

Aya: assistente pessoal local em Python 3.12. Fala e ouve em pt-BR (STT
`faster-whisper` local, TTS `edge-tts`/`say`), roda um loop de agente próprio com
ferramentas, guarda memória em SQLite + Second Brain em Markdown, e é proativa
(lembretes, check-in, consolidação e sonho noturno). Roda em macOS e Linux,
inclusive headless, controlada por Telegram ou por `aya serve`.

**Este repositório é o motor genérico.** Agenda, estudos, carteira, vagas e
vocabulário de uma pessoa não vivem aqui: entram por um *perfil*
(`profile.toml` + pacote Python que declara `Capability`). O núcleo não pode
importar o pacote do perfil — ver `aya/capabilities.py` e `docs/perfil.md`.

**Pendências são do núcleo, de propósito.** Projetos e tarefas não são domínio
de um perfil: todo mundo tem. `aya/pendencias/` é o pacote (arquivo `.md` como
fonte, banco para o despacho, executor por projeto), `controller/pendencias.py`
é o serviço que o motor instancia e `serve/rotas/pendencias.py` serve
`/pendencias/*` com o alias `/backlog/*` (link salvo e `[backlog]` do TOML
antigo). O que é de perfil é o **vocabulário** (`Capability.pending_label`) e a
persona — nada do backend.

Histórico, porque o contrário foi verdade e a doc mentiu por isso: até a v14 o
backlog era "passivo de domínio no núcleo", 235 refs em 16 módulos, e o plano
era extrair (`E4`). A decisão invertida é que ele **sobe**: passa a ser
capacidade de primeira classe, e o perfil só configura (fontes, projetos).

## Comandos

```bash
# setup (o venv é obrigatório para os comandos abaixo)
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# verificação — o CI roda exatamente estes três
.venv/bin/python -m pytest -q
.venv/bin/ruff check aya tests
.venv/bin/mypy

# uso
.venv/bin/aya                  # TUI (padrão; config interface.ui)
.venv/bin/aya -old             # terminal Rich
.venv/bin/aya --watch          # reinicia ao mudar .py
.venv/bin/aya ask "..."        # turno único, sem interface
.venv/bin/aya serve            # motor + HTTP/SSE + (opcional) Telegram
.venv/bin/aya --remote URL     # cliente fino do serve
.venv/bin/aya config --init    # cria ~/.config/aya/config.toml
.venv/bin/aya doctor           # ambiente, provedor, voz, Second Brain
```

O CI (`.github/workflows/ci.yml`) instala as deps e roda `pytest`, `ruff check
aya tests` e `mypy` em Python 3.12. Não faça commit com qualquer um vermelho.

**Verificação é no fim, uma vez.** Enquanto você edita, não rode a suíte (nem o
`ruff`/`mypy` inteiros): isso é a parte lenta e não acha nada que a rodada final
não ache. Termine a mudança, rode os três **uma vez** e commite. Rodada extra se
justifica em dois casos só — o usuário pediu, ou você vai mexer em algo que
sabidamente depende de um teste ainda não exercitado neste mesmo trabalho. Na
dúvida, não rode: o custo de descobrir no fim é um `git diff` a mais, o de rodar
a cada edição é a sessão inteira.

## Mapa do código

| Caminho | Responsabilidade |
|---|---|
| `aya/cli.py`, `cli_parser.py`, `cli_commands.py`, `cli_integrations.py`, `cli_runtime.py`, `cli_serve.py` | entrada, subcomandos, bootstrap |
| `aya/config/` | modelo de config (pydantic), env `AYA_*`, migração legada, template TOML, `Config.extras` |
| `aya/capabilities.py` | registro das capacidades opcionais: personas, ferramentas, comandos, skills, rotinas, automações, telas, mixins, roles, `config_models` |
| `aya/profile.py` | `profile.toml` (pasta do perfil), `aya profile show/dir/export/import` |
| `aya/roles.py` | bloco adaptativo do prompt ("o que está instalado") |
| `aya/agent/runtime.py` | loop do agente: provedor, streaming, ferramentas, permissões |
| `aya/agent/session.py` | `AgentSession` e `SessionStore` (JSON em `sessions/`) |
| `aya/agent/providers/` | `factory.py` (presets), `openai_compat.py`, `anthropic.py` |
| `aya/agent/tools/` | `build_tools()` registra `read/list/glob/grep/write/edit/bash` + planilha + audiobook + `pi` (com `[pi] enabled`) + `criar_automacao` + `anotar_pendencia` (só com `Capability.pending_label`) + `reagir`/`reaction` (só com canal que reage) + skills; agrega `Capability.tools` |
| `aya/controller/orchestrator.py` | cola entre UI e agente; conversa, sessão, workers |
| `aya/controller/turns.py` | execução de um turno, eventos, permissão |
| `aya/controller/commands.py` | comandos de barra (`/status`, `/modelo`, `/sonhar`…) + despacho dos comandos do perfil |
| `aya/controller/command_catalog.py` | catálogo dos comandos: ajuda do terminal, `GET /commands` e paleta do web |
| `aya/controller/modes.py` | personas/modos (prompt, não infraestrutura) |
| `aya/controller/prompt.py` | prompt em camadas (prefixo estável + bloco dinâmico) |
| `aya/controller/initiative.py` | lembretes e check-in proativo |
| `aya/controller/memory.py` | consolidação diária e sonho |
| `aya/controller/automation_builder.py` | frase -> automação: slots (dia/hora/skill/entrega), confiança por regra e gravação em `automations`; o perfil acrescenta alvos por `register_targets` |
| `aya/controller/scheduler.py` | agendador único: lê `automations`, calcula `due()`, chama o handler da skill, faz retry e notifica falha; despacha as `user:*` pela coluna `skill` |
| `aya/controller/routines.py` | gate único (`_routine_on`) e "rodar agora" das rotinas contínuas |
| `aya/memory/store.py` | SQLite (`aya.db`, schema **v14**). Tabelas: `conversations`, `turns`, `records`, `meta`, `reminders`, `runs`, `automations`, `routines`, `pending_items` (era `backlog_items`; a v14 copia as linhas) |
| `aya/memory/consolidation.py`, `dream.py` | memória do dia e sonho |
| `aya/secondbrain/` | índice FTS5, frontmatter, notas, embeddings opcionais |
| `aya/interface/terminal.py` | UI Rich; `textual_app.py` | TUI |
| `aya/interface/remote.py` | `RemoteUI`: serializa eventos para o serve (fan-out + histórico) |
| `aya/serve/server.py` | HTTP + SSE + `/control`; `app.py` | ponte `OrchestratorTarget`; `voice.py` | modo voz do web; `control_api.py` | rotas do painel; `session.py` | nonces de cookie; `instances.py` | `instances.json` e sonda `/health`; `web.py`/`static/` | web |
| `aya/control/` | Control Center: `runs`, `skills`, `automations` (agenda + seed/load/retry), `routines`, `health`, `secrets`, `settings`, `providers`, `center` |
| `aya/agent/tools/automations.py` | ferramenta `criar_automacao` (aprovação obrigatória; só existe com `cfg`+`store`) |
| `aya/mcp/` | cliente MCP stdio: `config.py` (`[mcp]`), `client.py` (JSON-RPC), `session.py` (servidores vivos), `tools.py` (tool do servidor -> `Tool`) |
| `aya/cli_mcp.py` | `aya mcp list` / `aya mcp call`: diagnóstico sem passar pelo modelo |
| `aya/client/remote_client.py` | cliente `aya --remote` |
| `aya/telegram/`, `whatsapp/`, `browser/` | canais e integrações |
| `aya/audiobook/` | PDF/texto → MP3: `extract.py` (PDF sem dependência), `normalize.py` (limpeza + capítulos), `jobs.py` (narração, ID3/CHAP), `service.py` (lote inbox→outbox) |
| `aya/pi/` | ponte com o pi: `config.py` (`[pi]` do TOML), `runner.py` (subprocesso `pi --print --mode json` → JSONL → `PiResult`) |

## Fluxo de um turno

1. A UI (terminal/TUI/Telegram/serve) chama `Orchestrator`.
2. `turns.py` monta o prompt via `controller/prompt.py`, registra o turno no
   `MemoryStore` e chama `AgentClient.prompt_async(session_id, ...)`.
3. `AgentClient` fala direto com a API do provedor (sem servidor intermediário),
   emite eventos (`TextDelta`, `ReasoningDelta`, `ToolStarted`,
   `PermissionAsked`…) e executa ferramentas em thread (`asyncio.to_thread`).
4. A UI consome eventos. No `serve`, `RemoteUI` serializa em `queue.Queue` e o
   transporte HTTP/SSE entrega aos clientes.

## Invariantes — não quebre

- **Um único processo escritor.** `aya serve` é dono do `aya.db`, do Second
  Brain, dos workers proativos e do poller do Telegram. Nunca rode dois
  processos com o mesmo banco nem dois pollers do Telegram (409 `getUpdates` e
  mensagem duplicada).
- **A seta é única: o núcleo nunca importa o perfil.** `grep -rnE
  "^\s*(from|import) aya_personal" aya --include=*.py` tem de sair vazio. O
  perfil importa o núcleo à vontade; sem perfil, o app sobe genérico — e é isso
  que a suíte prova (fixture `sem_perfil_instalado` em `tests/conftest.py`).
- **Seção de domínio não mora no `Config`.** `[agenda]`,
  `[briefing]`, `[career]`, `[estudos]`, `[focus]` e `[x]` chegam cruas em
  `Config.extras`; o schema (e o default) é do perfil, publicado em
  `Capability.config_models`. O núcleo lê caminho (`career.enabled`), não
  modelo — `control/settings.py`, `control/routines.py`, `control/skills.py`,
  `control/automations.py` e `roles.py` fazem atributo e depois `extras`.
  `[pendencias]` (e o antigo `[backlog]`) também chega em `extras`, mas quem
  valida é o motor: `PendingConfig` em `aya/pendencias/config.py`.
- **Canais têm escopo.** O modo ativo é salvo por canal (`mode` no `cli`,
  `mode@telegram`/`mode@serve` fora dele). `channel` é `cli`, `telegram` ou
  `serve`.
- **Permissões são a fronteira de segurança.** `write`, `edit` e `bash` exigem
  aprovação. `agent.auto_approve` é opt-in. No Telegram, `auto_approve` só vale
  com `allowed_chat_id` fixado, e `bash/write/edit` continuam negados a menos
  que `telegram.shell_access = true`. Em `serve`, a decisão remota passa pelo
  `RemoteUI` (`POST /permission/{id}`).
- **Segredos só no `.env`/ambiente**, nunca no TOML. A precedência é
  ambiente/`.env` > `config.toml`. `Config.public_dict()` redige os segredos
  conhecidos (`agent.api_key`, WhatsApp, Telegram, embed, `serve.token` e
  `serve.control_token`).
- **O Control Center tem token próprio.** `/control/api/*` exige
  `AYA_CONTROL_TOKEN`, nunca `AYA_SERVE_TOKEN`. Sem ele, a API responde 503.
  Toda resposta mascara segredo (`sk-…1234`) e nenhum valor completo aparece em
  JSON ou log.
- **Duas sessões de cookie, dois segredos.** O chat autentica com
  `AYA_SERVE_TOKEN` (`POST /session` -> cookie `aya_chat`, `Path=/`); o painel
  com `AYA_CONTROL_TOKEN` (`POST /control/api/session` -> `aya_control`,
  `Path=/control`). Um nonce nunca vale no conjunto do outro, e o `Bearer`
  continua aceito nas duas. Guardar token no `localStorage` é opt-in ("lembrar
  token neste navegador"); o padrão é não guardar.
- **`instances.json` é manual e nunca exposto.** Fica em `AYA_DATA_DIR`
  (segredos, `chmod 600`); `GET /instances` devolve só `id`/`name`/`url`/
  `current`/`has_*_token` + status medido pelo servidor. O seletor **navega**
  para a outra URL: cookie é por origem, então não há CORS com credenciais.
- **Dados ficam fora do repo por padrão:** `~/.local/share/aya`
  (`AYA_DATA_DIR`).
- **Legado:** `ZAYA_*` é espelhado para `AYA_*` e `zaya.db` é renomeado para
  `aya.db` na primeira execução. Não remova essa migração sem migrar os dados.
- **Second Brain:** escrever fora da raiz é proibido; editar/excluir pede
  confirmação, gera backup em `.aya/backups` e move para `.aya/trash`.
- **Prompt em duas camadas:** prefixo estável (persona/preferências, cacheável) +
  bloco dinâmico (data/hora/modo). Respeite isso ao adicionar contexto.
- **Estilo do repo:** UI, mensagens e testes em português; comentários em ASCII
  sem acento ("sessao", "execucao"). Evite dependência nova.
- **Audiobook é estado em disco, não em banco.** `inbox` = pendente;
  `processados`/`erros` = terminado (nunca reprocessa). Trechos já narrados ficam
  em `tmp/<hash>/NNNN.mp3` para retomar após queda; só são apagados no sucesso.
  A ferramenta `audiobook` roda em `asyncio.create_task` e devolve na hora — quem
  entrega o MP3 é o canal (`AgentClient.set_audiobook_watch`), não a ferramenta.

## Receitas

- **Nova ferramenta:** crie o spec/handler em `aya/agent/tools/`, registre em
  `build_tools()` e marque `requires_approval=True` se alterar algo. Para
  ferramenta de domínio, ela entra pelo perfil (`Capability.tools`), nunca aqui.
  Caso especial: ferramenta que só **registra** algo do domínio (como
  `anotar_pendencia`) não precisa ir para o perfil — o núcleo tem o mecanismo e
  o perfil publica o vocabulário (`Capability.pending_label`) e o corpo
  (`Orchestrator.pending_create`). Sem o campo, a ferramenta não entra no
  ToolSet.
- **Nova rota que muda o que a tela mostra:** chame
  `AgentClient.set_canal(change_watch=...)` e emita o evento com o **canal** em
  `type` e o assunto em `event` (`RemoteUI.emit` reserva o envelope — passar
  `type=` no payload já estragou o card do backlog uma vez). A tela deve
  recarregar de forma **idempotente** (`estado.automacoesCarregando`): N eventos
  no mesmo turno custam uma requisição, não N.
- **Ferramenta `pi` (delegar código ao harness):** desligada por padrão em
  `[pi] enabled = false`. O pi roda com `cwd = pi.workspace` (padrão
  `~/pr-workspace`). O binário sai de `pi.binary`, do `PATH` ou de
  `~/.pi/agent/bin/pi`. O GitHub **não** vai no `.env`: `gh auth login` grava
  `~/.config/gh/hosts.yml` (600) e o subprocesso herda por `HOME`. Testes em
  `tests/test_pi.py` (JSONL fake, nada de rede).
- **Nova skill no Control Center (do núcleo):** adicione um `Skill(...)` em
  `aya/control/skills.py` (id, kind, `requires`, `provides`, `schedule_hint`,
  `module`). Se tiver horário, descreva a janela em
  `control/automations.py::describe` e registre o handler em
  `controller/scheduler.py::_AUTOMATION_METHODS`. Se executar de verdade,
  envolva o corpo com `record_run(...)` **depois** do gate de horário. Skill de
  domínio entra por `Capability.skills`.
- **Nova rota do chat:** adicione no `do_GET`/`do_POST` de
  `aya/serve/server.py` (atrás de `_autorizado()`) e implemente o método
  opcional no `OrchestratorTarget` (`aya/serve/app.py`). A suíte de `serve/`
  foi podada em 2026-12-06: escreva o teste junto com a rota.
- **Nova rota do painel:** adicione no `get`/`post` de
  `aya/serve/control_api.py` e o método correspondente em
  `aya/control/center.py`. Toda rota `/control/api/*` exige
  `AYA_CONTROL_TOKEN` (o teste da rota entra em `tests/test_control_health.py`
  ou num vizinho de `control/` que ainda exista — a suíte enxugou em
  2026-12-06).
- **Novo comando de barra (do núcleo):** adicione o `elif` em
  `controller/commands.py:_handle_command` **e** o `Command(...)` em
  `controller/command_catalog.py` (de lá saem a ajuda do terminal e a paleta do
  web; o catálogo e o despacho são comparados por AST — se o par divergir, a
  suíte acusa).
  Comando de domínio entra por `Capability.commands` (com `handler`).
- **Novo provedor:** edite `aya/agent/providers/factory.py` (`PRESETS`,
  `PUBLIC_PROVIDERS`, `preset_api_key`) e documente em `.env.example` e README.
- **Novo campo de config:** adicione no modelo pydantic, em `_ENV_MAP`, no
  `_DEFAULT_CONFIG_TEMPLATE` e em `.env.example`; atualize README se for
  visível. Campo de domínio é do perfil (ele publica o schema em
  `Capability.config_models` e aplica o env no `boot(cfg)`).
- **Novo idioma do eco (tradução embaixo de cada mensagem):** é um item em
  `ECHO_LANGUAGES`/`ECHO_LABELS`/`ECHO_NAMES` (`aya/config/models.py`) mais a
  tupla `(instrucao, system, titulo)` em `ECHO_PROMPTS` (`commands.py`). O
  caminho é um só: `Orchestrator.translate_echo`. No `serve`, `IDIOMAS_ECO`
  (`aya/serve/app.py`) deriva a lista do config e `POST /language` troca
  `interface.echo_language`.
- **Novo modo:** `controller/modes.py` (`PERSONAS`).
  Modo de domínio entra por `Capability.personas`/`aliases`.
- **Nova rotina contínua:** rotina é o que roda **sem horário declarado** —
  boot, laço, evento ou varredura. São três passos:
  1. o `Routine(...)` em `aya/control/routines.py` (id namespaced, `trigger`,
     `requires` com caminhos de config, `module`, `worker` e `runnable`);
  2. o `id -> método` em `aya/controller/routines.py::_ROUTINE_HANDLERS` **só**
     se ela puder rodar à mão; se o laço tiver throttle, zere o relógio em
     `_ROUTINE_CLOCKS`;
  3. a chamada no laço dono passa por `_run_routine("id", handler, now)` (e o
     boot por `_routine_on("id")`). **Nunca** um `if` solto no laço: o gate tem
     de ser um só, senão a rotina nasce sem checkbox no painel.
  A pausa mora na tabela `routines` como **override**: linha ausente
  = ligada. Disparo automático **não** grava `runs`; só `trigger=manual` grava.
  Rotina de domínio entra por `Capability.routines`/`routine_handlers`.
- **Nova automação (do núcleo):** `controller/initiative.py`; use `claim_meta`
  para garantir "uma vez por dia". Automação de domínio entra por
  `Capability.automations` + `scheduler.register_automation_methods` (handler,
  relógios de tentativa e `intervals`).
- **Nova tela do web:** o núcleo só tem o mecanismo (`carregarTelas`, containers
  `[data-view]`, `eventoDaTelaDoPerfil`). Tela de domínio é um módulo ES
  declarado em `Capability.views` (contrato no `index.html` e em
  `docs/perfil.md`); o `.js` é servido por `web.profile_asset` com allowlist do
  registro, nunca da URL.
- **Proteger branch no GitHub:** `scripts/branches-protegidas.sh` aplica o
  ruleset `protege-branch-padrao` na branch padrão (proíbe `deletion` e
  `non_fast_forward`, sem `bypass_actors`). O dono vem de `OWNER` ou do login do
  `gh auth`. Rode `--check` antes; é idempotente.

## Armadilhas já descobertas

- **Servidor MCP que não declara `readOnlyHint` pede aprovação em leitura.**
  Muitos servidores só-leitura não anotam as tools: sem `read_only = true` na
  entrada `[[mcp.servers]]`, perguntar qualquer coisa abre o diálogo de
  permissão. Mentir ali burla a fronteira: só marque servidor que realmente só
  lê. Por isso o MCP fica desligado por padrão até as respostas serem
  conversáveis (JSON cru entope o contexto).
- **`aya/mcp/__init__.py` não pode reexportar `session`/`tools`.** `config`
  importa dali (`Config` precisa de `McpConfig`) e `tools.py` importa
  `aya.agent`, que importa `aya.config` — reexportar fecha o ciclo.

- **SSE:** assine a fila **antes** de enviar os cabeçalhos; o cliente dispara no
  header e o evento se perde para sempre.
- **O payload do `emit` não pode carregar `type`.** `emit("backlog",
  type="backlog_added")` sobrescrevia o canal e o `case "backlog"` do web nunca
  casava (o card só aparecia no F5). Hoje `type` é o canal e o assunto vai em
  `event`; chave reservada no payload vira `_<chave>`.
- **Card do aside mostra um recorte.** O de automações lista as 3 próximas:
  ancorar (`estado.automacaoRecem`) é obrigatório, senão o que a pessoa acabou
  de criar some da tela e parece que não criou.
- **Permissão:** quem espera é o `RemoteUI`, não o `Target`; o transporte
  resolve a UI primeiro e só depois avisa o alvo (senão trava até o timeout).
- **`ui.permission` precisa de `request_id`**; sem ele, nega por padrão.
- **Texto final do turno** no `serve`/web vem em `run_finished.text`; o
  `stream_end` pode chegar sem texto (provedor sem deltas).
- **Reindex no start** roda antes de `servidor.start()`; com índice frio o HTTP
  fica sem resposta por minutos. Evite `reindex_on_start` no serve.
- **SIGTERM leva ~13 s** (worker de memória com `shield`); cada deploy paga isso.
- **`bash` não é sandbox:** o guard de caminho cobre `read/write/edit/list/glob/
  grep`, não o shell. O env do subprocesso herda o `.env` inteiro (chaves e
  tokens) — trate como pendência de segurança.
- **`always` de permissão** hoje é global ao processo, não à sessão (pendência
  registrada em `docs/prompt-correcoes.md`).
- **Rotina com gate duplicado escapa do painel.** Se o laço fizer
  `if self.cfg.x.enabled:` antes de chamar a rotina, o checkbox do painel não tem
  efeito nenhum. O gate de config mora em `Routine.requires`; no laço só pode
  existir `_run_routine`/`_routine_on`.
- **Seção do perfil ausente = default, não "desligado".** O núcleo não tem o
  schema: sem o pacote, `extras` fica vazio e `automations._configured`/
  `routines.config_value` consideram o caminho **ligado** (só um `false`
  explícito desliga). Quem publica o default é o perfil, no `boot(cfg)`.
- **Rotina não grava `run` a cada ciclo.** `_memory_loop` e `_proactive_loop`
  rodam a cada 30-60 s: registrar todo ciclo encheria a tabela `runs`. Só
  `trigger=manual` (o "rodar agora" da tela) registra.
- **Doc aposentado vira ponteiro, não lixo em `docs/plans/`.** Mover para
  `docs/historico/` (contrato em `docs/historico/README.md`) e atualizar quem
  citava; deixar um plano morto em `plans/` já rendeu ponteiro para arquivo
  inexistente em `AGENTS.md` e `README.md`. `docs/README.md` classifica o que é
  referência viva, plano e histórico — o link tem de existir no disco.

## Testes

- **A suíte roda uma vez, no fim do trabalho** — não a cada edição, não "para
  conferir" antes de terminar, não de novo para o mesmo commit. Ver a regra em
  Comandos.
- `pytest` com `asyncio_mode = "auto"`; use `tmp_path` para dados e fakes para
  rede/provedor. A suíte não toca microfone, rede nem baixa modelos.
- Padrões úteis: `tests/test_pendencias_motor.py` (despacho ao `pi` ponta a
  ponta, com fakes), `tests/test_capabilities.py` (mecanismo das capacidades),
  `tests/test_perfil_descoberta.py` (entry point × `AYA_PROFILE`),
  `tests/test_camadas.py` (a seta única, por AST), `tests/test_cli.py`
  (parser e despacho) e `tests/test_proactive.py` (laço proativo).
- A fixture `sem_perfil_instalado` (autouse) desliga o perfil: a suíte prova o
  núcleo genérico. Onde o teste precisa de domínio, ele instala uma capacidade
  de teste (`tests/agenda_de_teste.py`, `tests/rotinas_de_teste.py`).
- Para bug, escreva o teste que reproduz antes de corrigir; para permissão,
  teste os dois lados (auto_approve e shell_access).

## Status e backlog

- Control Center: implementado em `aya/control/` + `/control/api/*` (overview,
  engine, health, skills, automations, runs, errors, providers, settings,
  secrets, models, session). O agendador é **único** (`controller/scheduler.py`)
  com retry em `network`/`unknown` e notificação de falha no Telegram.
  Pendente de produto (não de código): botões de `pause`/`resume` na UI — a rota
  `POST /control/api/runs` só lista.
- Segurança pendente: sandbox/env do `bash`, lock no `POST /turn`, aprovação
  remota vs. callback do Telegram, timeout de permissão,
  `docs/prompt-correcoes.md` (spec ativa: lembretes perdidos, `always` por
  sessão, truncamento do `bash` mantendo o fim).
- Memória: o schema atual é **v13**. O `facts`/`recall`/check-in 18h do plano
  antigo **não** está implementado — é backlog de produto, não dívida de código.
- **Pendências no motor, desde a v14:** `aya/pendencias/` + serviço +
  `/pendencias/*`. Agenda, estudos, carteira, vagas e **vocabulário pessoal**
  continuam só no perfil. O invariante verificado pela suíte é a seta única.
