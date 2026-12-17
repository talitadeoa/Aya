// Mirrors backend/aya/models.py. Keep field names identical to the API JSON.

export type Effort = 'low' | 'medium' | 'high' | 'xhigh'
export type TaskStatus = 'todo' | 'in_progress' | 'done' | 'blocked' | 'cancelled'
export type ProjectStatus = 'active' | 'paused' | 'done' | 'archived'
export type RunState =
  | 'queued'
  | 'planning'
  | 'executing'
  | 'validating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  // Terminal but RESUMABLE: the run stopped on a budget/loop brake and can
  // continue from its persisted history (api.runs.resume).
  | 'interrupted'

/** `tasks.run_status` lifecycle (backend models.TaskRunStatus), not a RunState.
 *  Translated via `dash:runs.state.<value>`. */
export type TaskRunStatus = 'executing' | 'done' | 'blocked' | 'in_progress'

export interface Session {
  id: string
  title: string
  project_id: string | null
  language: string
  archived: number
  created_at: string
  updated_at: string
  last_message_at: string | null
  message_count: number
}

export interface Message {
  id: string
  session_id: string
  role: 'user' | 'assistant' | 'system' | 'tool'
  content: string
  translated: string | null
  lang: string | null
  run_id: string | null
  meta: Record<string, unknown>
  created_at: string
}

/** One full-text hit over a conversation: a message, or a whole session title. */
export interface SessionSearchHit {
  session_id: string
  session_title: string
  message_id: string
  role: string
  excerpt: string
  created_at: string | null
  score: number
}

export interface Project {
  id: string
  name: string
  description: string
  category: string
  status: ProjectStatus
  goals: string[]
  repo_url: string | null
  local_path: string | null
  github_sync: number
  color: string | null
  created_at: string
  updated_at: string
  progress?: { total: number; done: number }
}

export interface Task {
  id: string
  project_id: string | null
  parent_id: string | null
  title: string
  description: string
  status: TaskStatus
  priority: number
  effort: Effort
  depends_on: string[]
  milestone: string | null
  position: number
  /** ISO timestamp: when the task is due (null = no deadline). */
  due_at: string | null
  run_status: TaskRunStatus | null
  last_run_at: string | null
  created_at: string
  updated_at: string
}

export interface Run {
  id: string
  kind: 'chat' | 'task' | 'automation' | 'dream' | 'claude'
  ref_id: string | null
  session_id: string | null
  state: RunState
  effort: Effort
  model: string | null
  steps: number
  error: string | null
  usage: Record<string, number>
  result: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
}

export interface Automation {
  id: string
  name: string
  description: string
  kind: 'schedule' | 'watch' | 'prompt'
  trigger: Record<string, unknown>
  action: Record<string, unknown>
  enabled: number
  last_run_at: string | null
  next_run_at: string | null
  last_status: string | null
  /** Cron occurrences inside the requested window (ISO), from the API. */
  occurrences?: string[]
  created_at: string
  updated_at: string
}

export interface AutomationRun {
  id: string
  automation_id: string
  state: string
  output: string
  run_id: string | null
  created_at: string
  finished_at: string | null
}

/** An MCP server as returned by `/api/integrations` (never carries secrets). */
export interface Integration {
  id: string
  name: string
  transport: 'stdio' | 'http'
  command: string
  args: string[]
  url: string
  enabled: boolean
  autoload: boolean
  allow_tools: string[]
  disabled_tools: string[]
  status: 'unknown' | 'connecting' | 'ready' | 'error' | 'disabled'
  error: string | null
  has_env: boolean
}

/** Result of a backup export (manifest + where it landed). */
export interface BackupExport {
  name: string
  path: string
  bytes: number
  created_at: string
  secrets: boolean
  counts: Record<string, number>
  sessions: number
  messages: number
  automations: number
  notes: number
  skills: number
}

/** What a backup archive contains, read without touching this install. */
export interface BackupPreview {
  archive: string
  bytes: number
  format: string
  version: number
  created_at: string | null
  secrets: boolean
  counts: Record<string, number>
  sessions: number
  messages: number
  automations: number
  notes: number
  skills: number
}
export interface Skill {
  id: string
  name: string
  description: string
  version: string
  enabled: number
  path: string
  tools: string[]
  permissions: string[]
  created_at: string
  updated_at: string
}

export interface Notification {
  id: string
  title: string
  body: string
  level: 'info' | 'success' | 'warning' | 'error'
  source: string
  read: number
  session_id?: string | null
  created_at: string
}

export interface UsageTotals {
  cost: number
  input_tokens: number
  output_tokens: number
  cache_read: number
  cache_write: number
  calls: number
}

export interface UsageSummary {
  days: number
  totals: UsageTotals
  by_model: Array<{
    provider: string
    model: string
    calls: number
    input_tokens: number
    output_tokens: number
    cost: number
  }>
  by_day: Array<{ day: string; cost: number; tokens: number; calls: number }>
  by_kind: Array<{ kind: string; calls: number; cost: number }>
  deterministic: { automation_runs: number; agent_runs: number }
}

export interface MemoryNote {
  path: string
  title: string
  content: string
  meta: Record<string, string>
  updated_at: string | null
}

export interface MemoryCategory {
  category: string
  count: number
  notes: Array<{ path: string; title: string; updated_at: string | null }>
}

export interface MemoryHit {
  path: string
  title: string
  category: string
  score: number
  excerpt: string
}

export interface Dream {
  path: string
  title: string
  date: string
  content: string
}

