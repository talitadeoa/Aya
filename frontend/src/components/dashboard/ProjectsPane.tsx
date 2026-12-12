// Projects: editorial card list that opens an in-pane detail with editable
// fields, status-grouped tasks, milestones, subtasks and per-task runs.

import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  ArrowLeft,
  CalendarDays,
  ChevronDown,
  ChevronRight,
  CornerDownRight,
  Folder,
  FolderKanban,
  GitBranch,
  Loader2,
  Pencil,
  Play,
  Plus,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Effort, Project, ProjectStatus, Task, TaskStatus } from '../../lib/types'
import { formatDue, isDueOverdue, TaskEditor } from './TaskEditor'
import { useConfirm } from '../ConfirmDialog'

const CATEGORIES = [
  'software',
  'music',
  'video',
  'research',
  'study',
  'automation',
  'personal',
  'general',
] as const

const STATUSES: ProjectStatus[] = ['active', 'paused', 'done', 'archived']
const TASK_STATUS_ORDER: TaskStatus[] = ['in_progress', 'todo', 'blocked', 'done', 'cancelled']
const STATUS_CYCLE: TaskStatus[] = ['todo', 'in_progress', 'done', 'blocked', 'cancelled']
const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh']

const OPEN_STATUSES = new Set<TaskStatus>(['todo', 'in_progress', 'blocked'])

function nextStatus(status: TaskStatus): TaskStatus {
  const idx = STATUS_CYCLE.indexOf(status)
  return STATUS_CYCLE[(idx + 1) % STATUS_CYCLE.length]
}

function statusTone(status: TaskStatus): string {
  switch (status) {
    case 'done':
      return 'success'
    case 'in_progress':
      return 'accent'
    case 'blocked':
      return 'danger'
    case 'cancelled':
      return 'muted'
    default:
      return ''
  }
}

/** Translated project category with the raw value as fallback. */
function categoryLabel(t: (key: string) => string, category: string): string {
  const key = `dash:projects.category.${category}`
  const translated = t(key)
  return translated === key ? category : translated
}

interface Props {
  focusProjectId?: string | null
  onFocusHandled?: () => void
}

