// Global store. Hydrates from REST; reconciles live WS events; never required
// for rendering persisted state (the backend is the source of truth).

import { create } from 'zustand'
import { api } from '../lib/api'
import { ws } from '../lib/ws'
import type {
  Automation,
  Dream,
  Integration,
  LiveRun,
  MemoryCategory,
  Message,
  Notification,
  OnboardingStatus,
  Project,
  Run,
  Session,
  SettingsState,
  Skill,
  Task,
  UsageSummary,
  WsEvent,
} from '../lib/types'

export type ThemeName = 'aya' | 'dawn' | 'noir' | 'aurora'
export type Lang = 'pt' | 'en' | 'es' | 'fr' | 'zh'
/** Primary destinations: any of them can own either side of a split view. */
export type NavSection = 'chat' | 'pending' | 'overview' | 'projects' | 'automations' | 'usage' | 'memory'

/** Sections the user is offered in the Dock settings (order = dock order). */
export const DOCK_SECTIONS: NavSection[] = [
  'chat',
  'overview',
  'pending',
  'projects',
  'automations',
  'usage',
  'memory',
]

/** A section that may be shown in a dashboard pane. */
export type WorkspacePane = Exclude<NavSection, 'chat'> | 'notifications' | 'skills'

const RUN_STATES: LiveRun['state'][] = [
  'queued',
  'planning',
  'executing',
  'validating',
  'completed',
  'failed',
  'cancelled',
]

interface AppState {
  // connection / bootstrap
  booted: boolean
  connection: 'connecting' | 'open' | 'closed'
  bootError: string | null
  onboarding: OnboardingStatus | null

  // domain
  sessions: Session[]
  activeSessionId: string | null
  messages: Record<string, Message[]>
  projects: Project[]
  tasks: Task[]
  automations: Automation[]
  integrations: Integration[]
  /** Live run state per automation id, from `automation.run` WS events. */
  automationRuns: Record<string, { run_id: string; state: string; at: number }>
  skills: Skill[]
  notifications: Notification[]
  usage: UsageSummary | null
  memoryTree: MemoryCategory[]
  dreams: Dream[]
  settings: SettingsState | null
  liveRuns: Record<string, LiveRun>

  // ui
  lang: Lang
  theme: ThemeName
  /** Dashboard pane shown in the workspace (`pending | overview | projects | … | notifications`). */
  rightPane: string
  /** Primary destination shown outside split view (`chat` or a workspace pane). */
  navSection: NavSection
  /** Desktop split view: two freely chosen sections side by side. */
  splitMode: boolean
  /** Which section each side of the split shows; either can be `chat`. */
  splitLeft: NavSection
  splitRight: NavSection
  /** A pane opened in a modal full screen (notifications / skills). */
  overlayPane: string | null
  /** Dock sections the user hid in Settings (dock only — everything stays reachable). */
  dockHidden: NavSection[]
  settingsOpen: boolean
  /** Settings tab to preselect when the panel opens (e.g. 'integrations' after a chat action). */
  settingsTab: string | null
  mobileTab: 'chat' | 'dashboard'
  archivedOpen: boolean
  /** A message the chat should scroll to and flash once its session is loaded. */
  focusMessageId: string | null
  boot: () => Promise<void>
  completeOnboarding: (sessionId: string) => Promise<void>
  refreshAll: () => Promise<void>
  reloadSettings: () => Promise<void>
  setLang: (lang: Lang) => void
  setTheme: (theme: ThemeName) => void
  setRightPane: (pane: string) => void
  goNav: (section: NavSection) => void
  setSplitMode: (on: boolean) => void
  toggleSplitMode: () => void
  /** Put `section` on one side of the split (`right` by default). */
  setSplitSide: (side: 'left' | 'right', section: NavSection) => void
  /** Swap both sides of the split view. */
  swapSplitSides: () => void
  /** Dock customization: hide/show a section, persisted in settings. */
  toggleDockSection: (section: NavSection) => Promise<void>
  reloadDockPrefs: () => void
  /** Open a pane that is not a dock destination (notifications, skills) in a sheet. */
  openOverlayPane: (pane: string | null) => void
  /** Composer draft, kept in the store so switching panes/split never drops it. */
  chatDraft: string
  setChatDraft: (text: string) => void
  setSettingsOpen: (open: boolean) => void
  openSettings: (tab?: string) => void
  setMobileTab: (tab: 'chat' | 'dashboard') => void
  setFocusMessage: (messageId: string | null) => void

