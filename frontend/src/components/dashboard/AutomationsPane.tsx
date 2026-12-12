// Automations: deterministic specs first. Each card shows the trigger, the
// action's determinism class, last/next run, and inline history.

import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  CalendarDays,
  Clock,
  History,
  List,
  Loader2,
  Pencil,
  Play,
  Plus,
  Power,
  RefreshCw,
  Terminal,
  Trash2,
  Workflow,
  X,
  Zap,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Automation, AutomationRun } from '../../lib/types'
import { timeAgo } from './NotificationsPane'
import { AutomationWeek } from './AutomationWeek'
import { useConfirm } from '../ConfirmDialog'

type ActionType = 'command' | 'script' | 'http' | 'llm'
type AutoKind = Automation['kind']

const ACTION_TYPES: ActionType[] = ['command', 'script', 'http', 'llm']
const AUTO_KINDS: AutoKind[] = ['schedule', 'watch', 'prompt']

function actionTypeOf(auto: Automation): ActionType {
  const raw = String(auto.action?.type ?? '')
  if (raw === 'command' || raw === 'script' || raw === 'http' || raw === 'llm') return raw
  if (raw === 'notify') return 'command'
  return auto.kind === 'prompt' ? 'llm' : 'command'
}

function isDeterministic(auto: Automation): boolean {
  if (auto.kind === 'prompt') return false
  const type = actionTypeOf(auto)
  return type === 'command' || type === 'script' || type === 'http'
}

