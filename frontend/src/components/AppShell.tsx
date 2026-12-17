// Layout shell: liquid-glass dock (desktop, left), top-right utility bar,
// bottom navigation (mobile), and the chat ↔ workspace composition.
// Module components are injected so this file owns layout only.

import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  Archive,
  ArrowLeftRight,
  Bell,
  ChevronDown,
  Ellipsis,
  Plus,
  Search,
  Settings as SettingsIcon,
  Sparkles,
} from 'lucide-react'
import { DOCK_SECTIONS, useApp, type NavSection } from '../store/app'
import { SplitPane } from './SplitPane'
import { SECTION_META, SplitPicker, applySplitPick, type SplitSide as SplitSideName } from './SplitPicker'
import { Logo } from './Logo'
import { HolidayLights } from './chat/HolidayLights'
import { SessionsSearch, isSearchShortcut } from './SessionsSearch'
import { LANGUAGES, useI18n } from '../i18n'

interface ShellProps {
  header: React.ReactNode
  chat: React.ReactNode
  dashboard: React.ReactNode
  /** A pane that may be opened full screen (notifications, skills). */
  overlays: React.ReactNode
  /** Renders one workspace pane; both split sides share the single Dashboard. */
  renderDashboard?: (pane: string, onNavigate: (pane: string) => void) => React.ReactNode
}

/* ------------------------------------------------------------------ chrome */

/** Desktop destinations, in dock order. Derived from the shared section map. */
const DOCK_ITEMS: Array<{ id: NavSection; labelKey: string; icon: (typeof SECTION_META)[NavSection]['icon'] }> =
  DOCK_SECTIONS.map((id) => ({ id, labelKey: SECTION_META[id].labelKey, icon: SECTION_META[id].icon }))

const OPEN_TASK_STATES = new Set(['todo', 'in_progress', 'blocked'])
/** Mobile bottom bar capacity: five sections fit; "Mais" only adds a slot when
    something does not fit (so five chosen sections show five real icons). */
const MAX_MOBILE_INLINE = 5

