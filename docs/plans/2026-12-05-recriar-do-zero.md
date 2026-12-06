# Prompt — reconstruir a Aya do zero

> **Como usar.** Cole este arquivo inteiro como instrução inicial para um agente
> de código (ou para você mesmo em outra sessão). Ele descreve **o produto e os
> contratos**, não o histórico: a ordem das fases é a ordem de construção, e cada
> fase tem critério de aceite. Nada aqui depende do repositório original existir.
>
> Números de referência medidos no repo atual (`12b14a6`): ~33.400 linhas em
> `aya/`, 1.100 testes coletados, 60 rotas HTTP, 7 ferramentas de base, schema
> SQLite v13. Servem como ordem de grandeza, não como meta de linha.

---

## 0. Missão

Construa a **Aya**: uma assistente pessoal **local** em Python 3.12 que fala e
ouve em português, roda um loop de agente próprio com ferramentas, guarda memória
(SQLite + Second Brain em Markdown), é proativa (lembretes, check-in,
consolidação diária, sonho noturno) e roda em macOS e Linux — inclusive headless,
controlada por Telegram ou por um servidor HTTP+SSE (`aya serve`).

O produto tem **duas metades**:

1. **O motor genérico** (este projeto). Não conhece agenda, backlog, estudos,
   carteira, vagas nem o nome de ninguém. Sem nada instalado, sobe inteiro e é
   genérico.
2. **O perfil** (outro pacote, fora deste repo). Um `profile.toml` + um pacote
   Python que registra `Capability`. O perfil importa o núcleo; **o núcleo nunca
   importa o perfil**.

Essa separação é a decisão de arquitetura mais importante do projeto. Se você
errar só uma coisa, não erre essa.

### Não-objetivos

- Não é um SaaS, não tem multiusuário, não tem banco remoto.
- Não é um wrapper de chat: o loop de agente (streaming, ferramentas,
  permissões, sessões, histórico) é implementado aqui, sem harness externo.
- Não adicione dependência nova para coisas que a stdlib resolve (`http.server`,
  `sqlite3`, `zipfile`+XML para `.xlsx` e PDF, `ast` nos guardas, `tomllib`).

---

## 1. Restrições inegociáveis

| Restrição | Detalhe |
|---|---|
| Python | `>=3.12,<3.13` travado (o `faster-whisper` não tem wheel para 3.13+) |
| Ambiente | `uv venv --python 3.12 .venv` + `uv pip install -e ".[dev]"` |
| Dependências de runtime | `httpx`, `pydantic>=2`, `rich`, `PyYAML`, `numpy`, `sounddevice`, `faster-whisper`, `edge-tts`, `astronomy-engine`, `textual` |
| Dev | `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, `mypy` |
| Opcional | `playwright` (`[browser]`) |
| Build | `hatchling`; `packages = ["aya"]`; script `aya = "aya.cli:main"` |
| Lint | `ruff` line-length 100, py312, select `E4,E7,E9,F,I,UP,B,ASYNC,RUF` |
| Tipos | `mypy` em `aya/`, `ignore_missing_imports`, `follow_imports=silent` |
| Testes | `asyncio_mode = "auto"`, `testpaths = ["tests"]`, `addopts = "-q"` |
| Idioma | UI, mensagens, doc e nomes de teste em **português**; comentários em **ASCII sem acento** ("sessao", "execucao") |
| Segredos | só em `.env`/ambiente, **nunca** no `config.toml` |
| Dados | fora do repo: `~/.local/share/aya` (`AYA_DATA_DIR`); config em `~/.config/aya/config.toml` |

A suíte **não** toca microfone, rede, modelo baixado nem hardware. Fake tudo.

---

## 2. Arquitetura

### 2.1 Camadas (a seta aponta para baixo)

```
interface/  serve/  client/        <- transporte e telas
        controller/                <- orquestrador, turnos, comandos, iniciativa
             agent/                <- loop, provedores, ferramentas, sessões
                  memory/  secondbrain/  skills/  audio/ stt/ tts/ audiobook/
                       config/     <- TOML + ambiente + modelos pydantic