function formatStamp(value: string | null, fallback: string): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(undefined, {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function statusTone(status: string | null): string {
  if (!status) return ''
  if (status === 'ok' || status === 'done' || status === 'success') return 'success'
  if (status === 'error' || status === 'failed') return 'danger'
  if (status === 'running') return 'accent'
  return 'warning'
}

const KNOWN_RUN_STATUS = new Set(['ok', 'error', 'running', 'done', 'failed', 'success', 'skipped'])

function statusLabel(status: string, t: (key: string) => string): string {
  return KNOWN_RUN_STATUS.has(status) ? t(`dash:automations.status.${status}`) : status
}

type PaneView = 'week' | 'list'

export function AutomationsPane() {
  const { t } = useI18n()
  const { confirm, dialog } = useConfirm()
  const automations = useApp((s) => s.automations)
  const refreshAutomations = useApp((s) => s.refreshAutomations)
  const [showNew, setShowNew] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [view, setView] = useState<PaneView>('week')
  // Set when the week popover asks to edit: the list view expands that card.
  const [editTarget, setEditTarget] = useState<string | null>(null)

  const openEdit = (auto: Automation) => {
    setEditTarget(auto.id)
    setView('list')
  }

  const toggle = async (auto: Automation) => {
    setError(null)
    try {
      await api.automations.update(auto.id, { enabled: auto.enabled ? 0 : 1 })
      await refreshAutomations()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }
  const runNow = async (auto: Automation) => {
    setError(null)
    try {
      const result = await api.automations.run(auto.id)
      if (result && (result.state === 'error' || result.state === 'failed')) {
        setError(t('dash:automations.runFailed', { output: (result.output || '').slice(0, 240) }))
      }
      await refreshAutomations()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const remove = async (auto: Automation) => {
    if (
      !(await confirm({
        title: t('dash:automations.deleteConfirm', { name: auto.name }),
        confirmLabel: t('common:action.delete'),
        danger: true,
      }))
    ) {
      return
    }
    setError(null)
    try {
      await api.automations.remove(auto.id)
      await refreshAutomations()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className="dash-pane automations-pane">
      {dialog}
      <header className="pane-head">
        <div>
          <span className="pane-eyebrow">{t('dash:automations.eyebrow')}</span>
          <h2 className="pane-title">{t('dash:automations.title')}</h2>
          <p className="pane-sub">{t('dash:automations.subtitle')}</p>
        </div>
        <div className="auto-pane-tools">
          <div
            className="segmented auto-view-toggle"
            role="tablist"
            aria-label={t('dash:automations.title')}
            onKeyDown={(event) => {
              if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
              event.preventDefault()
              const next: PaneView =
                event.key === 'ArrowRight'
                  ? view === 'week'
                    ? 'list'
                    : 'week'
                  : view === 'list'
                    ? 'week'
                    : 'list'
              setView(next)
              document.getElementById(next === 'week' ? 'auto-tab-week' : 'auto-tab-list')?.focus()
            }}
          >
            <button
              type="button"
              role="tab"
              id="auto-tab-week"
              aria-selected={view === 'week'}
              aria-controls="auto-panel-week"
              tabIndex={view === 'week' ? 0 : -1}
              className={view === 'week' ? 'active' : ''}
              onClick={() => setView('week')}
            >
              <CalendarDays size={12} aria-hidden />
              {t('dash:automations.week.view')}
            </button>
            <button
              type="button"
              role="tab"
              id="auto-tab-list"
              aria-selected={view === 'list'}
              aria-controls="auto-panel-list"
              tabIndex={view === 'list' ? 0 : -1}
              className={view === 'list' ? 'active' : ''}
              onClick={() => setView('list')}
            >
              <List size={12} aria-hidden />
              {t('dash:automations.list.view')}
            </button>
          </div>
          <div className="row">
            <button className="btn sm ghost icon" onClick={() => void refreshAutomations()} title={t('common:action.refresh')}>
              <RefreshCw size={13} />
            </button>
            <button className="btn sm primary" onClick={() => setShowNew((value) => !value)}>
              {showNew ? <X size={13} /> : <Plus size={13} />}
              {t('dash:automations.new')}
            </button>
          </div>
        </div>
      </header>

      {error && <p className="form-error banner">{error}</p>}

      <AnimatePresence initial={false}>
        {showNew && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="form-reveal"
          >
            <AutomationForm
              onSubmit={async (body) => {
                await api.automations.create(body)
                await refreshAutomations()
                setShowNew(false)
              }}
              onCancel={() => setShowNew(false)}
            />
          </motion.div>
        )}
      </AnimatePresence>

      {automations.length === 0 ? (
        <div className="empty empty-card">
          <Workflow size={26} aria-hidden />
          <p>{t('dash:automations.empty')}</p>
        </div>
      ) : view === 'week' ? (
        <div id="auto-panel-week" role="tabpanel" aria-labelledby="auto-tab-week">
          <AutomationWeek onEdit={openEdit} />
        </div>
      ) : (
        <div
          id="auto-panel-list"
          role="tabpanel"
          aria-labelledby="auto-tab-list"
          className="automation-list"
        >
          {automations.map((auto) => (
            <AutomationCard
              key={auto.id}
              auto={auto}
              openEdit={auto.id === editTarget}
              onEditHandled={() => setEditTarget(null)}
              onToggle={() => toggle(auto)}
              onRun={() => runNow(auto)}
              onDelete={() => void remove(auto)}
              onSaved={() => void refreshAutomations()}
            />
          ))}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ card

function AutomationCard({
  auto,
  openEdit,
  onEditHandled,
  onToggle,
  onRun,
  onDelete,
  onSaved,
}: {
  auto: Automation
  /** Opened from the week popover: expand this card's inline edit form. */
  openEdit?: boolean
  onEditHandled?: () => void
  onToggle: () => Promise<void>
  onRun: () => Promise<void>
  onDelete: () => void
  onSaved: () => void
}) {
  const { t } = useI18n()
  const live = useApp((s) => s.automationRuns[auto.id])
  const [editing, setEditing] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [runs, setRuns] = useState<AutomationRun[] | null>(null)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [toggling, setToggling] = useState(false)
  const cardRef = useRef<HTMLElement>(null)

  // The week popover's "edit" hands us a one-shot request to open this card.
  useEffect(() => {
    if (!openEdit) return
    setEditing(true)
    onEditHandled?.()
    cardRef.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }, [openEdit]) // eslint-disable-line react-hooks/exhaustive-deps

  const enabled = Boolean(auto.enabled)
  const type = actionTypeOf(auto)
  const deterministic = isDeterministic(auto)
  const cron = typeof auto.trigger?.cron === 'string' ? auto.trigger.cron : null
  const urls = Array.isArray(auto.trigger?.urls)
    ? (auto.trigger.urls as unknown[]).map(String)
    : typeof auto.trigger?.url === 'string'
      ? [auto.trigger.url]
      : []

  const loadHistory = async () => {
    setHistoryError(null)
    try {
      setRuns(await api.automations.runs(auto.id))
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : String(err))
    }
  }

  useEffect(() => {
    if (historyOpen && runs === null) void loadHistory()
  }, [historyOpen, runs]) // eslint-disable-line react-hooks/exhaustive-deps

  const run = async () => {
    setRunning(true)
    try {
      await onRun()
      if (historyOpen) await loadHistory()
    } finally {
      setRunning(false)
    }
  }

  const toggle = async () => {
    setToggling(true)
    try {
      await onToggle()
    } finally {
      setToggling(false)
    }
  }

  return (
    <article ref={cardRef} className={`automation-card${enabled ? '' : ' off'}`}>
      <div className="auto-top">
        <button
          type="button"
          role="switch"
          aria-checked={enabled}
          aria-label={enabled ? t('dash:automations.enabled') : t('dash:automations.disabled')}
          className={`switch${enabled ? ' on' : ''}`}
          onClick={() => void toggle()}
          disabled={toggling}
          title={enabled ? t('dash:automations.enabled') : t('dash:automations.disabled')}
        >
          <span className="switch-thumb" />
        </button>
        <div className="auto-headline">
          <span className="auto-name">{auto.name}</span>
          <span className="auto-chips">
            <span className="chip">{t(`dash:automations.kind.${auto.kind}`)}</span>
            <span className={`chip ${deterministic ? 'success' : 'accent'}`}>
              {deterministic ? <Zap size={10} aria-hidden /> : <Workflow size={10} aria-hidden />}
              {deterministic ? t('dash:automations.deterministic') : t('dash:automations.llmBased')}
            </span>
            <span className="chip mono-chip">{t(`dash:automations.action.${type}`)}</span>
          </span>
        </div>
        <div className="auto-actions">
          <button className="btn sm primary" onClick={() => void run()} disabled={running}>
            {running ? <Loader2 size={12} className="spin" /> : <Play size={12} aria-hidden />}
            {t('dash:automations.runNow')}
          </button>
          <button
            className={`btn sm${historyOpen ? ' active' : ''}`}
            onClick={() => setHistoryOpen((value) => !value)}
          >
            <History size={12} aria-hidden /> {t('dash:automations.history')}
          </button>
          <button
            className="icon-btn"
            onClick={() => setEditing((value) => !value)}
            title={t('common:action.edit')}
            aria-label={t('common:action.edit')}
          >
            {editing ? <X size={13} /> : <Pencil size={13} />}
          </button>
          <button
            className="icon-btn danger-ink"
            onClick={onDelete}
            title={t('common:action.delete')}
            aria-label={t('common:action.delete')}
          >
            <Trash2 size={13} />
          </button>
        </div>
      </div>

      {auto.description && <p className="auto-desc">{auto.description}</p>}

      <div className="auto-meta">
        <span className="auto-freq">
          <Clock size={12} aria-hidden />
          {auto.kind === 'watch'
            ? t('dash:automations.watchOn', { n: urls.length })
            : cron
              ? <code>{cron}</code>
              : t('dash:automations.noSchedule')}
        </span>
        <span className={`chip ${statusTone(live?.state ?? auto.last_status)}`}>
          <span className="dot" aria-hidden />
          {live?.state === 'running'
            ? t('dash:automations.status.running')
            : auto.last_status
              ? statusLabel(auto.last_status, t)
              : t('dash:automations.neverRun')}
        </span>
        <span className="auto-stamp">
          {t('dash:automations.lastRun', { when: auto.last_run_at ? timeAgo(auto.last_run_at, t) : t('dash:automations.never') })}
        </span>
        {auto.next_run_at && (
          <span className="auto-stamp">
            {t('dash:automations.nextRun', { when: formatStamp(auto.next_run_at, auto.next_run_at) })}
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
            <AutomationForm
              initial={auto}
              onSubmit={async (body) => {
                await api.automations.update(auto.id, body)
                setEditing(false)
                onSaved()
              }}
              onCancel={() => setEditing(false)}
            />
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence initial={false}>
        {historyOpen && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="history-block"
          >
            <div className="history-head">
              <span>{t('dash:automations.history')}</span>
              <button className="icon-btn" onClick={() => void loadHistory()} title={t('common:action.refresh')}>
                <RefreshCw size={12} />
              </button>
            </div>
            {historyError && <p className="form-error">{historyError}</p>}
            {runs === null ? (
              <div className="skel-rows" aria-label={t('common:status.loading')}>
                <span className="skeleton skel-row" />
                <span className="skeleton skel-row" />
              </div>
            ) : runs.length === 0 ? (
              <p className="empty-inline">{t('dash:automations.noHistory')}</p>
            ) : (
              <ul className="run-list">
                {runs.map((runEntry) => (
                  <li key={runEntry.id} className="run-row">
                    <span className={`chip ${statusTone(runEntry.state)}`}>
                      {statusLabel(runEntry.state, t)}
                    </span>
                    <span className="run-when">{formatStamp(runEntry.created_at, runEntry.created_at)}</span>
                    <span className="run-output" title={runEntry.output}>
                      {runEntry.output || '—'}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </article>
  )
}

// ------------------------------------------------------------------ form

interface FormValues {
  name: string
  description: string
  kind: AutoKind
  cron: string
  actionType: ActionType
  command: string
  scriptSource: string
  url: string
  prompt: string
  watchUrls: string
}

function valuesFrom(auto?: Automation): FormValues {
  const trigger = auto?.trigger ?? {}
  const action = auto?.action ?? {}
  const urls = Array.isArray(trigger.urls)
    ? (trigger.urls as unknown[]).map(String).join('\n')
    : typeof trigger.url === 'string'
      ? trigger.url
      : ''
  return {
    name: auto?.name ?? '',
    description: auto?.description ?? '',
    kind: auto?.kind ?? 'schedule',
    cron: typeof trigger.cron === 'string' ? trigger.cron : '',
    actionType: auto ? actionTypeOf(auto) : 'command',
    command: typeof action.command === 'string' ? action.command : '',
    scriptSource: typeof action.source === 'string' ? action.source : '',
    url: typeof action.url === 'string' ? action.url : '',
    prompt: typeof action.prompt === 'string' ? action.prompt : '',
    watchUrls: urls,
  }
}

function buildTrigger(values: FormValues): Record<string, unknown> {
  if (values.kind === 'watch') {
    return {
      urls: values.watchUrls
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean),
    }
  }
  return { cron: values.cron.trim() }
}

function buildAction(values: FormValues): Record<string, unknown> {
  switch (values.actionType) {
    case 'command':
      return { type: 'command', command: values.command.trim() }
    case 'script':
      return { type: 'script', language: 'python', source: values.scriptSource }
    case 'http':
      return { type: 'http', url: values.url.trim(), method: 'GET' }
    case 'llm':
      return { type: 'llm', prompt: values.prompt.trim(), effort: 'low' }
  }
}

function AutomationForm({
  initial,
  onSubmit,
  onCancel,
}: {
  initial?: Automation
  onSubmit: (body: Partial<Automation> & { name: string; kind: string }) => Promise<void>
  onCancel: () => void
}) {
  const { t } = useI18n()
  const [values, setValues] = useState<FormValues>(() => valuesFrom(initial))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const patch = <K extends keyof FormValues>(key: K, value: FormValues[K]) =>
    setValues((prev) => ({ ...prev, [key]: value }))

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!values.name.trim()) return
    if (values.kind !== 'watch' && !values.cron.trim()) {
      setError(t('dash:automations.cronRequired'))
      return
    }
    if (values.kind === 'watch' && !values.watchUrls.trim()) {
      setError(t('dash:automations.urlsRequired'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      await onSubmit({
        name: values.name.trim(),
        description: values.description.trim(),
        kind: values.kind,
        trigger: buildTrigger(values),
        action: buildAction(values),
        enabled: initial ? initial.enabled : 1,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setSaving(false)
    }
  }

  return (
    <form className="inline-form card automation-form" onSubmit={submit}>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="af-name">{t('dash:automations.name')}</label>
          <input
            id="af-name"
            className="input"
            value={values.name}
            onChange={(event) => patch('name', event.target.value)}
            autoFocus={!initial}
          />
        </div>
        <div className="field">
          <label htmlFor="af-kind">{t('dash:automations.kind')}</label>
          <select
            id="af-kind"
            className="select"
            value={values.kind}
            onChange={(event) => patch('kind', event.target.value as AutoKind)}
          >
            {AUTO_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {t(`dash:automations.kind.${kind}`)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="field">
        <label htmlFor="af-desc">{t('dash:automations.description')}</label>
        <input
          id="af-desc"
          className="input"
          value={values.description}
          onChange={(event) => patch('description', event.target.value)}
        />
      </div>

      {values.kind === 'watch' ? (
        <div className="field">
          <label htmlFor="af-urls">{t('dash:automations.watchUrls')}</label>
          <textarea
            id="af-urls"
            className="textarea mono"
            rows={3}
            value={values.watchUrls}
            onChange={(event) => patch('watchUrls', event.target.value)}
            placeholder="https://example.com/page"
          />
        </div>
      ) : (
        <div className="field">
          <label htmlFor="af-cron">{t('dash:automations.cron')}</label>
          <input
            id="af-cron"
            className="input mono"
            value={values.cron}
            onChange={(event) => patch('cron', event.target.value)}
            placeholder="0 9 * * 1"
          />
          <span className="hint">{t('dash:automations.cronHint')}</span>
        </div>
      )}

      <div className="field">
        <label htmlFor="af-action">{t('dash:automations.actionType')}</label>
        <div className="segmented" role="radiogroup" aria-label={t('dash:automations.actionType')}>
          {ACTION_TYPES.map((type) => (
            <button
              key={type}
              type="button"
              role="radio"
              aria-checked={values.actionType === type}
              className={values.actionType === type ? 'active' : ''}
              onClick={() => patch('actionType', type)}
            >
              {t(`dash:automations.action.${type}`)}
            </button>
          ))}
        </div>
      </div>

      {values.actionType === 'command' && (
        <div className="field">
          <label htmlFor="af-command">{t('dash:automations.command')}</label>
          <input
            id="af-command"
            className="input mono"
            value={values.command}
            onChange={(event) => patch('command', event.target.value)}
            placeholder="ls -la"
          />
        </div>
      )}
      {values.actionType === 'script' && (
        <div className="field">
          <label htmlFor="af-script">{t('dash:automations.scriptSource')}</label>
          <textarea
            id="af-script"
            className="textarea mono"
            rows={5}
            value={values.scriptSource}
            onChange={(event) => patch('scriptSource', event.target.value)}
            placeholder="print('hello')"
          />
        </div>
      )}
      {values.actionType === 'http' && (
        <div className="field">
          <label htmlFor="af-url">{t('dash:automations.url')}</label>
          <input
            id="af-url"
            className="input mono"
            value={values.url}
            onChange={(event) => patch('url', event.target.value)}
            placeholder="https://api.example.com/ping"
          />
        </div>
      )}
      {values.actionType === 'llm' && (
        <div className="field">
          <label htmlFor="af-prompt">{t('dash:automations.prompt')}</label>
          <textarea
            id="af-prompt"
            className="textarea"
            rows={3}
            value={values.prompt}
            onChange={(event) => patch('prompt', event.target.value)}
          />
          <span className="hint">{t('dash:automations.llmHint')}</span>
        </div>
      )}

      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <span className={`chip ${values.actionType === 'llm' ? 'accent' : 'success'}`}>
          {values.actionType === 'llm' ? (
            <>
              <Workflow size={10} aria-hidden /> {t('dash:automations.llmBased')}
            </>
          ) : (
            <>
              <Terminal size={10} aria-hidden /> {t('dash:automations.deterministic')}
            </>
          )}
        </span>
        <span className="grow" />
        <button type="button" className="btn ghost sm" onClick={onCancel}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn primary sm" disabled={saving || !values.name.trim()}>
          {saving ? <Loader2 size={12} className="spin" /> : <Power size={12} />}
          {initial ? t('common:action.save') : t('common:action.create')}
        </button>
      </div>
    </form>
  )
}

export { actionTypeOf, isDeterministic }
export type { ActionType }
