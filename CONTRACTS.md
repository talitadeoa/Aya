# Aya — Module Contracts

Read this before writing code. Aya is a personal agent harness: FastAPI backend
(`backend/aya`), React web client (`frontend`), CLI. Local-first, single user,
SQLite + Markdown, WebSocket realtime.

## Layout

```
backend/aya/
  config.py      # paths, env, constants
  db.py          # Database (aiosqlite), schema in db.SCHEMA
  models.py      # pydantic models + row mappers + now_iso()
  events.py      # EventBus: publish(type, payload); subscribe() -> asyncio.Queue
  security.py    # Vault (Fernet secrets), permission checks
  context.py     # AppContext dataclass, built in main.py
  llm/           # pricing.py, providers.py, router.py
  agent/         # prompt.py, tools.py, runtime.py, subagents.py
  features/      # sessions, projects, runs, settings, memory, dreaming,
                 # automations, scheduler, skills, voice, telegram, proactivity
  api/           # FastAPI routers, one module per feature group
  main.py        # app assembly, WS endpoint, static serving, CLI entry
backend/tests/
frontend/src/
```

Each service is `class XService` taking an `AppContext` (`ctx.db`, `ctx.bus`,
`ctx.settings`, `ctx.config`, `ctx.vault`, `ctx.runtime`, `ctx.runs`,
`ctx.memory`, ...). Routers are built by `def router(svc) -> APIRouter` in the
matching `api/*.py` module. `main.py` wires everything.

## REST API (prefix /api)

- `GET /health`
- Sessions: `GET/POST /sessions`, `GET/PATCH/DELETE /sessions/{id}`,
  `GET /sessions/{id}/messages`, `POST /sessions/{id}/messages`,
  `POST /sessions/search` `{query, limit?}` (FTS over titles + message bodies,
  `sessions_fts_idx`; hits carry `message_id` — empty for a title match)
- Chat: `POST /chat` (SSE stream; body `{session_id, text, effort?, project_id?}`),
  `POST /chat/stop` `{run_id}`
- Projects: `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}`;
  tasks: `GET/POST /projects/{id}/tasks`, `GET /tasks` (`project_id?`,
  `status?`), `POST /tasks` (standalone task, no project — the kanban's own
  "new task"), `PATCH/DELETE /tasks/{id}`, `POST /tasks/{id}/run`
  `{effort?}` → `{run_id}`. Tasks carry `due_at` (ISO or null); send `null`/
  `""` on PATCH to clear it. Every view (overview, kanban, projects) reads the
  same row, so an edit in one screen is reflected in the others.
- Runs: `GET /runs?active=1`, `GET /runs/{id}`, `POST /runs/{id}/cancel`
- Automations: `GET/POST /automations`, `PATCH/DELETE /automations/{id}`,
  `POST /automations/{id}/run`, `GET /automations/{id}/runs`,
  `GET /automations/{id}/occurrences?start=&end=` (cron firings inside the
  window as ISO timestamps; `[]` for `watch` automations; capped at 500 per
  request — ask for one week at a time)
- Memory: `GET /memory/tree`, `GET /memory/file?path=`, `PUT /memory/file`,
  `DELETE /memory/file?path=`, `POST /memory/search` `{query, limit?}`,
  `GET /memory/dreams`, `POST /memory/dream`
- Skills: `GET /skills`, `POST /skills`, `PATCH /skills/{id}`
- Settings: `GET /settings` (secrets redacted), `PATCH /settings`,
  `PUT /settings/secrets/{name}`, `DELETE /settings/secrets/{name}`,
  `GET /settings/catalog`
- Backup (`features/backup.py`): `POST /backup/export` `{include_secrets?,
  destination?}` → manifest + path, `POST /backup/upload` (multipart `file`,
  staged in `data/backups/`), `POST /backup/inspect` `{path}` → preview,
  `POST /backup/restore` `{path}`. CLI mirrors it: `aya backup [export|
  inspect FILE|import FILE] [--with-secrets] [--out DIR]`.
  One archive (`aya-backup.json` + `aya.db` snapshot + `brain/` + `skills/` +
  optional `secrets.json`) holds the personal state; checkpoints, logs and
  workspaces never travel. Export strips the `secrets` table always — the
  vault only goes in `secrets.json`, re-encrypted with this machine's key,
  when asked. Import validates first, copies the current data dir to
  `.aya-rollback-<stamp>` beside it, replaces rows inside one transaction and
  rebuilds settings/skills/FTS. Table and folder lists come from the schema,
  never from a profile, so personal integrations stay installation state.
- Usage: `GET /usage/summary?days=30`, `GET /usage/events?limit=`
- Notifications: `GET /notifications`, `POST /notifications/{id}/read`,
  `POST /notifications/read-all`
