// Usage & cost: hand-rolled SVG bars (no chart library), model table with
// in-row cost bars, kind breakdown and the deterministic-savings card.

import { useEffect, useMemo, useState } from 'react'
import { motion } from 'framer-motion'
import { Activity, BarChart3, Coins, Gauge, Loader2, RefreshCw, Wrench, Zap } from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { UsageSummary } from '../../lib/types'

const DAY_OPTIONS = [7, 30, 90] as const

function formatMoney(value: number): string {
  return `$${value.toFixed(value >= 10 ? 2 : 3)}`
}

function formatCompact(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`
  return String(Math.round(value))
}

/** Translated kind with the raw backend value as fallback. */
function kindLabel(t: (key: string) => string, kind: string): string {
  const key = `dash:usage.kind.${kind}`
  const translated = t(key)
  return translated === key ? kind : translated
}

export function UsagePane() {
  const { t } = useI18n()
  const usage = useApp((s) => s.usage)
  const refreshUsage = useApp((s) => s.refreshUsage)
  const [days, setDays] = useState<number>(30)
  const [summary, setSummary] = useState<UsageSummary | null>(usage)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [hoverDay, setHoverDay] = useState<string | null>(null)

  // Initial load / fallback when the store had nothing (usage endpoint failed on boot).
  useEffect(() => {
    if (summary) return
    let cancelled = false
    setLoading(true)
    api.usage
      .summary(days)
      .then((data) => {
        if (!cancelled) setSummary(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [summary, days])

  // Keep the selected window in sync with live store refreshes (which are 30d).
  useEffect(() => {
    if (usage && usage.days === days) setSummary(usage)
  }, [usage, days])

  const load = async (nextDays: number) => {
    setDays(nextDays)
    setLoading(true)
    setError(null)
    try {
      setSummary(await api.usage.summary(nextDays))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  const totals = summary?.totals
  const byDay = summary?.by_day ?? []
  const byModel = summary?.by_model ?? []
  const byKind = summary?.by_kind ?? []
  const maxDayCost = Math.max(...byDay.map((day) => day.cost), 0.000001)
  const maxModelCost = Math.max(...byModel.map((model) => model.cost), 0.000001)
  const maxKindCost = Math.max(...byKind.map((kind) => kind.cost), 0.000001)

  const chart = useMemo(() => {
    const width = 620
    const height = 168
    const padX = 8
    const padY = 12
    const innerW = width - padX * 2
    const innerH = height - padY * 2
    const barGap = 1.6
    const barW = byDay.length > 0 ? Math.max(2, innerW / byDay.length - barGap) : 0
    return { width, height, padX, padY, innerW, innerH, barW, barGap }
  }, [byDay.length])

  return (
    <div className="dash-pane usage-pane">
      <header className="pane-head">
        <div>
          <span className="pane-eyebrow">{t('dash:usage.eyebrow')}</span>
          <h2 className="pane-title">{t('dash:usage.title')}</h2>
          <p className="pane-sub">{t('dash:usage.subtitle')}</p>
        </div>
        <div className="row">
          <div className="segmented" role="radiogroup" aria-label={t('dash:usage.window')}>
            {DAY_OPTIONS.map((option) => (
              <button
                key={option}
                role="radio"
                aria-checked={days === option}
                className={days === option ? 'active' : ''}
                onClick={() => void load(option)}
                disabled={loading}
              >
                {t('dash:usage.days', { n: option })}
              </button>
            ))}
          </div>
          <button
            className="btn sm ghost icon"
            onClick={() => {
              void load(days)
              void refreshUsage()
            }}
            title={t('common:action.refresh')}
            disabled={loading}
          >
            <RefreshCw size={13} className={loading ? 'spin' : ''} />
          </button>
        </div>
      </header>

      {error && <p className="form-error banner">{error}</p>}

      {loading && !summary ? (
        <div className="usage-skeleton">
          <span className="skeleton skel-hero" />
          <span className="skeleton skel-chart" />
        </div>
      ) : !summary || (summary.totals?.calls ?? 0) === 0 ? (
        <div className="empty empty-card">
          <BarChart3 size={26} aria-hidden />
          <p>{t('dash:usage.noData')}</p>
        </div>
      ) : (
        <>
          <section className="usage-hero">
            <div className="cost-display">
              <span className="cost-label">
                <Coins size={13} aria-hidden /> {t('dash:usage.cost')} · {t('dash:usage.days', { n: summary.days })}
              </span>
              <span className="cost-number">{formatMoney(totals?.cost ?? 0)}</span>
            </div>
            <div className="usage-figures">
              <figure className="figure">
                <span className="figure-label">{t('dash:usage.calls')}</span>
                <span className="figure-value">{formatCompact(totals?.calls ?? 0)}</span>
              </figure>
              <figure className="figure">
                <span className="figure-label">{t('dash:usage.input')}</span>
                <span className="figure-value">{formatCompact(totals?.input_tokens ?? 0)}</span>
              </figure>
              <figure className="figure">
                <span className="figure-label">{t('dash:usage.output')}</span>
                <span className="figure-value">{formatCompact(totals?.output_tokens ?? 0)}</span>
              </figure>
              <figure className="figure">
                <span className="figure-label">{t('dash:usage.cache')}</span>
                <span className="figure-value">{formatCompact(totals?.cache_read ?? 0)}</span>
              </figure>
            </div>
          </section>

          <section className="usage-block">
            <header className="block-head">
              <h2 className="block-title">
                <Activity size={14} aria-hidden /> {t('dash:usage.byDay')}
              </h2>
              <span className="block-count">{t('dash:usage.barsHint')}</span>
            </header>
            <div className="chart-card">
              <svg
                className="day-chart"
                viewBox={`0 0 ${chart.width} ${chart.height}`}
                role="img"
                aria-label={t('dash:usage.chartAria', { n: byDay.length })}
                preserveAspectRatio="none"
              >
                <line
                  x1={chart.padX}
                  y1={chart.height - chart.padY}
                  x2={chart.width - chart.padX}
                  y2={chart.height - chart.padY}
                  className="chart-axis"
                />
                {byDay.map((day, index) => {
                  const barH = (day.cost / maxDayCost) * chart.innerH
                  const x = chart.padX + index * (chart.innerW / Math.max(byDay.length, 1))
                  const y = chart.height - chart.padY - barH
                  return (
                    <g
                      key={day.day}
                      onMouseEnter={() => setHoverDay(day.day)}
                      onMouseLeave={() => setHoverDay(null)}
                    >
                      <title>{`${day.day} · ${formatMoney(day.cost)} · ${formatCompact(day.tokens)} ${t('dash:usage.tokens')} · ${day.calls} ${t('dash:usage.calls').toLowerCase()}`}</title>
                      <rect
                        x={x + chart.barGap / 2}
                        y={y}
                        width={chart.barW}
                        height={Math.max(barH, 1.5)}
                        rx={2}
                        className={`chart-bar${hoverDay === day.day ? ' hover' : ''}`}
                      />
                    </g>
                  )
                })}
              </svg>
              <div className="chart-legend">
                <span>{byDay[0]?.day}</span>
                <span className="chart-max">
                  {t('dash:usage.maxDay', { value: formatMoney(maxDayCost) })}
                </span>
                <span>{byDay[byDay.length - 1]?.day}</span>
              </div>
            </div>
          </section>

          <div className="usage-columns">
            <section className="usage-block">
              <header className="block-head">
                <h2 className="block-title">
                  <Gauge size={14} aria-hidden /> {t('dash:usage.byModel')}
                </h2>
              </header>
              <div className="model-table" role="table" aria-label={t('dash:usage.byModel')}>
                <div className="model-head" role="row">
                  <span role="columnheader">{t('dash:usage.model')}</span>
                  <span role="columnheader" className="num">
                    {t('dash:usage.calls')}
                  </span>
                  <span role="columnheader" className="num">
                    {t('dash:usage.cost')}
                  </span>
                </div>
                {byModel.map((model) => (
                  <div key={`${model.provider}:${model.model}`} className="model-row" role="row">
                    <span className="model-name" role="cell">
                      <span className="model-provider">{model.provider}</span>
                      {model.model}
                      <span className="model-bar-track" aria-hidden>
                        <span
                          className="model-bar-fill"
                          style={{ width: `${Math.max(2, (model.cost / maxModelCost) * 100)}%` }}
                        />
                      </span>
                    </span>
                    <span className="num" role="cell">
                      {formatCompact(model.calls)}
                    </span>
                    <span className="num" role="cell">
                      {formatMoney(model.cost)}
                    </span>
                  </div>
                ))}
                {byModel.length === 0 && <p className="empty-inline">{t('dash:usage.noData')}</p>}
              </div>
            </section>

            <section className="usage-block">
              <header className="block-head">
                <h2 className="block-title">
                  <Wrench size={14} aria-hidden /> {t('dash:usage.byKind')}
                </h2>
              </header>
              <ul className="kind-list">
                {byKind.map((kind) => (
                  <li key={kind.kind} className="kind-row">
                    <span className="kind-name">{kindLabel(t, kind.kind)}</span>
                    <span className="kind-bar-track" aria-hidden>
                      <span
                        className="kind-bar-fill"
                        style={{ width: `${Math.max(3, (kind.cost / maxKindCost) * 100)}%` }}
                      />
                    </span>
                    <span className="kind-calls">{kind.calls}</span>
                    <span className="kind-cost">{formatMoney(kind.cost)}</span>
                  </li>
                ))}
                {byKind.length === 0 && <p className="empty-inline">{t('dash:usage.noData')}</p>}
              </ul>
            </section>
          </div>

          <motion.section
            className="deterministic-card"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.3 }}
          >
            <span className="deterministic-icon">
              <Zap size={18} aria-hidden />
            </span>
            <div className="deterministic-body">
              <span className="deterministic-label">{t('dash:usage.deterministic')}</span>
              <span className="deterministic-number">{summary.deterministic.automation_runs}</span>
              <span className="deterministic-detail">
                {t('dash:usage.automationRuns')} · {t('dash:usage.agentRuns', { n: summary.deterministic.agent_runs })}
              </span>
            </div>
            <span className="deterministic-note">{t('dash:usage.deterministicNote')}</span>
          </motion.section>
        </>
      )}

      {loading && summary && (
        <div className="chart-loading">
          <Loader2 size={14} className="spin" /> {t('common:status.loading')}
        </div>
      )}
    </div>
  )
}