```

Regras que o CI verifica (`scripts/checar_camadas.py`, grafo por `ast`, imports
tardios incluídos):

- `aya.config` não importa `aya.agent`, `aya.controller`, `aya.serve`,
  `aya.interface` (única exceção documentada: import tardio em `config/migrate.py`).
- `aya.memory` não importa `aya.controller`.
- `aya.controller` não importa `aya.interface.terminal`.
- Só `aya.cli*` e `aya.serve` podem importar `aya.interface`.
- `aya/` não importa `aya_personal` (grep vazio + teste).

Exceção explícita no script exige **motivo escrito**.

### 2.2 Registro de capacidades (`aya/capabilities.py`)

`@dataclass(frozen=True) Capability` com todos os campos opcionais e por
referência (`Any`):

```python
id: str
personas: tuple[Any, ...]                 # objetos com key/name/summary/directive
aliases: dict[str, str]                   # sinonimo falado -> chave da persona
tools: Callable[[ToolContext], Sequence[Tool]] | None
skills: tuple[Any, ...]                   # descritores do painel (control.skills.Skill)
routines: tuple[Any, ...]                 # control.routines.Routine
routine_handlers: dict[str, str]          # id da rotina -> nome do metodo no mixin
routine_clocks: dict[str, tuple[str, ...]]
automations: Callable[[Config], Sequence[Automation]] | None
mixins: tuple[type, ...]                  # mixins extra do Orchestrator
commands: tuple[Any, ...]                 # controller.command_catalog.Command + handler
views: dict[str, Any] | None              # {"views": [{id, hash, title, script}]}
routes: tuple[Any, ...]                   # serve.rotas.Rota
dashboard: Callable[[Any], Any] | None
cli_parser: Callable[[argparse.ArgumentParser], None] | None
cli_commands: dict[str, Callable[..., Any]]
roles: dict[str, str]                     # "career.enabled" -> "vagas"
config_models: dict[str, Any]             # secao -> classe pydantic (painel)
```

API do módulo: `register(*caps)` (substitui por `id`), `unregister`, `clear`,
`capabilities()`, `get(id)`, `configure(cfg)` (chama `boot(cfg)` do perfil),
`ensure_loaded()` (importa `AYA_PROFILE` uma vez; ausente = `aya_personal`;
`""` = desligado; sem pacote = núcleo puro, sem erro), `reset_loaded()` para
testes, `views()`, `personas()`, `routes()`, `orchestrator_base(base)`.

`Config.load()` chama `ensure_loaded()` e depois `configure(cfg)`, então CLI,
serve, TUI e testes enxergam o mesmo conjunto.

### 2.3 Perfil (`aya/profile.py` + `docs/perfil.md`)

- Pasta: `[profile].dir` > `AYA_PROFILE_DIR` > `~/.config/aya/profile`.
- `profile.toml` traz seções que o núcleo não conhece. Precedência:
  `config.toml` local > `profile.toml` > default do núcleo (seção por seção).
- `Config.extras: dict[str, Any]` recebe as seções cruas. **Nenhuma seção de
  domínio mora no modelo `Config`.**
- Comandos: `aya profile show|dir|export|import`.

---

## 3. Fase 0 — esqueleto, config e CLI

### 3.1 `aya/config/`

- `models.py`: `AgentConfig`, `STTConfig`, `TTSConfig`, `AudioConfig`,
  `SecondBrainConfig`, `InterfaceConfig`, `MemoryConfig`, `ProactiveConfig`,
  `WhatsAppConfig`, `TelegramConfig`, `BrowserConfig`, `ServeConfig`,
  `SkillsConfig`, `ProfileConfig` (+ `PiConfig` e `AudiobookConfig` nos módulos
  deles). Todos com `extra="ignore"`.
- `core.py`: `Config` agrega as sub-configs, guarda `extras`, `data_dir`,
  caminho de origem, `load(config_path=None, env=None)`, `save_*` com `.bak` e
  releitura de conferência, `public_dict()` que **redige** segredos conhecidos
  (`agent.api_key`, WhatsApp, Telegram, embed, `serve.token`,
  `serve.control_token`), `resolved_data_dir()`.
- `env.py`: `.env` + ambiente vencem o TOML; `_ENV_MAP` explícito
  `AYA_* -> (secao, campo)`; parsing de bool; `ZAYA_*` (e `GAIA_*`) espelhados
  para `AYA_*`; `zaya.db` renomeado para `aya.db` na primeira execução.
- `template.py`: TOML padrão **todo comentado**, sem dado pessoal.
- `migrate.py`: formato legado `[opencode]`/`AYA_OPENCODE_*` aceito e migrado.
- `.env.example`: toda variável conhecida, comentada, agrupada
  (agente, voz, audiobook, second brain, skills, permissões, memória,
  iniciativa, WhatsApp, Telegram, navegador, pi, serve, control, perfil, dados).

Defaults que importam (não invente outros): `agent.provider="commandcode"`,
`agent.model="deepseek/deepseek-v4.1-flash"`, `agent.max_tokens=4096`,
`temperature=0.3`, `max_steps=0` (sem teto), `request_timeout=0`,
`stall_timeout=90`, `auto_approve=False`, `tools=True`,
`allow_outside_project=True`, `max_history_messages=20`,
`max_history_chars=24000`, `summary_chars=1200`, `history_summary="local"`,
`stt.model="small"`, `stt.language="pt"`, `tts.provider="edge"`,
`tts.edge_voice="pt-BR-FranciscaNeural"`, `audio.sample_rate=16000`,
`audio.silence_ms=5000`, `audio.vad_threshold=0.5`,
`secondbrain.path="~/SecondBrain"`, `interface.ui="textual"`,
`interface.default_mode="assistente"`, `memory.at="23:00"`,
`memory.dream_at="02:00"`, `memory.dream_until="08:00"`,
`memory.dream_notify_at="08:00"`, `proactive.idle_minutes=45`,
`proactive.daily_max=4`, `proactive.quiet_hours="23:00-08:00"`,
`serve.host="127.0.0.1"`, `serve.port=8787`, `serve.telegram=True`,
`serve.voice_source="browser"`.

`ServeConfig.remote_bind_without_token()`: bind fora do loopback **exige**
`allow_remote` e token; o servidor recusa subir caso contrário.

### 3.2 CLI (`cli.py`, `cli_parser.py`, `cli_commands.py`, `cli_integrations.py`, `cli_runtime.py`, `cli_serve.py`)

`aya` sem comando abre a interface (`[interface].ui`: `textual` padrão,
`terminal` com `-old`/`--ui terminal`). Flags globais: `--config`, `--verbose`,
`--ui`, `-tui/--tui`, `-old/--old`, `--watch`, `--remote URL`, `--version`.

Subcomandos: `serve` (`--host`, `--port`, `--token`, `--control-token`,
`--no-telegram`), `doctor`, `config` (`--init`, `--force`), `profile`
(`show|dir|export|import`), `index --force`, `search <termo>`, `note <título>`,
`ask <msg> [--no-voice]`, `whatsapp send|audio|serve`,
`telegram send|audio|updates|poll [--echo]|serve|me`,
`browser open|text|html|login|screenshot`.

Regra de ordem em `main()`: **`--remote` vem primeiro** (o cliente fino não pode
construir o motor local); depois despacho por comando; comandos do perfil entram
por `Capability.cli_commands`. `doctor` confere ambiente, dados, provedor, voz,
Second Brain e privacidade.

`--watch` reinicia quando `.py` do pacote mudam (snapshot por mtime, reexec).

---

## 4. Fase 1 — memória (`aya/memory/store.py`)

SQLite único (`aya.db`, WAL), `_init_schema()` + `_migrate()` incremental com
`meta.schema_version`. **Schema final = v13**. Tabelas:

| Tabela | Colunas essenciais |
|---|---|
| `conversations` | id, project_path, mode, channel, agent_session_id, title, is_current, created_at, updated_at |
| `turns` | id, conversation_id, role, text, reasoning, created_at |
| `records` | id, conversation_id, kind, path, title, created_at |
| `meta` | key PK, value (claim_meta, schema_version, contadores) |
| `reminders` | id, text, due_at, created_at, spoken, cancelled + índice `(spoken, cancelled, due_at)` |
| `runs` | id, kind, automation, trigger, status, started_at, finished_at, duration_ms, delivery, detail, error, error_kind, attempt + índices por started_at/kind/status |
| `automations` | id PK, skill, enabled, days, at, until, delivery, retry_max, retry_backoff_minutes, last_result, updated_at, name, params |
| `backlog_items` | id, source, page_id, project, title, title_html, context, status, source_done, fingerprint, repo, branch, pr_url, pr_number, detail, error, attempts, created_at/updated_at/queued_at/started_at/finished_at + índices |
| `routines` | id PK, enabled, updated_at |

Regras:

- `connection` com `check_same_thread=False` + `Lock`; tudo dentro de
  `with self._lock, self._conn`.
- Migrações idempotentes, cada uma com `if version < N` e comentário `-- vN:`.
- `claim_meta(key, value, today)` garante "uma vez por dia" para automações.
- `is_current` por canal: `mode` no CLI, `mode@telegram` / `mode@serve` fora.
- Banco antigo migra sem linha nova (todo campo novo com `DEFAULT ''`/`0`).
- Nada de domínio (agenda, backlog como conceito de produto) no núcleo: as
  tabelas acima são o **mecanismo**; quem interpreta é o perfil.

Em `consolidation.py`: `day_bounds`, `parse_day("hoje"|"ontem"|"YYYY-MM-DD")`,
`format_turns`, `_fallback_summary` determinístico, `compose_note` com seções
**Síntese / Decisões / Conversas / Registros**, `DailyMemory.consolidate(day)`
que grava `Memoria/Memória AAAA-MM-DD.md` via Second Brain (LLM com timeout;
falha => resumo local).

Em `dream.py`: janela `dream_at`→`dream_until` (pode virar a meia-noite),
`in_dream_window`, `dream_target_day` (de madrugada = dia que acabou), coleta de
memória do dia + buscas por palavras-chave no índice + dois sonhos anteriores,
nota em `Sonhos/Sonho AAAA-MM-DD.md` com **parágrafo onírico**, **Ecos do dia**,
**Ressonâncias**, **Pergunta para amanhã** e memórias revisitadas (máx. 2
trechos por nota); costura determinística se o modelo falhar ou fugir do
formato; nota nasce com `[[Memória AAAA-MM-DD]]`.

### 4.1 Second Brain (`aya/secondbrain/`)

`frontmatter.py` (parse/dump YAML, tags do frontmatter + `#tag` no corpo,
`[[links]]`, título), `index.py` (`SecondBrainIndex`: SQLite FTS5 incremental em
`<data_dir>/sb_index.db`, chunks por seção, `index_note`, `reindex(force)`,
`search`, `find_by_title`, `recent`, `stats`, `remove_missing`, embeddings
opcionais com score mínimo), `notes.py` (`SecondBrain`: `create_note`,
`update_note`, `delete_note`, `resolve`, `suggest_links`, `load_preferences`,
`append_preference`).