export function ProjectsPane({ focusProjectId, onFocusHandled }: Props) {
  const { t } = useI18n()
  const projects = useApp((s) => s.projects)
  const tasks = useApp((s) => s.tasks)
  const createProject = useApp((s) => s.createProject)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [showNewProject, setShowNewProject] = useState(false)

  useEffect(() => {
    if (focusProjectId) {
      setSelectedId(focusProjectId)
      onFocusHandled?.()
    }
    // `onFocusHandled` is a stable parent callback; focusProjectId drives this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusProjectId])

  // A deleted / missing project falls back to the list.
  const selected = projects.find((project) => project.id === selectedId) ?? null
  useEffect(() => {
    if (selectedId && !projects.some((project) => project.id === selectedId)) setSelectedId(null)
  }, [projects, selectedId])

  const tasksFor = useMemo(() => {
    const map = new Map<string, Task[]>()
    for (const task of tasks) {
      if (!task.project_id) continue
      const list = map.get(task.project_id) ?? []
      list.push(task)
      map.set(task.project_id, list)
    }
    return map
  }, [tasks])

  const [boardTab, setBoardTab] = useState<'all' | 'active' | 'upcoming'>('all')
  const projectHasActive = (projectId: string) =>
    (tasksFor.get(projectId) ?? []).some(
      (task) =>
        ['executing', 'planning', 'validating'].includes(task.run_status || '') ||
        task.status === 'blocked',
    )
  const projectHasUpcoming = (projectId: string) =>
    (tasksFor.get(projectId) ?? []).some((task) => task.status === 'todo' && !task.run_status)
  const activeProjects = projects.filter((project) => projectHasActive(project.id))
  const upcomingProjects = projects.filter(
    (project) => !projectHasActive(project.id) || projectHasUpcoming(project.id),
  )
  const shownProjects =
    boardTab === 'active' ? activeProjects : boardTab === 'upcoming' ? upcomingProjects : projects

  /** Tasks a group row lists for the current tab: live work, next up, or everything. */
  const tasksForTab = (list: Task[]): Task[] => {
    if (boardTab === 'active') {
      return list.filter(
        (task) =>
          ['executing', 'planning', 'validating'].includes(task.run_status || '') ||
          task.status === 'blocked',
      )
    }
    if (boardTab === 'upcoming') return list.filter((task) => task.status === 'todo' && !task.run_status)
    return list
  }

  return (
    <div className="dash-pane projects-pane">
      <AnimatePresence mode="wait" initial={false}>
        {selected ? (
          <motion.div
            key={`detail-${selected.id}`}
            initial={{ opacity: 0, x: 14 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -10 }}
            transition={{ duration: 0.22 }}
          >
            <ProjectDetail
              project={selected}
              tasks={tasksFor.get(selected.id) ?? []}
              onBack={() => setSelectedId(null)}
            />
          </motion.div>
        ) : (
          <motion.div
            key="list"
            initial={{ opacity: 0, x: -10 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 14 }}
            transition={{ duration: 0.22 }}
          >
            <header className="pane-head">
              <div>
                <span className="pane-eyebrow">{t('dash:projects.eyebrow')}</span>
                <h2 className="pane-title">{t('dash:projects.title')}</h2>
                <p className="pane-sub">{t('dash:projects.subtitle')}</p>
              </div>
              <button className="btn sm primary" onClick={() => setShowNewProject((value) => !value)}>
                {showNewProject ? <X size={13} /> : <Plus size={13} />}
                {t('dash:projects.new')}
              </button>
            </header>

            <AnimatePresence initial={false}>
              {showNewProject && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  className="form-reveal"
                >
                  <NewProjectForm
                    onCreate={async (body) => {
                      await createProject(body)
                      setShowNewProject(false)
                    }}
                    onCancel={() => setShowNewProject(false)}
                  />
                </motion.div>
              )}
            </AnimatePresence>

            {projects.length === 0 ? (
              <div className="empty empty-card">
                <FolderKanban size={26} aria-hidden />
                <p>{t('dash:projects.empty')}</p>
                <p className="hint">{t('dash:projects.emptyHint')}</p>
              </div>
            ) : (
              <>
                <div className="project-tabs" role="tablist">
                  <button
                    role="tab"
                    aria-selected={boardTab === 'all'}
                    className={`project-tab ${boardTab === 'all' ? 'active' : ''}`}
                    onClick={() => setBoardTab('all')}
                  >
                    {t('dash:expand.all')}
                    <span className="tag-count">{projects.length}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={boardTab === 'active'}
                    className={`project-tab ${boardTab === 'active' ? 'active' : ''}`}
                    onClick={() => setBoardTab('active')}
                  >
                    {t('dash:expand.active')}
                    <span className="tag-count">{activeProjects.length}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={boardTab === 'upcoming'}
                    className={`project-tab ${boardTab === 'upcoming' ? 'active' : ''}`}
                    onClick={() => setBoardTab('upcoming')}
                  >
                    {t('dash:expand.upcoming')}
                    <span className="tag-count">{upcomingProjects.length}</span>
                  </button>
                </div>
              <div className="project-groups">
                {shownProjects.length === 0 && (
                  <div className="empty empty-card">
                    <FolderKanban size={22} aria-hidden />
                    <p>
                      {boardTab === 'active' ? t('dash:expand.noneActive') : t('dash:expand.noneUpcoming')}
                    </p>
                  </div>
                )}
                {shownProjects.map((project) => {
                  const list = tasksFor.get(project.id) ?? []
                  const done = list.filter((task) => task.status === 'done').length
                  const total = list.length || project.progress?.total || 0
                  const doneCount = list.length ? done : project.progress?.done ?? 0
                  const open = list.filter((task) => OPEN_STATUSES.has(task.status)).length
                  const ratio = total > 0 ? Math.min(1, doneCount / total) : 0
                  const visibleList = tasksForTab(list)
                  return (
                    <details key={project.id} className="project-group" open={visibleList.length > 0}>
                      <summary className="project-group-summary">
                        <span className="project-avatar sm" aria-hidden>
                          {project.name.slice(0, 2).toUpperCase()}
                        </span>
                        <span className="project-group-name">{project.name}</span>
                        <span className={`chip status-${project.status}`}>
                          {t(`dash:projects.status.${project.status}`)}
                        </span>
                        <span className="hint">{visibleList.length}</span>
                        <button
                          className="btn sm ghost project-group-open"
                          onClick={(event) => {
                            event.preventDefault()
                            setSelectedId(project.id)
                          }}
                        >
                          {t('dash:projects.open')} <ChevronRight size={12} />
                        </button>
                      </summary>
                      {visibleList.length > 0 && (
                        <ul className="project-group-tasks">
                          {visibleList.map((task) => (
                            <InlineTaskRow key={task.id} task={task} />
                          ))}
                        </ul>
                      )}
                      <InlineNewTask projectId={project.id} />
                      <div className="project-card-foot compact">
                        <span className="task-count">{t('dash:projects.openTasks', { n: open })}</span>
                        <span className="progress-inline" title={t('dash:projects.progress', { done: doneCount, total })}>
                          <span className="progress-track">
                            <span className="progress-fill" style={{ width: `${Math.round(ratio * 100)}%` }} />
                          </span>
                          <span className="progress-label">
                            {t('dash:projects.progress', { done: doneCount, total })}
                          </span>
                        </span>
                      </div>
                    </details>
                  )
                })}
              </div>
              </>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

// ------------------------------------------------------------------ new project

function NewProjectForm({
  onCreate,
  onCancel,
}: {
  onCreate: (body: Partial<Project> & { name: string }) => Promise<void>
  onCancel: () => void
}) {
  const { t } = useI18n()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState<string>('general')
  const [repo, setRepo] = useState('')
  const [localPath, setLocalPath] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim()) return
    setSaving(true)
    setError(null)
    try {
      await onCreate({
        name: name.trim(),
        description: description.trim(),
        category,
        status: 'active',
        goals: [],
        repo_url: repo.trim() || null,
        local_path: localPath.trim() || null,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setSaving(false)
    }
  }

  return (
    <form className="inline-form card" onSubmit={submit}>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="np-name">{t('dash:projects.name')}</label>
          <input
            id="np-name"
            className="input"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t('dash:projects.namePlaceholder')}
            autoFocus
          />
        </div>
        <div className="field">
          <label htmlFor="np-category">{t('dash:projects.category')}</label>
          <select id="np-category" className="select" value={category} onChange={(event) => setCategory(event.target.value)}>
            {CATEGORIES.map((value) => (
              <option key={value} value={value}>
                {t(`dash:projects.category.${value}`)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor="np-desc">{t('dash:projects.description')}</label>
        <textarea
          id="np-desc"
          className="textarea"
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="np-repo">{t('dash:projects.repo')}</label>
          <input id="np-repo" className="input" value={repo} onChange={(event) => setRepo(event.target.value)} />
        </div>
        <div className="field grow">
          <label htmlFor="np-path">{t('dash:projects.path')}</label>
          <input
            id="np-path"
            className="input"
            value={localPath}
            onChange={(event) => setLocalPath(event.target.value)}
          />
        </div>
      </div>
      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost sm" onClick={onCancel}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn primary sm" disabled={saving || !name.trim()}>
          {saving ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
          {t('common:action.create')}
        </button>
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ detail

function ProjectDetail({ project, tasks, onBack }: { project: Project; tasks: Task[]; onBack: () => void }) {
  const { t } = useI18n()
  const { confirm, dialog } = useConfirm()
  const updateProject = useApp((s) => s.updateProject)
  const deleteProject = useApp((s) => s.deleteProject)
  const createTask = useApp((s) => s.createTask)
  const [editing, setEditing] = useState(false)
  const [showTaskForm, setShowTaskForm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [collapsedMilestones, setCollapsedMilestones] = useState<Record<string, boolean>>({})

  const done = tasks.filter((task) => task.status === 'done').length
  const total = tasks.length || project.progress?.total || 0
  const doneCount = tasks.length ? done : project.progress?.done ?? 0
  const ratio = total ? Math.min(1, doneCount / total) : 0

  const remove = async () => {
    if (
      !(await confirm({
        title: t('dash:projects.deleteConfirm', { name: project.name }),
        confirmLabel: t('common:action.delete'),
        danger: true,
      }))
    ) {
      return
    }
    setDeleting(true)
    try {
      await deleteProject(project.id)
      onBack()
    } catch {
      setDeleting(false)
    }
  }

  return (
    <div className="project-detail">
      {dialog}
      <button className="back-link" onClick={onBack}>
        <ArrowLeft size={13} aria-hidden /> {t('dash:projects.all')}
      </button>

      <header className="detail-head">
        <div className="detail-heading">
          <div className="detail-title-row">
            <h2 className="pane-title">{project.name}</h2>
            <span className={`chip status-${project.status}`}>{t(`dash:projects.status.${project.status}`)}</span>
            <span className="chip">{categoryLabel(t, project.category)}</span>
          </div>
          {project.description && <p className="pane-sub">{project.description}</p>}
        </div>
        <div className="row">
          <button className="btn sm" onClick={() => setEditing((value) => !value)}>
            {editing ? <X size={12} /> : <Pencil size={12} />}
            {editing ? t('dash:projects.closeEdit') : t('dash:projects.edit')}
          </button>
          <button className="btn sm danger" onClick={() => void remove()} disabled={deleting}>
            {deleting ? <Loader2 size={12} className="spin" /> : <Trash2 size={12} />}
          </button>
        </div>
      </header>

      <div className="project-progress detail-progress">
        <div className="progress-track">
          <div className="progress-fill" style={{ width: `${Math.round(ratio * 100)}%` }} />
        </div>
        <span className="progress-label">{t('dash:projects.progress', { done: doneCount, total })}</span>
      </div>

      <div className="detail-meta">
        {project.repo_url && (
          <a className="meta-pill" href={project.repo_url} target="_blank" rel="noreferrer">
            <GitBranch size={12} aria-hidden /> {project.repo_url}
          </a>
        )}
        {project.local_path && (
          <span className="meta-pill">
            <Folder size={12} aria-hidden /> {project.local_path}
          </span>
        )}
      </div>

      <AnimatePresence initial={false}>
        {editing && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="form-reveal"
          >
            <ProjectEditForm project={project} onSave={updateProject} onDone={() => setEditing(false)} />
          </motion.div>
        )}
      </AnimatePresence>

      {project.goals.length > 0 && !editing && (
        <section className="goals-box">
          <h3 className="block-title">{t('dash:projects.goals')}</h3>
          <ul className="goals-list">
            {project.goals.map((goal, index) => (
              <li key={`${goal}-${index}`}>{goal}</li>
            ))}
          </ul>
        </section>
      )}

      <section className="tasks-section">
        <header className="block-head">
          <h3 className="block-title">
            <FolderKanban size={14} aria-hidden /> {t('dash:projects.tasks')}
            <span className="block-count">{tasks.length}</span>
          </h3>
          <button className="btn sm primary" onClick={() => setShowTaskForm((value) => !value)}>
            {showTaskForm ? <X size={12} /> : <Plus size={12} />}
            {t('dash:tasks.new')}
          </button>
        </header>

        <AnimatePresence initial={false}>
          {showTaskForm && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="form-reveal"
            >
              <TaskForm
                projectId={project.id}
                onCreate={async (body) => {
                  await createTask(project.id, body)
                  setShowTaskForm(false)
                }}
                onCancel={() => setShowTaskForm(false)}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {tasks.length === 0 ? (
          <div className="empty">
            <Plus size={18} aria-hidden />
            {t('dash:projects.noTasks')}
          </div>
        ) : (
          <div className="task-groups">
            {TASK_STATUS_ORDER.map((status) => {
              const group = tasks.filter(
                (task) => task.status === status && !hasParent(task, tasks),
              )
              if (group.length === 0) return null
              const milestoneNames = Array.from(
                new Set(group.map((task) => task.milestone).filter((value): value is string => Boolean(value))),
              )
              const loose = group.filter((task) => !task.milestone)
              return (
                <div key={status} className="task-group">
                  <div className="task-group-head">
                    <span className="task-group-title">{t(`dash:tasks.status.${status}`)}</span>
                    <span className="task-group-count">{group.length}</span>
                  </div>
                  {milestoneNames.map((milestone) => {
                    const collapsed = collapsedMilestones[`${project.id}:${status}:${milestone}`]
                    const milestoneTasks = group.filter((task) => task.milestone === milestone)
                    return (
                      <div key={milestone} className="milestone-block">
                        <button
                          className="milestone-head"
                          onClick={() =>
                            setCollapsedMilestones((prev) => ({
                              ...prev,
                              [`${project.id}:${status}:${milestone}`]: !collapsed,
                            }))
                          }
                          aria-expanded={!collapsed}
                        >
                          {collapsed ? <ChevronRight size={12} /> : <ChevronDown size={12} />}
                          <span className="milestone-name">{milestone}</span>
                          <span className="task-group-count">{milestoneTasks.length}</span>
                        </button>
                        <AnimatePresence initial={false}>
                          {!collapsed && (
                            <motion.div
                              initial={{ opacity: 0, height: 0 }}
                              animate={{ opacity: 1, height: 'auto' }}
                              exit={{ opacity: 0, height: 0 }}
                              className="milestone-body"
                            >
                              {milestoneTasks.map((task) => (
                                <TaskRow key={task.id} task={task} allTasks={tasks} depth={0} />
                              ))}
                            </motion.div>
                          )}
                        </AnimatePresence>
                      </div>
                    )
                  })}
                  {loose.map((task) => (
                    <TaskRow key={task.id} task={task} allTasks={tasks} depth={0} />
                  ))}
                </div>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}

function hasParent(task: Task, tasks: Task[]): boolean {
  return Boolean(task.parent_id && tasks.some((candidate) => candidate.id === task.parent_id))
}

// ------------------------------------------------------------- inline task row

/** Add a task from the list: type the title in a row that sits under the
 *  project's tasks, press Enter (or the + button) to create it, and the field
 *  stays open with the text cleared so several tasks go in a row. Escape closes. */
function InlineNewTask({ projectId }: { projectId: string }) {
  const { t } = useI18n()
  const createTask = useApp((s) => s.createTask)
  const inputRef = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (open) inputRef.current?.focus()
  }, [open])

  const create = async () => {
    const next = title.trim()
    if (!next || saving) return
    setSaving(true)
    setError(null)
    try {
      await createTask(projectId, { title: next, status: 'todo' })
      setTitle('')
      inputRef.current?.focus()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('dash:tasks.saveError'))
    } finally {
      setSaving(false)
    }
  }

  if (!open) {
    return (
      <button
        className="inline-add-task"
        onClick={() => setOpen(true)}
        aria-label={t('dash:tasks.new')}
      >
        <Plus size={12} aria-hidden /> {t('dash:tasks.new')}
      </button>
    )
  }

  return (
    <div className="inline-add-form">
      <div className="inline-add-row">
        <Plus size={12} className="inline-add-mark" aria-hidden />
        <input
          ref={inputRef}
          className="inline-title inline-add-input"
          value={title}
          disabled={saving}
          placeholder={t('dash:tasks.newPlaceholder')}
          aria-label={t('dash:tasks.title_field')}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void create()
            } else if (event.key === 'Escape') {
              setTitle('')
              setOpen(false)
            }
          }}
          onBlur={(event) => {
            // Keep the row open when focus moves to the + button beside it.
            const next = event.relatedTarget
            const stayed = next instanceof Node && event.currentTarget.parentElement?.contains(next)
            if (!title.trim() && !stayed) setOpen(false)
          }}
        />
        <button
          className="btn sm primary"
          onClick={() => void create()}
          disabled={saving || !title.trim()}
        >
          {saving ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
          {t('common:action.add')}
        </button>
      </div>
      {error && <p className="form-error inline-task-error">{error}</p>}
    </div>
  )
}

/** A task inside a project group on the list screen. Only its title edits here,
 *  in place: Enter or blur saves, Escape reverts. Everything else — status,
 *  description, milestone, due date — lives in the project detail. */
function InlineTaskRow({ task }: { task: Task }) {
  const { t } = useI18n()
  const tasks = useApp((s) => s.tasks)
  const updateTask = useApp((s) => s.updateTask)
  const cancel = useRef(false)
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const children = tasks.filter((candidate) => candidate.parent_id === task.id)
  const running = ['executing', 'planning', 'validating'].includes(task.run_status || '')

  const commit = async () => {
    // Escape flags the blur that follows, so leaving the field discards.
    if (cancel.current) {
      cancel.current = false
      setDraft(null)
      return
    }
    if (draft === null || busy) return
    const next = draft.trim()
    if (!next || next === task.title) {
      setDraft(null)
      return
    }
    setBusy(true)
    setError(null)
    try {
      await updateTask(task.id, { title: next })
      setDraft(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('dash:tasks.saveError'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="inline-task">
      <div className={`inline-task-row status-${task.status}`}>
        <span className={`status-chip tone-${statusTone(task.status)}`}>
          <span className="status-pip" aria-hidden />
          {t(`dash:tasks.status.${task.status}`)}
        </span>

        <input
          className="inline-title"
          value={draft ?? task.title}
          disabled={busy || running}
          aria-label={t('dash:tasks.title_field')}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => void commit()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              event.currentTarget.blur()
            } else if (event.key === 'Escape') {
              cancel.current = true
              setDraft(null)
              event.currentTarget.blur()
            }
          }}
        />

        {running && (
          <span className="chip accent inline-flag">
            <span className="dot pulse" /> {t('dash:tasks.running')}
          </span>
        )}
        {!running && task.status === 'blocked' && (
          <span className="chip warning inline-flag">{t('dash:expand.awaitingApproval')}</span>
        )}
      </div>
      {error && <p className="form-error inline-task-error">{error}</p>}
      {children.length > 0 && (
        <ul className="project-group-tasks inline-subtasks">
          {children.map((child) => (
            <InlineTaskRow key={child.id} task={child} />
          ))}
        </ul>
      )}
    </li>
  )
}

// ------------------------------------------------------------------ task row

function TaskRow({ task, allTasks, depth }: { task: Task; allTasks: Task[]; depth: number }) {
  const { t, lang } = useI18n()
  const { confirm, dialog } = useConfirm()
  const updateTask = useApp((s) => s.updateTask)
  const deleteTask = useApp((s) => s.deleteTask)
  const refreshTasks = useApp((s) => s.refreshTasks)
  const [effort, setEffort] = useState<Effort>(task.effort)
  const [running, setRunning] = useState(false)
  const [runState, setRunState] = useState<string | null>(null)
  const [showDesc, setShowDesc] = useState(false)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    setEffort(task.effort)
  }, [task.effort])

  const children = allTasks.filter((candidate) => candidate.parent_id === task.id)
  const isRunning = running || runState === 'executing' || task.run_status === 'executing'
  const overdue = isDueOverdue(task)
  const dueLabel = formatDue(task.due_at, lang)

  const cycleStatus = async () => {
    if (busy) return
    setBusy(true)
    try {
      await updateTask(task.id, { status: nextStatus(task.status) })
    } catch {
      /* keep the old status; the next WS refresh reconciles */
    } finally {
      setBusy(false)
    }
  }

  const run = async () => {
    setRunning(true)
    setRunState('queued')
    try {
      const result = await api.tasks.run(task.id, effort)
      setRunState(result.state)
      await refreshTasks()
      window.setTimeout(() => setRunState(null), 4000)
    } catch {
      setRunState(null)
    } finally {
      setRunning(false)
    }
  }

  const remove = async () => {
    if (
      !(await confirm({
        title: t('dash:tasks.deleteConfirm'),
        confirmLabel: t('common:action.delete'),
        danger: true,
      }))
    ) {
      return
    }
    try {
      await deleteTask(task.id)
    } catch {
      /* nothing to roll back: the task keeps existing */
    }
  }

  return (
    <div className={`task-item depth-${Math.min(depth, 3)}`}>
      {dialog}
      <div className="task-row">
        {depth > 0 && <CornerDownRight size={12} className="subtask-mark" aria-hidden />}
        <button
          className={`status-btn tone-${statusTone(task.status)}`}
          onClick={() => void cycleStatus()}
          disabled={busy}
          title={t('dash:tasks.statusClick', { status: t(`dash:tasks.status.${nextStatus(task.status)}`) })}
        >
          <span className="status-pip" aria-hidden />
          {t(`dash:tasks.status.${task.status}`)}
        </button>
        <span className={`priority-pip p${task.priority}`} title={t(`dash:tasks.priority.${task.priority}`)}>
          {task.priority}
        </span>
        <button className="task-title" onClick={() => setShowDesc((value) => !value)}>
          {task.title}
          {task.description && <ChevronDown size={11} className={showDesc ? 'flip' : ''} aria-hidden />}
        </button>
        {dueLabel && (
          <span
            className={`task-due${overdue ? ' overdue' : ''}`}
            title={overdue ? t('dash:tasks.overdue') : t('dash:tasks.dueDate')}
          >
            <CalendarDays size={10} aria-hidden /> {overdue ? t('dash:tasks.overdue') : dueLabel}
          </span>
        )}
        <div className="task-actions">
          <button
            className="icon-btn task-edit"
            onClick={() => setEditing(true)}
            title={t('dash:tasks.edit')}
            aria-label={t('dash:tasks.edit')}
          >
            <Pencil size={12} />
          </button>
          <select
            className="select effort-select"
            value={effort}
            onChange={(event) => setEffort(event.target.value as Effort)}
            aria-label={t('dash:tasks.effortLabel')}
            title={t('dash:tasks.effortLabel')}
          >
            {EFFORTS.map((value) => (
              <option key={value} value={value}>
                {t(`common:effort.${value}`)}
              </option>
            ))}
          </select>
          <button
            className="btn sm"
            onClick={() => void run()}
            disabled={isRunning}
            title={t('dash:tasks.startRun', { effort: t(`common:effort.${effort}`) })}
          >
            {isRunning ? <Loader2 size={12} className="spin" /> : <Play size={12} aria-hidden />}
            {isRunning ? t('dash:tasks.running') : t('dash:tasks.run')}
          </button>
          <button className="icon-btn task-delete" onClick={() => void remove()} title={t('common:action.delete')}>
            <Trash2 size={12} />
          </button>
        </div>
      </div>
      <AnimatePresence initial={false}>
        {showDesc && task.description && (
          <motion.p
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="task-desc"
          >
            {task.description}
          </motion.p>
        )}
      </AnimatePresence>
      {children.length > 0 && (
        <div className="subtasks">
          {children.map((child) => (
            <TaskRow key={child.id} task={child} allTasks={allTasks} depth={depth + 1} />
          ))}
        </div>
      )}
      <AnimatePresence>
        {editing && <TaskEditor task={task} onClose={() => setEditing(false)} />}
      </AnimatePresence>
    </div>
  )
}

// ------------------------------------------------------------------ task form

function TaskForm({
  projectId,
  onCreate,
  onCancel,
}: {
  projectId: string
  onCreate: (body: Partial<Task> & { title: string }) => Promise<void>
  onCancel: () => void
}) {
  const { t } = useI18n()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [priority, setPriority] = useState(2)
  const [effort, setEffort] = useState<Effort>('medium')
  const [milestone, setMilestone] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!title.trim()) return
    setSaving(true)
    setError(null)
    try {
      await onCreate({
        title: title.trim(),
        description: description.trim(),
        priority,
        effort,
        milestone: milestone.trim() || null,
        status: 'todo',
        project_id: projectId,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setSaving(false)
    }
  }

  return (
    <form className="inline-form card task-form" onSubmit={submit}>
      <div className="field">
        <label htmlFor={`tf-${projectId}-title`}>{t('dash:tasks.title_field')}</label>
        <input
          id={`tf-${projectId}-title`}
          className="input"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          autoFocus
        />
      </div>
      <div className="field">
        <label htmlFor={`tf-${projectId}-desc`}>{t('dash:tasks.description')}</label>
        <textarea
          id={`tf-${projectId}-desc`}
          className="textarea"
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor={`tf-${projectId}-priority`}>{t('dash:tasks.priority')}</label>
          <select
            id={`tf-${projectId}-priority`}
            className="select"
            value={priority}
            onChange={(event) => setPriority(Number(event.target.value))}
          >
            {[1, 2, 3, 4].map((value) => (
              <option key={value} value={value}>
                {t(`dash:tasks.priority.${value}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="field grow">
          <label htmlFor={`tf-${projectId}-effort`}>{t('dash:tasks.effort')}</label>
          <select
            id={`tf-${projectId}-effort`}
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
        <div className="field grow">
          <label htmlFor={`tf-${projectId}-milestone`}>{t('dash:tasks.milestone')}</label>
          <input
            id={`tf-${projectId}-milestone`}
            className="input"
            value={milestone}
            onChange={(event) => setMilestone(event.target.value)}
            placeholder={t('dash:tasks.milestonePlaceholder')}
          />
        </div>
      </div>
      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost sm" onClick={onCancel}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn primary sm" disabled={saving || !title.trim()}>
          {saving ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
          {t('common:action.add')}
        </button>
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ edit form

function ProjectEditForm({
  project,
  onSave,
  onDone,
}: {
  project: Project
  onSave: (id: string, body: Partial<Project>) => Promise<void>
  onDone: () => void
}) {
  const { t } = useI18n()
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description)
  const [category, setCategory] = useState(project.category)
  const [status, setStatus] = useState<ProjectStatus>(project.status)
  const [goals, setGoals] = useState(project.goals.join('\n'))
  const [repo, setRepo] = useState(project.repo_url ?? '')
  const [localPath, setLocalPath] = useState(project.local_path ?? '')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const categories = CATEGORIES.includes(category as (typeof CATEGORIES)[number])
    ? CATEGORIES
    : ([...CATEGORIES, category] as readonly string[])

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim()) return
    setSaving(true)
    setError(null)
    try {
      await onSave(project.id, {
        name: name.trim(),
        description: description.trim(),
        category,
        status,
        goals: goals
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
        repo_url: repo.trim() || null,
        local_path: localPath.trim() || null,
      })
      setSaved(true)
      window.setTimeout(() => setSaved(false), 1800)
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="inline-form card project-edit" onSubmit={submit}>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="pe-name">{t('dash:projects.name')}</label>
          <input id="pe-name" className="input" value={name} onChange={(event) => setName(event.target.value)} autoFocus />
        </div>
        <div className="field">
          <label htmlFor="pe-category">{t('dash:projects.category')}</label>
          <select id="pe-category" className="select" value={category} onChange={(event) => setCategory(event.target.value)}>
            {categories.map((value) => (
              <option key={value} value={value}>
                {categoryLabel(t, value)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="pe-status">{t('dash:projects.status')}</label>
          <select
            id="pe-status"
            className="select"
            value={status}
            onChange={(event) => setStatus(event.target.value as ProjectStatus)}
          >
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {t(`dash:projects.status.${value}`)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor="pe-desc">{t('dash:projects.description')}</label>
        <textarea
          id="pe-desc"
          className="textarea"
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="pe-goals">{t('dash:projects.goals')}</label>
        <textarea
          id="pe-goals"
          className="textarea"
          rows={3}
          value={goals}
          onChange={(event) => setGoals(event.target.value)}
          placeholder={t('dash:projects.goalsHint')}
        />
      </div>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="pe-repo">{t('dash:projects.repo')}</label>
          <input id="pe-repo" className="input" value={repo} onChange={(event) => setRepo(event.target.value)} />
        </div>
        <div className="field grow">
          <label htmlFor="pe-path">{t('dash:projects.path')}</label>
          <input
            id="pe-path"
            className="input"
            value={localPath}
            onChange={(event) => setLocalPath(event.target.value)}
          />
        </div>
      </div>
      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost sm" onClick={onDone}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn primary sm" disabled={saving || !name.trim()}>
          {saving && <Loader2 size={12} className="spin" />}
          {saved ? t('common:status.saved') : t('common:action.save')}
        </button>
      </div>
    </form>
  )
}