export function AppShell({ header, chat, dashboard, overlays, renderDashboard }: ShellProps) {
  const isMobile = useMediaQuery('(max-width: 900px)')
  const splitMode = useApp((s) => s.splitMode)
  const reduceMotion = useReducedMotion()
  const split = !isMobile && splitMode

  return (
    <div className="app" data-split={split || undefined} data-mobile={isMobile || undefined}>
      <header className="header">{header}</header>

      <div className="shell-body">
        {!isMobile && <SideDock />}

        <main className="shell-main">
          {/* One instance per module — never both. The composition below decides
              which mounts, so stateful panes (chat scroll, voice, forms) have a
              single live copy at a time. */}
          <AnimatePresence initial={false} mode="sync">
            <motion.div
              key={isMobile ? 'mobile' : split ? 'split' : 'single'}
              className="shell-stage"
              initial={reduceMotion ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={reduceMotion ? undefined : { opacity: 0 }}
              transition={{ duration: reduceMotion ? 0 : 0.24, ease: 'easeOut' }}
            >
              {isMobile ? (
                <MobilePanes chat={chat} dashboard={dashboard} renderDashboard={renderDashboard} />
              ) : (
                <DesktopPanes
                  split={split}
                  chat={chat}
                  dashboard={dashboard}
                  renderDashboard={renderDashboard}
                />
              )}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>

      {isMobile && <MobileNav />}

      <ConnectionBanner />
      {overlays}
    </div>
  )
}

type RenderDashboard = (pane: string, onNavigate: (pane: string) => void) => React.ReactNode

/**
 * One section's content: the chat, or the single Dashboard driven to a pane.
 * `onNavigate` keeps deeper links inside that same side, so a pane is never
 * mounted twice and the dock never jumps under the other side.
 */
function paneContent(
  section: NavSection,
  side: SplitSideName,
  chat: React.ReactNode,
  dashboard: React.ReactNode,
  renderDashboard?: RenderDashboard,
): React.ReactNode {
  if (section === 'chat') return chat
  if (renderDashboard) {
    return renderDashboard(section, (pane) => {
      // Only real destinations can own a side; sheet-only panes keep their
      // overlay instead of replacing a split half.
      if (!DOCK_SECTIONS.includes(pane as NavSection)) return
      applySplitPick(side, pane as NavSection)
    })
  }
  // No renderer injected (a bare shell): fall back to the pre-built dashboard.
  return dashboard
}

/** Small glass strip above each split side: section picker + actions. */
function SplitSideHeader({ side }: { side: SplitSideName }) {
  const { t } = useI18n()
  const splitLeft = useApp((s) => s.splitLeft)
  const splitRight = useApp((s) => s.splitRight)
  const splitMode = useApp((s) => s.splitMode)
  const swapSplitSides = useApp((s) => s.swapSplitSides)
  const section = side === 'left' ? splitLeft : splitRight

  return (
    <div className="split-header" data-side={side}>
      <SplitPicker side={side} section={section} align={side === 'right' ? 'right' : 'left'} />
      {side === 'right' && (
        <>
          <button
            type="button"
            className="split-head-btn"
            onClick={swapSplitSides}
            title={t('common:split.swapSides')}
            aria-label={t('common:split.swapSides')}
          >
            <ArrowLeftRight size={14} aria-hidden />
          </button>
          <button
            type="button"
            className="split-head-btn"
            onClick={() => useApp.setState({ splitMode: !splitMode })}
            title={t('common:header.splitExit')}
            aria-label={t('common:header.splitExit')}
          >
            <CloseSplitGlyph />
          </button>
        </>
      )}
    </div>
  )
}

function DesktopPanes({
  split,
  chat,
  dashboard,
  renderDashboard,
}: {
  split: boolean
  chat: React.ReactNode
  dashboard: React.ReactNode
  renderDashboard?: RenderDashboard
}) {
  const navSection = useApp((s) => s.navSection)
  const splitLeft = useApp((s) => s.splitLeft)
  const splitRight = useApp((s) => s.splitRight)
  const reduceMotion = useReducedMotion()
  // Split: two freely chosen sections side by side (each may be the chat).
  // Single: whichever destination the dock last selected owns the screen.
  const single = navSection === 'chat' ? 'chat' : 'dashboard'

  if (split) {
    const left = paneContent(splitLeft, 'left', chat, dashboard, renderDashboard)
    const right = paneContent(splitRight, 'right', chat, dashboard, renderDashboard)
    return (
      <div className="desktop-stage">
        <SplitPane
          storageKey={`aya.split.${splitLeft}.${splitRight}`}
          left={
            <div className="pane-inner split-side">
              <SplitSideHeader side="left" />
              <div className="split-side-body pane-inner">{left}</div>
            </div>
          }
          right={
            <div className="pane-inner split-side">
              <SplitSideHeader side="right" />
              <div className="split-side-body pane-inner">{right}</div>
            </div>
          }
        />
      </div>
    )
  }

  return (
    <div className="desktop-stage">
      <AnimatePresence initial={false} mode="wait">
        <motion.div
          key={single}
          className="single-pane"
          initial={reduceMotion ? false : { opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
          transition={{ duration: reduceMotion ? 0 : 0.22, ease: 'easeOut' }}
        >
          <div className="pane-inner">{single === 'chat' ? chat : dashboard}</div>
        </motion.div>
      </AnimatePresence>
    </div>
  )
}

function MobilePanes({
  chat,
  dashboard,
  renderDashboard,
}: {
  chat: React.ReactNode
  dashboard: React.ReactNode
  renderDashboard?: RenderDashboard
}) {
  const mobileTab = useApp((s) => s.mobileTab)
  const rightPane = useApp((s) => s.rightPane)
  // Two mount points, one instance each; only the active tab displays.
  const workspace =
    renderDashboard?.(rightPane, (pane) => useApp.getState().setRightPane(pane)) ?? dashboard
  return (
    <div className="mobile-panes">
      <div className="mobile-pane" data-active={mobileTab === 'chat'}>
        <div className="pane-inner">{chat}</div>
      </div>
      <div className="mobile-pane" data-active={mobileTab === 'dashboard'}>
        <div className="pane-inner">{workspace}</div>
      </div>
    </div>
  )
}

/** Left vertical dock — a liquid-glass capsule. Only visible sections show;
    customization lives in Settings, so the dock itself has no editor UI. */
function SideDock() {
  const { t } = useI18n()
  const navSection = useApp((s) => s.navSection)
  const goNav = useApp((s) => s.goNav)
  const splitMode = useApp((s) => s.splitMode)
  const setSplitSide = useApp((s) => s.setSplitSide)
  const dockHidden = useApp((s) => s.dockHidden)
  const openTasks = useApp((s) => s.tasks.filter((task) => OPEN_TASK_STATES.has(task.status)).length)
  const activeRuns = useApp((s) => s.liveRuns)
  const running = Object.values(activeRuns).filter(
    (run) => run.state !== 'completed' && run.state !== 'failed' && run.state !== 'cancelled',
  ).length
  const active = navSection
  const visible = DOCK_ITEMS.filter((item) => !dockHidden.includes(item.id))

  // Split view: the dock edits the right side; single view: it owns the screen.
  const select = (section: NavSection) => {
    if (splitMode) setSplitSide('right', section)
    goNav(section)
  }

  // Nothing to dock and no live runs: collapse to no capsule at all. Settings
  // (not the dock) is where sections are brought back. Navigation stays
  // reachable from the header, split pickers and mobile "Mais".
  if (visible.length === 0 && running === 0) return null

  return (
    <nav className="side-dock glass glass-sheen" aria-label={t('common:nav.main')} title={t('common:nav.dockHelp')}>
      {visible.length > 0 && (
        <div className="side-dock-items">
          {visible.map((item) => {
            const Icon = item.icon
            const isActive = item.id === active
            const badge = item.id === 'pending' ? openTasks : 0
            return (
              <button
                key={item.id}
                type="button"
                className={`glass-control glass-item side-dock-item${isActive ? ' active' : ''}`}
                onClick={() => select(item.id)}
                aria-current={isActive ? 'page' : undefined}
                aria-label={t(item.labelKey)}
              >
                <Icon size={19} strokeWidth={1.9} aria-hidden />
                {badge > 0 && <span className="side-dock-badge">{badge > 99 ? '99+' : badge}</span>}
                {item.id === 'chat' && running > 0 && <span className="side-dock-live" aria-hidden />}
                <span className="glass-tip">{t(item.labelKey)}</span>
              </button>
            )
          })}
        </div>
      )}
      {running > 0 && (
        <div className="side-dock-foot">
          <span className="side-dock-running" title={t('dash:overview.activeRuns')}>
            <span className="dot pulse" /> {running}
          </span>
        </div>
      )}
    </nav>
  )
}

/** Bottom dock — the same glass capsule, floating over mobile content. */
function MobileNav() {
  const { t } = useI18n()
  const navSection = useApp((s) => s.navSection)
  const mobileTab = useApp((s) => s.mobileTab)
  const goNav = useApp((s) => s.goNav)
  const dockHidden = useApp((s) => s.dockHidden)
  const splitMode = useApp((s) => s.splitMode)
  const splitRight = useApp((s) => s.splitRight)
  const setSplitSide = useApp((s) => s.setSplitSide)
  const openTasks = useApp((s) => s.tasks.filter((task) => OPEN_TASK_STATES.has(task.status)).length)
  const [moreOpen, setMoreOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!moreOpen) return
    const onDoc = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setMoreOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [moreOpen])

  const visible = DOCK_ITEMS.filter((item) => !dockHidden.includes(item.id))
  // Compact bar: up to five inline items, in dock order, chat first when
  // visible. With five chosen sections the bar is full and there is no "Mais"
  // button — the fifth slot belongs to the section the user picked, never to
  // an overflow control. "Mais" only appears when something is left over.
  const ordered = [...visible].sort((a, b) => Number(b.id === 'chat') - Number(a.id === 'chat'))
  const inline = ordered.slice(0, MAX_MOBILE_INLINE)
  const inlineIds = new Set(inline.map((item) => item.id))
  const inMore = ordered.filter((item) => !inlineIds.has(item.id))
  const hasMore = inMore.length > 0
  // Nothing visible: keep one way in — "Mais" opens the full list.
  const moreList = visible.length === 0 ? DOCK_ITEMS : inMore
  const activeMore = inMore.some((item) => item.id === navSection)
  const navigate = (section: NavSection) => {
    if (splitMode) setSplitSide('right', section)
    goNav(section)
    setMoreOpen(false)
  }

  return (
    <div className="mobile-nav-wrap" ref={ref}>
      <AnimatePresence>
        {moreOpen && (
          <motion.div
            className="mobile-more glass glass-sheen"
            role="menu"
            aria-label={t('common:nav.moreTitle')}
            initial={{ opacity: 0, y: 10, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: 0.18, ease: 'easeOut' }}
          >
            {moreList.map((item) => {
              const Icon = item.icon
              const isActive = navSection === item.id && (item.id === 'chat' ? mobileTab === 'chat' : mobileTab === 'dashboard')
              return (
                <button
                  key={item.id}
                  role="menuitem"
                  className={`mobile-more-item glass-control${isActive ? ' active' : ''}`}
                  onClick={() => navigate(item.id)}
                >
                  <Icon size={17} aria-hidden />
                  <span>{t(item.labelKey)}</span>
                </button>
              )
            })}
          </motion.div>
        )}
      </AnimatePresence>

      <nav className="mobile-nav glass glass-sheen" aria-label={t('common:nav.main')}>
        {inline.map((item) => {
          const Icon = item.icon
          // Inside the split the dock edits its right side, so a side that
          // already shows this section is the active one there.
          const isActive =
            item.id === 'chat'
              ? mobileTab === 'chat'
              : mobileTab === 'dashboard' &&
                (navSection === item.id || (splitMode && splitRight === item.id))
          return (
            <button
              key={item.id}
              type="button"
              className={`glass-control mobile-nav-item${isActive ? ' active' : ''}`}
              onClick={() => {
                setMoreOpen(false)
                if (item.id === 'chat' && navSection === 'chat' && mobileTab === 'chat') return
                if (splitMode) setSplitSide('right', item.id)
                goNav(item.id)
              }}
              aria-current={isActive ? 'page' : undefined}
            >
              <span className="mobile-nav-icon">
                <Icon size={19} strokeWidth={1.9} aria-hidden />
                {item.id === 'pending' && openTasks > 0 && (
                  <span className="mobile-nav-badge">{openTasks > 9 ? '9+' : openTasks}</span>
                )}
              </span>
              <span className="mobile-nav-label">{t(item.labelKey)}</span>
            </button>
          )
        })}
        {(hasMore || visible.length === 0) && (
        <button
          type="button"
          data-more="1"
          className={`glass-control mobile-nav-item${activeMore && !moreOpen ? ' active' : ''}`}
          onClick={() => setMoreOpen((value) => !value)}
          aria-expanded={moreOpen}
          aria-haspopup="menu"
        >
          <span className="mobile-nav-icon">
            <Ellipsis size={19} strokeWidth={1.9} aria-hidden />
          </span>
          <span className="mobile-nav-label">{t('common:nav.more')}</span>
        </button>
        )}
      </nav>
    </div>
  )
}

/** Two-tone split-square glyph: left half quiet, right half lit. */
export function SplitGlyph({ size = 18, active = false }: { size?: number; active?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" aria-hidden>
      <rect x="2.6" y="3.6" width="14.8" height="12.8" rx="3.2" stroke="currentColor" strokeWidth="1.5" opacity="0.85" />
      <path
        d="M10 4.6v10.8"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        opacity="0.55"
      />
      <path
        d="M11.2 5.2h4.1c.9 0 1.6.7 1.6 1.6v6.4c0 .9-.7 1.6-1.6 1.6h-4.1z"
        fill={active ? 'var(--accent-1)' : 'color-mix(in srgb, var(--accent-1) 55%, transparent)'}
        opacity={active ? 0.95 : 0.8}
      />
      <path
        d="M8.8 5.2H4.7c-.9 0-1.6.7-1.6 1.6v6.4c0 .9.7 1.6 1.6 1.6h4.1z"
        fill="color-mix(in srgb, var(--accent-2) 42%, transparent)"
        opacity={active ? 0.9 : 0.55}
      />
    </svg>
  )
}

/** Split-square glyph with a small close mark: leaves split view. */
function CloseSplitGlyph() {
  return (
    <svg width="17" height="17" viewBox="0 0 20 20" fill="none" aria-hidden>
      <rect x="2.6" y="3.6" width="14.8" height="12.8" rx="3.2" stroke="currentColor" strokeWidth="1.5" opacity="0.6" />
      <path d="M10 4.6v10.8" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" opacity="0.45" />
      <path d="M13.1 7.1l3.4 3.4m0-3.4-3.4 3.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
}

function ConnectionBanner() {
  const { t } = useI18n()
  const connection = useApp((s) => s.connection)
  if (connection === 'open') return null
  return (
    <div className="conn-banner" data-state={connection}>
      <span className="dot pulse" />
      {connection === 'connecting' ? t('common:status.reconnecting') : t('common:status.offline')}
    </div>
  )
}

/* ------------------------------------------------------------------ header */

/** Header pieces modules can drop in; the sessions menu is owned here. */
export function SessionsMenu() {
  const { t } = useI18n()
  const sessions = useApp((s) => s.sessions)
  const activeId = useApp((s) => s.activeSessionId)
  const selectSession = useApp((s) => s.selectSession)
  const createSession = useApp((s) => s.createSession)
  const renameSession = useApp((s) => s.renameSession)
  const archiveSession = useApp((s) => s.archiveSession)
  const [open, setOpen] = useState(false)
  const [searching, setSearching] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const active = sessions.find((s) => s.id === activeId)

  useEffect(() => {
    if (!open) {
      setSearching(false)
      return
    }
    const onDoc = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  // ⌘K / Ctrl+K (or "/" outside a field) opens the menu straight into search.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!isSearchShortcut(event)) return
      event.preventDefault()
      setOpen(true)
      setSearching(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <div className="menu-wrap" ref={ref}>
      <button
        className="session-pill"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-haspopup="dialog"
      >
        <Sparkles size={14} className="pill-icon" />
        <span className="pill-title">{active?.title || t('common:header.untitled')}</span>
        <ChevronDown size={14} className="pill-caret" />
      </button>
      {open && (
        <div className="menu sessions-menu" role="dialog" aria-label={t('common:header.sessions')}>
          <div className="menu-head">
            <span>{t('common:header.sessions')}</span>
            <div className="menu-head-actions">
              <button
                className={`icon-btn search-toggle ${searching ? 'active' : ''}`}
                title={t('common:header.searchSessions')}
                aria-label={t('common:header.searchSessions')}
                aria-pressed={searching}
                onClick={() => setSearching((value) => !value)}
              >
                <Search size={14} />
              </button>
              <button
                className="btn sm primary"
                onClick={async () => {
                  setOpen(false)
                  await createSession()
                }}
              >
                <Plus size={13} /> {t('common:header.newSession')}
              </button>
            </div>
          </div>
          {searching ? (
            <SessionsSearch autoFocus onClose={() => setOpen(false)} />
          ) : (
            <div className="menu-list scroll">
              {sessions.map((session) => (
                <div key={session.id} className={`menu-item ${session.id === activeId ? 'active' : ''}`}>
                  <button
                    className="menu-item-main"
                    onClick={() => {
                      setOpen(false)
                      void selectSession(session.id)
                    }}
                  >
                    <span className="menu-item-title">{session.title}</span>
                    <span className="menu-item-sub">
                      {session.message_count} msg · {new Date(session.updated_at).toLocaleDateString()}
                    </span>
                  </button>
                  <div className="menu-item-actions">
                    <button
                      className="icon-btn"
                      title={t('common:header.rename')}
                      onClick={() => {
                        const title = window.prompt(t('common:header.rename'), session.title)
                        if (title) void renameSession(session.id, title)
                      }}
                    >
                      ✎
                    </button>
                    <button
                      className="icon-btn"
                      title={t('common:header.archiveSession')}
                      onClick={() => void archiveSession(session.id, true)}
                    >
                      <Archive size={13} />
                    </button>
                  </div>
                </div>
              ))}
              {sessions.length === 0 && <div className="empty">{t('common:status.empty')}</div>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function HeaderBar({ right }: { right?: React.ReactNode }) {
  const isMobile = useMediaQuery('(max-width: 900px)')
  return (
    <>
      <HolidayLights />
      <div className="header-left">
        {isMobile && <Logo size={26} withWordmark={false} />}
        <SessionsMenu />
        <button
          className="btn sm ghost"
          title="Nova sessão"
          onClick={() => void useApp.getState().createSession()}
        >
          <Plus size={14} />
        </button>
      </div>

      <div className="header-right">{right}</div>

      <HeaderTools />
    </>
  )
}

/** Top-right glass cluster: split view, language, theme, notifications, settings. */
function HeaderTools() {
  const { t, lang, setLang } = useI18n()
  const theme = useApp((s) => s.theme)
  const setTheme = useApp((s) => s.setTheme)
  const setSettingsOpen = useApp((s) => s.setSettingsOpen)
  const splitMode = useApp((s) => s.splitMode)
  const toggleSplitMode = useApp((s) => s.toggleSplitMode)
  const setRightPane = useApp((s) => s.setRightPane)
  const unread = useApp((s) => s.notifications.filter((n) => !n.read).length)
  const [langOpen, setLangOpen] = useState(false)
  const [themeOpen, setThemeOpen] = useState(false)
  const langRef = useRef<HTMLDivElement>(null)
  const themeRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!langOpen && !themeOpen) return
    const onDoc = (event: MouseEvent) => {
      const target = event.target as Node
      if (!langRef.current?.contains(target)) setLangOpen(false)
      if (!themeRef.current?.contains(target)) setThemeOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [langOpen, themeOpen])

  return (
    <div className="header-tools glass glass-sheen">
      {!useMediaQuery('(max-width: 900px)') && (
      <button
        type="button"
        className={`glass-control tool-btn split-toggle${splitMode ? ' active' : ''}`}
        onClick={toggleSplitMode}
        aria-pressed={splitMode}
        title={splitMode ? t('common:header.splitExit') : t('common:header.splitView')}
        aria-label={splitMode ? t('common:header.splitExit') : t('common:header.splitView')}
      >
        <SplitGlyph size={16} active={splitMode} />
      </button>
      )}
      <div className="menu-wrap" ref={langRef}>
        <button
          className="glass-control tool-btn"
          onClick={() => {
            setLangOpen((v) => !v)
            setThemeOpen(false)
          }}
          title={t('common:header.language')}
          aria-expanded={langOpen}
        >
          <span className="lang-code">{lang.toUpperCase()}</span>
        </button>
        {langOpen && (
          <div className="menu right">
            {LANGUAGES.map((language) => (
              <button
                key={language.code}
                className={`menu-option ${language.code === lang ? 'active' : ''}`}
                onClick={() => {
                  setLang(language.code)
                  setLangOpen(false)
                }}
              >
                <span className="lang-code">{language.flag}</span> {language.label}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="menu-wrap" ref={themeRef}>
        <button
          className="glass-control tool-btn"
          onClick={() => {
            setThemeOpen((v) => !v)
            setLangOpen(false)
          }}
          title={t('common:header.theme')}
          aria-expanded={themeOpen}
        >
          <span className={`theme-swatch theme-${theme}`} />
        </button>
        {themeOpen && (
          <div className="menu right">
            {(['aya', 'dawn', 'noir', 'aurora'] as const).map((name) => (
              <button
                key={name}
                className={`menu-option ${name === theme ? 'active' : ''}`}
                onClick={() => {
                  setTheme(name)
                  setThemeOpen(false)
                }}
              >
                <span className={`theme-swatch theme-${name}`} /> {t(`common:theme.${name}`)}
              </button>
            ))}
          </div>
        )}
      </div>

      <button
        className="glass-control tool-btn"
        title={t('common:header.notifications')}
        onClick={() => {
          useApp.getState().setMobileTab('dashboard')
          setRightPane('notifications')
          // In split view the dashboard is already showing two other panes;
          // float notifications instead of silently replacing one of them.
          if (useApp.getState().splitMode) useApp.getState().openOverlayPane('notifications')
        }}
      >
        <Bell size={16} />
        {unread > 0 && <span className="badge">{unread > 9 ? '9+' : unread}</span>}
      </button>
      <button className="glass-control tool-btn" title={t('common:header.settings')} onClick={() => setSettingsOpen(true)}>
        <SettingsIcon size={16} />
      </button>
    </div>
  )
}

/** Match a CSS media query with live updates (SSR-safe default: false). */
export function useMediaQuery(query: string): boolean {
  const get = () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(query).matches : false)
  const [matches, setMatches] = useState(get)
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const list = window.matchMedia(query)
    const handler = (event: MediaQueryListEvent) => setMatches(event.matches)
    setMatches(list.matches)
    list.addEventListener('change', handler)
    return () => list.removeEventListener('change', handler)
  }, [query])
  return matches
}