  selectSession: (id: string) => Promise<void>
  openMessage: (sessionId: string, messageId: string) => Promise<void>
  createSession: (title?: string) => Promise<Session | null>
  renameSession: (id: string, title: string) => Promise<void>
  archiveSession: (id: string, archived: boolean) => Promise<void>
  deleteSession: (id: string) => Promise<void>

  /** Sends a chat turn; resolves with the pending run id that `run.started` will confirm. */
  sendChat: (text: string, opts?: { effort?: string; projectId?: string | null }) => Promise<string | null>
  stopRun: (runId: string) => Promise<void>
  resumeRun: (runId: string, text?: string) => Promise<void>

  createProject: (body: Partial<Project> & { name: string }) => Promise<void>
  updateProject: (id: string, body: Partial<Project>) => Promise<void>
  deleteProject: (id: string) => Promise<void>
  createTask: (projectId: string | null, body: Partial<Task> & { title: string }) => Promise<void>
  updateTask: (id: string, body: Partial<Task>) => Promise<void>
  deleteTask: (id: string) => Promise<void>
  runTask: (id: string, effort?: string) => Promise<void>

  refreshAutomations: () => Promise<void>
  refreshIntegrations: () => Promise<void>
  refreshMemory: () => Promise<void>
  refreshUsage: () => Promise<void>

  markNotificationRead: (id: string) => Promise<void>
  markAllNotificationsRead: () => Promise<void>
  openNotificationChat: (id: string) => Promise<void>
  refreshTasks: () => Promise<void>
  refreshProjects: () => Promise<void>

  /** Applies one WS event. Exported for tests. */
  applyEvent: (event: WsEvent) => void
}

let wsBound = false

/** Dock sections hidden in settings (`settings.dock.hidden`), sanitized. */
function readDockHidden(settings: { dock?: { hidden?: unknown } } | null | undefined): NavSection[] {
  const raw = settings?.dock?.hidden
  if (!Array.isArray(raw)) return []
  return raw.filter((entry): entry is NavSection =>
    DOCK_SECTIONS.includes(entry as NavSection),
  )
}

