// Draggable vertical split with keyboard + persistent ratio. Below `mobileBreak`
// (managed by the parent via CSS) children stack instead. The shell passes a
// `storageKey` per section pair, so each layout remembers its own ratio.

import { useCallback, useEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n'

interface Props {
  left: React.ReactNode
  right: React.ReactNode
  storageKey?: string
  minRatio?: number
  maxRatio?: number
  defaultRatio?: number
}

/** Ratio is stored as a 0–1 fraction under `aya.split.ratio.<layout>`. */
function readRatio(key: string, fallback: number): number {
  if (typeof localStorage === 'undefined') return fallback
  const parsed = Number(localStorage.getItem(key))
  return Number.isFinite(parsed) && parsed > 0 && parsed < 1 ? parsed : fallback
}

export function SplitPane({
  left,
  right,
  storageKey = 'aya.split',
  minRatio = 0.3,
  maxRatio = 0.72,
  defaultRatio = 0.46,
}: Props) {
  const { t } = useI18n()
  const ratioKey = `aya.split.ratio.${storageKey}`
  const containerRef = useRef<HTMLDivElement>(null)
  const [ratio, setRatio] = useState<number>(() => {
    const stored = readRatio(ratioKey, defaultRatio)
    // A stored ratio outside this layout's bounds is clamped, not discarded.
    return Math.min(maxRatio, Math.max(minRatio, stored))
  })
  const dragging = useRef(false)
  const [isDragging, setIsDragging] = useState(false)

  const clamp = useCallback(
    (value: number) => Math.min(maxRatio, Math.max(minRatio, value)),
    [minRatio, maxRatio],
  )

  const persist = useCallback(
    (value: number) => {
      try {
        localStorage.setItem(ratioKey, String(value))
      } catch {
        /* storage unavailable (private mode) — ratio stays in memory */
      }
    },
    [ratioKey],
  )

  const onPointerDown = (event: React.PointerEvent) => {
    // Keep the default so the grip receives focus and keyboard users continue.
    if (event.pointerType === 'mouse') event.preventDefault()
    dragging.current = true
    setIsDragging(true)
    ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }

  useEffect(() => {
    const move = (event: PointerEvent) => {
      if (!dragging.current || !containerRef.current) return
      const rect = containerRef.current.getBoundingClientRect()
      if (rect.width === 0) return
      setRatio(clamp((event.clientX - rect.left) / rect.width))
    }
    const up = () => {
      if (!dragging.current) return
      dragging.current = false
      setIsDragging(false)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      setRatio((value) => {
        persist(value)
        return value
      })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
  }, [clamp, persist])

  const onKeyDown = (event: React.KeyboardEvent) => {
    let next: number | null = null
    if (event.key === 'ArrowLeft') next = clamp(ratio - 0.03)
    else if (event.key === 'ArrowRight') next = clamp(ratio + 0.03)
    else if (event.key === 'Home') next = minRatio
    else if (event.key === 'End') next = maxRatio
    if (next !== null) {
      event.preventDefault()
      setRatio(next)
      persist(next)
    }
  }

  return (
    <div ref={containerRef} className="split" data-dragging={isDragging || undefined}>
      <div className="split-pane left" style={{ flexBasis: `${ratio * 100}%` }}>
        {left}
      </div>
      <div
        className="split-divider"
        role="separator"
        aria-orientation="vertical"
        aria-valuenow={Math.round(ratio * 100)}
        aria-valuemin={Math.round(minRatio * 100)}
        aria-valuemax={Math.round(maxRatio * 100)}
        tabIndex={0}
        onPointerDown={onPointerDown}
        onKeyDown={onKeyDown}
        title={t('common:split.resize')}
        aria-label={t('common:split.resize')}
        onDoubleClick={() => {
          setRatio(defaultRatio)
          persist(defaultRatio)
        }}
      >
        <span className="split-grip" aria-hidden>
          <i />
          <i />
          <i />
        </span>
      </div>
      <div className="split-pane right" style={{ flexBasis: `${(1 - ratio) * 100}%` }}>
        {right}
      </div>
    </div>
  )
}
