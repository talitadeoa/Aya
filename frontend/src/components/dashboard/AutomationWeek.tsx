// Weekly calendar for scheduled automations. Every event is a real cron firing
// from `GET /automations/{id}/occurrences` (one week per automation at a time);
// nothing here is simulated. The pane passes the edit intent back up so the
// existing inline form in the list view owns mutations.

import { Fragment, useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Pencil,
  Play,
  PowerOff,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Automation } from '../../lib/types'

const DAY_MS = 86_400_000
const MAX_PER_CELL = 1
const DEFAULT_FIRST_HOUR = 6
const DEFAULT_LAST_HOUR = 23

function startOfWeek(date: Date): Date {
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  const offset = (day.getDay() + 6) % 7 // Monday first
  day.setDate(day.getDate() - offset)
  return day
}

function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
}

function localKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

function clockLabel(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

function formatStamp(value: string | null, fallback: string, lang: string): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(lang, {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

/** Action label for the event card's second line (falls back to the raw type). */
function actionLabel(auto: Automation, t: (key: string) => string): string {
  const raw = String(auto.action?.type ?? '')
  const known = ['command', 'script', 'http', 'llm', 'mcp', 'notify']
  const type = known.includes(raw) ? raw : auto.kind === 'prompt' ? 'llm' : 'command'
  const key = `dash:automations.action.${type}`
  const label = t(key)
  return label === key ? type : label
}

interface WeekEvent {
  auto: Automation
  at: Date
}

interface WeekData {
  /** Local Monday key of the week this data belongs to. */
  key: string
  cells: Map<string, WeekEvent[]>
  total: number
}

export function AutomationWeek({ onEdit }: { onEdit: (auto: Automation) => void }) {
  const { t, lang } = useI18n()
  const automations = useApp((s) => s.automations)
  const automationRuns = useApp((s) => s.automationRuns)
  const refreshAutomations = useApp((s) => s.refreshAutomations)
  const reduce = useReducedMotion()

  const [anchorMs, setAnchorMs] = useState(() => startOfWeek(new Date()).getTime())
  const [reloadToken, setReloadToken] = useState(0)
  const [data, setData] = useState<WeekData | null>(null)
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState<{ id: string; at: Date } | null>(null)
  const [runBusy, setRunBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [now, setNow] = useState(() => new Date())

  const anchor = useMemo(() => new Date(anchorMs), [anchorMs])
  const weekKey = localKey(anchor)
  const days = useMemo(
    () => Array.from({ length: 7 }, (_, index) => addDays(anchor, index)),
    [anchor],
  )

  // Refresh the "now" line once a minute.
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])

  // One week at a time per automation, in parallel. A single failure keeps the
  // rest of the grid alive instead of blanking the whole week.
  useEffect(() => {
    let cancelled = false
    const weekStart = new Date(anchorMs)
    // One second of slack on both edges so a firing exactly at midnight is not lost.
    const startIso = new Date(weekStart.getTime() - 1000).toISOString()
    const endIso = new Date(weekStart.getTime() + 7 * DAY_MS - 1000).toISOString()
    const dayIndex = new Map<string, number>()
    for (let index = 0; index < 7; index += 1) {
      dayIndex.set(localKey(addDays(weekStart, index)), index)
    }

    setLoading(true)
    void (async () => {
      try {
        const lists = await Promise.all(
          automations.map((auto) =>
            api.automations.occurrences(auto.id, startIso, endIso).catch(() => [] as string[]),
          ),
        )
        if (cancelled) return
        const cells = new Map<string, WeekEvent[]>()
        let total = 0
        automations.forEach((auto, index) => {
          for (const iso of lists[index] ?? []) {
            const at = new Date(iso)
            if (Number.isNaN(at.getTime())) continue
            const day = dayIndex.get(localKey(at))
            if (day === undefined) continue
            const cellKey = `${day}:${at.getHours()}`
            const bucket = cells.get(cellKey)
            if (bucket) bucket.push({ auto, at })
            else cells.set(cellKey, [{ auto, at }])
            total += 1
          }
        })
        for (const bucket of cells.values()) {
          bucket.sort((a, b) => a.at.getTime() - b.at.getTime())
        }
        setData({ key: weekKey, cells, total })
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [anchorMs, automations, reloadToken]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectedAuto = selected ? automations.find((auto) => auto.id === selected.id) ?? null : null

  useEffect(() => {
    if (selected && !selectedAuto) setSelected(null)
  }, [selected, selectedAuto])

  useEffect(() => {
    if (!selected) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelected(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selected])

  const weekdayFormatter = useMemo(
    () => new Intl.DateTimeFormat(lang, { weekday: 'short' }),
    [lang],
  )

  const rangeLabel = useMemo(() => {
    const start = days[0]
    const end = days[6]
    const thisYear = new Date().getFullYear()
    const withYear =
      start.getFullYear() !== end.getFullYear() || start.getFullYear() !== thisYear
    const options: Intl.DateTimeFormatOptions = {
      day: 'numeric',
      month: 'long',
      ...(withYear ? { year: 'numeric' as const } : {}),
    }
    const formatter = new Intl.DateTimeFormat(lang, options)
    try {
      return formatter.formatRange(start, end)
    } catch {
      return `${formatter.format(start)} – ${formatter.format(end)}`
    }
  }, [days, lang])

  // `shown` is the last painted week: the skeleton only appears on the very
  // first load, and later loads dim the existing grid instead of flashing.
  const shown: WeekData | null = data
  const stale = Boolean(data) && data?.key !== weekKey

  // Hour range follows what the week actually contains, but always keeps the
  // working day in sight (06–23): an early cron must not hide the rest of the
  // day, and an empty week must not collapse the grid.
  const hourRange = useMemo(() => {
    let min = DEFAULT_FIRST_HOUR
    let max = DEFAULT_LAST_HOUR
    if (shown && shown.cells.size > 0) {
      let seenMin = 23
      let seenMax = 0
      for (const key of shown.cells.keys()) {
        const hour = Number(key.split(':')[1])
        if (hour < seenMin) seenMin = hour
        if (hour > seenMax) seenMax = hour
      }
      min = Math.max(0, Math.min(DEFAULT_FIRST_HOUR, seenMin - 1))
      max = Math.min(23, Math.max(DEFAULT_LAST_HOUR, seenMax + 1))
    }
    const hours: number[] = []
    for (let hour = min; hour <= max; hour += 1) hours.push(hour)
    return hours
  }, [shown])

  const todayIndex = days.findIndex((day) => localKey(day) === localKey(now))
  const offCount = automations.filter((auto) => !auto.enabled).length

  const runSelected = async () => {
    if (!selectedAuto) return
    setActionError(null)
    setRunBusy(true)
    try {
      const result = await api.automations.run(selectedAuto.id)
      if (result && (result.state === 'error' || result.state === 'failed')) {
        setActionError(
          t('dash:automations.runFailed', { output: (result.output || '').slice(0, 240) }),
        )
      }
      await refreshAutomations()
      setReloadToken((value) => value + 1)
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err))
    } finally {
      setRunBusy(false)
    }
  }

  const editSelected = () => {
    if (!selectedAuto) return
    const auto = selectedAuto
    setSelected(null)
    onEdit(auto)
  }

  const triggerLabel = (auto: Automation): string => {
    if (auto.kind === 'watch') {
      const urls = Array.isArray(auto.trigger?.urls) ? auto.trigger.urls.length : 0
      return t('dash:automations.watchOn', { n: urls })
    }
    const cron = typeof auto.trigger?.cron === 'string' ? auto.trigger.cron.trim() : ''
    return cron ? cron : t('dash:automations.noSchedule')
  }

  return (
    <section className="automation-week" aria-label={t('dash:automations.week.view')}>
      <header className="aw-top">
        <span className="aw-range">{rangeLabel}</span>
        <div className="aw-nav">
          {loading && (
            <Loader2
              size={13}
              className="spin aw-spin"
              role="status"
              aria-label={t('common:status.loading')}
            />
          )}
          <button
            type="button"
            className="btn sm ghost icon"
            onClick={() => setAnchorMs(addDays(anchor, -7).getTime())}
            aria-label={t('dash:automations.week.prev')}
            title={t('dash:automations.week.prev')}
          >
            <ChevronLeft size={14} />
          </button>
          <button
            type="button"
            className="btn sm ghost"
            onClick={() => setAnchorMs(startOfWeek(new Date()).getTime())}
          >
            {t('dash:automations.week.today')}
          </button>
          <button
            type="button"
            className="btn sm ghost icon"
            onClick={() => setAnchorMs(addDays(anchor, 7).getTime())}
            aria-label={t('dash:automations.week.next')}
            title={t('dash:automations.week.next')}
          >
            <ChevronRight size={14} />
          </button>
        </div>
      </header>

      {shown === null ? (
        <div
          className="aw-skeleton skeleton"
          role="status"
          aria-label={t('common:status.loading')}
        />
      ) : (
        <motion.div
          key={shown.key}
          initial={reduce ? false : { opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: reduce ? 0 : 0.22, ease: 'easeOut' }}
          className="aw-scroll"
          aria-busy={loading}
        >
          <div className={`aw-grid${stale && loading ? ' is-stale' : ''}`}>
            <div className="aw-corner" aria-hidden />
            {days.map((day, index) => (
              <div
                key={`head-${index}`}
                className={`aw-day${index === todayIndex ? ' is-today' : ''}`}
              >
                <span className="aw-dow">{weekdayFormatter.format(day)}</span>
                <span className="aw-daynum">{day.getDate()}</span>
              </div>
            ))}

            {hourRange.map((hour) => (
              <Fragment key={`row-${hour}`}>
                <div className="aw-hour" aria-hidden>
                  <span>{String(hour).padStart(2, '0')}:00</span>
                </div>
                {days.map((_, dayIndex) => {
                  const bucket = shown.cells.get(`${dayIndex}:${hour}`) ?? []
                  const visible = bucket.slice(0, MAX_PER_CELL)
                  const extra = bucket.length - visible.length
                  const isToday = dayIndex === todayIndex
                  return (
                    <div
                      key={`cell-${dayIndex}-${hour}`}
                      className={`aw-cell${isToday ? ' is-today' : ''}`}
                    >
                      {visible.map((event) => {
                        const live = automationRuns[event.auto.id]
                        const failed =
                          live?.state === 'error' ||
                          live?.state === 'failed' ||
                          (!live && (event.auto.last_status === 'error' || event.auto.last_status === 'failed'))
                        const tone = !event.auto.enabled
                          ? 'off'
                          : live?.state === 'running'
                            ? 'accent'
                            : failed
                              ? 'danger'
                              : 'success'
                        const time = clockLabel(event.at)
                        const label = actionLabel(event.auto, t)
                        const aria = t('dash:automations.week.eventAria', {
                          name: event.auto.name,
                          day: weekdayFormatter.format(event.at),
                          time,
                        })
                        return (
                          <button
                            key={`${event.auto.id}-${event.at.getTime()}`}
                            type="button"
                            className={`aw-event tone-${tone}`}
                            onClick={() => {
                              setActionError(null)
                              setSelected({ id: event.auto.id, at: event.at })
                            }}
                            aria-label={aria}
                            title={aria}
                          >
                            <span className="aw-event-name">{event.auto.name}</span>
                            <span className="aw-event-sub">
                              {time} · {label}
                            </span>
                          </button>
                        )
                      })}
                      {extra > 0 && (
                        <span className="aw-more" aria-hidden>
                          +{extra}
                        </span>
                      )}
                      {isToday && now.getHours() === hour && (
                        <span
                          className="aw-now"
                          style={{ top: `${(now.getMinutes() / 60) * 100}%` }}
                          aria-hidden
                        />
                      )}
                    </div>
                  )
                })}
              </Fragment>
            ))}
          </div>
        </motion.div>
      )}

      <footer className="aw-foot">
        {shown && !loading && shown.total === 0 ? (
          <span>{t('dash:automations.week.empty')}</span>
        ) : (
          <span>{t('dash:automations.week.total', { n: shown?.total ?? 0 })}</span>
        )}
        <span className="grow" />
        {offCount > 0 && (
          <span className="aw-off">
            <PowerOff size={11} aria-hidden />
            {t('dash:automations.week.offCount', { n: offCount })}
          </span>
        )}
      </footer>

      <AnimatePresence>
        {selected && selectedAuto && (
          <motion.div
            className="aw-pop-overlay"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduce ? 0 : 0.16 }}
            onClick={() => setSelected(null)}
          >
            <motion.div
              className="aw-pop"
              role="dialog"
              aria-modal="true"
              aria-label={selectedAuto.name}
              onClick={(event) => event.stopPropagation()}
              initial={reduce ? { opacity: 0 } : { opacity: 0, y: 14, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={reduce ? { opacity: 0 } : { opacity: 0, y: 10, scale: 0.98 }}
              transition={{ duration: reduce ? 0 : 0.2, ease: [0.22, 1, 0.36, 1] }}
            >
              <header className="aw-pop-head">
                <div>
                  <h3>{selectedAuto.name}</h3>
                  <div className="aw-pop-chips">
                    <span className="chip">{t(`dash:automations.kind.${selectedAuto.kind}`)}</span>
                    <span className="chip mono-chip">
                      {actionLabel(selectedAuto, t)}
                    </span>
                    <span className={`chip${selectedAuto.enabled ? ' success' : ''}`}>
                      {selectedAuto.enabled
                        ? t('dash:automations.enabled')
                        : t('dash:automations.disabled')}
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setSelected(null)}
                  aria-label={t('common:action.close')}
                  title={t('common:action.close')}
                  autoFocus
                >
                  <X size={14} />
                </button>
              </header>

              {selectedAuto.description && <p className="aw-pop-desc">{selectedAuto.description}</p>}

              <dl className="aw-pop-meta">
                <dt>{t('dash:automations.week.trigger')}</dt>
                <dd>
                  <code>{triggerLabel(selectedAuto)}</code>
                </dd>
                <dt>{t('dash:automations.week.when')}</dt>
                <dd>
                  <IntlDate at={selected.at} lang={lang} />
                </dd>
                <dt>{t('dash:automations.week.nextRun')}</dt>
                <dd>
                  {selectedAuto.next_run_at
                    ? formatStamp(selectedAuto.next_run_at, selectedAuto.next_run_at, lang)
                    : t('dash:automations.never')}
                </dd>
              </dl>

              {actionError && <p className="form-error">{actionError}</p>}

              <div className="aw-pop-actions">
                <button
                  type="button"
                  className="btn sm primary"
                  onClick={() => void runSelected()}
                  disabled={runBusy}
                >
                  {runBusy ? <Loader2 size={12} className="spin" /> : <Play size={12} />}
                  {t('dash:automations.runNow')}
                </button>
                <button type="button" className="btn sm" onClick={editSelected}>
                  <Pencil size={12} aria-hidden />
                  {t('common:action.edit')}
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}

/** The occurrence's local weekday/date/time, formatted in the active language. */
function IntlDate({ at, lang }: { at: Date; lang: string }) {
  const label = new Intl.DateTimeFormat(lang, {
    weekday: 'long',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(at)
  return <span>{label}</span>
}

export { startOfWeek }