Invariantes: **nunca** escrever fora da raiz; editar/excluir exige confirmação,
gera backup em `.aya/backups` e move para `.aya/trash`; escrita atômica
(tmp + rename); `.xlsx` lido com `zipfile`+XML (sem `openpyxl`); busca só entra
no turno quando a mensagem tem pista de retomada, com poucos trechos e teto de
caracteres.

---

## 5. Fase 2 — agente (`aya/agent/`)

### 5.1 Tipos e eventos

`types.py`: `ModelRef(provider_id, model_id)`, `ChatMessage(role, content,
tool_calls, tool_call_id, name)`, `ToolCall(id, name, arguments)`,
`AssistantMessage(id, text, reasoning, raw)`, `SessionInfo`, `Usage`
(input/output/cached/cache_write/total, soma, dict round-trip).

`events.py` (dataclasses): `TurnStarted`, `TextDelta`, `ReasoningDelta`,
`ToolStarted`, `ToolFinished`, `PermissionAsked(request_id, tool, resources)`,
`TurnCompleted`, `TurnFailed`, `TurnCancelled`, `ModelFallback`.

### 5.2 Provedores (`agent/providers/`)

`base.py`: `Provider` Protocol com
`stream(ChatRequest) -> AsyncIterator[Delta]`, `list_models()`, `ping()`,
`aclose()`; `ProviderError(message, status_code, body)`; deltas `TextDelta`,
`ReasoningDelta`, `ToolCallDelta`, `Finish`, `UsageDelta`; `ChatRequest` com
`model, messages, system, tools, temperature, max_tokens, cache_prefix,
cache_messages, thinking`; tradução de `thinking` (`off|leve|medio|alto`) para
`reasoning_effort` e orçamento de thinking do Anthropic.

