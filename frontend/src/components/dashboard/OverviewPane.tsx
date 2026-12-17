// "Living" overview: greeting, animated stat tiles, due-soon spotlight,
// next steps with quick run, recent activity (live runs + notifications) and
// the latest dream.

import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  Activity,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ArrowUpRight,
  BellRing,
  FolderKanban,
  ListTodo,
  Loader2,
  MessageSquare,
  Moon,
  Play,
  Sparkles,
  Workflow,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { LiveRun, Notification, Task } from '../../lib/types'
import { AyaGreetingAvatar } from '../chat/AyaGreetingAvatar'
import { timeAgo } from './NotificationsPane'
import { TaskEditor, dueTime, formatDue, isDueOverdue } from './TaskEditor'

const OPEN_STATES = new Set(['todo', 'in_progress', 'blocked'])
const ACTIVE_RUN_STATES = new Set(['queued', 'planning', 'executing', 'validating'])
const WEEK_MS = 7 * 24 * 60 * 60 * 1000

function useCountUp(value: number, decimals = 0): string {
  const [display, setDisplay] = useState(value)
  const prevRef = useRef(value)
  const reduce = useReducedMotion()

  useEffect(() => {
    if (reduce) {
      prevRef.current = value
      setDisplay(value)
      return
    }
    const from = prevRef.current
    const to = value
    if (from === to) return
    let raf = 0
    const start = performance.now()
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / 520)
      const eased = 1 - Math.pow(1 - progress, 3)
      setDisplay(from + (to - from) * eased)
      if (progress < 1) {
        raf = requestAnimationFrame(tick)
      } else {
        prevRef.current = to
      }
    }
    raf = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      prevRef.current = to
    }
  }, [value, reduce])

  return display.toFixed(decimals)
}

function StatValue({ value, decimals = 0 }: { value: number; decimals?: number }) {
  const display = useCountUp(value, decimals)
  return <>{display}</>
}

interface Props {
  onOpenProject: (projectId: string) => void
  onOpenDreams: () => void
  onExpandPending: () => void
  onExpandBoard: () => void
  onOpenAutomations: () => void
  onOpenTask: (task: Task) => void
}

interface ActivityItem {
  id: string
  kind: 'run' | 'notification'
  title: string
  detail: string
  at: number
  live: boolean
  level?: Notification['level']
}

