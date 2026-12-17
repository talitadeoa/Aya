// Typed fetch wrapper. All paths are relative to the backend origin; in dev,
// Vite proxies /api and /ws to the Python server.

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown) {
    const text = typeof detail === 'string' ? detail : JSON.stringify(detail)
    super(text || `HTTP ${status}`)
    this.status = status
    this.detail = detail
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    let detail: unknown = res.statusText
    try {
      const body = await res.json()
      detail = body.detail ?? body
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  const type = res.headers.get('content-type') || ''
  if (!type.includes('application/json')) return (await res.text()) as unknown as T
  return (await res.json()) as T
}

const get = <T>(path: string) => request<T>(path)
const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
const patch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
const put = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'PUT', body: JSON.stringify(body) })
const del = <T>(path: string) => request<T>(path, { method: 'DELETE' })

import type {
  Automation,
  AutomationRun,
  BackupExport,
  BackupPreview,
  Catalog,
  Dream,
  Integration,
  MemoryCategory,
  MemoryHit,
  MemoryNote,
  Message,
  Notification,
  OnboardingStatus,
  Project,
  ProviderModels,
  ProviderSet,
  Run,
  Session,
  SessionSearchHit,
  SettingsPayload,
  Skill,
  SubagentInfo,
  Task,
  TaskThread,
  TaskTrace,
  TelegramStatus,
  UsageSummary,
  VoiceConfig,
} from './types'