`factory.py`: `PRESETS` (`deepseek`, `openai`, `openrouter`, `ollama`,
`anthropic`, `commandcode`, `commandcode-anthropic`, `opendesign`, `opencode`,
`groq`, `mistral`, `xai`, `custom`), aliases (`cc`, `cc-claude`, `od`, `zen`,
`claude`, `grok`, `local`...), `normalize_provider`, `preset_api_key` (chave
`AYA_AGENT_API_KEY` ou a nativa do provedor, incluindo `~/.commandcode/auth.json`
e `~/.pi/agent/auth.json`), `PUBLIC_PROVIDERS`, atalhos do `/modelo`
(`cc/ds/od/glm/turbo/zen`), `fast_model` por preset (id de outro provedor é
descartado).

`openai_compat.py`: SSE `/chat/completions` com ferramentas, deltas de texto,
reasoning, tool_calls acumuladas por índice, usage. `anthropic.py`: wire próprio
(messages, system com cache_control, tools, thinking budget). Nada de SDK.

### 5.3 Loop (`runtime.py`, `session.py`)

`AgentSession`: id, title, directory, messages, busy, cancel (`asyncio.Event`),
permissions (`dict[str, asyncio.Future[str]]`), task, summary, usage_*,
allowed_tools. `SessionStore` grava JSON em `<data_dir>/sessions/`.

`AgentClient`: `create_session/get/delete/list/set_title`, `session_status`,
`is_idle`, `usage`, `abort`, `prompt_async(session_id, ...)` (emite eventos),
`prompt_sync`, `stream_events`, `reply_permission`, `ensure_ready`, `health`,
`list_models`, `reset_provider`, `aclose`.

`_run_turn` (núcleo): monta request, itera provedor, acumula texto/reasoning/
tool_calls, executa ferramentas em `asyncio.to_thread`, respeita `max_steps`
(0 = sem teto), `request_timeout`/`stall_timeout`, cancela por evento, faz
fallback de modelo quando o erro permite (`ModelFallback`), comprime histórico
(`max_history_messages`/`max_history_chars`, resumo local ou LLM), trima
resultados de ferramenta no histórico (`tool_result_chars`), registra usage.

Permissões: ferramenta com `requires_approval=True` emite `PermissionAsked` e
**espera** o `Future`; decisões `once` / `always` / `reject`. Quem espera é a
UI; no serve é o `RemoteUI`. `request_id` ausente = nega por padrão.

### 5.4 Ferramentas (`agent/tools/`)

`base.py`: `Tool(name, description, parameters, handler, requires_approval)`
com `spec()` e `summary(arguments)`; `ToolResult(ok, content, diff_name, diff)`
com `success`/`failure`; `ToolContext(directory, allow_outside_project,
agenda, secondbrain, audiobook, audiobook_watch, reaction_watch, estudos, pi, x,
cfg, store, skills)` com `resolve()` (expande `~`, recusa fora da raiz quando
`allow_outside_project=False`) e `relative()`; helpers `schema`, `string`,
`integer`, `boolean`, `unified_diff`; `ToolSet` ordenado com `add/get/specs/
names`.

`build_tools(cfg, store, ...)` registra, nesta ordem:

1. `read`, `write`, `edit`, `list`, `glob`, `grep`, `bash` (os três últimos de
   escrita/shell com `requires_approval=True`);
2. `planilha` quando o Second Brain existe (abas, faixa de linhas, busca);
3. `audiobook` quando `cfg.audiobook` existe (dispara e devolve na hora);
4. `criar_automacao` quando há `cfg` + `store` (aprovação obrigatória);
5. `pi` quando `[pi].enabled` (subprocesso `pi --print --mode json`, cwd
   `pi.workspace`, `protect` de diretórios, timeout, teto de saída);
6. `reagir` quando o canal fornece `reaction_watch`;
7. `criar_skill`/`ler_skill`/`listar_skills` quando há `SkillStore`;
8. `Capability.tools(ctx)` do perfil.

`bash` não é sandbox: guard de caminho cobre só as ferramentas de arquivo. Trate
como pendência de segurança conhecida (o env do subprocesso herda o `.env`).

---

## 6. Fase 3 — voz

- `audio/recorder.py`: `SileroVAD` (onnxruntime do faster-whisper, janela 512,
  estado recorrente persistente; fallback RMS com warning), `UtteranceSegmenter`
  (pré-roll, silêncio, `min_speech_ms`), `Recorder.record_until_silence`,
  `ContinuousListener` (fila de falas, `pause/resume/force_start/force_end/
  snapshot`). `sounddevice`/PortAudio importado tarde.
