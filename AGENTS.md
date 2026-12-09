# AGENTS.md — manual do agente que trabalha neste repo

Fonte de verdade para agentes de código (humanos ou IA) que mexem na Aya. Se o
código e a documentação divergirem, **o código vence** — e a doc se corrige na
mesma mudança. `README.md` é o manual do usuário; o índice da documentação está
em `docs/README.md`.

## O que é

Aya: assistente pessoal local em Python 3.12. Fala e ouve em pt-BR (STT
`faster-whisper` local, TTS `edge-tts`/`say`), roda um loop de agente próprio com
ferramentas, guarda memória em SQLite + Second Brain em Markdown e é proativa
(lembretes, check-in, consolidação diária e sonho noturno). Roda em macOS e
Linux, inclusive headless, controlada por Telegram ou por `aya serve`.

**O núcleo é genérico.** Agenda, estudos, carteira, vagas e vocabulário de uma
pessoa não vivem aqui: entram por um *perfil* (`profile.toml` + pacote Python
que registra `Capability`). O núcleo nunca importa o pacote do perfil — ver
`aya/capabilities.py` e `docs/perfil.md`.

**A doutrina: motor = mecanismo; perfil = dado e configuração.** O motor tem o
ciclo de vida (agendar, reservar, executar, entregar, registrar); o perfil tem
o conteúdo (textos, seções, schemas, vocabulário). Código de mecanismo que mora
no perfil é dívida: migra para o motor como serviço genérico que executa uma
declaração. O plano dessa inversão está em
`docs/plans/2026-12-07-refatoracao-organizacao.md`.

**Pendências são do núcleo, de propósito.** Projetos e tarefas todo mundo tem.
`aya/pendencias/` é o pacote (arquivo `.md` como fonte, banco para o despacho,
executor plugável — hoje só o `pi`), `aya/controller/pendencias.py` é o serviço e
`aya/serve/rotas/pendencias.py` serve `/pendencias/*` com alias `/backlog/*`.
O que é de perfil é o **vocabulário** (`Capability.pending_label`) e a persona —
nada do backend, **nem a tela**: o card do aside e a view `#pendencias` vêm de
`aya/serve/static/pendencias.js`, que o `index.html` importa em
`carregarPendencias()`. Sem perfil, a tela continua inteira (só o rótulo é o
padrão do núcleo).

**O despacho das pendências é plugável (`Executor`).** Pendências são do motor
— a coleção, a tela, as rotas e o banco existem com ou sem perfil. Quem
implementa o item é um `Executor` (`aya/pendencias/executor.py`): hoje só o
`pi` (`PiExecutor`, ligado por `[pi] enabled`). O `BacklogJob` não conhece
binário, modelo nem `--thinking`; ele monta o prompt, faz clone/commit/push/PR
(ou recolhe a pasta) e entrega o texto ao executor, que devolve `ok/text/error`.
Sem executor instalado, listar, sincronizar e editar continuam funcionando; só o
despacho falha, com `SEM_EXECUTOR` dizendo o que ligar. Um harness novo
implementa o mesmo contrato (`nome`, `disponivel()`, `com_workspace(raiz)`,
`executar(prompt, workspace, thinking=...)`) e é injetado via
`BacklogJob(executor=...)` — não precisa importar o pacote do `pi`.