- Memory: `settings.memory.enabled` is a master switch (default on): when off,
  `memory.context_for` injects nothing and writes/activity/reindex are refused
  (`MemoryDisabled`). Settings tab "Memória" owns the toggle and the limits.
- Voice: `GET /voice/config`, `POST /voice/stt` (multipart `file`),
  `POST /voice/tts` `{text, voice?}` → audio stream
- Telegram: `GET /telegram/status`, `POST /telegram/start`, `POST /telegram/stop`,
  `POST /telegram/detect` `{timeout_s?}` (espera a próxima mensagem ao bot e
  devolve o status). `status()` traz `seen[]` com quem já escreveu ao bot
  (`user_id`, `username`, `name`, `chat_type`, `authorized`), para o painel
  autorizar em um clique sem o usuário procurar o id numérico; `detect` empresta
  o poller quando o bot está rodando e, quando não está, drena o backlog e faz
  long-poll ele mesmo. Quem não está autorizado recebe o próprio id na recusa
  (no máximo uma vez a cada 5 min).
- Task threads: `GET /tasks/{id}/thread`, `POST /tasks/{id}/message`
- Translate: `POST /translate` `{text, target}` → `{translation}`
- Integrations: `GET/POST /integrations`, `GET /integrations/presets`,
  `DELETE /integrations/{id}`, `POST /integrations/{id}/{toggle,test,disconnect}`
  (MCP; tools `mcp__<server>__<tool>`). Agent tools: `add_mcp_server`,
  `list_mcp_servers`, `connect_mcp_server`, `remove_mcp_server`. Servers are
  lazy: an enabled server's allow-listed tools reach the prompt cold and the
  client starts on first call. Changes publish `integration.updated`.