- `audio/player.py`: escolhe `afplay` (macOS) ou `ffplay/pw-play/paplay/mpv/
  aplay` (Linux).
- `stt/faster_whisper.py`: modelo carregado sob demanda, pt-BR, `transcribe`
  de array e de arquivo, `warmup`, `real_stdio` para não brigar com a TUI.
- `tts/`: `TTSManager` com backends `edge` (edge-tts → mp3), `say` (macOS) e
  `none`; limpeza de Markdown antes de falar (`aya/interface/markdown_text.py`);
  fala em streaming por sentença com `sentence_pause_ms`.
- `audiobook/`: `extract.py` (PDF por `zipfile`+XML + texto), `normalize.py`
  (limpeza, capítulos `Capitulo N`/`Parte N`/CAPS), `jobs.py` (narração em
  trechos `tmp/<hash>/NNNN.mp3`, ID3+CHAP, retomada após queda), `service.py`
  (inbox → outbox, `processados/` e `erros/`, PDF sem camada de texto vai para
  `erros`).

Audiobook é **estado em disco, não em banco**: `inbox` = pendente;
`processados`/`erros` = terminado (nunca reprocessa).

---

## 7. Fase 4 — controlador

### 7.1 Prompt em duas camadas (`controller/prompt.py`)

- **Estático** (system, cacheável): persona + preferências + diretrizes fixas.
  Idêntico entre turnos para o cache do provedor cobrir o histórico.
- **Dinâmico** (no fim da mensagem do usuário, nunca no system): data/hora,
  pedido curto, modo rápido, diretriz de concisão.
- Contexto recuperado (Second Brain, metas) vai **junto da mensagem**, só quando
  a busca é acionada. Teto de caracteres.
- Diretrizes de humor `leve|medio|alto`; bloco de papéis adaptativo
  (`aya/roles.py`: `CORE_ROLES` do núcleo + `Capability.roles` + personas do
  TOML; config vazia = bloco vazio).
- Nome de quem usa: `interface.user_name`, vazio => "você" (`aya/identity.py`).

### 7.2 Orquestrador (`controller/orchestrator.py` + mixins)

`Orchestrator` compõe mixins coesos; `build_orchestrator()` aplica
`Capability.mixins` por cima. O contrato entre eles fica em `contract.py`
(hoje grande demais — na reconstrução, prefira colaboradores a mixins com 50
métodos declarados).

Mixins: `turns.py` (execução de um turno, eventos, permissão, quick replies,
smalltalk), `speech.py` (fala/streaming), `voice.py` (loop contínuo),
`commands.py` (comandos de barra), `modes.py` (personas), `initiative.py`
(proatividade e lembretes), `memory.py` (consolidação/sonho), `registration.py`
(notas e preferências), `goals.py`, `contract.py`.

`controller/turns.py`: monta prompt, obtém contexto, registra turno no
`MemoryStore`, chama `AgentClient.prompt_async`, consome eventos e traduz para
a UI; `_run_turn`/`_consume_events` com responsabilidade única.

`controller/scheduler.py`: **agendador único** no processo dono do banco.
A cada ciclo lê a tabela `automations`, calcula `due()` (dia + janela `at`-
`until` + `claim_meta` como segunda barreira), chama o handler da skill,
registra `runs` só quando executa de verdade, faz retry com backoff em
`network`/`unknown` até `retry_max`, **nunca** em `auth`/`config`, e notifica
falha uma vez (Telegram quando `delivery=telegram`). Despacha `user:*` pela
coluna `skill` via `register_user_skill_methods`.

`controller/routines.py`: rotinas contínuas (boot/laço/evento/varredura), gate
único `_routine_on(id)` + `_run_routine(id, handler, now)`, "rodar agora"
(`run_routine_now`) que zera os relógios de tentativa. Disparo automático **não**
grava `runs`; só `trigger=manual`.

`controller/initiative.py`: lembrete (`/lembrar`, `ReminderSpec` com
"daqui a X", "às HH:MM", dias), check-in por ociosidade (`idle_minutes`,
`min_interval_minutes`, `daily_max`, `quiet_hours`), saudação de boot, entrega
no canal em uso (TUI ou Telegram).

`controller/automation_builder.py`: frase → automação. Parser de slots (dias,
hora, skill alvo, entrega, parâmetros) e **confiança medida por regras**
(0–10): ≥7 cria ativada; 4–6 cria **pausada** e pede conferência; <4 não cria.
Guardas: skill ligada na config, HH:MM válido, máx. 10 criações/dia, **nunca**
edita nem apaga automação existente (pedido repetido devolve a existente).
Perfil acrescenta alvos por `register_targets`.

`controller/commands.py`: tabela declarativa
`COMMANDOS: dict[str, str]` (canônico → método `_command_*`) + `NOMES`
(sinônimos) e `Command(...)` em `command_catalog.py` (de lá saem `/ajuda`, o
web e a paleta). Um teste compara catálogo × despacho por AST.

Comandos do núcleo: `/ajuda`, `/status`, `/tokens`, `/buscar`, `/nota`,
`/indexar`, `/novo`, `/modelo`, `/modo`, `/contexto`, `/rapido`, `/chines`,
`/pensando`, `/voz`, `/audiobook`, `/audiobooks`, `/preferencia`,
`/preferencias`, `/skill`, `/consolidar`, `/sonhar`, `/lembrar`, `/lembretes`,
`/cancelar`, `/proativo`, `/continuo`, `/fala`, `/texto`, `/confirmar`,
`/autoaprovar`, `/historico`, `/sessao`, `/interromper`, `/sair`, `/reiniciar`,
`/painel` (só com `Capability.dashboard`).