export const api = {
  health: () => get<{ ok: boolean; version: string }>('/health'),

  onboarding: {
    status: () => get<OnboardingStatus>('/onboarding'),
    verify: (body: { provider: string; model: string; api_key: string }) =>
      post<{ ok: boolean; message: string }>('/onboarding/verify', body),
    complete: (body: {
      user_name: string
      provider: string
      model: string
      api_key?: string
      language?: string
      theme?: string
      effort?: string
      skip_verification?: boolean
    }) => post<{ ok: boolean; session_id: string }>('/onboarding/complete', body),
  },

  sessions: {
    list: (includeArchived = false) =>
      get<Session[]>(`/sessions${includeArchived ? '?include_archived=true' : ''}`),
    create: (body: { title?: string; project_id?: string | null; language?: string } = {}) =>
      post<Session>('/sessions', body),
    get: (id: string) => get<Session>(`/sessions/${id}`),
    update: (id: string, body: Partial<Pick<Session, 'title' | 'project_id' | 'language' | 'archived'>>) =>
      patch<Session>(`/sessions/${id}`, body),
    remove: (id: string) => del<{ ok: boolean }>(`/sessions/${id}`),
    messages: (id: string, limit?: number) =>
      get<Message[]>(`/sessions/${id}/messages${limit ? `?limit=${limit}` : ''}`),
    search: (query: string, limit = 12) =>
      post<SessionSearchHit[]>('/sessions/search', { query, limit }),
  },

  projects: {
    list: () => get<Project[]>('/projects'),
    create: (body: Partial<Project> & { name: string }) => post<Project>('/projects', body),
    update: (id: string, body: Partial<Project>) => patch<Project>(`/projects/${id}`, body),
    remove: (id: string) => del<{ ok: boolean }>(`/projects/${id}`),
  },

  tasks: {
    list: (projectId?: string) =>
      get<Task[]>(`/tasks${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`),
    create: (projectId: string | null, body: Partial<Task> & { title: string }) =>
      projectId
        ? post<Task>(`/projects/${projectId}/tasks`, body)
        : post<Task>('/tasks', { ...body, project_id: null }),
    update: (id: string, body: Partial<Task>) => patch<Task>(`/tasks/${id}`, body),
    remove: (id: string) => del<{ ok: boolean }>(`/tasks/${id}`),
    run: (id: string, effort?: string) =>
      post<{ run_id: string; state: string; thread_session_id?: string }>(
        `/tasks/${id}/run`,
        effort ? { effort } : {},
      ),
    /** Stops a live run and clears the task's `executing` marker. */
    interrupt: (id: string) =>
      post<{ ok: boolean; cancelled: boolean; run_id: string | null; run_status: string | null }>(
        `/tasks/${id}/interrupt`,
      ),
    /** Change effort, including on a live run (applies on its next step). */
    setEffort: (id: string, effort: string) =>
      post<{ ok: boolean; effort: string; run_id: string | null; applied: boolean; run_status: string | null }>(
        `/tasks/${id}/effort`,
        { effort },
      ),
    /** Persisted trace of the latest run: plan, tool calls and reasoning. */
    trace: (id: string) => get<TaskTrace>(`/tasks/${id}/trace`),
    thread: (id: string) => get<TaskThread>(`/tasks/${id}/thread`),
    message: (id: string, text: string, effort?: string) =>
      post<{ run_id: string; session_id: string }>(`/tasks/${id}/message`, { text, effort }),
  },

  runs: {
    list: (active = false) => get<Run[]>(`/runs${active ? '?active=true' : ''}`),
    get: (id: string) => get<Run>(`/runs/${id}`),
    cancel: (id: string) => post<{ cancelled: boolean }>(`/runs/${id}/cancel`),
    /** Continue an interrupted run from where it stopped. Returns a NEW run. */
    resume: (id: string, text?: string) =>
      post<{ run_id: string; session_id: string | null; resumed_from: string }>(
        `/runs/${id}/resume`,
        text ? { text } : {},
      ),
  },

  automations: {
    list: () => get<Automation[]>('/automations'),
    create: (body: Partial<Automation> & { name: string; kind: string }) =>
      post<Automation>('/automations', body),
    update: (id: string, body: Partial<Automation>) => patch<Automation>(`/automations/${id}`, body),
    remove: (id: string) => del<{ ok: boolean }>(`/automations/${id}`),
    run: (id: string) => post<AutomationRun>(`/automations/${id}/run`),
    runs: (id: string) => get<AutomationRun[]>(`/automations/${id}/runs`),
    /** Cron occurrences (ISO timestamps) inside [start, end]. */
    occurrences: (id: string, start: string, end: string) =>
      get<string[]>(
        `/automations/${id}/occurrences?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`,
      ),
  },

  backup: {
    export: (includeSecrets = false, destination = '') =>
      post<BackupExport>('/backup/export', { include_secrets: includeSecrets, destination }),
    inspect: (path: string) => post<BackupPreview>('/backup/inspect', { path }),
    /** Uploads a chosen archive and returns its preview (server-side path). */
    upload: async (file: File) => {
      const form = new FormData()
      form.append('file', file, file.name)
      const res = await fetch('/api/backup/upload', { method: 'POST', body: form })
      if (!res.ok) throw new ApiError(res.status, await res.text())
      return (await res.json()) as BackupPreview
    },
    restore: (path: string) =>
      post<{ ok: boolean; rollback: string | null }>('/backup/restore', { path }),
  },

  integrations: {
    list: () => get<Integration[]>('/integrations'),
    /** `connect` also starts the server so `status` comes back real. */
    upsert: (body: Partial<Integration> & { name: string; env?: Record<string, string>; connect?: boolean }) =>
      post<Integration>('/integrations', body),
    remove: (id: string) => del<{ ok: boolean }>(`/integrations/${id}`),
    toggle: (id: string, enabled: boolean) =>
      post<{ ok: boolean }>(`/integrations/${id}/toggle`, { enabled }),
    test: (id: string) => post<{ status: string; tools: string[] }>(`/integrations/${id}/test`),
    disconnect: (id: string) => post<{ ok: boolean }>(`/integrations/${id}/disconnect`),
  },

  memory: {
    tree: () => get<MemoryCategory[]>('/memory/tree'),
    file: (path: string) => get<MemoryNote>(`/memory/file?path=${encodeURIComponent(path)}`),
    write: (body: { path: string; content: string; title?: string }) =>
      put<{ path: string; title: string }>('/memory/file', body),
    remove: (path: string) => del<{ ok: boolean }>(`/memory/file?path=${encodeURIComponent(path)}`),
    search: (query: string, limit = 20) => post<MemoryHit[]>('/memory/search', { query, limit }),
    dreams: () => get<Dream[]>('/memory/dreams'),
    dream: () => post<{ status: string; path?: string }>('/memory/dream'),
  },

  skills: {
    list: () => get<Skill[]>('/skills'),
    create: (body: { name: string; description: string; instructions: string }) =>
      post<Skill>('/skills', body),
    setEnabled: (id: string, enabled: boolean) => patch<Skill>(`/skills/${id}`, { enabled }),
    docs: (name: string) => get<{ name: string; content: string }>(`/skills/${name}/docs`),
  },

  settings: {
    get: () => get<SettingsPayload>('/settings'),
    patch: (body: Record<string, unknown>) => patch<{ settings: SettingsPayload['settings'] }>('/settings', body),
    setSecret: (name: string, value: string) =>
      put<{ ok: boolean; secrets: SettingsPayload['secrets'] }>(`/settings/secrets/${name}`, { value }),
    deleteSecret: (name: string) =>
      del<{ ok: boolean; secrets: SettingsPayload['secrets'] }>(`/settings/secrets/${name}`),
    catalog: () => get<Catalog>('/settings/catalog'),
  },

  providers: {
    list: () => get<ProviderSet>('/providers'),
    add: (provider: string) => post<ProviderSet & { ok: boolean }>('/providers', { provider }),
    remove: (name: string) =>
      del<ProviderSet & { ok: boolean; moved_slots: Record<string, string> }>(`/providers/${name}`),
    models: (name: string, refresh = false) =>
      get<ProviderModels>(`/providers/${name}/models${refresh ? '?refresh=true' : ''}`),
  },

  usage: {
    summary: (days = 30) => get<UsageSummary>(`/usage/summary?days=${days}`),
  },

  notifications: {
    list: (unread = false) => get<Notification[]>(`/notifications${unread ? '?unread=true' : ''}`),
    read: (id: string) => post<{ ok: boolean }>(`/notifications/${id}/read`),
    readAll: () => post<{ ok: boolean }>('/notifications/read-all'),
    chat: (id: string) =>
      post<{ session_id: string; session: Session }>(`/notifications/${id}/chat`),
  },

  voice: {
    config: () => get<VoiceConfig>('/voice/config'),
    stt: async (blob: Blob, filename = 'audio.webm') => {
      const form = new FormData()
      form.append('file', blob, filename)
      const res = await fetch('/api/voice/stt', { method: 'POST', body: form })
      if (!res.ok) throw new ApiError(res.status, await res.text())
      return (await res.json()) as { text: string; provider: string }
    },
    tts: async (text: string, voice?: string): Promise<Blob> => {
      const res = await fetch('/api/voice/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, voice }),
      })
      if (!res.ok) throw new ApiError(res.status, await res.text())
      return await res.blob()
    },
  },

  telegram: {
    status: () => get<TelegramStatus>('/telegram/status'),
    start: () => post<TelegramStatus>('/telegram/start'),
    stop: () => post<TelegramStatus>('/telegram/stop'),
    detect: (timeout_s?: number) => post<TelegramStatus>('/telegram/detect', { timeout_s }),
  },

  translate: (text: string, target: string) =>
    post<{ translation: string; target: string }>('/translate', { text, target }),

  subagents: () => get<SubagentInfo[]>('/agent/subagents'),
}