export const useApp = create<AppState>((set, get) => ({
  booted: false,
  connection: 'connecting',
  bootError: null,
  onboarding: null,

  sessions: [],
  activeSessionId: null,
  messages: {},
  projects: [],
  tasks: [],
  automations: [],
  integrations: [],
  automationRuns: {},
  skills: [],
  notifications: [],
  usage: null,
  memoryTree: [],
  dreams: [],
  settings: null,
  liveRuns: {},

  lang: 'pt',
  theme: 'aya',
  rightPane: 'overview',
  navSection: 'chat',
  splitMode: false,
  splitLeft: 'chat',
  splitRight: 'overview',
  overlayPane: null,
  dockHidden: [],
  settingsOpen: false,
  settingsTab: null,
  mobileTab: 'chat',
  archivedOpen: false,
  focusMessageId: null,
  chatDraft: '',

  boot: async () => {
    try {
      const onboarding = await api.onboarding.status()
      const settingsPayload = await api.settings.get().catch(() => null)
      const lang = (settingsPayload?.settings.language as Lang) || onboarding.language || 'pt'
      const theme = (settingsPayload?.settings.theme as ThemeName) || onboarding.theme || 'aya'
      document.documentElement.dataset.theme = theme
      document.documentElement.lang = lang
      set({
        onboarding,
        settings: settingsPayload?.settings || null,
        lang: lang as Lang,
        theme: theme as ThemeName,
        dockHidden: readDockHidden(settingsPayload?.settings),
        booted: true,
      })
      if (!onboarding.complete) {
        // Onboarding screen owns the flow; the rest hydrates after it completes.
        return
      }
      await get().refreshAll()
      if (!wsBound) {
        wsBound = true
        ws.subscribe((event) => get().applyEvent(event))
        ws.onStatus((status) => set({ connection: status }))
      }
      ws.connect()
      const sessions = get().sessions
      if (sessions.length) await get().selectSession(sessions[0].id)
    } catch (error) {
      set({ booted: true, bootError: error instanceof Error ? error.message : String(error) })
    }
  },

  completeOnboarding: async (sessionId) => {
    await get().refreshAll()
    set({ onboarding: { ...(get().onboarding as OnboardingStatus), complete: true } })
    if (!wsBound) {
      wsBound = true
      ws.subscribe((event) => get().applyEvent(event))
      ws.onStatus((status) => set({ connection: status }))
    }
    ws.connect()
    await get().selectSession(sessionId)
    void get().reloadSettings()
  },

  refreshAll: async () => {
    const [sessions, projects, tasks, automations, integrations, skills, notifications, usage, memoryTree, dreams] =
      await Promise.all([
        api.sessions.list().catch(() => []),
        api.projects.list().catch(() => []),
        api.tasks.list().catch(() => []),
        api.automations.list().catch(() => []),
        api.integrations.list().catch(() => []),
        api.skills.list().catch(() => []),
        api.notifications.list().catch(() => []),
        api.usage.summary(30).catch(() => null),
        api.memory.tree().catch(() => []),
        api.memory.dreams().catch(() => []),
      ])
    set({
      sessions,
      projects,
      tasks,
      automations,
      integrations,
      skills,
      notifications,
      usage,
      memoryTree,
      dreams,
      activeSessionId: get().activeSessionId ?? sessions[0]?.id ?? null,
    })
  },

  reloadSettings: async () => {
    const payload = await api.settings.get()
    set({ settings: payload.settings })
    const lang = (payload.settings.language as Lang) || 'pt'
    const theme = (payload.settings.theme as ThemeName) || 'aya'
    document.documentElement.dataset.theme = theme
    document.documentElement.lang = lang
    set({ lang, theme })
    get().reloadDockPrefs()
  },

  setLang: (lang) => {
    set({ lang })
    document.documentElement.lang = lang
    void api.settings.patch({ language: lang }).catch(() => {})
  },

  setTheme: (theme) => {
    set({ theme })
    document.documentElement.dataset.theme = theme
    void api.settings.patch({ theme }).catch(() => {})
  },

  setRightPane: (pane) => set({ rightPane: pane, overlayPane: null }),

  /** Navigate to a primary destination (dock / bottom bar). */
  goNav: (section) => {
    if (section === 'chat') {
      set({ navSection: 'chat', mobileTab: 'chat', overlayPane: null })
      return
    }
    set({ navSection: section, rightPane: section, mobileTab: 'dashboard', overlayPane: null })
    if (section === 'pending' || section === 'overview') void get().refreshTasks()
    if (section === 'projects') void get().refreshProjects()
    if (section === 'automations') void get().refreshAutomations()
    if (section === 'usage') void get().refreshUsage()
    if (section === 'memory') void get().refreshMemory()
  },

  setSplitMode: (on) => set({ splitMode: on }),
  toggleSplitMode: () => set((state) => ({ splitMode: !state.splitMode })),

  setSplitSide: (side, section) =>
    set(side === 'left' ? { splitLeft: section } : { splitRight: section }),

  swapSplitSides: () => set((state) => ({ splitLeft: state.splitRight, splitRight: state.splitLeft })),

  toggleDockSection: async (section) => {
    const current = get().dockHidden
    const next = current.includes(section)
      ? current.filter((entry) => entry !== section)
      : [...current, section]
    set({ dockHidden: next })
    // Persisted so the choice survives a reload (and any other client).
    await api.settings.patch({ dock: { hidden: next } }).catch(() => {})
  },

  reloadDockPrefs: () => set({ dockHidden: readDockHidden(get().settings) }),

  openOverlayPane: (pane) => set({ overlayPane: pane }),
  setChatDraft: (text) => set({ chatDraft: text }),

  setSettingsOpen: (open) => set({ settingsOpen: open, settingsTab: open ? get().settingsTab : null }),
  openSettings: (tab) => set({ settingsOpen: true, settingsTab: tab || null }),
  setMobileTab: (tab) => set({ mobileTab: tab }),
  setFocusMessage: (messageId) => set({ focusMessageId: messageId }),

  selectSession: async (id) => {
    // The draft belongs to the session it was typed in, so switching threads
    // never carries text into another conversation.
    set({ activeSessionId: id, focusMessageId: null, navSection: 'chat', chatDraft: '' })
    const messages = await api.sessions.messages(id).catch(() => [])
    set((state) => ({ messages: { ...state.messages, [id]: messages } }))
  },

  /** Open a session and land on one message (used by session search).
      `selectSession` clears the target, so it is set again afterwards; on
      desktop the chat has to own the screen for the message to exist. */
  openMessage: async (sessionId, messageId) => {
    set({ mobileTab: 'chat', navSection: 'chat' })
    await get().selectSession(sessionId)
    // A dot is still a layout change the browser has not painted yet; setting
    // the target on the next tick lets the chat render the new messages first.
    await new Promise((resolve) => window.setTimeout(resolve, 0))
    set({ focusMessageId: messageId })
  },

  createSession: async (title) => {
    const session = await api.sessions.create(title ? { title } : {})
    set((state) => ({
      sessions: [session, ...state.sessions.filter((s) => s.id !== session.id)],
      activeSessionId: session.id,
      messages: { ...state.messages, [session.id]: [] },
      mobileTab: 'chat',
      navSection: 'chat',
      splitMode: false,
      focusMessageId: null,
    }))
    return session
  },

  renameSession: async (id, title) => {
    await api.sessions.update(id, { title })
    set((state) => ({
      sessions: state.sessions.map((s) => (s.id === id ? { ...s, title } : s)),
    }))
  },

  archiveSession: async (id, archived) => {
    await api.sessions.update(id, { archived: archived ? 1 : 0 })
    set((state) => ({
      sessions: state.sessions.filter((s) => s.id !== id || !archived),
      activeSessionId:
        state.activeSessionId === id ? state.sessions.find((s) => s.id !== id)?.id ?? null : state.activeSessionId,
    }))
  },

  deleteSession: async (id) => {
    await api.sessions.remove(id)
    set((state) => ({
      sessions: state.sessions.filter((s) => s.id !== id),
      activeSessionId: state.activeSessionId === id ? null : state.activeSessionId,
    }))
  },

  sendChat: async (text, opts) => {
    let sessionId = get().activeSessionId
    if (!sessionId) {
      const session = await get().createSession()
      sessionId = session?.id ?? null
    }
    if (!sessionId) return null
    const runId = `pending_${Date.now()}`
    const nowIso = new Date().toISOString()
    const optimistic: Message = {
      id: runId,
      session_id: sessionId,
      role: 'user',
      content: text,
      translated: null,
      lang: null,
      run_id: runId,
      meta: {},
      created_at: nowIso,
    }
    set((state) => ({
      messages: { ...state.messages, [sessionId!]: [...(state.messages[sessionId!] || []), optimistic] },
    }))
    ws.send('chat.send', {
      session_id: sessionId,
      text,
      effort: opts?.effort ?? get().settings?.default_effort ?? 'medium',
      project_id: opts?.projectId ?? null,
    })
    return runId
  },

  stopRun: async (runId) => {
    await api.runs.cancel(runId).catch(() => {})
  },

  resumeRun: async (runId, text) => {
    try {
      await api.runs.resume(runId, text)
      // On success drop the dead card; the new run announces itself over the
      // socket as its own LiveRun. On failure (409: no longer interrupted)
      // the card stays, so no resumable state is lost.
      set((state) => {
        if (!state.liveRuns[runId]) return state
        const next = { ...state.liveRuns }
        delete next[runId]
        return { liveRuns: next }
      })
    } catch {
      /* not resumable anymore; leave the card as-is */
    }
  },

  createProject: async (body) => {
    const project = await api.projects.create(body)
    set((state) => ({ projects: [project, ...state.projects] }))
  },

  updateProject: async (id, body) => {
    const updated = await api.projects.update(id, body)
    set((state) => ({ projects: state.projects.map((p) => (p.id === id ? updated : p)) }))
  },

  deleteProject: async (id) => {
    await api.projects.remove(id)
    set((state) => ({
      projects: state.projects.filter((p) => p.id !== id),
      tasks: state.tasks.filter((t) => t.project_id !== id),
    }))
  },

  createTask: async (projectId, body) => {
    const task = await api.tasks.create(projectId, body)
    set((state) => ({ tasks: [...state.tasks.filter((t) => t.id !== task.id), task] }))
  },

  updateTask: async (id, body) => {
    const task = await api.tasks.update(id, body)
    set((state) => ({ tasks: state.tasks.map((t) => (t.id === id ? task : t)) }))
  },

  deleteTask: async (id) => {
    await api.tasks.remove(id)
    set((state) => ({ tasks: state.tasks.filter((t) => t.id !== id) }))
  },

  runTask: async (id, effort) => {
    await api.tasks.run(id, effort)
  },

  refreshAutomations: async () => {
    const automations = await api.automations.list()
    set({ automations })
  },

  refreshIntegrations: async () => {
    const integrations = await api.integrations.list().catch(() => [])
    set({ integrations })
  },

  refreshMemory: async () => {
    const [memoryTree, dreams] = await Promise.all([
      api.memory.tree().catch(() => []),
      api.memory.dreams().catch(() => []),
    ])
    set({ memoryTree, dreams })
  },

  refreshUsage: async () => {
    const usage = await api.usage.summary(30).catch(() => null)
    set({ usage })
  },

  markNotificationRead: async (id) => {
    await api.notifications.read(id)
    set((state) => ({
      notifications: state.notifications.map((n) => (n.id === id ? { ...n, read: 1 } : n)),
    }))
  },

  markAllNotificationsRead: async () => {
    await api.notifications.readAll()
    set((state) => ({ notifications: state.notifications.map((n) => ({ ...n, read: 1 })) }))
  },

  openNotificationChat: async (id) => {
    const { session } = await api.notifications.chat(id)
    set((state) => {
      const next: Partial<AppState> = {
        sessions: [session, ...state.sessions.filter((s) => s.id !== session.id)],
        notifications: state.notifications.map((n) =>
          n.id === id ? { ...n, read: 1, session_id: session.id } : n,
        ),
        overlayPane: null,
        mobileTab: 'chat',
      }
      // In split view the chat must own a side; otherwise the dock jump
      // (`navSection: 'chat'`) is enough.
      if (state.splitMode && state.splitLeft !== 'chat' && state.splitRight !== 'chat') {
        next.splitRight = 'chat'
      }
      return next
    })
    await get().selectSession(session.id)
  },

  refreshTasks: async () => {
    const tasks = await api.tasks.list().catch(() => [])
    set({ tasks })
  },

  refreshProjects: async () => {
    const projects = await api.projects.list().catch(() => [])
    set({ projects })
  },

  // ------------------------------------------------------------------ events
  applyEvent: (event) => {
    const { type, payload } = event
    switch (type) {
      case 'session.created': {
        set((state) =>
          state.sessions.some((s) => s.id === payload.id)
            ? state
            : { sessions: [payload as Session, ...state.sessions] },
        )
        break
      }
      case 'session.updated': {
        set((state) => ({
          sessions: state.sessions.map((s) => (s.id === payload.id ? { ...s, ...payload } : s)),
        }))
        break
      }
      case 'session.deleted': {
        set((state) => ({
          sessions: state.sessions.filter((s) => s.id !== payload.id),
          activeSessionId: state.activeSessionId === payload.id ? null : state.activeSessionId,
        }))
        break
      }
      case 'message.created': {
        const message = payload as Message
        set((state) => {
          const existing = state.messages[message.session_id] || []
          // Replace the optimistic copy for the same run, if present. Optimistic
          // messages carry a `pending_` run id, so match on role+content too.
          const deduped = existing.filter(
            (m) =>
              m.id !== message.id &&
              !(
                m.role === 'user' &&
                m.content === message.content &&
                (m.run_id === message.run_id || String(m.run_id || '').startsWith('pending_'))
              ),
          )
          return { messages: { ...state.messages, [message.session_id]: [...deduped, message] } }
        })
        break
      }
      case 'message.updated': {
        const message = payload as Message
        set((state) => {
          const existing = state.messages[message.session_id] || []
          return {
            messages: {
              ...state.messages,
              [message.session_id]: existing.map((m) => (m.id === message.id ? message : m)),
            },
          }
        })
        break
      }
      case 'run.started': {
        const runId: string = payload.run_id
        const sessionId: string | null = payload.session_id ?? null
        const kind = (payload.kind as LiveRun['kind']) || 'chat'
        set((state) => ({
          liveRuns: {
            ...state.liveRuns,
            [runId]: {
              runId,
              sessionId,
              kind,
              state: 'queued',
              effort: (payload.effort as LiveRun['effort']) || 'medium',
              model: payload.model ?? null,
              startedAt: Date.now(),
              text: '',
              thinking: '',
              tools: [],
              plan: null,
              error: null,
              taskId: payload.ref_id ?? null,
            },
          },
        }))
        break
      }
      case 'run.effort': {
        // Effort changed mid-run (task or chat): keep the live card in sync.
        const runId: string = payload.run_id
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: { ...live, effort: (payload.effort as LiveRun['effort']) || live.effort },
            },
          }
        })
        if (payload.task_id) void get().refreshTasks()
        break
      }
      case 'run.state': {
        const runId: string = payload.run_id
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: { ...live, state: payload.state as LiveRun['state'], error: payload.error ?? live.error },
            },
          }
        })
        break
      }
      case 'message.delta': {
        const runId: string = payload.run_id
        const channel = payload.channel === 'thinking' ? 'thinking' : 'text'
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: { ...live, [channel]: live[channel] + (payload.delta || '') },
            },
          }
        })
        break
      }
      case 'run.tool': {
        const runId: string = payload.run_id
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          const entries = [...live.tools]
          const key = `${payload.tool}:${payload.status === 'running' ? Date.now() : ''}`
          if (payload.status === 'running') {
            entries.push({
              id: key,
              runId,
              tool: payload.tool,
              status: 'running',
              input: payload.input,
              at: Date.now(),
            })
          } else {
            const idx = [...entries].reverse().findIndex((t) => t.tool === payload.tool && t.status === 'running')
            if (idx >= 0) {
              const realIdx = entries.length - 1 - idx
              entries[realIdx] = {
                ...entries[realIdx],
                status: payload.status,
                output: payload.output,
              }
            }
          }
          return { liveRuns: { ...state.liveRuns, [runId]: { ...live, tools: entries.slice(-12) } } }
        })
        break
      }
      case 'run.plan': {
        const runId: string = payload.run_id
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: {
                ...live,
                plan: { runId, summary: payload.summary || '', steps: payload.steps || [] },
              },
            },
          }
        })
        break
      }
      case 'run.completed': {
        const runId: string = payload.run_id
        const status = (payload.status as LiveRun['state']) || 'completed'
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: { ...live, state: status, error: payload.error ?? live.error },
            },
          }
        })
        if (status === 'interrupted') {
          // Keep the card: it carries the pause reason and the Resume button.
          // It is only replaced when the user resumes (or dismisses) it.
          break
        }
        // Drop the finished run shortly after so the bubble swaps to the
        // persisted assistant message.
        window.setTimeout(() => {
          set((state) => {
            const live = state.liveRuns[runId]
            if (!live) return state
            const next = { ...state.liveRuns }
            delete next[runId]
            return { liveRuns: next }
          })
        }, 1200)
        if (payload.kind === 'task') {
          void get().refreshTasks()
        }
        break
      }
      case 'subagent.started':
      case 'subagent.completed': {
        const runId: string = payload.parent_run_id || payload.run_id
        set((state) => {
          const live = state.liveRuns[runId]
          if (!live) return state
          const title = (payload.title as string) || 'subagent'
          const status = type === 'subagent.started' ? 'running' : 'ok'
          return {
            liveRuns: {
              ...state.liveRuns,
              [runId]: {
                ...live,
                tools: [
                  ...live.tools,
                  {
                    id: `${payload.run_id}:${type}`,
                    runId,
                    tool: `↳ ${title}`,
                    status: status as 'running' | 'ok',
                    at: Date.now(),
                  },
                ].slice(-12),
              },
            },
          }
        })
        break
      }
      case 'project.created':
      case 'project.updated': {
        void get().refreshProjects()
        break
      }
      case 'project.deleted': {
        set((state) => ({ projects: state.projects.filter((p) => p.id !== payload.id) }))
        break
      }
      case 'task.created':
      case 'task.updated': {
        // Task events can be sparse (e.g. run status); reconcile in the background.
        void get().refreshTasks()
        break
      }
      case 'task.deleted': {
        set((state) => ({ tasks: state.tasks.filter((t) => t.id !== payload.id) }))
        break
      }
      case 'automation.created':
      case 'automation.updated':
      case 'automation.deleted': {
        void get().refreshAutomations()
        break
      }
      case 'automation.run': {
        // Live execution state (e.g. a scheduled run while the pane is open).
        const autoId = payload.automation_id as string | undefined
        const state = payload.state as string | undefined
        if (autoId && state) {
          set((s) => ({
            automationRuns: {
              ...s.automationRuns,
              [autoId]: { run_id: String(payload.run_id || ''), state, at: Date.now() },
            },
          }))
          const live = state === 'running'
          // Terminal states also change last_status/last_run_at — reconcile then.
          if (!live) void get().refreshAutomations()
        }
        break
      }
      case 'integration.updated': {
        // Aya can add/connect MCP servers by chat/voice; mirror that in the store
        // so the Integrations page is already current when it is opened.
        const servers = payload.servers
        if (Array.isArray(servers)) set({ integrations: servers as Integration[] })
        break
      }
      case 'memory.updated': {
        void get().refreshMemory()
        break
      }
      case 'usage.updated': {
        void get().refreshUsage()
        break
      }
      case 'notification.created': {
        set((state) => ({
          notifications: [payload as Notification, ...state.notifications.filter((n) => n.id !== payload.id)],
        }))
        break
      }
      case 'notification.updated': {
        if (payload.all) {
          set((state) => ({ notifications: state.notifications.map((n) => ({ ...n, read: 1 })) }))
        } else {
          set((state) => ({
            notifications: state.notifications.map((n) =>
              n.id === payload.id
                ? {
                    ...n,
                    ...(payload.read !== undefined ? { read: payload.read } : {}),
                    ...(payload.session_id !== undefined ? { session_id: payload.session_id } : {}),
                  }
                : n,
            ),
          }))
        }
        break
      }
      case 'settings.updated': {
        void get().reloadSettings()
        break
      }
      default:
        break
    }
  },
}))

export { RUN_STATES }