`controller/modes.py`: persona `assistente` (única do núcleo), `DEFAULT_MODE`,
aliases falados, `persona_block(persona, user_name=...)`. Modo ativo persistido
em `meta` por canal.

`controller/smalltalk.py`: respostas locais para saudação/hora/data/agradecimento
(sem chamar modelo quando `fast_smalltalk`).

`aya/texto.py`: `normalize` sem acento e extração de hashtag; `aya/secrets.py`:
cofre de credenciais de terceiros (um arquivo por serviço, fora do `.env`).

---

## 8. Fase 5 — interfaces

### 8.1 Terminal Rich (`interface/terminal.py`)

Implementa o contrato da UI: `info/success/warning/error/check`,
`print_markdown`, `print_user`, `token/reasoning/tool/diff`,
`begin_stream/update_stream/end_stream/finish_stream`, `permission(...)`
(o=r=uma vez, a=sempre, r=rejeitar), `prompt`, `confirm`, `status`, `banner`,
`help`, `context_hits`, `search_results`, `print_note`, `note_preview`,
`reminders`, `dashboard`, `proactive`, `reaction`, `close`.

### 8.2 TUI Textual (`interface/textual_app.py` + `textual_screens.py`,
`textual_render.py`, `textual_markdown.py`, `textual_sink.py`)

Streaming, painéis recolhíveis, paleta de comandos, seletor de sessão, seletor
de modelo, troca de modo, seleção de texto, diffs. Teclas: `F1` comandos, `F2`
sessões, `F3`/`Tab` modo, `F4` seleção, `F5` painéis, `F6` modelo, `F` falar,
`V` voz, `C` escuta contínua, `M` silenciar, `Enter`/`I` digitar, `Ctrl+C`
copiar, `Ctrl+L` limpar, `Esc` interromper.

### 8.3 `RemoteUI` (`interface/remote.py`)

Serializa tudo em eventos `{kind, ...}` com id incremental, fan-out para filas
(`queue.Queue`) + histórico para reconexão, `subscribe(since)`/`unsubscribe`.
`permission` publica o pedido e **bloqueia** até `resolve_permission(id,
decision)`. Nada de rede aqui.

### 8.4 Cliente fino (`client/remote_client.py`)

`aya --remote URL`: consome `/events` (SSE), envia `/turn`, `/permission/{id}`,
`/abort`, `/session`; `pedir_um_turno` para `ask`.

---

## 9. Fase 6 — `aya serve`

### 9.1 Transporte (`serve/server.py`)

`ThreadingHTTPServer` + `BaseHTTPRequestHandler`, **stdlib**, HTTP/1.1.
`ServeServer` é dono do socket, da thread, do `Target`, do `RemoteUI` e das
sessões de cookie. `server.py` tem ~300 linhas: **nada de rota aqui**.

### 9.2 Router declarativo (`serve/rotas/`)

- `__init__.py`: `Rota(metodo, caminho, handler, acesso, corpo)`,
  `RotaPrefixo`, `Acesso(PUBLICO|PROPRIO|PAINEL)`,
  `Corpo(NENHUM|JSON|DRENAR)`, `Ctx` (handler, app, corpo, query, rota,
  `json()`, `erro()`, `arquivo()`, `alvo`, `opcional(nome)` → 503),
  `ErroHttp`, `registrar/limpar/encontrar/despachar/rotas_publicas`,
  `sem_motor`. Middleware único traduz `ValueError/KeyError/RuntimeError/
  NotImplementedError` e `ErroHttp`.
- Tabelas: `nucleo` (12: páginas, assets, `/health`, `/instances`), `agente`
  (27: turnos, sessões, modelo, modo, idioma, busca, histórico), `automacoes`
  (6), `voz` (5) e `legado` (10: as rotas `/backlog/*`, que devem migrar para o
  perfil — a capacidade `Capability.routes` já existe para isso). Cada handler
  com docstring `GET /rota: ...`.

Ordem de cada pedido: acha rota → lê corpo → autoriza → chama handler →
traduz erro. Nenhuma rota escreve `if not self._autorizado()`.

### 9.3 Rotas (contrato público)

Chat: `GET /`, `/favicon.ico`, `/health`, `/session`, `/instances`, `/engine`,
`/modes`, `/languages`, `/views`, `/commands`, `/history`, `/search`,
`/sessions`, `/models`, `/automations`, `/providers`, `/switching`, `/voice`,
`/events` (SSE), `/static/{nome}`;
`POST /session`, `/turn`, `/abort`, `/permission/{id}`, `/chinese`,
`/language`, `/provider`, `/thinking`, `/provider/key/{nome}`, `/model`,
`/mode`, `/session/open`, `/session/new`, `/automations/set`,
`/automations/run`, `/proactive`, `/upload` (voz), `/voice/listen`,
`/voice/stop`, `/voice/speak`, `/voice/upload`; `DELETE /session`.
Painel: `GET /control`, `GET /control/static/{nome}`, `GET|POST /control/api/*`.

### 9.4 Segurança do serve

