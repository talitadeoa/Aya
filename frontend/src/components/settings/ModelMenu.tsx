// Model selection menu. The list comes from the selected provider's own
// `/models` endpoint (see `api.providers.models`), so a model is always chosen
// from what the account actually offers — never typed from memory.

import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Check, ChevronDown, Loader2, RefreshCw } from 'lucide-react'
import type { ModelOption } from '../../lib/types'
import { useI18n } from '../../i18n'

const KIND_KEY: Record<string, string> = {
  image: 'dash:settings.kind.image',
  video: 'dash:settings.kind.video',
  audio: 'dash:settings.kind.audio',
  embedding: 'dash:settings.kind.embedding',
}

interface Props {
  value: string
  models: ModelOption[]
  source?: 'live' | 'catalog' | 'unknown'
  loading?: boolean
  disabled?: boolean
  ariaLabel: string
  onPick: (modelId: string) => void
  onRefresh: () => void
}

export function ModelMenu({
  value,
  models,
  source,
  loading = false,
  disabled = false,
  ariaLabel,
  onPick,
  onRefresh,
}: Props) {
  const { t } = useI18n()
  const reduceMotion = useReducedMotion()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  // On a phone the trigger often sits near the bottom edge: flip the popup above
  // it and cap the list height to whatever the viewport can actually show.
  const [placement, setPlacement] = useState<'down' | 'up'>('down')
  const [listMaxHeight, setListMaxHeight] = useState(264)
  const rootRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const current = models.find((model) => model.id === value)

  const measure = () => {
    const rect = rootRef.current?.getBoundingClientRect()
    if (!rect) return
    const below = window.innerHeight - rect.bottom - 12
    const above = rect.top - 12
    const goesUp = below < 300 && above > below
    setPlacement(goesUp ? 'up' : 'down')
    const room = (goesUp ? above : below) - 92 // search row + footer
    setListMaxHeight(Math.max(132, Math.min(320, room)))
  }

  // Chat models first: the others are listed, but cannot serve a router slot.
  const entries = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const filtered = needle
      ? models.filter(
          (model) =>
            model.id.toLowerCase().includes(needle) || model.label.toLowerCase().includes(needle),
        )
      : models
    return [...filtered].sort((a, b) => {
      const chat = Number(b.kind === 'chat') - Number(a.kind === 'chat')
      return chat !== 0 ? chat : a.id.localeCompare(b.id)
    })
  }, [models, query])

  const usable = entries.filter((model) => model.kind === 'chat')

  useEffect(() => {
    if (!open) return
    setQuery('')
    setActive(0)
    measure()
    const timer = window.setTimeout(() => searchRef.current?.focus(), 30)
    return () => window.clearTimeout(timer)
  }, [open])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onReflow = () => measure()
    document.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('resize', onReflow)
    window.addEventListener('scroll', onReflow, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('resize', onReflow)
      window.removeEventListener('scroll', onReflow, true)
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const list = listRef.current
    const node = list?.querySelector<HTMLElement>('[data-active="true"]')
    if (!list || !node) return
    // Only scroll when the active row is actually clipped. Scrolling on every
    // hover made the row slide away from the cursor (and from a tap).
    const bounds = list.getBoundingClientRect()
    const row = node.getBoundingClientRect()
    if (row.top < bounds.top || row.bottom > bounds.bottom) {
      node.scrollIntoView({ block: 'nearest' })
    }
  }, [active, open])

  useEffect(() => {
    if (value) setActive(Math.max(0, usable.findIndex((model) => model.id === value)))
    // Only when the value changes from outside (provider switch, save reload).
  }, [value]) // eslint-disable-line react-hooks/exhaustive-deps

  const pick = (modelId: string) => {
    setOpen(false)
    if (modelId !== value) onPick(modelId)
  }

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.stopPropagation()
      setOpen(false)
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!usable.length) return
      const delta = event.key === 'ArrowDown' ? 1 : -1
      setActive((current) => (current + delta + usable.length) % usable.length)
      return
    }
    if (event.key === 'Enter' && usable[active]) {
      event.preventDefault()
      pick(usable[active].id)
      return
    }
    if (event.key.startsWith('Arrow') || event.key === 'Tab') return
  }

  return (
    <div className="model-menu" ref={rootRef}>
      <button
        type="button"
        className="model-menu-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
      >
        <span className="model-menu-value" title={value || undefined}>
          {value ? current?.label ?? value : t('dash:settings.pickModel')}
        </span>
        {loading ? <Loader2 size={13} className="spin" /> : <ChevronDown size={14} className="model-menu-chevron" />}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            className={`model-menu-pop ${placement === 'up' ? 'up' : ''}`}
            role="listbox"
            aria-label={ariaLabel}
            initial={reduceMotion ? false : { opacity: 0, y: -4, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduceMotion ? undefined : { opacity: 0, y: -4, scale: 0.985 }}
            transition={{ duration: reduceMotion ? 0 : 0.14, ease: [0.22, 1, 0.36, 1] }}
            onKeyDown={onKeyDown}
          >
            <div className="model-menu-search">
              <input
                ref={searchRef}
                className="input"
                value={query}
                placeholder={t('dash:settings.searchModel')}
                aria-label={t('dash:settings.searchModel')}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => {
                  setQuery(event.target.value)
                  setActive(0)
                }}
              />
              <button
                type="button"
                className="settings-icon-btn"
                title={t('dash:settings.refreshModels')}
                aria-label={t('dash:settings.refreshModels')}
                onClick={onRefresh}
              >
                <RefreshCw size={13} className={loading ? 'spin' : undefined} />
              </button>
            </div>

            <div className="model-menu-list" ref={listRef} style={{ maxHeight: listMaxHeight }}>
              {entries.length === 0 && (
                <p className="model-menu-empty">
                  {loading ? t('common:status.loading') : t('dash:settings.noModelMatches')}
                </p>
              )}
              {entries.map((model) => {
                const isChat = model.kind === 'chat'
                const isActive = usable[active]?.id === model.id
                return (
                  <button
                    key={model.id}
                    type="button"
                    role="option"
                    aria-selected={model.id === value}
                    aria-disabled={!isChat}
                    data-active={isActive}
                    className={`model-menu-item ${model.id === value ? 'selected' : ''} ${isChat ? '' : 'disabled'}`}
                    onMouseEnter={() => {
                      const index = usable.findIndex((entry) => entry.id === model.id)
                      if (index >= 0) setActive(index)
                    }}
                    onClick={() => {
                      if (isChat) pick(model.id)
                    }}
                  >
                    <span className="model-menu-name">{model.label}</span>
                    {model.tier && <span className="chip accent">{model.tier}</span>}
                    {!isChat && (
                      <span className="chip warning">
                        {t(KIND_KEY[model.kind] ?? 'dash:settings.kind.other')}
                      </span>
                    )}
                    {model.id === value && <Check size={13} className="model-menu-check" />}
                  </button>
                )
              })}
            </div>

            <footer className="model-menu-foot">
              <span className={source === 'live' ? 'ok' : ''}>
                {source === 'live'
                  ? t('dash:settings.modelsLive')
                  : t('dash:settings.modelsCatalog')}
              </span>
            </footer>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