export function OverviewPane({ onOpenProject, onOpenDreams, onExpandPending, onExpandBoard, onOpenAutomations, onOpenTask }: Props) {
  const { t, lang } = useI18n()
  const settings = useApp((s) => s.settings)
  const tasks = useApp((s) => s.tasks)
  const projects = useApp((s) => s.projects)
  const automations = useApp((s) => s.automations)
  const notifications = useApp((s) => s.notifications)
  const dreams = useApp((s) => s.dreams)
  const liveRuns = useApp((s) => s.liveRuns)
  const refreshTasks = useApp((s) => s.refreshTasks)
  const [runningIds, setRunningIds] = useState<Set<string>>(new Set())
  const [editingTask, setEditingTask] = useState<Task | null>(null)

  const liveList = Object.values(liveRuns)
  const activeRuns = liveList.filter((run) => ACTIVE_RUN_STATES.has(run.state))
  const openTasks = tasks.filter((task) => OPEN_STATES.has(task.status))
  const todayUtc = new Date().toISOString().slice(0, 10)
  const automationsToday = automations.filter(
    (auto) => auto.last_run_at && auto.last_run_at.slice(0, 10) === todayUtc,
  ).length

  const now = Date.now()
  const doneThisWeek = tasks.filter(
    (task) => task.status === 'done' && new Date(task.updated_at).getTime() >= now - WEEK_MS,
  ).length
  const dueSoon = openTasks
    .filter((task) => {
      const at = dueTime(task.due_at)
      return at !== null && at <= now + WEEK_MS
    })
    .sort((a, b) => (dueTime(a.due_at) ?? 0) - (dueTime(b.due_at) ?? 0))
    .slice(0, 5)

  const nextSteps = [...openTasks]
    .sort((a, b) => b.priority - a.priority || a.created_at.localeCompare(b.created_at))
    .slice(0, 5)

  const projectName = (id: string | null) =>
    (id && projects.find((project) => project.id === id)?.name) || null

  const activity: ActivityItem[] = [
    ...liveList.map<ActivityItem>((run) => ({
      id: `run-${run.runId}`,
      kind: 'run',
      title: `${t(`dash:runs.kind.${run.kind}`)} · ${t(`common:effort.${run.effort}`)}`,
      detail: t(`dash:runs.state.${run.state}`),
      at: run.startedAt,
      live: ACTIVE_RUN_STATES.has(run.state),
    })),
    ...notifications.slice(0, 6).map<ActivityItem>((note) => ({
      id: `note-${note.id}`,
      kind: 'notification',
      title: note.title,
      detail: note.body || note.source,
      at: new Date(note.created_at).getTime(),
      live: false,
      level: note.level,
    })),
  ]
    .sort((a, b) => b.at - a.at)
    .slice(0, 7)

  const dream = dreams[0]
  const runEffort = async (task: Task) => {
    setRunningIds((prev) => new Set(prev).add(task.id))
    try {
      await api.tasks.run(task.id, task.effort)
      await refreshTasks()
    } catch {
      /* surfaced by the store refresh; the chip returns to idle */
    } finally {
      setRunningIds((prev) => {
        const next = new Set(prev)
        next.delete(task.id)
        return next
      })
    }
  }

  const name = settings?.user_name?.trim()
  const dateLabel = new Intl.DateTimeFormat(lang, {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(new Date())

  const reduceMotion = useReducedMotion()

  return (
    <div className="dash-pane overview-pane">
      <header className="overview-head">
        <div className="overview-head-copy">
          <span className="pane-eyebrow">{dateLabel}</span>
          <h1 className="overview-greeting display">
            {name ? t('dash:overview.greeting', { name }) : t('dash:overview.greetingAnon')}
          </h1>
          <p className="overview-sub">{t('dash:overview.subtitle')}</p>
        </div>
        <AyaGreetingAvatar />
      </header>

      <section className="stat-grid" aria-label={t('dash:overview.statsAria')}>
        <motion.article
          layout
          className={`stat-tile${activeRuns.length > 0 ? ' live' : ''}`}
          transition={reduceMotion ? { duration: 0 } : undefined}
        >
          <span className="stat-icon">
            <Activity size={16} aria-hidden />
          </span>
          <div className="stat-body">
            <span className="stat-label">{t('dash:overview.activeRuns')}</span>
            <span className="stat-value">
              {activeRuns.length > 0 && <span className="dot pulse" aria-hidden />}
              <StatValue value={activeRuns.length} />
            </span>
            <span className="stat-detail">
              {activeRuns.length > 0
                ? activeRuns
                    .slice(0, 2)
                    .map((run: LiveRun) => t(`dash:runs.kind.${run.kind}`))
                    .join(' · ')
                : t('dash:overview.idle')}
            </span>
          </div>
        </motion.article>

        <motion.button
          type="button"
          layout
          className="stat-tile stat-link"
          transition={reduceMotion ? { duration: 0 } : undefined}
          onClick={onExpandPending}
          aria-label={t('dash:pending.title')}
        >
          <span className="stat-icon">
            <ListTodo size={16} aria-hidden />
          </span>
          <div className="stat-body">
            <span className="stat-label">{t('dash:pending.title')}</span>
            <span className="stat-value">
              <StatValue value={openTasks.length} />
            </span>
            <span className="stat-detail">
              {t('dash:overview.pendingDetail', { projects: projects.filter((p) => p.status === 'active').length })}
            </span>
          </div>
        </motion.button>

        <motion.button
          type="button"
          layout
          className="stat-tile stat-link"
          transition={reduceMotion ? { duration: 0 } : undefined}
          onClick={onOpenAutomations}
          aria-label={t('dash:nav.automations')}
        >
          <span className="stat-icon">
            <Workflow size={16} aria-hidden />
          </span>
          <div className="stat-body">
            <span className="stat-label">{t('dash:overview.automationsToday')}</span>
            <span className="stat-value">
              <StatValue value={automationsToday} />
            </span>
            <span className="stat-detail">
              {t('dash:overview.automationsTotal', { n: automations.filter((a) => a.enabled).length })}
            </span>
          </div>
        </motion.button>

        <motion.article
          layout
          className="stat-tile stat-done"
          transition={reduceMotion ? { duration: 0 } : undefined}
        >
          <span className="stat-icon">
            <CheckCircle2 size={16} aria-hidden />
          </span>
          <div className="stat-body">
            <span className="stat-label">{t('dash:overview.doneThisWeek')}</span>
            <span className="stat-value">
              <StatValue value={doneThisWeek} />
            </span>
            <span className="stat-detail">{t('dash:overview.doneThisWeekDetail')}</span>
          </div>
        </motion.article>
      </section>

      <div className="overview-spotlight">
        {dream && (
          <motion.section
            className="dream-card"
            initial={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.35 }}
          >
            <div className="dream-card-head">
              <span className="dream-icon">
                <Moon size={15} aria-hidden />
              </span>
              <span className="dream-label">{t('dash:overview.dreamTitle')}</span>
              <span className="dream-date">{dream.date}</span>
            </div>
            <p className="dream-excerpt">{dream.content.slice(0, 200)}{dream.content.length > 200 ? '…' : ''}</p>
            <button className="dream-link" onClick={onOpenDreams}>
              {t('dash:overview.dreamOpen')} <ArrowUpRight size={13} aria-hidden />
            </button>
          </motion.section>
        )}

        <section className="due-card" aria-label={t('dash:overview.dueSoon')}>
          <header className="block-head">
            <h2 className="block-title">
              <CalendarClock size={14} aria-hidden /> {t('dash:overview.dueSoon')}
              {dueSoon.length > 0 && <span className="block-count">{dueSoon.length}</span>}
            </h2>
            <button className="btn sm ghost" onClick={onExpandPending}>
              {t('dash:overview.viewPending')}
            </button>
          </header>
          {dueSoon.length === 0 ? (
            <div className="empty due-empty">
              <CalendarClock size={18} aria-hidden />
              {t('dash:overview.noDueSoon')}
            </div>
          ) : (
            <ul className="due-list">
              {dueSoon.map((task) => {
                const overdue = isDueOverdue(task, now)
                return (
                  <li key={task.id} className={`due-row${overdue ? ' overdue' : ''}`}>
                    <button className="due-title" onClick={() => setEditingTask(task)} title={t('dash:tasks.edit')}>
                      {task.title}
                    </button>
                    <span className={`due-date${overdue ? ' overdue' : ''}`}>
                      {overdue
                        ? t('dash:tasks.overdue')
                        : formatDue(task.due_at, lang)}
                    </span>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      </div>

      <div className="overview-columns">
        <section className="overview-block">
          <header className="block-head">
            <button className="block-title block-title-button" onClick={onExpandPending} title={t('dash:expand.open')}>
              <Sparkles size={14} aria-hidden /> {t('dash:overview.nextSteps')}
              <span className="block-count">{openTasks.length}</span>
              <span className="expand-hint">{t('dash:expand.hint')} <ChevronDown size={11} /></span>
            </button>
            <button className="btn sm ghost" onClick={onExpandBoard} title={t('dash:expand.board')}>
              {t('dash:expand.board')}
            </button>
          </header>
          {nextSteps.length === 0 ? (
            <div className="empty">
              <ListTodo size={20} aria-hidden />
              {t('dash:overview.quiet')}
            </div>
          ) : (
            <ul className="next-list">
              <AnimatePresence initial={false}>
                {nextSteps.map((task) => {
                  const project = projectName(task.project_id)
                  const isExecuting = runningIds.has(task.id) || task.run_status === 'executing'
                  return (
                    <motion.li
                      key={task.id}
                      layout
                      initial={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.2 }}
                      className="next-row"
                    >
                      <span className={`priority-pip p${task.priority}`} title={t(`dash:tasks.priority.${task.priority}`)}>
                        {task.priority}
                      </span>
                      <div className="next-main">
                        <button
                          className={`next-title next-title-button${task.status === 'done' ? ' done' : ''}`}
                          onClick={() => setEditingTask(task)}
                          title={t('dash:tasks.edit')}
                        >
                          {task.title}
                        </button>
                        <span className="next-meta">
                          {project && task.project_id ? (
                            <button className="inline-link" onClick={() => onOpenProject(task.project_id as string)}>
                              <FolderKanban size={11} aria-hidden /> {project}
                            </button>
                          ) : (
                            <span className="muted">{t('dash:tasks.noProject')}</span>
                          )}
                          <span className="effort-tag">{t(`common:effort.${task.effort}`)}</span>
                          {task.milestone && <span className="milestone-tag">{task.milestone}</span>}
                        </span>
                      </div>
                      <button
                        className="icon-btn next-thread"
                        onClick={() => onOpenTask(task)}
                        title={t('dash:expand.openThread')}
                        aria-label={t('dash:expand.openThread')}
                      >
                        <MessageSquare size={12} />
                      </button>
                      <button
                        className="btn sm next-run"
                        onClick={() => void runEffort(task)}
                        disabled={isExecuting}
                        title={t('dash:tasks.startRun', { effort: t(`common:effort.${task.effort}`) })}
                      >
                        {isExecuting ? <Loader2 size={12} className="spin" /> : <Play size={12} aria-hidden />}
                        {isExecuting ? t('dash:tasks.running') : t('dash:tasks.run')}
                      </button>
                    </motion.li>
                  )
                })}
              </AnimatePresence>
            </ul>
          )}
        </section>

        <section className="overview-block">
          <header className="block-head">
            <h2 className="block-title">
              <Activity size={14} aria-hidden /> {t('dash:overview.recent')}
            </h2>
            {activeRuns.length > 0 && (
              <span className="chip accent">
                <span className="dot pulse" aria-hidden /> {t('dash:overview.liveNow')}
              </span>
            )}
          </header>
          {activity.length === 0 ? (
            <div className="empty">
              <BellRing size={20} aria-hidden />
              {t('dash:overview.noRuns')}
            </div>
          ) : (
            <ul className="activity-list">
              {activity.map((item) => (
                <li key={item.id} className={`activity-row${item.live ? ' live' : ''}`}>
                  <span
                    className={`activity-dot${item.kind === 'notification' ? ` level-${item.level}` : ''}`}
                    aria-hidden
                  >
                    {item.kind === 'run' ? (
                      item.live ? (
                        <span className="dot pulse" />
                      ) : (
                        <Activity size={11} />
                      )
                    ) : (
                      <span className="dot" />
                    )}
                  </span>
                  <div className="activity-main">
                    <span className="activity-title">{item.title}</span>
                    <span className="activity-detail">{item.detail}</span>
                  </div>
                  <span className="activity-time">{timeAgo(new Date(item.at).toISOString(), t)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <AnimatePresence>
        {editingTask && <TaskEditor task={editingTask} onClose={() => setEditingTask(null)} />}
      </AnimatePresence>
    </div>
  )
}