Isso é o oposto de mover o banco de pendências para o perfil: o motor tem o
mecanismo, o ambiente fornece o executor.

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
.venv/bin/aya --watch          # reinicia ao mudar arquivos do pacote
.venv/bin/aya ask "..."        # turno único, sem interface
.venv/bin/aya serve            # motor + HTTP/SSE + (opcional) Telegram
.venv/bin/aya --remote URL     # cliente fino do serve
.venv/bin/aya config --init    # cria ~/.config/aya/config.toml
.venv/bin/aya doctor           # ambiente, provedor, voz, Second Brain
```

O CI (`.github/workflows/ci.yml`) instala as deps e roda `pytest`, `ruff check
aya tests` e `mypy` em Python 3.12. Não faça commit com qualquer um vermelho.

**Encontrar coisa no repo: `scripts/rag.py`.** Antes de varrer arquivos por
assunto, consulte o índice — ele ranqueia por símbolo e por seção de doc, não
por `grep`:

```bash
.venv/bin/python scripts/rag.py indexar            # incrementa (hash por arquivo)
.venv/bin/python scripts/rag.py buscar "claim_meta"   # nome, assinatura e corpo
.venv/bin/python scripts/rag.py buscar "permissao telegram" -n 3 --tipo teste
.venv/bin/python scripts/rag.py buscar "doutrina" --tipo doc
.venv/bin/python scripts/rag.py arquivo aya/control/briefing.py
.venv/bin/python scripts/rag.py mapa               # módulos, tamanhos, símbolos
```

Corpus: `aya/`, `scripts/`, `tests/` (símbolos) e `AGENTS.md`/`README.md`/
`docs/` (uma entrada por seção). O banco fica em `.aya/rag.db` (ignorado pelo
git) e é derivado: apagar e rodar `indexar --total` devolve o mesmo.
`tests/test_rag.py` cobre colheita, incremento, corte de seção e a ordenação.
Rode `indexar` de novo depois de mexer em código; o índice velho não esconde
nada, só devolve linha errada.

**Outro repo:** `--raiz ~/GitHub/aya-perfil` aponta o corpus e o banco para
lá (o banco é `<raiz>/.aya/rag.db`, nunca compartilhado). Sem `aya/`, o pacote
é descoberto pela pasta de nível superior que tem `*.py` — `aya_personal/`
entra como código, `tests/` como teste, `docs/` como doc. Vale para o repo do
perfil, que usa o mesmo script sem cópia.

**Verificação é no fim, uma vez.** Enquanto você edita, não rode a suíte (nem o
`ruff`/`mypy` inteiros): isso é a parte lenta e não acha nada que a rodada final
não ache. Termine a mudança, rode os três **uma vez** e commite. Rodada extra se
justifica em dois casos só — o usuário pediu, ou você vai mexer em algo que
sabidamente depende de um teste ainda não exercitado neste mesmo trabalho.

## Mapa do código

| Caminho | Responsabilidade |
|---|---|
| `aya/cli.py`, `cli_parser.py`, `cli_commands.py`, `cli_integrations.py`, `cli_runtime.py`, `cli_serve.py` | entrada, subcomandos, bootstrap |
| `aya/config/` | modelo de config (pydantic), env `AYA_*`, migração legada, template TOML, `Config.extras` |
| `aya/capabilities.py` | registro das capacidades opcionais: personas, ferramentas, comandos, skills, rotinas, automações, `briefing_specs`, `scoring_specs`, telas, rotas, mixins, roles, `config_models` |
| `aya/control/briefing.py` | briefing declarado: `BriefingSpec`/`BriefingResultado`, `compor()`, `executar()` (reserva, janela, entrega e `record_run`) e `spec_do_perfil()` |
| `aya/control/scoring.py` | triagem de vagas declarada: `ScoringSpec`/`SearchResult`, `collect()`, `executar()` (gate, reserva, estado em JSON, entrega e `record_run`), `state_path`/`load_state` e `spec_do_perfil()` |
| `aya/profile.py` | `profile.toml` (pasta do perfil) e `aya profile show/dir/export/import` |
| `aya/identity.py` | `AGENT_NAME` ("Aya") e `interface.user_name` — o repo não sabe o nome de ninguém |
| `aya/roles.py` | bloco adaptativo do prompt ("o que está instalado") |
| `aya/agent/runtime.py` | loop do agente: provedor, streaming, ferramentas, permissões |
| `aya/agent/session.py` | `AgentSession` e `SessionStore` (JSON em `sessions/`) |
| `aya/agent/providers/` | `factory.py` (`PRESETS`, `PUBLIC_PROVIDERS`, `preset_api_key`), `openai_compat.py`, `anthropic.py` |
| `aya/agent/tools/` | `build_tools()` registra `read/list/glob/grep/write/edit/bash`, e sob condição: planilha (com SecondBrain), audiobook (`[audiobook]`), `pi` (`[pi]`), `criar_automacao` (cfg+store), `anotar_pendencia` (`Capability.pending_label`), reações (canal que reage), skills aprendidas e MCP; agrega `Capability.tools` |
| `aya/controller/orchestrator.py` | cola entre UI e agente. Os nove colaboradores (F4) — `registration`, `speech`, `memory`, `initiative`, `scheduler`, `commands`, `turns`, `voice`, `routines` — são criados no `__init__`; os nomes antigos (`_speak`, `_dispatch`, `_say_proactive`…) continuam no motor e delegam pela tabela `_SERVICOS` (`__getattr__`/metaclasse). Não há mais mixin nem `contract.py` |
| `aya/controller/turns.py` | execução de um turno, eventos, permissão |
| `aya/controller/prompt.py` | prompt em camadas (`SystemPrompt.static` + `dynamic`) |
| `aya/controller/modes.py` | personas/modos (`PERSONAS`: só `assistente` no núcleo) |
| `aya/controller/commands.py` + `command_catalog.py` | comandos de barra e o catálogo que alimenta `/ajuda`, `GET /commands` e a paleta do web |
| `aya/controller/initiative.py` | lembretes, check-in e o laço proativo (`_proactive_loop`) |
| `aya/controller/memory.py`, `routines.py` | consolidação diária e sonho; gate único das rotinas |
| `aya/controller/proactive.py` | regras puras: parse de lembrete em português, quiet hours, saudação (sem laço) |
| `aya/controller/automation_builder.py` | frase -> automação: slots (dia/hora/skill/entrega), confiança por regra, gravação em `automations`; o perfil acrescenta alvos por `register_targets` |
| `aya/controller/scheduler.py` | agendador único: resolve a `BriefingSpec` do perfil antes do registry, lê `automations`, chama o handler (`_AUTOMATION_METHODS`), faz retry e notifica falha; as `user:*` vão pela coluna `skill` via `user_skill_method` |
| `aya/controller/pendencias.py` | serviço das pendências (`Orchestrator.pending_create`/`pending_edit`) e o ciclo de vida do executor |
| `aya/pendencias/executor.py` | executor plugável do despacho (`Executor`, `PiExecutor`): sem ele a coleção lista e edita, só o despacho falha |
| `aya/focus.py` | foco do ciclo: `Focus`/`FocusStore` (JSON), `period_label`, `focus_path(cfg)`. **Só estado** — a astronomia (fases, rituais, signos) é do perfil |
| `aya/net.py` | HTTP/JSON e credenciais genéricos (`EnvSource`, `HttpJsonError`, `JsonClient`): o mecanismo que os clients de domínio repetiam |
| `aya/memory/store.py` | SQLite (`aya.db`, schema **v14**). Tabelas: `conversations`, `turns`, `records`, `meta`, `reminders`, `runs`, `automations`, `pending_items`, `routines` |
| `aya/memory/consolidation.py`, `dream.py` | memória do dia e sonho |
| `aya/secondbrain/` | índice FTS5, frontmatter, notas, embeddings opcionais |
| `aya/interface/terminal.py`, `textual_app.py` | UI Rich e TUI |
| `aya/interface/remote.py` | `RemoteUI`: serializa eventos para o serve (fan-out + histórico) |
| `aya/serve/server.py`, `app.py`, `target.py` | transporte HTTP/SSE, ponte `OrchestratorTarget`, modo voz. `target.py` tem `CAPACIDADES` (repasses declarados; `app.py` delega por `__getattr__`) |
| `aya/serve/rotas/` | tabela de rotas do núcleo (`nucleo`, `agente`, `automacoes`, `pendencias`, `voz`) |
| `aya/serve/control_api.py`, `aya/control/` | Control Center: `runs`, `skills`, `automations`, `routines`, `health`, `secrets`, `settings`, `providers`, `center` |
| `aya/serve/web.py`, `serve/static/` | chat web (`index.html`), assets estáticos. **Mapa do front:** `shared.js` = comum às telas; `<tela>.js` = uma tela (ES module: `estilo`, `montar`, `render`, `card`, `evento` — o contrato está no topo de `pendencias.js`); `index.html` = casca, importa e delega. Tela nova: um `.js` na allowlist (`STATIC_ASSETS` em `web.py`) + `node --check` no CI. `tests/harness_pendencias.mjs` é o harness de DOM falso (o teste só o roda se `node` existir) |
| `aya/serve/instances.py`, `session.py` | `instances.json` (600) e nonces de cookie |
| `aya/mcp/` + `aya/cli_mcp.py` | cliente MCP stdio (`config`, `client`, `session`, `tools`) e `aya mcp list/call` |
| `aya/client/remote_client.py` | cliente `aya --remote` |
| `aya/telegram/`, `aya/whatsapp/`, `aya/browser/` | canais e integrações |
| `aya/audiobook/` | PDF/texto → MP3: `extract.py` (PDF sem dependência), `normalize.py` (limpeza + capítulos), `jobs.py` (narração, ID3/CHAP), `service.py` (lote inbox→outbox) |
| `aya/pi/` | ponte com o pi: `config.py` (`[pi]`), `runner.py` (subprocesso `pi --print --mode json` → JSONL) |

## Fluxo de um turno

1. A UI (TUI/terminal/Telegram/serve) chama o `Orchestrator`.
2. `turns.py` monta o prompt via `controller/prompt.py`, registra o turno no
   `MemoryStore` e chama `prompt_async(session_id, ...)` do runtime do agente.
3. `aya/agent/runtime.py` fala direto com a API do provedor (sem servidor
   intermediário), emite eventos (`TextDelta`, `ReasoningDelta`, `ToolStarted`,
   `PermissionAsked`…) e executa ferramentas em thread.
4. A UI consome os eventos. No `serve`, `RemoteUI` serializa em fila e o
   transporte HTTP/SSE entrega aos clientes.

## Invariantes — não quebre

- **Um único processo escritor.** `aya serve` é dono do `aya.db`, do Second
  Brain, dos workers proativos e do poller do Telegram. Nunca rode dois
  processos com o mesmo banco nem dois pollers do Telegram (409 `getUpdates` e
  mensagem duplicada).
- **A seta é única: o núcleo nunca importa o perfil.** `scripts/checar_camadas.py`
  verifica isso por AST (junto com a direção das camadas) e roda em
  `tests/test_camadas.py`. Sem perfil, o app sobe genérico — é o que a fixture
  `sem_perfil_instalado` (`tests/conftest.py`) prova.
- **Seção de domínio não mora no `Config`.** `[agenda]`, `[career]`, `[estudos]`,
  `[focus]` chegam cruas em `Config.extras`; o schema é do perfil, publicado em
  `Capability.config_models`. O núcleo lê caminho (`career.enabled`), não modelo:
  `control/settings.py`, `control/routines.py`, `control/skills.py`,
  `control/automations.py` e `roles.py` fazem atributo e depois `extras`.
  `[pendencias]` (e o antigo `[backlog]`) também chegam em `extras`, mas quem
  valida é o motor: `PendingConfig` em `aya/pendencias/config.py`.
- **Canais têm escopo.** O modo ativo é salvo por canal (`mode` no cli,
  `mode@telegram`/`mode@serve` fora dele). `channel` é `cli`, `telegram` ou
  `serve`.
- **Permissões são a fronteira de segurança.** `write`, `edit` e `bash` exigem
  aprovação. `agent.auto_approve` é opt-in. No Telegram, `auto_approve` só vale
  com `telegram.allowed_chat_id` fixado, e `bash/write/edit` continuam negados a
  menos que `telegram.shell_access = true`. Em `serve`, a decisão remota passa
  pelo `RemoteUI` (`POST /permission/{id}`).
- **Segredos só no `.env`/ambiente**, nunca no TOML. `Config.public_dict()`
  redige `agent.api_key`, WhatsApp (`access_token`, `verify_token`), Telegram
  (`bot_token`), `secondbrain.embed_api_key`, `serve.token` e
  `serve.control_token`.
- **O Control Center tem token próprio.** `/control/api/*` exige
  `AYA_CONTROL_TOKEN`, nunca `AYA_SERVE_TOKEN`. Sem ele, o painel fica
  desativado. Resposta de segredo sai mascarada (`aya/control/secrets.py::mask`).
- **Duas sessões de cookie, dois segredos.** O chat autentica com
  `AYA_SERVE_TOKEN` (cookie `aya_chat`); o painel com `AYA_CONTROL_TOKEN`
  (cookie `aya_control`). Um nonce nunca vale no conjunto do outro; `Bearer`
  continua aceito nas duas.
- **`instances.json` é manual e nunca exposto.** Fica em `AYA_DATA_DIR` com
  `chmod 600`; `GET /instances` devolve só `id`/`name`/`url`/`current`/
  `has_*_token` + status medido pelo servidor.
- **Dados ficam fora do repo por padrão:** `~/.local/share/aya`
  (`AYA_DATA_DIR`). O launcher `Abrir Aya.command` muda isso para `./data`.
- **Legado:** `ZAYA_*`/`GAIA_*` são espelhados para `AYA_*` e `zaya.db`/`gaia.db`
  viram `aya.db` na primeira execução. Não remova essa migração sem migrar os
  dados.
- **Second Brain:** escrever fora da raiz é proibido; editar/excluir pede
  confirmação, gera backup em `.aya/backups` e move para `.aya/trash`.
- **Prompt em duas camadas:** `SystemPrompt.static` (persona, ambiente,
  preferências — cacheável) + `dynamic` (data/hora, diretriz do turno). Respeite
  isso ao adicionar contexto.
- **Estilo do repo:** UI, mensagens e testes em português; comentários em ASCII
  sem acento ("sessao", "execucao"). Evite dependência nova.
- **Audiobook é estado em disco, não em banco.** `inbox` = pendente;
  `processados`/`erros` = terminado. Trechos já narrados ficam em
  `tmp/<hash>/NNNN.mp3` para retomar após queda; só são apagados no sucesso. A
  ferramenta roda em task e devolve na hora — quem entrega o MP3 é o canal
  (`set_canal(audiobook_watch=...)`).

## Receitas

- **Nova ferramenta:** crie spec/handler em `aya/agent/tools/`, registre em
  `build_tools()` e marque `requires_approval=True` se alterar algo. Ferramenta
  de domínio entra pelo perfil (`Capability.tools`), nunca aqui. Exceção:
  ferramenta que só **registra** algo do domínio (como `anotar_pendencia`) não
  precisa ir para o perfil — o núcleo tem o mecanismo, o perfil publica o
  vocabulário (`Capability.pending_label`) e o corpo
  (`Orchestrator.pending_create`/`pending_edit`). Sem o campo, a ferramenta não
  entra no ToolSet.
- **Edição das pendências pelo chat:** três caminhos, **um** corpo
  (`PendenciasService.pending_edit`, ação `add|done|remove|project_add|project_remove`).
  1. atalho de conversa: `parse_pending_intent` (`controller/intents.py`) roda
     em `_dispatch`/`_dispatch_silent` **antes** do modelo, como o
     `parse_reminder` — é o caminho instantâneo;
  2. ferramenta `anotar_pendencia` (`acao` como primeiro campo), para o pedido
     conversacional que o parser não casou;
  3. rota `POST /pendencias/edit` (e `/pendencias/project/remove`), sem modelo.
  Os três disparam o evento `backlog` (`event` = `added|done|removed|
  project|project_removed`), e o `index.html` pinta `[data-id]`/`[data-projeto]`
  com a classe `.mudou` (`prefers-reduced-motion` respeitado). Item apagado
  **sai do `.md` antes do banco** (senão o próximo sync o traz de volta com id
  novo) e o `.md` de um projeto apagado vai para `<data_dir>/pendencias-trash`.
- **O nível de raciocínio do item é o de `agent.thinking`.** A coluna continua
  se chamando `size` (schema v14) e a tag do `.md` continua virando "tamanho"
  nas variáveis — o **vocabulário** é o único: `off|leve|medio|alto`
  (`THINKING_LEVELS`), com `""` = o nível do motor. O job traduz para
  `--thinking <nível>` no `pi` (sem sobrescrever `[pi] extra_args`); tag antiga
  (`[rapido]`/`[chato]`/`[criativo]`/`[longo]`) sai do título e **não** vira
  flag nem nível. `gravar_tamanho("" )` remove a tag: vazio é valor, não
  "não edite".
- **Nova rota que muda o que a tela mostra:** ligue
  `set_canal(change_watch=...)` e emita o evento com o **canal** em `type` e o
  assunto em `event` (`RemoteUI.emit` já renomeia chave reservada no payload
  para `_<chave>`). A tela recarrega de forma **idempotente**: N eventos no mesmo
  turno custam uma requisição, não N. O serviço de pendências segue o mesmo
  contrato por `PendenciasService.set_watch` (ligado no `Orchestrator` quando a
  UI tem `emit`), então o evento sai também das rotas HTTP.
- **Ferramenta `pi`:** desligada por padrão em `[pi] enabled = false`. O pi roda
  com `cwd = pi.workspace` (padrão `~/pr-workspace`). O binário sai de
  `pi.binary`, do `PATH` ou de `~/.pi/agent/bin/pi`. O GitHub **não** vai no
  `.env`: `gh auth login` grava `~/.config/gh/hosts.yml` (600) e o subprocesso
  herda por `HOME`. Testes em `tests/test_pi.py` (JSONL fake, nada de rede).
- **Nova skill no Control Center (do núcleo):** adicione um `Skill(...)` em
  `aya/control/skills.py` (id, kind, `requires`, `provides`, `schedule_hint`,
  `module`). Se tiver horário, descreva a janela em
  `control/automations.py::describe` e registre o handler em
  `controller/scheduler.py::_AUTOMATION_METHODS`. Se executar de verdade, envolva
  o corpo com `record_run(...)` **depois** do gate de horário. Skill de domínio
  entra por `Capability.skills`.
- **Nova rota:** rota nova entra em `aya/serve/rotas/*` (uma `Rota` com método,
  caminho, handler, política de corpo e de acesso) e o `do_GET`/`do_POST` de
  `server.py` a despacha por `rotas_mod.tem(...)`/`despachar(...)`. Ainda restam
  ~46 `if rota ==`/`startswith` no `server.py` (o que não migrou); rota nova não
  entra por lá. Acesso é seguro por padrão (`Acesso.CHAT`), e o handler levanta
  `ErroHttp` para o que já sabia — o resto o middleware traduz.
- **Nova rota do painel:** `aya/serve/control_api.py` + o método em
  `aya/control/center.py`. Toda `/control/api/*` exige `AYA_CONTROL_TOKEN`; o
  teste entra num vizinho de `tests/test_control_*.py`.
- **Novo briefing do perfil:** o perfil publica
  `Capability.briefing_specs[id] = fabrica(cfg) -> BriefingSpec` (abertura,
  seções, rodapé, gate, canal, `prompt_nota`). O motor executa tudo: gate
  `enabled`, `claim_meta` do slot, relógio entre tentativas, composição,
  entrega e `record_run` (`aya/control/briefing.py`). O `scheduler` resolve a
  spec **antes** do registry de métodos. **Não se cria mixin** — mixin é
  mecanismo no perfil, e vai contra a doutrina. O `BriefingSpec` é dado puro:
  não pode importar o pacote do perfil (as seções recebem o motor).
- **Nova triagem de vagas do perfil:** o perfil publica
  `Capability.scoring_specs[id] = fabrica(cfg) -> ScoringSpec` (gate, pasta do
  estado, `fetch`, `reject`, `score`, `key`, `norm`, `compose`, `limite`,
  `canal`, `relogio`, `deve_enviar`). O motor executa tudo: `claim_meta` do dia,
  relógio entre tentativas, filtro/dedupe/pontuação, estado em
  `<data_dir>/<pasta>/state.json` (grava **antes** de enviar), entrega e
  `record_run` (`aya/control/scoring.py`). O `scheduler` resolve a spec
  **antes** do registry de métodos, pelo mesmo caminho do briefing
  (`_spec_declarada`). O `ScoringSpec` é dado puro: `fetch` recebe o motor,
  não importa o perfil; as vagas cruas são dicionários (`title`, `company`,
  `url`, `source`...), não objetos do domínio.
- **Novo comando de barra (do núcleo):** adicione o `elif` em
  `controller/commands.py::_handle_command` **e** o `Command(...)` em
  `controller/command_catalog.py` (de lá saem a ajuda, `GET /commands` e a
  paleta do web). Comando de domínio entra por `Capability.commands`.
- **Novo provedor:** edite `aya/agent/providers/factory.py` (`PRESETS`,
  `PUBLIC_PROVIDERS`, `preset_api_key`) e documente em `.env.example` e README.
- **Novo campo de config:** adicione no modelo pydantic, em `_ENV_MAP`
  (`aya/config/env.py`), no `_DEFAULT_CONFIG_TEMPLATE` (`aya/config/template.py`)
  e em `.env.example`; atualize README se for visível. Campo de domínio é do
  perfil (`Capability.config_models` + env aplicado no `boot(cfg)`).
- **Novo idioma do eco:** um item em `ECHO_LANGUAGES`/`ECHO_LABELS`/`ECHO_NAMES`
  (`aya/config/models.py`) e a tupla do prompt em `ECHO_PROMPTS`
  (`controller/commands.py`). O caminho é um só: `Orchestrator.translate_echo`.
  No `serve`, `IDIOMAS_ECO` (`aya/serve/app.py`) deriva a lista do config e
  `POST /language` troca `interface.echo_language`.
- **Novo modo:** `controller/modes.py` (`PERSONAS`). Modo de domínio entra por
  `Capability.personas`/`aliases`.
- **Nova rotina contínua:** rotina é o que roda **sem horário declarado** —
  boot, laço, evento ou varredura. Três passos:
  1. o `Routine(...)` em `aya/control/routines.py` (id namespaced, `trigger`,
     `requires` com caminhos de config, `module`, `worker`, `runnable`);
  2. o `id -> método` em `aya/controller/routines.py::_ROUTINE_HANDLERS` **só**
     se ela puder rodar à mão; se o laço tiver throttle, zere o relógio em
     `_ROUTINE_CLOCKS`;
  3. a chamada no laço dono passa por `_run_routine("id", handler, now)` (e o
     boot por `_routine_on("id")`). **Nunca** um `if` solto no laço: o gate tem de
     ser um só, senão a rotina nasce sem checkbox no painel.
  A pausa mora na tabela `routines` como **override**: linha ausente = ligada.
  Disparo automático **não** grava `runs`; só `trigger=manual` grava. Rotina de
  domínio entra por `Capability.routines`/`routine_handlers`.
- **Nova automação (do núcleo):** `controller/initiative.py`; use `claim_meta`
  para garantir "uma vez por dia". Automação de domínio entra por
  `Capability.automations` + `scheduler.register_automation_methods` (handler,
  relógios de tentativa e `intervals`).
- **Nova tela do web:** o núcleo só tem o mecanismo (`carregarTelas` e
  `eventoDaTelaDoPerfil` em `serve/static/index.html`, containers `[data-view]`).
  Tela de domínio é um módulo ES declarado em `Capability.views` (contrato em
  `docs/perfil.md`); o `.js` é servido por `web.profile_asset` com allowlist do
  registro, nunca da URL. Pendências são o exemplo de tela **do núcleo**: o `.js`
  mora em `serve/static/pendencias.js`, entra na allowlist `STATIC_ASSETS` e é
  importado por `carregarPendencias()`; a view `#view-pendencias` e o slot
  `#pendencias-card` já existem no `index.html`, e o mapa é
  `TELAS_DO_NUCLEO`. Tela que todo mundo tem entra assim, não pelo perfil.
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
- **MCP é desligado por padrão.** `McpConfig.enabled = False` e
  `McpConfig.ativos()` devolve lista vazia sem `enabled = true`: sem isso nenhum
  processo filho sobe e nenhuma ferramenta aparece.
- **SSE:** assine a fila **antes** de enviar os cabeçalhos (`server.py::_eventos`
  faz `subscribe` primeiro); o cliente dispara no header e o evento se perderia.
- **O payload do `emit` não pode carregar `type`.** `type` é o canal; o assunto
  vai em `event`, e chave reservada no payload vira `_<chave>`. Errar isso já fez
  o card do backlog só aparecer no F5.
- **Card do aside mostra um recorte.** O de automações lista as 3 próximas:
  ancorar a recém-criada é obrigatório, senão o que a pessoa acabou de criar some
  da tela e parece que não criou. O de pendências não tem o formulário de
  projeto (`novo/editar projeto`): em 320px os campos não cabem e empurravam a
  lista — ele mora só na tela `#pendencias` (`local !== "card"`).
- **`default_mode` inválido não avisa.** `resolve_mode()` cai no fallback
  (`or all_personas(cfg)[DEFAULT_MODE]`): um nome errado em
  `interface.default_mode` não gera erro e a pessoa acha que configurou. O modo
  precisa existir em `[interface].personas` ou em `Capability.personas`.
- **Permissão:** quem espera é o `RemoteUI`, não o `Target`; o transporte resolve
  a UI primeiro e só depois avisa o alvo (senão trava até o timeout).
- **`ui.permission` precisa de `request_id`**; sem ele, nega por padrão.
- **Texto final do turno** no `serve`/web vem em `run_finished.text`; o
  `stream_end` pode chegar sem texto (provedor sem deltas).
- **Reindex no start** roda no `start_services()` do orquestrador, antes de
  `servidor.start()`; com índice frio o HTTP fica sem resposta por minutos. Evite
  `secondbrain.reindex_on_start` no serve.
- **SIGTERM demora** (worker de memória com `asyncio.shield`, timeout 15 s);
  cada deploy paga isso.
- **`bash` não é sandbox:** `aya/agent/tools/shell.py` chama `subprocess.run`
  com `shell=True` e **sem `env=`**, então herda o `os.environ` do processo: o
  subprocesso lê `~/.config/aya/.env` e o `.env` do cwd pelo mesmo caminho que
  qualquer comando faria. O guard de caminho cobre `read/write/edit/list/glob/
  grep`, não o shell.
- **`always` de permissão** vale por `AgentSession` (`session.always_approved`,
  não persistido: reiniciar limpa). Aprovar `bash` numa conversa não libera na
  outra. `auto_approve` continua fora desse set.
- **O `.md` do item usa `<!-- aya:N -->`, não `[id:N]`.** Quem procura o id
  numa linha tem de usar `markdown._id_da_linha` (aceita as duas formas);
  comparar só com `[id:N]` não achava o item que a própria Aya escreveu, e
  concluir/apagar mexia no banco sem tocar no arquivo.
- **`anotar_pendencia` já foi um no-op.** Ela chamava `pending_create`, que não
  existia em lugar nenhum: o modelo pedia desculpa e nada mudava na tela. O
  corpo agora está em `controller/pendencias.py` (`pending_create` e
  `pending_edit`) e `tests/test_pendencias_edicao.py` cobre o caminho todo.
- **Rotina com gate duplicado escapa do painel.** Se o laço fizer
  `if self.cfg.x.enabled:` antes de chamar a rotina, o checkbox não tem efeito.
  O gate de config mora em `Routine.requires`; no laço só pode existir
  `_run_routine`/`_routine_on`.
- **Seção do perfil ausente = default, não "desligado".** O núcleo não tem o
  schema: sem o pacote, `extras` fica vazio e `automations._configured`/
  `routines.config_value` consideram o caminho **ligado** (só um `false`
  explícito desliga). Quem publica o default é o perfil, no `boot(cfg)`.
- **Rotina não grava `run` a cada ciclo.** `_proactive_loop` acorda a cada
  `proactive.check_interval_seconds` (mínimo 5 s) e `_memory_loop` a cada 60 s:
  registrar todo ciclo encheria a tabela `runs`. Só `trigger=manual` registra.
- **Doc aposentado vira ponteiro, não lixo em `docs/plans/`.** Mover para
  `docs/historico/` (contrato em `docs/historico/README.md`) e atualizar quem
  citava. `docs/README.md` classifica referência viva, plano e histórico — o link
  tem de existir no disco.
- **`checar_tamanho.py --atualizar` só baixa teto.** Função congelada que
  cresceu continua no teto antigo e o script sai 1: subir é decisão explícita
  (`--atualizar --aceitar-crescimento`), nunca efeito colateral de rodar o
  atualizador. Achatar o baseline para "deixar o CI verde" esconde exatamente a
  regressão que o guarda existe para pegar.
- **`BriefingSpec` é dado puro.** Ele carrega callables, mas não pode importar
  o pacote do perfil: o motor o consome sem conhecer domínio. Se o spec
  precisa de dado do perfil, o caminho é a função de seção receber o motor e
  ler `motor.cfg`/serviços — nunca um import cruzado.
- **Sem executor não significa sem pendências.** `SEM_EXECUTOR` só derruba o
  despacho: listar, sincronizar, editar e a tela continuam funcionando. Não
  transforme "falta executor" em 503 na coleção inteira.

## Testes

- **A suíte roda uma vez, no fim do trabalho** — não a cada edição, não "para
  conferir" antes de terminar, não de novo para o mesmo commit.
- `pytest` com `asyncio_mode = "auto"`; use `tmp_path` para dados e fakes para
  rede/provedor. A suíte não toca microfone, rede nem baixa modelos.
- Padrões úteis: `tests/test_pendencias_motor.py` (despacho ao `pi` ponta a
  ponta, com fakes), `tests/test_briefing_contrato.py` (mecanismo do briefing
  isolado) e `tests/test_briefing_declarativo.py` (pelo scheduler, com spec de
  perfil), `tests/test_capabilities.py` (mecanismo das capacidades),
  `tests/test_perfil_descoberta.py` (entry point × `AYA_PROFILE`),
  `tests/test_camadas.py` (a seta única, por AST), `tests/test_tamanho.py` (o
  baseline de tamanho, mesma função do script), `tests/test_docs.py` (caminho
  citado na doc existe), `tests/test_cli.py` (parser e despacho),
  `tests/test_proactive.py` (laço proativo) e `tests/com_perfil/`
  (o app com uma capacidade instalada de verdade). A fixture de perfil limpa o
  cache (`capabilities.clear()` + `reset_loaded()`), senão um teste enxerga o
  perfil do anterior.
- **Guarda de tamanho:** `tests/test_tamanho.py` roda a mesma verificação de
  `scripts/checar_tamanho.py`, e o CI executa o script no job `lint`. O
  baseline em `scripts/baseline-tamanho.toml` é o passivo congelado; a
  contagem de itens sai do script, não da doc.
- A fixture `sem_perfil_instalado` (autouse) desliga o perfil: a suíte prova o
  núcleo genérico. Onde o teste precisa de domínio, ele instala uma capacidade de
  teste (`tests/agenda_de_teste.py`, `tests/rotinas_de_teste.py`,
  `tests/perfil_de_teste.py`).
- **Teste que prova módulo do motor mora aqui**, não no repo do perfil (T2,
  2026-12-08): `tests/test_config.py`, `test_serve_web.py`,
  `test_control_automations.py`, `test_automation_builder.py` e a fatia genérica
  de `test_orchestrator.py` vieram de lá. O perfil ficou só com o que exige
  `aya_personal` instalado. O critério é mecânico: no perfil,
  `grep -L aya_personal tests/test_*.py` só devolve exceção com motivo escrito.
- `tests/agenda_de_teste.py` é a fixture de domínio compartilhada: `ajustar(cfg,
  "career", at="09:00")` escreve a seção em `Config.extras` (o núcleo não tem
  schema), `config_extras` publica os defaults e `MODELOS` são os schemas que o
  perfil declara em `Capability.config_models`. O fixture `config_models_de_perfil`
  registra os modelos de teste para os casos do painel.
- `isolated_env` também isola `AYA_PROFILE_DIR`: sem isso o `profile.toml` real
  da máquina vaza para `Config.extras` e a suíte mede o ambiente de quem roda.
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
  remota vs. callback do Telegram, timeout de permissão.
  **Feito** (`docs/prompt-correcoes.md`): lembrete perdido sai num resumo
  (`proactive.reminder_grace_hours`, `due_reminders_split`), `always` de
  permissão vale por `AgentSession` (`session.always_approved`, fora do JSON),
  e o `bash` trunca o começo, mantendo o fim.
- Memória: o schema atual é **v14** (`aya/memory/store.py::SCHEMA_VERSION`). O
  `facts`/`recall`/check-in 18h do plano antigo **não** está implementado — é
  backlog de produto, não dívida de código.
- Pendências no motor (v14): `aya/pendencias/` + serviço + `/pendencias/*`.
  Agenda, estudos, carteira, vagas e **vocabulário pessoal** continuam só no
  perfil. O invariante verificado pela suíte é a seta única.
- **F4 (Orchestrator) entregue em 2026-12-09.** Os nove mixins viraram
  colaboradores com dependências explícitas (`Protocol` no próprio módulo):
  `RegistrationService`, `SpeechService`, `MemoryService`, `InitiativeService`,
  `Scheduler`, `CommandService`, `TurnService`, `VoiceService` e
  `RoutineService` (o gate das rotinas). O `Orchestrator` mantém a fachada por
  nome: a tabela `_SERVICOS` (`nome -> (serviço, método)`) + `__getattr__` e
  uma metaclasse (para `hasattr(Orchestrator, nome)`), então o perfil e as UIs
  continuam chamando `motor._say_proactive`, `_dispatch` etc. **`contract.py`
  foi deletado**: cada serviço declara o próprio `Protocol`, e o
  `StreamSink` mora em `orchestrator.py`. Método novo de serviço: uma linha em
  `_SERVICOS`, nunca outro mixin.
- **Foco (M6) e HTTP (M4) no motor.** `self.focus` nasce no
  `Orchestrator.__init__` (`aya/focus.py`, sempre existe — o perfil lê
  `motor.focus`); a astronomia fica no perfil, que reexporta o estado. O caminho
  do JSON vem de `focus_path(cfg)`: atributo `cfg.focus.path` →
  `extras["focus"]["path"]` → default `~/.config/aya/focus.json` (a mesma ordem
  do `secao()` do perfil; ler só `extras` apontaria para o arquivo errado). Os
  clients do perfil (Agenda, estudos, X) usam `aya.net`; `finance/quotes.py` não
  usa porque o ganho não pagava o risco de mudar a assinatura.
