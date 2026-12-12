// Per-side section picker for split view: a small glass pill showing the
// section currently on that side, opening a menu with every dock destination.
// Also the single source of truth for section icons + label keys, reused by
// the side dock, the mobile bar and the Dock settings tab.

import { useEffect, useRef, useState } from 'react'
import {
  BarChart3,
  Brain,
  Check,
  ChevronDown,
  FolderKanban,
  LayoutDashboard,
  ListTodo,
  MessageCircle,
  Workflow,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { DOCK_SECTIONS, useApp, type NavSection } from '../store/app'
import { useI18n } from '../i18n'

export type SplitSide = 'left' | 'right'

export const SECTION_META: Record<NavSection, { labelKey: string; icon: LucideIcon }> = {
  chat: { labelKey: 'common:nav.chat', icon: MessageCircle },
  overview: { labelKey: 'common:nav.overview', icon: LayoutDashboard },
  pending: { labelKey: 'common:nav.pending', icon: ListTodo },
  projects: { labelKey: 'common:nav.projects', icon: FolderKanban },
  automations: { labelKey: 'common:nav.automations', icon: Workflow },
  usage: { labelKey: 'common:nav.usage', icon: BarChart3 },
  memory: { labelKey: 'common:nav.memory', icon: Brain },
}

/** Picking a section already shown on the other side swaps the two sides, so
    the split never mounts the same pane twice. */
export function applySplitPick(side: SplitSide, section: NavSection) {
  const state = useApp.getState()
  const other = side === 'left' ? state.splitRight : state.splitLeft
  if (section === other) state.swapSplitSides()
  else state.setSplitSide(side, section)
}

export function SplitPicker({
  side,
  section,
  align = 'left',
}: {
  side: SplitSide
  section: NavSection
  align?: 'left' | 'right'
}) {
  const { t } = useI18n()
  const other = useApp((s) => (side === 'left' ? s.splitRight : s.splitLeft))
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDoc = (event: PointerEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      setOpen(false)
    }
    document.addEventListener('pointerdown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const Icon = SECTION_META[section].icon

  return (
    <div className="menu-wrap split-picker" ref={ref}>
      <button
        type="button"
        className={`split-picker-btn${open ? ' open' : ''}`}
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={t('common:split.pickSection')}
        title={t(SECTION_META[section].labelKey)}
      >
        <Icon size={13} strokeWidth={2} aria-hidden />
        <span className="split-picker-label">{t(SECTION_META[section].labelKey)}</span>
        <ChevronDown size={12} className="split-picker-caret" aria-hidden />
      </button>
      {open && (
        <div
          className={`menu split-picker-menu${align === 'right' ? ' right' : ''}`}
          role="menu"
          aria-label={t('common:split.pickSection')}
        >
          {DOCK_SECTIONS.map((entry) => {
            const EntryIcon = SECTION_META[entry].icon
            const checked = entry === section
            const onOtherSide = entry === other
            return (
              <button
                key={entry}
                type="button"
                role="menuitemradio"
                aria-checked={checked}
                className={`menu-option split-picker-option${checked ? ' active' : ''}`}
                title={onOtherSide ? t('common:split.swapHint') : undefined}
                onClick={() => {
                  applySplitPick(side, entry)
                  setOpen(false)
                }}
              >
                <EntryIcon size={14} aria-hidden />
                <span className="grow">{t(SECTION_META[entry].labelKey)}</span>
                {onOtherSide && <SwapBadge />}
                {checked && <Check size={13} aria-hidden />}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

/** Tiny "other side" marker on the candidate that would trigger a swap. */
function SwapBadge() {
  return (
    <span className="split-picker-swap" aria-hidden>
      <svg width="12" height="12" viewBox="0 0 16 16" fill="none">
        <path d="M2.5 5.5h9.5M9.5 2.8l2.7 2.7-2.7 2.7" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M13.5 10.5H4M6.5 7.8 3.8 10.5l2.7 2.7" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  )
}
