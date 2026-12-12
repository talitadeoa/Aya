// Shared task editor. Every screen (overview, kanban, project detail) opens
// this same dialog and saves through `updateTask`, so the store stays the one
// source of truth — a saved edit shows up everywhere without local copies.

import { useEffect, useState } from 'react'
import { Check, Loader2, X } from 'lucide-react'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import { FullScreenSheet } from './FullScreen'
import type { Effort, Task, TaskStatus } from '../../lib/types'

const STATUSES: TaskStatus[] = ['todo', 'in_progress', 'blocked', 'done', 'cancelled']
const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh']
const PRIORITIES = [1, 2, 3, 4]

/** Parse a due date (ISO timestamp or bare date) into a local timestamp.
 *  Bare dates are anchored at noon so a timezone never shifts the day. */
export function dueTime(value: string | null | undefined): number | null {
  const text = value?.trim()
  if (!text) return null
  const date = /^\d{4}-\d{2}-\d{2}$/.test(text) ? new Date(`${text}T12:00:00`) : new Date(text)
  const time = date.getTime()
  return Number.isNaN(time) ? null : time
}

/** A task whose due date passed and is not finished. */
export function isDueOverdue(task: Task, now = Date.now()): boolean {
  if (task.status === 'done' || task.status === 'cancelled') return false
  const at = dueTime(task.due_at)
  return at !== null && at < now
}

/** Localized short date for a due timestamp, or null when unset. */
export function formatDue(value: string | null | undefined, lang: string): string | null {
  const at = dueTime(value)
  if (at === null) return null
  const date = new Date(at)
  const sameYear = date.getFullYear() === new Date().getFullYear()
  return new Intl.DateTimeFormat(lang, {
    day: 'numeric',
    month: 'short',
    ...(sameYear ? {} : { year: 'numeric' }),
  }).format(date)
}

/** `YYYY-MM-DD` for `<input type="date">`, from any due value. */
export function dueInputValue(value: string | null | undefined): string {
  const at = dueTime(value)
  if (at === null) return ''
  const date = new Date(at)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function TaskEditor({ task, onClose }: { task: Task; onClose: () => void }) {
  const { t } = useI18n()
  const projects = useApp((s) => s.projects)
  const updateTask = useApp((s) => s.updateTask)
  const [title, setTitle] = useState(task.title)
  const [description, setDescription] = useState(task.description)
  const [status, setStatus] = useState<TaskStatus>(task.status)
  const [priority, setPriority] = useState(task.priority)
  const [effort, setEffort] = useState<Effort>(task.effort)
  const [milestone, setMilestone] = useState(task.milestone ?? '')
  const [due, setDue] = useState(dueInputValue(task.due_at))
  const [projectId, setProjectId] = useState(task.project_id ?? '')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!saved) return
    const timer = window.setTimeout(onClose, 650)
    return () => window.clearTimeout(timer)
  }, [saved, onClose])

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!title.trim() || saving) return
    setSaving(true)
    setError(null)
    const body: Partial<Task> = {
      title: title.trim(),
      description: description.trim(),
      status,
      priority,
      effort,
      // The API drops explicit nulls, so an empty string is how a field is
      // cleared; the UI treats '' as "unset" everywhere.
      milestone: milestone.trim(),
      due_at: due ? `${due}T12:00:00` : '',
    }
    // Moving between projects, or detaching to "sem projeto" (empty string).
    if (projectId !== (task.project_id ?? '')) body.project_id = projectId
    try {
      await updateTask(task.id, body)
      setSaved(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('dash:tasks.saveError'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <FullScreenSheet title={t('dash:tasks.edit')} subtitle={task.title} onClose={onClose}>
      <form className="task-editor" onSubmit={submit}>
        <div className="field">
          <label htmlFor="te-title">{t('dash:tasks.title_field')}</label>
          <input
            id="te-title"
            className="input"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            autoFocus
          />
        </div>

        <div className="field">
          <label htmlFor="te-desc">{t('dash:tasks.description')}</label>
          <textarea
            id="te-desc"
            className="textarea"
            rows={4}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>

        <div className="editor-grid">
          <div className="field">
            <label htmlFor="te-status">{t('dash:tasks.statusLabel')}</label>
            <select
              id="te-status"
              className="select"
              value={status}
              onChange={(event) => setStatus(event.target.value as TaskStatus)}
            >
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {t(`dash:tasks.status.${value}`)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="te-priority">{t('dash:tasks.priority')}</label>
            <select
              id="te-priority"
              className="select"
              value={priority}
              onChange={(event) => setPriority(Number(event.target.value))}
            >
              {PRIORITIES.map((value) => (
                <option key={value} value={value}>
                  {t(`dash:tasks.priority.${value}`)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="te-effort">{t('dash:tasks.effort')}</label>
            <select
              id="te-effort"
              className="select"
              value={effort}
              onChange={(event) => setEffort(event.target.value as Effort)}
            >
              {EFFORTS.map((value) => (
                <option key={value} value={value}>
                  {t(`common:effort.${value}`)}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="editor-grid two">
          <div className="field">
            <label htmlFor="te-milestone">{t('dash:tasks.milestone')}</label>
            <input
              id="te-milestone"
              className="input"
              value={milestone}
              onChange={(event) => setMilestone(event.target.value)}
              placeholder={t('dash:tasks.milestonePlaceholder')}
            />
          </div>
          <div className="field">
            <label htmlFor="te-due">{t('dash:tasks.dueDate')}</label>
            <div className="editor-due">
              <input
                id="te-due"
                type="date"
                className="input"
                value={due}
                onChange={(event) => setDue(event.target.value)}
              />
              {due && (
                <button
                  type="button"
                  className="icon-btn editor-clear"
                  onClick={() => setDue('')}
                  aria-label={t('dash:tasks.clearDue')}
                  title={t('dash:tasks.clearDue')}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          </div>
        </div>

        <div className="field">
          <label htmlFor="te-project">{t('dash:tasks.project')}</label>
          <select
            id="te-project"
            className="select"
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
          >
            <option value="">{t('dash:tasks.noProject')}</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
        </div>

        {error && <p className="form-error">{error}</p>}

        <div className="form-actions">
          <button type="button" className="btn ghost sm" onClick={onClose}>
            {t('common:action.cancel')}
          </button>
          <button type="submit" className="btn primary sm" disabled={saving || !title.trim()}>
            {saving ? (
              <Loader2 size={12} className="spin" />
            ) : saved ? (
              <Check size={12} />
            ) : null}
            {saved ? t('common:status.saved') : t('common:action.save')}
          </button>
        </div>
      </form>
    </FullScreenSheet>
  )
}
