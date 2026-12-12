// Pending: a four-column kanban over the existing TaskStatus. Columns map
// todo / in_progress / blocked / done; cancelled tasks stay reachable in a
// collapsed strip. Drag and drop is native HTML5; every card also has a
// keyboard-friendly status menu because touch drag is unreliable.

import { useMemo, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  Ban,
  CalendarDays,
  Check,
  FolderKanban,
  Loader2,
  MessageSquare,
  Pencil,
  Plus,
  Square,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Task, TaskStatus } from '../../lib/types'
import { formatDue, isDueOverdue, TaskEditor } from './TaskEditor'

const COLUMNS: Array<{ status: Extract<TaskStatus, 'todo' | 'in_progress' | 'blocked' | 'done'> }> = [
  { status: 'todo' },
  { status: 'in_progress' },
  { status: 'blocked' },
  { status: 'done' },
]

const ALL_STATUSES: TaskStatus[] = ['todo', 'in_progress', 'blocked', 'done', 'cancelled']
const RUNNING = new Set(['executing', 'planning', 'validating'])

interface Props {
  /** Open a task's execution thread (deep link into the thread sheet). */
  onOpenTask?: (task: Task) => void
}

export function PendingPane({ onOpenTask }: Props) {
  const { t, lang } = useI18n()
  const tasks = useApp((s) => s.tasks)
  const projects = useApp((s) => s.projects)
  const createTask = useApp((s) => s.createTask)
  const updateTask = useApp((s) => s.updateTask)
  const refreshTasks = useApp((s) => s.refreshTasks)
  const reduce = useReducedMotion()

  const [filter, setFilter] = useState('')
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const [overColumn, setOverColumn] = useState<TaskStatus | null>(null)
  const [moving, setMoving] = useState<Record<string, TaskStatus>>({})
  const [moveError, setMoveError] = useState<string | null>(null)
  const [stopping, setStopping] = useState<Record<string, boolean>>({})
  const [effortBusy, setEffortBusy] = useState<Record<string, boolean>>({})
  const [editTask, setEditTask] = useState<Task | null>(null)
  const [showNew, setShowNew] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [creating, setCreating] = useState(false)

  const visible = useMemo(
    () => tasks.filter((task) => !filter || task.project_id === filter),
    [tasks, filter],
  )
  const cancelled = visible.filter((task) => task.status === 'cancelled')

  const projectName = (id: string | null) =>
    (id && projects.find((project) => project.id === id)?.name) || null

  const move = async (task: Task, status: TaskStatus) => {
    if (task.status === status || moving[task.id]) return
    setMoveError(null)
    setMoving((prev) => ({ ...prev, [task.id]: status }))
    try {
      await updateTask(task.id, { status })
    } catch {
      setMoveError(t('dash:pending.moveError'))
    } finally {
      setMoving((prev) => {
        const next = { ...prev }
        delete next[task.id]
        return next
      })
    }
  }

  /** Stop a live run from the board: the same endpoint the thread uses, so
      the task never stays stuck in "executing" even if the sheet is closed. */
  const stop = async (task: Task) => {
    if (stopping[task.id]) return
    setMoveError(null)
    setStopping((prev) => ({ ...prev, [task.id]: true }))
    try {
      await api.tasks.interrupt(task.id)
      await refreshTasks()
    } catch {
      setMoveError(t('dash:pending.moveError'))
    } finally {
      setStopping((prev) => {
        const next = { ...prev }
        delete next[task.id]
        return next
      })
    }
  }

  /** Change effort from the board, including while the task is executing. */
  const changeEffort = async (task: Task, effort: string) => {
    if (effort === task.effort || effortBusy[task.id]) return
    setMoveError(null)
    setEffortBusy((prev) => ({ ...prev, [task.id]: true }))
    try {
      await api.tasks.setEffort(task.id, effort)
      await refreshTasks()
    } catch {
      setMoveError(t('dash:pending.moveError'))
    } finally {
      setEffortBusy((prev) => {
        const next = { ...prev }
        delete next[task.id]
        return next
      })
    }
  }

  const drop = (status: TaskStatus, event: React.DragEvent) => {
    event.preventDefault()
    setOverColumn(null)
    const id = draggingId || event.dataTransfer.getData('text/plain')
    setDraggingId(null)
    const task = tasks.find((candidate) => candidate.id === id)
    if (task) void move(task, status)
  }

  const create = async (event: React.FormEvent) => {
    event.preventDefault()
    const title = newTitle.trim()
    if (!title || creating) return
    setCreating(true)
    try {
      await createTask(filter || null, {
        title,
        status: 'todo',
        priority: 2,
        effort: 'medium',
      })
      setNewTitle('')
      setShowNew(false)
      await refreshTasks()
    } catch {
      setMoveError(t('dash:pending.moveError'))
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="dash-pane pending-pane">
      <header className="pane-head">
        <div>
          <span className="pane-eyebrow">{t('dash:pending.eyebrow')}</span>
          <h2 className="pane-title">{t('dash:pending.title')}</h2>
          <p className="pane-sub">{t('dash:pending.subtitle')}</p>
        </div>
        <button className="btn sm primary" onClick={() => setShowNew((value) => !value)}>
          {showNew ? <X size={13} /> : <Plus size={13} />}
          {t('dash:pending.new')}
        </button>
      </header>

      <div className="kanban-toolbar">
        <div className="kanban-filters" role="group" aria-label={t('dash:pending.filter')}>
          <button
            className={`chip ${filter === '' ? 'accent' : ''}`}
            onClick={() => setFilter('')}
            aria-pressed={filter === ''}
          >
            {t('dash:pending.allProjects')}
          </button>
          {projects.map((project) => (
            <button
              key={project.id}
              className={`chip ${filter === project.id ? 'accent' : ''}`}
              onClick={() => setFilter(project.id)}
              aria-pressed={filter === project.id}
            >
              {project.name}
            </button>
          ))}
        </div>
        <span className="hint">{t('dash:pending.dragHint')}</span>
      </div>

      <AnimatePresence initial={false}>
        {showNew && (
          <motion.form
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="form-reveal"
            onSubmit={create}
          >
            <div className="kanban-new-form">
              <input
                className="input"
                value={newTitle}
                onChange={(event) => setNewTitle(event.target.value)}
                placeholder={t('dash:pending.newPlaceholder')}
                aria-label={t('dash:tasks.title_field')}
                autoFocus
              />
              <button type="submit" className="btn primary sm" disabled={creating || !newTitle.trim()}>
                {creating ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
                {t('common:action.add')}
              </button>
            </div>
          </motion.form>
        )}
      </AnimatePresence>

      {moveError && <p className="form-error">{moveError}</p>}

      <div className="kanban-board">
        {COLUMNS.map(({ status }) => {
          const list = visible
            .filter((task) => task.status === status)
            .sort((a, b) => b.priority - a.priority)
          return (
            <section
              key={status}
              className={`kanban-col${overColumn === status ? ' drop-target' : ''}`}
              aria-label={t(`dash:pending.col.${status}`)}
              onDragOver={(event) => {
                event.preventDefault()
                event.dataTransfer.dropEffect = 'move'
                if (overColumn !== status) setOverColumn(status)
              }}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                  setOverColumn(null)
                }
              }}
              onDrop={(event) => drop(status, event)}
            >
              <header className="kanban-col-head">
                <span className={`kanban-dot tone-${status}`} aria-hidden />
                <h3 className="kanban-col-title">{t(`dash:pending.col.${status}`)}</h3>
                <span className="kanban-count">{list.length}</span>
              </header>
              <div className="kanban-col-list">
                {list.length === 0 ? (
                  <p className="kanban-empty">{t(`dash:pending.empty.${status}`)}</p>
                ) : (
                  <AnimatePresence initial={false}>
                    {list.map((task) => (
                      <motion.article
                        key={task.id}
                        layout={!reduce}
                        initial={reduce ? false : { opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={reduce ? undefined : { opacity: 0, scale: 0.97 }}
                        transition={{ duration: 0.18 }}
                      >
                        <div
                          className={`kanban-card${draggingId === task.id ? ' dragging' : ''}${
                            moving[task.id] ? ' moving' : ''
                          }`}
                          draggable
                          onDragStart={(event) => {
                            setDraggingId(task.id)
                            event.dataTransfer.effectAllowed = 'move'
                            event.dataTransfer.setData('text/plain', task.id)
                          }}
                          onDragEnd={() => {
                            setDraggingId(null)
                            setOverColumn(null)
                          }}
                        >
                          <div className="kanban-card-top">
                            <span
                              className={`priority-pip p${task.priority}`}
                              title={t(`dash:tasks.priority.${task.priority}`)}
                            >
                              {task.priority}
                            </span>
                            <button
                              className="kanban-card-title"
                              onClick={() => setEditTask(task)}
                              title={t('dash:tasks.edit')}
                            >
                              {task.title}
                            </button>
                            <button
                              className="icon-btn kanban-card-edit"
                              onClick={() => setEditTask(task)}
                              aria-label={t('dash:tasks.edit')}
                              title={t('dash:tasks.edit')}
                            >
                              <Pencil size={11} />
                            </button>
                          </div>

                          <div className="kanban-card-meta">
                            {task.project_id && projectName(task.project_id) && (
                              <span className="kanban-project">
                                <FolderKanban size={10} aria-hidden /> {projectName(task.project_id)}
                              </span>
                            )}
                            <select
                              className={`select kanban-effort${effortBusy[task.id] ? ' busy' : ''}`}
                              value={task.effort}
                              onChange={(event) => void changeEffort(task, event.target.value)}
                              disabled={Boolean(effortBusy[task.id])}
                              aria-label={t('dash:tasks.effortLabel')}
                              title={
                                task.run_status === 'executing'
                                  ? t('dash:expand.effortLive')
                                  : t('dash:tasks.effortLabel')
                              }
                            >
                              {(['low', 'medium', 'high', 'xhigh'] as const).map((level) => (
                                <option key={level} value={level}>
                                  {t(`common:effort.${level}`)}
                                </option>
                              ))}
                            </select>
                            {task.due_at && (
                              <span className={`kanban-due${isDueOverdue(task) ? ' overdue' : ''}`}>
                                <CalendarDays size={10} aria-hidden />
                                {isDueOverdue(task)
                                  ? t('dash:tasks.overdue')
                                  : formatDue(task.due_at, lang)}
                              </span>
                            )}
                            {task.run_status && RUNNING.has(task.run_status) && (
                              <span className="chip accent kanban-run">
                                <span className="dot pulse" aria-hidden />
                                {t(`dash:runs.state.${task.run_status}`)}
                              </span>
                            )}
                          </div>

                          <div className="kanban-card-foot">
                            <select
                              className="select kanban-move"
                              value={task.status}
                              onChange={(event) => void move(task, event.target.value as TaskStatus)}
                              aria-label={t('dash:pending.moveTo')}
                              title={t('dash:pending.moveTo')}
                              disabled={Boolean(moving[task.id])}
                            >
                              {ALL_STATUSES.map((value) => (
                                <option key={value} value={value}>
                                  {t(`dash:tasks.status.${value}`)}
                                </option>
                              ))}
                            </select>
                            {moving[task.id] && (
                              <span className="hint kanban-moving">
                                <Loader2 size={11} className="spin" /> {t('dash:pending.moving')}
                              </span>
                            )}
                            {task.run_status === 'executing' && (
                              <button
                                className="btn sm danger kanban-stop"
                                onClick={() => void stop(task)}
                                disabled={Boolean(stopping[task.id])}
                                aria-label={t('dash:expand.stopTask')}
                                title={t('dash:expand.stopTask')}
                              >
                                {stopping[task.id] ? (
                                  <Loader2 size={11} className="spin" />
                                ) : (
                                  <Square size={10} fill="currentColor" />
                                )}
                                {t('dash:expand.stop')}
                              </button>
                            )}
                            {onOpenTask && (
                              <button
                                className="icon-btn kanban-thread"
                                onClick={() => onOpenTask(task)}
                                aria-label={t('dash:expand.openThread')}
                                title={t('dash:expand.openThread')}
                              >
                                <MessageSquare size={11} />
                              </button>
                            )}
                          </div>
                        </div>
                      </motion.article>
                    ))}
                  </AnimatePresence>
                )}
              </div>
            </section>
          )
        })}
      </div>

      {cancelled.length > 0 && (
        <details className="kanban-cancelled">
          <summary>
            <Ban size={12} aria-hidden />
            {t('dash:pending.cancelled')}
            <span className="kanban-count">{cancelled.length}</span>
          </summary>
          <ul className="kanban-cancelled-list">
            {cancelled.map((task) => (
              <li key={task.id}>
                <button className="kanban-cancel-title" onClick={() => setEditTask(task)}>
                  {task.title}
                </button>
                <button
                  className="btn sm ghost"
                  onClick={() => void move(task, 'todo')}
                  disabled={Boolean(moving[task.id])}
                >
                  {moving[task.id] ? <Loader2 size={11} className="spin" /> : <Check size={11} />}
                  {t('dash:pending.restore')}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}

      <AnimatePresence>
        {editTask && <TaskEditor task={editTask} onClose={() => setEditTask(null)} />}
      </AnimatePresence>
    </div>
  )
}