- `AYA_SERVE_TOKEN` protege o chat (`Bearer` **ou** cookie `aya_chat`,
  `HttpOnly`, `Path=/`, `SameSite=Strict`, 12 h). Nonce vive em memória:
  reiniciar derruba sessões. `localStorage` é opt-in ("lembrar token").
- `AYA_CONTROL_TOKEN` protege `/control/api/*` (cookie `aya_control`,
  `Path=/control`). **O token do chat não vale no painel** e vice-versa; um nonce
  nunca vale no conjunto do outro. Sem `AYA_CONTROL_TOKEN`: `/control/api`
  responde 503 e a página explica.
- `instances.json` em `AYA_DATA_DIR`, escrito à mão, `chmod 600`; `GET
  /instances` é público e devolve só `id/name/url/current/has_*_token` + status
  medido. O seletor **navega** (cookie é por origem, sem CORS com credenciais).
- Static por **allowlist** (`web.STATIC_ASSETS`), nunca caminho da URL; o perfil
  só serve o `.js` que declarou em `views`.
- Resposta de segredo sempre mascarada (`sk-…1234`); nada completo em JSON/log.

### 9.5 Ponte (`serve/target.py`, `serve/app.py`, `serve/voice.py`,
`serve/session.py`, `serve/instances.py`, `serve/control_api.py`, `serve/web.py`)

`Target` = protocolo mínimo (`health`, `sessions`, `models`, `switch_model`,
`search`, `turn`, `decide`, `abort`); tudo além é opcional (`_opcional` → 503).
`OrchestratorTarget` liga `Orchestrator` (loop asyncio numa thread) ao
transporte (`run_coroutine_threadsafe` / `_aguardar`). `voice.py`: modo voz do
web (browser grava WAV, motor transcreve; `voice_source=server` grava no motor).

### 9.6 Web (`serve/static/`)

`index.html` (chat completo: streaming, ferramentas, aprovação por botão, busca,
troca de modelo/modo/idioma/provedor, sessões, próximas automações, tela
`#automacoes` com pausar/retomar/rodar agora, modo voz, telas do perfil),
`control.html`+`control.js` (painel), `shared.js` (temas, utilidades),
`themes.css`, `ui.css`, `control.css`, `icon.png/svg`.

Componentes e tokens de tema vivem em `themes.css`/`ui.css` — chat e painel
**não** duplicam raio, fonte nem cor (foi essa duplicação que os fez divergir).

---

## 10. Fase 7 — Control Center (`aya/control/`)

`runs.py` (`RunHandle`, `record_run(...)` como context manager, `classify_error`,
`recent_runs`, `summary_since`), `skills.py` (`Skill(id, kind, requires,
provides, schedule_hint, module)` — catálogo do que o núcleo sabe fazer),
`automations.py` (`Automation(id, skill, enabled, days, at, until, delivery,
retry_max, retry_backoff_minutes)`, `due`, `window_key`, `describe`, seed/load/
save, `retry_allowed`), `routines.py` (`Routine`), `health.py`
(`engine/database/second_brain/providers/telegram/scheduler/config/
system_health`, `overall_status`), `secrets.py` (allowlist de chaves, máscara,
escrita segura `chmod 600` com backup), `settings.py` (config efetiva com
**origem** `toml`/`.env`/default; campo travado quando o `.env` vence; update
preservando comentários, `.bak`, releitura de conferência e rollback),
`providers.py` (teste real de conexão: 401/402/timeout), `center.py` (fachada
que as rotas chamam).

Aba do painel: Overview, Models & Providers, Skills, Automations, Activity,
Error Center, System Settings.

---

## 11. Fase 8 — integrações

- `telegram/client.py` + `service.py`: long polling com offset persistido em
  `meta`, `allowed_chat_id`, texto e áudio (transcrição local), voz de resposta,
  `/pensando on|off`, `/modelo`, `/novo`, documentos PDF/TXT → audiobook,
  entrega do MP3 e reação por emoji (`reaction_watch`). Permissões: com
  `auto_approve` **e** `allowed_chat_id` fixado, aprova no chat; `bash/write/
  edit` continuam negados a menos que `shell_access=true`. Um poller por
  processo (409 `getUpdates` se duplicar).
- `whatsapp/`: Cloud API (send/audio) + webhook local.
- `browser/session.py`: Playwright com perfil persistente (login), `open/text/
  html/screenshot`.
- `pi/`: ponte com o harness externo (`[pi] enabled=false`, `binary`,
  `workspace=~/pr-workspace`, `protect`, `timeout=900`, `max_output_chars`,
  `extra_args`) → subprocesso `pi --print --mode json`, JSONL → `PiResult`.

---

## 12. Fase 9 — guardas, testes e CI

- `scripts/checar_camadas.py`: grafo de imports por `ast` (inclui tardios),
  regras com motivo, `--listar`, exit 1. Espelhado em `tests/test_camadas.py`.
- `scripts/checar_tamanho.py` + `scripts/baseline-tamanho.toml`:
  `LIMITES = {"arquivo": 500, "funcao": 60, "metodos_por_classe": 40}`.
  Crescer acima do baseline = falha; encolher pede `--atualizar`; passivo
  congelado por chave `arquivo::funcao`.
- `tests/conftest.py`: fixture **autouse** `sem_perfil_instalado`
  (`AYA_PROFILE=""` + `capabilities.clear()/reset_loaded()`), `isolated_env`
  (`AYA_DOTENV`, `AYA_DATA_DIR`, `AYA_CONFIG` em `tmp_path`), `cfg`, `store`,
  `brain`, `write_note`, e fixtures que instalam domínio de teste
  (`agenda_de_teste.py`, `rotinas_de_teste.py`).