- Claude Code hosts (`features/claude_hosts.py`): Aya drives Claude Code
  headlessly. `GET/POST /claude/hosts`, `DELETE /claude/hosts/{id}`,
  `POST /claude/hosts/{id}/check`, `POST /claude/run` `{session_id, prompt,
  host?, cwd?, permission_mode?, allowed_tools?, model?, effort?,
  max_budget_usd?, timeout_s?, claude_session_id?}` → `{run_id}`, `GET
  /claude/runs?limit=`, `POST /claude/runs/{id}/cancel`. Agent tools:
  `claude_list_hosts`, `claude_run`, `claude_status`, `claude_cancel`.
  Hosts live in the `claude_hosts` settings key (installation state; the
  built-in first host is this machine). Every execution is a `Run` with
  `kind="claude"` and `ref_id=<host id>`, streaming `message.delta` +
  `run.tool`, notifying on completion, and recording the CLI's reported cost
  as a `usage_events` row (`provider='claude-code'`, `kind='claude'`). The
  Claude Code `session_id` is kept as a hidden `system` message in the chat so
  a follow-up resumes it. Transport is `local` (subprocess) or `ssh`
  (`ssh -o BatchMode=yes <alias> 'cd <cwd> && claude ...'`); remote auth needs
  `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) or `ANTHROPIC_API_KEY`.
  Invocation is `claude -p PROMPT --output-format stream-json --verbose`
  (`--bg` cannot be combined with `-p`; `claude mcp serve` exposes tools, it
  does not accept a prompt).
- Self-edit: `GET /selfedit/status`, `POST /selfedit/{begin,validate,publish,rollback}`
  (see `AUTO_EDIT_CONTRACT.md`; agent tools: `self_edit_*`, file tools accept
  `workspace:"self"`; reserved project `p_self` points at `config.repo_root`)
- Static: `/` → `frontend/dist` when built.

## WebSocket `/ws`

Server → client events are `{type, payload, ts, seq}`. Subscribe to `ctx.bus`.

Types: `hello`, `session.created|updated|deleted`, `message.created`,
`message.delta` `{run_id, session_id, message_id, delta, channel:"text"|"thinking"}`,
`message.completed`, `run.started`, `run.state` `{run_id, state}`,
`run.tool` `{run_id, tool, status:"running"|"ok"|"error", input?, output?}`,
`run.completed` `{run_id, status, usage}`, `project.*`, `task.*`,
`automation.*`, `automation.run` `{automation_id, run_id, state, output?}`,
`integration.updated` `{servers: [...]}`, `memory.updated`,
`notification.created`, `usage.updated`,
`settings.updated`, `subagent.started|completed`, `approval.required`.

Client → server: `{type:"chat.send", payload:{session_id,text,effort,project_id}}`,
`{type:"run.cancel", payload:{run_id}}`, `{type:"ping"}`. Publishing helper
`bus.publish(type, payload)`; all WS clients receive (single-user app).

## DB tables (see db.py SCHEMA)

`sessions, messages, projects, tasks, runs, automations, automation_runs,
usage_events, settings, secrets, notifications, skills, memory_fts, llm_cache,
audit_log, sessions_fts_idx, sessions_fts_meta`.

`sessions_fts_idx` (FTS5) indexes conversation search: one row per session
title plus one per message, kept in sync by triggers in `SCHEMA` (so every
write path indexes itself). Built once on boot for older databases
(`sessions_fts_meta.built`).

IDs are `prefix_` + `uuid4().hex[:12]` (`s_`, `m_`, `p_`, `t_`, `r_`, `a_`,
`sk_`, `n_`). Timestamps: `now_iso()` UTC. JSON columns stored as TEXT and
parsed by mappers.

## Agent runtime contract

`ctx.runtime.chat(session_id, text, effort="medium", project_id=None, run_id=None)`
streams events and returns final text; callers (REST/WS/CLI/Telegram) share it.
`ctx.runtime.execute_task(task_id, effort)` runs a task in the background via
`ctx.runs.start(kind, ref_id, runner, ...)`.

`tasks.run_status` is a task *lifecycle* marker (`models.TaskRunStatus`), separate
from a run's `RunState`: `executing` while the run is going, then finalised to
`done` (no error), `blocked` (error, no output) or `in_progress` (error with
partial output, or an interruption). It is written only by
`projects.set_task_run` / `projects.complete_task_run` /
`projects.interrupt_task_run` (which drops the write-through cache so a GET
never returns the pre-update row) and translated in the UI through
`dash:runs.state.<value>` — add a locale key whenever a new value is introduced.
A task must never stay stuck in `executing`: `projects.reconcile_stale_runs`
runs on boot and every scheduler tick and finalises markers whose run is
terminal or has no owner in this process (age-guarded), and the client Stop
button calls the interrupt endpoint.

Effort levels: `low | medium | high | xhigh` (UI: Extra High). Model router maps
each level through settings slots `economical|main|complex|subagent`, with
`provider:model` strings (e.g. `anthropic:claude-opus-5-5`).

Tools (`agent/tools.py`) are declared with a JSON schema, handler, and flags
(`dangerous`, `contexts`, `permission`). Handlers receive `(args, tool_ctx)`.
Tool context carries `ctx`, `session_id`, `run_id`, `project_id`, `effort`.

## Frontend contract

- `src/lib/types.ts` mirrors API JSON. `src/lib/api.ts` fetch wrapper.
- `src/lib/ws.ts` reconnecting WS with typed events; `src/store/app.ts` Zustand
  store: sessions, messages, projects, tasks, automations, runs, notifications,
  settings, connection state; actions hydrate from REST and reconcile WS events.
- `src/i18n/` i18n hook + `locales/<lang>/<namespace>.json` (pt, en, es, fr, zh).
  Namespaces owned: `common` (foundation), `chat` (chat module), `dash`
  (dashboard module).
- Design tokens in `src/styles/theme.css` via CSS variables; themes
  `aya` (default dark), `dawn` (light), `noir`, `aurora`. Accent gradient
  `--accent-1/--accent-2`. GSAP animations respect `prefers-reduced-motion`.
- Layout: liquid-glass vertical dock (left, desktop) with Chat, Visão geral,
  Pendências, Projetos, Automações, Contabilidade, Second Brain; utility cluster
  top-right (split view, language, theme, notifications, settings). Single screen
  shows the dock's selection. Split view shows **two freely chosen sections**
  side by side (any combination, either side can be Chat or a workspace pane;
  each side has its own picker, `SplitPane` is resizable and persists its ratio).
  The dock is customizable in Settings → Dock (`settings.dock.hidden`): a hidden
  section leaves the dock only — every screen stays reachable (dock editor,
  mobile "Mais" sheet, split pickers). Mobile (<900px): floating glass bottom bar with up to
  five visible destinations — with five chosen sections the bar is full and has
  no "Mais" button (the fifth slot is a real section, never an overflow control);
  "Mais" appears only when a sixth has to live behind it. Pendências is a four-column kanban (Pra fazer / Fazendo /
  Precisa de você / Pronto) mapped onto `tasks.status` (`todo` / `in_progress` /
  `blocked` / `done`) with drag-and-drop plus a keyboard/tap fallback; Visão
  geral is the consolidated dashboard.
  Glass material lives in `base.css` (`.glass`, `.glass-control`, `.glass-tip`)
  with per-theme tokens `--glass-*` in `theme.css`.

## Rules

- No invented/mocked functionality in the product path. The `mock` LLM provider
  exists only for tests/dev and is labeled as such.
- Never log or return secret values. Secrets live in `secrets` (Fernet).
- Filesystem tools are rooted at configured workspaces; reject path escapes.
- Everything user-visible is persisted before it is emitted, so a reconnect can
  rebuild state from REST without the LLM.
