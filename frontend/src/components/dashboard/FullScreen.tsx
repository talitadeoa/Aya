// Full-screen detail views that a dashboard card title expands into.
// Desktop: a centered sheet over the dashboard. Mobile: a full page.
// Views: TransactionsPane (pending), AutomationsPane already lives as a screen,
//        and the task thread (task-as-conversation) with live execution status.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  ArrowLeft,
  Brain,
  ChevronDown,
  Clock3,
  Loader2,
  MessageSquare,
  Play,
  Send,
  Sparkles,
  Square,
  Wrench,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import type { Effort, Task, TaskThread, TaskTrace } from '../../lib/types'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import { Markdown } from '../chat/Markdown'
import './FullScreen.css'

const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh']

/** A dashboard card that expands into a full view when its title is clicked. */
export function ExpandCard({
  title,
  icon,
  count,
  onExpand,
  children,
  className,
}: {
  title: string
  icon?: React.ReactNode
  count?: number
  onExpand: () => void
  children: React.ReactNode
  className?: string
}) {
  const { t } = useI18n()
  return (
    <section className={`expand-card ${className || ''}`}>
      <header className="expand-card-head">
        <button
          className="expand-card-title"
          onClick={onExpand}
          title={t('dash:expand.open')}
        >
          {icon}
          <span>{title}</span>
          {typeof count === 'number' && <span className="block-count">{count}</span>}
          <span className="expand-hint">
            {t('dash:expand.hint')} <ChevronDown size={12} />
          </span>
        </button>
      </header>
      {children}
    </section>
  )
}

/** Full-screen sheet, shared by every expanded title. */
export function FullScreenSheet({
  title,
  subtitle,
  onClose,
  children,
  actions,
}: {
  title: string
  subtitle?: string
  onClose: () => void
  children: React.ReactNode
  actions?: React.ReactNode
}) {
  const { t } = useI18n()
  const reduce = useReducedMotion()
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <motion.div
      className="fs-overlay"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onClick={onClose}
    >
      <motion.section
        className="fs-sheet"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(event) => event.stopPropagation()}
        initial={reduce ? { opacity: 0 } : { opacity: 0, y: 18, scale: 0.99 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={reduce ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.99 }}
        transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
      >
        <header className="fs-head">
          <div className="fs-head-main">
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <div className="fs-head-actions">
            {actions}
            <button className="fs-close" onClick={onClose} aria-label={t('common:action.close')}>
              <X size={17} />
            </button>
          </div>
        </header>
        <div className="fs-body scroll">{children}</div>
      </motion.section>
    </motion.div>
  )
}

/** Task-as-conversation: opens a task's execution thread with live status.
 *
 *  While a run is live the panel shows the same reasoning the agent is doing:
 *  the plan, each tool call as it happens (with input/output), the thinking
 *  stream and the reply — plus a real Stop button. Stopping is always
 *  available, so a task can never stay stuck in "executing": the backend
 *  cancels the run, finalises the lifecycle marker and the UI reloads. */