- `tests/perfil_de_teste.py` + `tests/com_perfil/`: exercitam o caminho
  **com** perfil (persona, tool, skill, rotina, automação, comando com handler,
  mixin, rota, `config_models`), em job separado.
- `.github/workflows/ci.yml`: três jobs — `lint` (`ruff check aya tests
  scripts`, `mypy`, `checar_camadas`, `checar_tamanho`), `test` (venv uv +
  pytest), `perfil` (`pytest tests/com_perfil`).
- Padrões de teste: `tmp_path` para dados, fakes para rede/provedor, nenhum
  microfone/rede/download. Para bug, primeiro o teste que reproduz; para
  permissão, teste os dois lados (`auto_approve` e `shell_access`).

Comando de verificação local (é exatamente o CI):

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check aya tests
.venv/bin/mypy
```

---

## 13. Invariantes (teste cada um)

1. **Um único processo escritor.** `aya serve` é dono do `aya.db`, do Second
   Brain, dos workers e do poller do Telegram. Nunca dois processos com o mesmo
   banco nem dois pollers.
2. **A seta é única:** o núcleo nunca importa o perfil.
3. **Seção de domínio não mora no `Config`** — chega crua em `extras`.
4. **Canais têm escopo:** modo salvo por canal (`cli`, `telegram`, `serve`).
5. **Permissões são a fronteira de segurança**; `auto_approve` é opt-in.
6. **Segredos só no `.env`/ambiente**; `public_dict()` redige.
7. **Control token ≠ serve token**, nonces separados, 503 sem control token.
8. **`instances.json` nunca exposto**, `chmod 600`.
9. **Dados fora do repo** (`~/.local/share/aya`).
10. **Legado `ZAYA_*`/`zaya.db` migrado**, não removido sem migrar dados.
11. **Second Brain:** escrita fora da raiz proibida; editar/excluir confirmado,
    backup e lixeira.
12. **Prompt em duas camadas** (prefixo estável + bloco dinâmico).
13. **Rotina tem gate único** (`Routine.requires`); `if` solto no laço escapa do
    painel. Disparo automático não grava `runs`.
14. **Seção do perfil ausente = default, não "desligado"** (só um `false`
    explícito desliga).
15. **Audiobook é estado em disco**, nunca tabela.

---

## 14. Armadilhas já descobertas (não repita)

- **SSE:** assine a fila **antes** de enviar os cabeçalhos; o cliente dispara no
  header e o evento some para sempre.
- **Permissão:** quem espera é o `RemoteUI`, não o `Target`; o transporte
  resolve a UI primeiro e só depois avisa o alvo (senão trava até o timeout).
- **`ui.permission` sem `request_id`** nega por padrão.
- **Texto final do turno** no serve/web vem em `run_finished.text`; o
  `stream_end` pode chegar sem texto (provedor sem deltas).
- **Reindex no start** roda antes de `servidor.start()`; com índice frio o HTTP
  fica mudo por minutos — evite `reindex_on_start` no serve.
- **SIGTERM leva ~13 s** (worker de memória com `shield`).
- **`bash` não é sandbox** e herda o `.env` inteiro no subprocesso.
- **`always` de permissão** hoje é global ao processo, não à sessão (corrija:
  escopo por sessão).
- **`MODE`: `AYA_PROFILE=""` desliga o perfil**; só a variável ausente usa o
  padrão. `or` transformaria `""` no pacote padrão — bug real.
- **`fast_model` de outro provedor** deve ser descartado, não enviado (400).
- **Rodar rotina pausada é permitido** ("rodar agora" é explícito).
- **Migração de config:** campo novo entra no modelo, em `_ENV_MAP`, no template
  e no `.env.example` — os quatro juntos.

---

## 15. Ordem de construção e critério de aceite

| Fase | Entrega | Aceite |
|---|---|---|
| 0 | pyproject, config, CLI, template, `.env.example` | `aya config --init` + `aya doctor` rodam sem perfil |
| 1 | `MemoryStore` v13 + Second Brain | testes de migração do v1 ao v13, busca FTS5 e nota criada/editada/excluída com backup |
| 2 | agente + provedores + ferramentas | turno fake com streaming, tool_call, permissão e fallback; 7 ferramentas com guard de caminho |
| 3 | voz + audiobook | STT/TTS com fakes; PDF → MP3 retomável, inbox/outbox |
| 4 | controller + comandos + automações | `/ajuda` == catálogo; automação `user:*` dispara no horário; retry só em rede |
| 5 | terminal + TUI + RemoteUI | streaming e permissão nos três canais |
| 6 | serve + web | 60 rotas, SSE sem evento perdido, cookie/token, 503 sem control token |
| 7 | Control Center | health, runs, settings com origem e rollback, segredo mascarado |
| 8 | integrações | Telegram com `shell_access=false` nega bash; WhatsApp e browser com fakes |
| 9 | guardas + CI | pytest, ruff, mypy, camadas e tamanho verdes; job `perfil` verde |

**Pronto** = os três comandos do CI verdes, `aya` sobe sem perfil, `aya serve`
serve o web e o painel, a suíte não toca rede nem hardware, e `grep -rnE
"^\s*(from|import) aya_personal" aya --include=*.py` sai vazio.