export interface VoiceConfig {
  silence_end_s: number
  silence_exit_s: number
  stt_provider: string | null
  tts_provider: string | null
  stt_available: string[]
  tts_available: string[]
  voice: string
  rate: number
  server_available: boolean
  /** The server transcribes on-device (faster-whisper), no key needed. */
  local_stt: boolean
  /** The server speaks with macOS `say`, no key needed. */
  local_tts: boolean
  /** Which faster-whisper size the local STT runs. */
  local_stt_model: string
  browser_fallback: boolean
}

export interface SettingsState {
  user_name: string
  language: string
  theme: string
  models: { economical: string; main: string; complex: string; subagent: string; classifier: string }
  provider_base_urls: Record<string, string>
  /** Providers the user added (or connected during onboarding). */
  providers_added: string[]
  default_effort: Effort
  chat_max_tokens: number
  agent_max_tokens: number
  server_fallbacks: boolean
  proactivity: {
    enabled: boolean
    min_interval_min: number
    max_per_day: number
    quiet_start: string
    quiet_end: string
    channels: string[]
  }
  dreaming: { enabled: boolean; time: string; max_input_chars: number }
  voice: {
    silence_end_s: number
    silence_exit_s: number
    stt_provider: string
    tts_provider: string
    voice: string
    language: string
    rate: number
    stt_model: string
  }
  memory: { enabled: boolean; recall_limit: number; context_chars: number }
  telegram: { allowed_user_ids: number[]; reply_with_voice: boolean }
  automations: { tick_seconds: number }
  workspaces: { default_dir: string }
  checkpoints: { enabled: boolean; max_per_day: number }
  /** Dock customization: sections the user hid from the navigation. */
  dock: { hidden: string[] }
  onboarding?: {
    complete: boolean
    step: string
    provider?: string
    model?: string
    completed_at?: string
  }
}

export interface ProviderInfo {
  label: string
  models: Array<{ id: string; label: string; tier: string }>
  secret: string | null
  docs: string
  local?: boolean
  fallback_model?: string
  /** Static catalog is empty: the live list is the only source. */
  allow_custom_model?: boolean
}

/** One model offered by the selected provider (live `/models` or fallback). */
export interface ModelOption {
  id: string
  label: string
  tier?: string
  /** chat | image | video | audio | embedding — only chat fits a router slot. */
  kind: string
}

export interface ProviderModels {
  provider: string
  models: ModelOption[]
  /** "live" = fetched from the account; "catalog" = static fallback. */
  source: 'live' | 'catalog' | 'unknown'
  configured?: boolean
  error?: string
}

export interface ProviderStatusEntry {
  configured: boolean
  added: boolean
  local: boolean
  secret: string | null
}

export interface ProviderSet {
  providers: string[]
  status: Record<string, ProviderStatusEntry>
}

export interface AvailableProvider {
  key: string
  label: string
  docs: string
  local: boolean
}

export interface Catalog {
  providers: Record<string, ProviderInfo>
  available?: AvailableProvider[]
  efforts: Effort[]
  languages: string[]
  themes: string[]
  agent_kinds: string[]
}

export interface SettingsPayload {
  settings: SettingsState
  secrets: Record<string, { set: boolean; updated_at: string }>
  providers: Record<string, ProviderStatusEntry>
}

export interface OnboardingStatus {
  complete: boolean
  step: string
  user_name: string | null
  language: string
  theme: string
  providers_ready: string[]
  has_any_provider: boolean
}

export interface TelegramSender {
  user_id: string
  username: string
  name: string
  chat_id: string
  chat_type: string
  chat_title: string
  seen_at: string
  authorized: boolean
}

export interface TelegramStatus {
  configured: boolean
  running: boolean
  bot: string | null
  allowed_user_ids: Array<number | string>
  seen: TelegramSender[]
}

export interface SubagentInfo {
  key: string
  title: string
  tools: string[]
  steps: number
}

/** Every WS frame: `type` plus a payload; ordering by `seq`. */
export interface WsEvent {
  type: string
  payload: Record<string, any>
  seq: number
  ts: number
}

export interface ToolActivity {
  id: string
  runId: string
  tool: string
  status: 'running' | 'ok' | 'error'
  input?: Record<string, unknown>
  output?: string
  at: number
}

export interface PlanStep {
  title: string
  status: 'pending' | 'running' | 'done' | 'failed'
}

export interface PlanState {
  runId: string
  summary: string
  steps: PlanStep[]
}

export interface ClaudeHost {
  id: string
  name: string
  transport: 'local' | 'ssh'
  ssh_alias: string
  cwd: string
  claude_bin: string
  permission_mode: string
  allowed_tools: string[]
  model: string
  effort: string
  max_budget_usd: number
  timeout_s: number
  enabled: boolean
  local: boolean
  available?: boolean
}

export interface LiveRun {
  runId: string
  sessionId: string | null
  kind: Run['kind']
  state: RunState
  effort: Effort
  model: string | null
  startedAt: number
  text: string
  thinking: string
  tools: ToolActivity[]
  plan: PlanState | null
  error: string | null
  taskId?: string | null
}

export interface TaskThread {
  task_id: string
  session_id: string | null
  messages: Message[]
  runs: Run[]
  active_run: Run | null
  run_status: TaskRunStatus | null
  status: TaskStatus
}

/** One entry of a task's live trace: a model turn, a tool call, or reasoning. */
export interface TraceTool {
  name: string
  input: Record<string, unknown>
  result?: string
  error?: boolean
}

export interface TaskTrace {
  task_id: string
  run: Run | null
  steps: Array<{ role: string; text: string }>
  tools: TraceTool[]
  thinking: string
  text: string
}
