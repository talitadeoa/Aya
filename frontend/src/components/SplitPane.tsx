// Draggable vertical split with keyboard + persistent ratio. Below `mobileBreak`
// (managed by the parent via CSS) children stack instead.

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

export function SplitPane({
  left,
  right,
  storageKey = 'aya.split',
  minRatio = 0.3,
  maxRatio = 0.72,
  defaultRatio = 0.46,
}: Props) {
  const { t } = useI18n()
  const containerRef = useRef<HTMLDivElement>(null)
  const [ratio, setRatio] = useState<number>(() => {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(storageKey) : null
    const parsed = raw ? Number(raw) : NaN
    return Number.isFinite(parsed) && parsed >= minRatio && parsed <= maxRatio ? parsed : defaultRatio
  })
  const dragging = useRef(false)
  const [isDragging, setIsDragging] = useState(false)

  const clamp = useCallback(
    (value: number) => Math.min(maxRatio, Math.max(minRatio, value)),
    [minRatio, maxRatio],
  )

  const onPointerDown = (event: React.PointerEvent) => {
    event.preventDefault()
    dragging.current = true
    setIsDragging(true)
    ;(event.target as HTMLElement).setPointerCapture(event.pointerId)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }

  useEffect(() => {
    const move = (event: PointerEvent) => {
      if (!dragging.current || !containerRef.current) return
      const rect = containerRef.current.getBoundingClientRect()
      setRatio(clamp((event.clientX - rect.left) / rect.width))
    }
    const up = () => {
      if (!dragging.current) return
      dragging.current = false
      setIsDragging(false)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      setRatio((value) => {
        localStorage.setItem(storageKey, String(value))
        return value
      })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
  }, [clamp, storageKey])

  const onKeyDown = (event: React.KeyboardEvent) => {
    let next: number | null = null
    if (event.key === 'ArrowLeft') next = clamp(ratio - 0.03)
    else if (event.key === 'ArrowRight') next = clamp(ratio + 0.03)
    else if (event.key === 'Home') next = minRatio
    else if (event.key === 'End') next = maxRatio
    if (next !== null) {
      event.preventDefault()
      setRatio(next)
      localStorage.setItem(storageKey, String(next))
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
        onDoubleClick={() => {
          setRatio(defaultRatio)
          localStorage.setItem(storageKey, String(defaultRatio))
        }}
      >
        <span className="split-grip" />
      </div>
      <div className="split-pane right" style={{ flexBasis: `${(1 - ratio) * 100}%` }}>
        {right}
      </div>
    </div>
  )
}