export function TaskThreadView({ task, onClose }: { task: Task; onClose: () => void }) {
  const { t } = useI18n()
  const [thread, setThread] = useState<TaskThread | null>(null)
  const [trace, setTrace] = useState<TaskTrace | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [effortBusy, setEffortBusy] = useState(false)
  const [effortOpen, setEffortOpen] = useState(false)
  const effortRef = useRef<HTMLDivElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [showThinking, setShowThinking] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const liveRuns = useApp((s) => s.liveRuns)
  const refreshTasks = useApp((s) => s.refreshTasks)
  const live = useMemo(() => {
    if (!thread?.session_id) return null
    return (
      Object.values(liveRuns)
        .filter((run) => run.sessionId === thread.session_id)
        .sort((a, b) => b.startedAt - a.startedAt)[0] || null
    )
  }, [liveRuns, thread?.session_id])

  const load = useCallback(async () => {
    try {
      const [next, nextTrace] = await Promise.all([
        api.tasks.thread(task.id),
        api.tasks.trace(task.id).catch(() => null),
      ])
      setThread(next)
      if (nextTrace) setTrace(nextTrace)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [task.id])

  // If the row says a run is in flight but this client never saw it start
  // (opened later, another tab, a websocket gap), ask the runs API once.
  // A stale marker is finalised by the server-side reconciler, then the poll
  // above stops and the Stop button disappears.
  useEffect(() => {
    if (task.run_status !== 'executing' || live) return
    let cancelled = false
    void api.runs
      .list(true)
      .then((runs) => {
        if (cancelled) return
        const mine = runs.find((run) => run.kind === 'task' && run.ref_id === task.id)
        if (!mine) {
          // Nothing is actually running: refresh so the marker clears visually.
          void refreshTasks()
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [task.run_status, task.id, live, refreshTasks])

  useEffect(() => {
    void load()
  }, [load])

  // Re-poll after a run finishes so the thread reflects the final message,
  // and keep the persisted trace in sync while it runs.
  useEffect(() => {
    if (live && live.state !== 'completed' && live.state !== 'failed' && live.state !== 'cancelled') return
    const timer = window.setTimeout(() => void load(), 400)
    return () => window.clearTimeout(timer)
  }, [live?.state, live?.runId, load])

  // Poll while anything says the task is executing — including a run started
  // in another tab (or before this page loaded), where no liveRuns entry
  // exists yet. The persisted trace is what fills the panel then.
  const busyHint = Boolean(live) || task.run_status === 'executing'
  useEffect(() => {
    if (!busyHint) return
    const timer = window.setInterval(() => void load(), 2500)
    return () => window.clearInterval(timer)
  }, [busyHint, live?.runId, load])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [thread?.messages.length, live?.text.length, live?.tools.length])

  useEffect(() => {
    if (!effortOpen) return
    const onPointer = (event: PointerEvent) => {
      if (!effortRef.current?.contains(event.target as Node)) setEffortOpen(false)
    }
    document.addEventListener('pointerdown', onPointer)
    return () => document.removeEventListener('pointerdown', onPointer)
  }, [effortOpen])

  /** Effort can change while the task executes: the backend applies it on the
      run's next step (and persists it for a later run). */
  const changeEffort = async (next: Effort) => {
    if (effortBusy || next === currentEffort) {
      setEffortOpen(false)
      return
    }
    setEffortBusy(true)
    setEffortOpen(false)
    setError(null)
    try {
      await api.tasks.setEffort(task.id, next)
      await Promise.all([refreshTasks(), load()])
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setEffortBusy(false)
    }
  }

  const send = async () => {
    const text = draft.trim()
    if (!text || sending) return
    setSending(true)
    setDraft('')
    try {
      await api.tasks.message(task.id, text, thread?.active_run?.effort || task.effort)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSending(false)
    }
  }

  const runNow = async () => {
    try {
      await api.tasks.run(task.id, task.effort)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  /** Stop from any screen: cancels the live run *and* clears the marker. */
  const stop = async () => {
    if (stopping) return
    setStopping(true)
    setError(null)
    try {
      await api.tasks.interrupt(task.id)
      await refreshTasks()
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setStopping(false)
    }
  }

  // The task row is the freshest truth for "is anything running" (the thread
  // reloads it every 2.5s); the liveRuns entry only enriches the view. Using
  // the row first avoids a stale "done" label when a run started in another tab.
  const liveState = live?.state
  const taskExecuting = task.run_status === 'executing'
  const running = taskExecuting || Boolean(live && ['queued', 'planning', 'executing', 'validating'].includes(live.state))
  const canStop = running
  const tools = live?.tools ?? []
  const traceLive = running && !live
  // The persisted trace is a fallback only for THIS live run. An older run's
  // tools must never look like the steps of the execution in progress.
  const traceRun = trace?.run ?? null
  const traceIsCurrent = Boolean(
    traceRun && !['completed', 'failed', 'cancelled'].includes(traceRun.state),
  )
  const fallbackTools =
    traceLive && traceIsCurrent && trace
      ? trace.tools.map((tool, index) => ({
          id: `trace-${index}`,
          runId: traceRun!.id,
          tool: tool.name,
          status: (tool.error ? 'error' : 'ok') as 'ok' | 'error',
          at: 0,
        }))
      : []
  const currentEffort: Effort = (live?.effort || task.effort) as Effort
  const effortLocked = effortBusy
  const visibleTools = tools.length > 0 ? tools : fallbackTools
  // While a run is in flight, partial text arrives through the stream; the
  // persisted text of the *previous* run must not masquerade as this reply.
  const liveText = live?.text
  const liveThinking = live?.thinking ?? (traceLive && traceIsCurrent ? trace?.thinking : undefined)

  // The sheet subtitle: the live state when a run is going, otherwise the
  // task's own status plus its lifecycle marker — collapsed when both say the
  // same thing (e.g. "Em andamento · Em andamento").
  const taskStatusLabel = t(`dash:tasks.status.${task.status}`)
  let subtitle = taskStatusLabel
  if (canStop) {
    subtitle = `${t('dash:expand.liveNow')} · ${t('dash:tasks.status.in_progress')}`
  } else if (task.run_status === 'executing' || task.run_status === 'in_progress') {
    // A run that is going (or was just interrupted) owns the label: the task's
    // own status can still say "done" from an earlier successful run, and
    // "Concluída · Em andamento" reads as a contradiction.
    subtitle = t('dash:tasks.status.in_progress')
  } else if (task.run_status) {
    const runLabel = t(`dash:runs.state.${task.run_status}`)
    subtitle = taskStatusLabel === runLabel ? taskStatusLabel : `${taskStatusLabel} · ${runLabel}`
  }

  return (
    <FullScreenSheet
      title={task.title}
      subtitle={subtitle}
      onClose={onClose}
      actions={
        canStop ? (
          <button className="btn sm danger" onClick={() => void stop()} disabled={stopping}>
            {stopping ? <Loader2 size={13} className="spin" /> : <Square size={12} fill="currentColor" />}
            {t('dash:expand.stopTask')}
          </button>
        ) : (
          <button className="btn sm" onClick={() => void runNow()} disabled={running}>
            <Play size={13} /> {t('dash:tasks.run')}
          </button>
        )
      }
    >
      <div className="thread-view">
        <div className="thread-status-strip">
          <span className={`chip ${running ? 'accent' : task.run_status === 'done' ? 'success' : ''}`}>
            {running ? <span className="dot pulse" /> : <Clock3 size={11} />}
            {running
              ? t(`dash:runs.state.${live?.state ?? 'executing'}`)
              : task.run_status
                ? t(`dash:runs.state.${task.run_status}`)
                : t('dash:expand.notRun')}
          </span>
          <div className="menu-wrap thread-effort" ref={effortRef}>
            <button
              type="button"
              className={`composer-chip thread-effort-btn${effortBusy ? ' busy' : ''}`}
              onClick={() => setEffortOpen((value) => !value)}
              disabled={effortLocked}
              aria-haspopup="menu"
              aria-expanded={effortOpen}
              title={
                running ? t('dash:expand.effortLive') : t('dash:expand.effortHint')
              }
            >
              {effortBusy ? <Loader2 size={11} className="spin" /> : <Sparkles size={11} aria-hidden />}
              {t(`common:effort.${currentEffort}`)}
              <ChevronDown size={10} aria-hidden />
            </button>
            {effortOpen && (
              <div className="menu thread-effort-menu" role="menu">
                <div className="thread-effort-head">
                  {running ? t('dash:expand.effortLive') : t('dash:tasks.effortLabel')}
                </div>
                {EFFORTS.map((level) => (
                  <button
                    key={level}
                    type="button"
                    role="menuitemradio"
                    aria-checked={level === currentEffort}
                    className={`menu-option thread-effort-option${level === currentEffort ? ' active' : ''}`}
                    onClick={() => void changeEffort(level)}
                  >
                    <span className="grow">{t(`common:effort.${level}`)}</span>
                    <span className="hint">{t(`common:effort.${level}.hint`)}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
          {live?.model && <span className="chip mono-chip">{live.model}</span>}
          {visibleTools.length > 0 && (
            <span className="hint">
              {t('dash:expand.liveStats', { tools: visibleTools.length, chars: liveText?.length ?? 0 })}
            </span>
          )}
        </div>

        <div className="thread-scroll scroll" ref={scrollRef}>
          {!thread?.messages.length && !running && (
            <div className="empty">
              <MessageSquare size={22} />
              {t('dash:expand.emptyThread')}
            </div>
          )}
          {thread?.messages.map((message) => {
            const isBrief = (message.meta as { kind?: string })?.kind === 'task-brief'
            return (
              <article key={message.id} className={`thread-msg ${message.role === 'user' ? 'user' : 'aya'}`}>
                {isBrief && <span className="thread-tag">{t('dash:expand.brief')}</span>}
                <div className={`thread-bubble ${message.role === 'user' ? 'user' : ''}`}>
                  <Markdown content={message.content} />
                </div>
              </article>
            )
          })}

          {/* Live reasoning: plan, tool activity and thinking, in place. */}
          {(running || visibleTools.length > 0) && (
            <section className="thread-trace" aria-label={t('dash:expand.trace')}>
              <header className="thread-trace-head">
                <Brain size={13} aria-hidden />
                <span>{t('dash:expand.trace')}</span>
                {running && <span className="dot pulse" aria-hidden />}
              </header>
              {visibleTools.length === 0 && running && (
                <div className="run-waiting">
                  <span className="typing"><i /><i /><i /></span> {t('dash:expand.executing')}
                </div>
              )}
              {visibleTools.length > 0 && (
                <ul className="thread-tools">
                  {visibleTools.map((tool) => (
                    <li key={tool.id} className={`thread-tool ${tool.status}`}>
                      <span className="thread-tool-icon" aria-hidden>
                        {tool.status === 'running' ? (
                          <Loader2 size={10} className="spin" />
                        ) : tool.status === 'ok' ? (
                          <Wrench size={10} />
                        ) : (
                          '✕'
                        )}
                      </span>
                      <span className="thread-tool-name">{tool.tool}</span>
                      {tool.status === 'running' && <span className="hint">{t('common:tool.running')}</span>}
                    </li>
                  ))}
                </ul>
              )}
              {liveThinking && (
                <div className="thread-thinking">
                  <button
                    type="button"
                    className="run-thinking-toggle"
                    onClick={() => setShowThinking((value) => !value)}
                    aria-expanded={showThinking}
                  >
                    {t('chat:thinking')}
                    <ChevronDown size={11} className={showThinking ? 'flip' : ''} />
                  </button>
                  <AnimatePresence initial={false}>
                    {showThinking && (
                      <motion.pre
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        className="run-thinking-body"
                      >
                        {liveThinking}
                      </motion.pre>
                    )}
                  </AnimatePresence>
                </div>
              )}
              {liveText && (
                <div className="thread-bubble thread-live-text">
                  <Markdown content={liveText} />
                  <span className="stream-cursor" />
                </div>
              )}
            </section>
          )}

          {/* Persisted trace from the last run (survives reloads). */}
          {!running && trace?.run && trace.tools.length > 0 && (
            <details className="thread-trace history">
              <summary>
                <Brain size={12} aria-hidden /> {t('dash:expand.traceLast', { n: trace.tools.length })}
              </summary>
              <ul className="thread-tools">
                {trace.tools.map((tool, index) => (
                  <li key={`${tool.name}-${index}`} className={`thread-tool ${tool.error ? 'error' : 'ok'}`}>
                    <span className="thread-tool-icon" aria-hidden>
                      {tool.error ? '✕' : <Wrench size={10} />}
                    </span>
                    <span className="thread-tool-name">{tool.name}</span>
                  </li>
                ))}
              </ul>
              {trace.thinking && <pre className="run-thinking-body">{trace.thinking}</pre>}
            </details>
          )}

          {live && !running && live.text && (
            <article className="thread-msg aya">
              <div className="thread-bubble">
                <Markdown content={live.text} />
              </div>
            </article>
          )}
        </div>

        {error && <p className="selfedit-error">{error}</p>}

        <div className="thread-composer">
          <textarea
            className="input thread-input"
            rows={1}
            placeholder={t('dash:expand.steer')}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                void send()
              }
            }}
          />
          <button className="chat-send" onClick={() => void send()} disabled={!draft.trim() || sending}>
            {sending ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
          </button>
        </div>
      </div>
    </FullScreenSheet>
  )
}

/** Expanded pending view: every open task, grouped by project and status.
 *  The overview's pending tile now navigates to the kanban (`goNav('pending')`);
 *  this sheet stays available as a compact grouped alternative. */
export function PendingFullView({ onClose, onOpenTask }: { onClose: () => void; onOpenTask: (task: Task) => void }) {
  const { t } = useI18n()
  const tasks = useApp((s) => s.tasks)
  const projects = useApp((s) => s.projects)
  const [filter, setFilter] = useState<'all' | 'ready' | 'running' | 'approval'>('all')

  const groups = useMemo(() => {
    const byProject = new Map<string, Task[]>()
    for (const task of tasks) {
      if (!['todo', 'in_progress', 'blocked'].includes(task.status)) continue
      const key = task.project_id || 'none'
      byProject.set(key, [...(byProject.get(key) || []), task])
    }
    return [...byProject.entries()].map(([projectId, list]) => ({
      projectId,
      name: projects.find((p) => p.id === projectId)?.name ?? t('dash:tasks.noProject'),
      tasks: list.sort((a, b) => b.priority - a.priority),
    }))
  }, [tasks, projects, t])

  const isRunning = (task: Task) => ['executing', 'planning', 'validating'].includes(task.run_status || '')
  const needsApproval = (task: Task) => task.status === 'blocked'

  const applyFilter = (list: Task[]) => {
    if (filter === 'ready') return list.filter((task) => task.status === 'todo' && !isRunning(task))
    if (filter === 'running') return list.filter(isRunning)
    if (filter === 'approval') return list.filter(needsApproval)
    return list
  }

  return (
    <FullScreenSheet title={t('dash:pending.title')} subtitle={t('dash:expand.pendingSub')} onClose={onClose}>
      <div className="fs-filter-row">
        {(['all', 'ready', 'running', 'approval'] as const).map((key) => (
          <button
            key={key}
            className={`chip ${filter === key ? 'accent' : ''}`}
            onClick={() => setFilter(key)}
          >
            {t(`dash:expand.filter.${key}`)}
          </button>
        ))}
      </div>
      {groups.map((group) => {
        const visible = applyFilter(group.tasks)
        if (!visible.length) return null
        return (
          <details key={group.projectId} open className="fs-group">
            <summary>
              {group.name} <span className="hint">· {visible.length}</span>
            </summary>
            <ul className="fs-task-list">
              {visible.map((task) => (
                <li key={task.id} className="fs-task-row">
                  <span className={`priority-pip p${task.priority}`}>{task.priority}</span>
                  <button className="fs-task-main" onClick={() => onOpenTask(task)}>
                    <span className="fs-task-title">{task.title}</span>
                    <span className="fs-task-meta">
                      {isRunning(task) ? (
                        <span className="chip accent"><span className="dot pulse" /> {t('dash:tasks.running')}</span>
                      ) : (
                        <span className="chip">{t(`dash:tasks.status.${task.status}`)}</span>
                      )}
                      <span className="effort-tag">{t(`common:effort.${task.effort}`)}</span>
                      {task.milestone && <span className="milestone-tag">{task.milestone}</span>}
                    </span>
                  </button>
                  <button className="btn sm" onClick={() => onOpenTask(task)}>
                    <MessageSquare size={12} /> {t('dash:expand.openThread')}
                  </button>
                </li>
              ))}
            </ul>
          </details>
        )
      })}
      {groups.every((group) => applyFilter(group.tasks).length === 0) && (
        <div className="empty">{t('dash:overview.quiet')}</div>
      )}
    </FullScreenSheet>
  )
}

/** Expanded task board: active vs upcoming, projects collapsible (mobile-first). */
export function TaskBoardView({ onClose, onOpenTask }: { onClose: () => void; onOpenTask: (task: Task) => void }) {
  const { t } = useI18n()
  const tasks = useApp((s) => s.tasks)
  const projects = useApp((s) => s.projects)
  const [tab, setTab] = useState<'active' | 'upcoming'>('active')

  const running = (task: Task) => ['executing', 'planning', 'validating'].includes(task.run_status || '')
  const activeTasks = tasks.filter(
    (task) => running(task) || task.status === 'blocked' || task.run_status === 'blocked',
  )
  const upcoming = tasks.filter(
    (task) => task.status === 'todo' && !task.run_status && !running(task),
  )

  const source = tab === 'active' ? activeTasks : upcoming
  const byProject = useMemo(() => {
    const map = new Map<string, Task[]>()
    for (const task of source) {
      const key = task.project_id || 'none'
      map.set(key, [...(map.get(key) || []), task])
    }
    return [...map.entries()]
  }, [source])

  return (
    <FullScreenSheet
      title={t('dash:expand.board')}
      subtitle={t('dash:expand.boardSub')}
      onClose={onClose}
    >
      <div className="fs-filter-row">
        <button className={`chip ${tab === 'active' ? 'accent' : ''}`} onClick={() => setTab('active')}>
          {t('dash:expand.active')} · {activeTasks.length}
        </button>
        <button className={`chip ${tab === 'upcoming' ? 'accent' : ''}`} onClick={() => setTab('upcoming')}>
          {t('dash:expand.upcoming')} · {upcoming.length}
        </button>
      </div>
      {byProject.map(([projectId, list]) => (
        <details key={projectId} className="fs-group" open>
          <summary>
            {projects.find((p) => p.id === projectId)?.name ?? t('dash:tasks.noProject')}{' '}
            <span className="hint">· {list.length}</span>
          </summary>
          <ul className="fs-task-list">
            {list.map((task) => (
              <li key={task.id} className="fs-task-row">
                <button className="fs-task-main" onClick={() => onOpenTask(task)}>
                  <span className="fs-task-title">{task.title}</span>
                  <span className="fs-task-meta">
                    {running(task) ? (
                      <span className="chip accent"><span className="dot pulse" /> {t('dash:tasks.running')}</span>
                    ) : task.status === 'blocked' ? (
                      <span className="chip warning">{t('dash:expand.awaitingApproval')}</span>
                    ) : (
                      <span className="chip">{t('dash:expand.scheduled')}</span>
                    )}
                  </span>
                </button>
                <button className="btn sm ghost" onClick={() => onOpenTask(task)}>
                  <Sparkles size={12} />
                </button>
              </li>
            ))}
          </ul>
        </details>
      ))}
      {!byProject.length && (
        <div className="empty">{tab === 'active' ? t('dash:expand.noneActive') : t('dash:expand.noneUpcoming')}</div>
      )}
    </FullScreenSheet>
  )
}
