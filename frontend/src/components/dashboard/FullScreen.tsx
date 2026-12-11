// Full-screen detail views that a dashboard card title expands into.
// Desktop: a centered sheet over the dashboard. Mobile: a full page.
// Views: TransactionsPane (pending), AutomationsPane already lives as a screen,
//        and the task thread (task-as-conversation) with live execution status.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  ArrowLeft,
  ChevronDown,
  Clock3,
  Loader2,
  MessageSquare,
  Play,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import type { Task, TaskThread } from '../../lib/types'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import { Markdown } from '../chat/Markdown'
import './FullScreen.css'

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

/** Task-as-conversation: opens a task's execution thread with live status. */
export function TaskThreadView({ task, onClose }: { task: Task; onClose: () => void }) {
  const { t } = useI18n()
  const [thread, setThread] = useState<TaskThread | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const liveRuns = useApp((s) => s.liveRuns)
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
      setThread(await api.tasks.thread(task.id))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [task.id])

  useEffect(() => {
    void load()
  }, [load])

  // Re-poll after a run finishes so the thread reflects the final message.
  useEffect(() => {
    if (live && live.state !== 'completed' && live.state !== 'failed' && live.state !== 'cancelled') return
    const timer = window.setTimeout(() => void load(), 400)
    return () => window.clearTimeout(timer)
  }, [live?.state, live?.runId, load])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [thread?.messages.length, live?.text.length])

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

  const running = Boolean(live && ['queued', 'planning', 'executing', 'validating'].includes(live.state))

  return (
    <FullScreenSheet
      title={task.title}
      subtitle={`${t(`dash:tasks.status.${task.status}`)}${
        task.run_status ? ` · ${t(`dash:runs.state.${task.run_status}`)}` : ''
      }`}
      onClose={onClose}
      actions={
        <button className="btn sm" onClick={() => void runNow()} disabled={running}>
          {running ? <Loader2 size={13} className="spin" /> : <Play size={13} />} {t('dash:tasks.run')}
        </button>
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
          {live?.tools?.length ? (
            <span className="hint">
              {t('dash:expand.liveStats', { tools: live.tools.length, chars: live.text.length })}
            </span>
          ) : null}
        </div>

        <div className="thread-scroll scroll" ref={scrollRef}>
          {!thread?.messages.length && (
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
          {live && (live.text || live.thinking) && (
            <article className="thread-msg aya">
              <div className="thread-bubble">
                <Markdown content={live.text} />
                <span className="stream-cursor" />
              </div>
            </article>
          )}
          {running && !live?.text && (
            <div className="run-waiting">
              <span className="typing"><i /><i /><i /></span> {t('dash:expand.executing')}
            </div>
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

/** Expanded pending view: every open task, grouped by project and status. */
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
    <FullScreenSheet title={t('dash:overview.pending')} subtitle={t('dash:expand.pendingSub')} onClose={onClose}>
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
