// Layout shell: liquid-glass dock (desktop, left), top-right utility bar,
// bottom navigation (mobile), and the chat ↔ workspace composition.
// Module components are injected so this file owns layout only.

import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  Archive,
  BarChart3,
  Bell,
  Brain,
  ChevronDown,
  Ellipsis,
  FolderKanban,
  LayoutDashboard,
  ListTodo,
  MessageCircle,
  Plus,
  Search,
  Settings as SettingsIcon,
  Sparkles,
  Workflow,
  X,
} from 'lucide-react'
import { useApp, type NavSection } from '../store/app'
import { SplitPane } from './SplitPane'
import { Logo } from './Logo'
import { SessionsSearch, isSearchShortcut } from './SessionsSearch'
import { LANGUAGES, useI18n } from '../i18n'

interface ShellProps {
  header: React.ReactNode
  chat: React.ReactNode
  dashboard: React.ReactNode
  overlays: React.ReactNode
}

/* ------------------------------------------------------------------ chrome */

/** Desktop destinations, in dock order. Chat leads: it's the front door. */
const DOCK_ITEMS: Array<{ id: NavSection; labelKey: string; icon: typeof MessageCircle }> = [
  { id: 'chat', labelKey: 'common:nav.chat', icon: MessageCircle },
  { id: 'overview', labelKey: 'common:nav.pending', icon: ListTodo },
  { id: 'projects', labelKey: 'common:nav.projects', icon: FolderKanban },
  { id: 'automations', labelKey: 'common:nav.automations', icon: Workflow },
  { id: 'usage', labelKey: 'common:nav.usage', icon: BarChart3 },
  { id: 'memory', labelKey: 'common:nav.memory', icon: Brain },
]

/** Mobile keeps four fixed destinations; the rest live behind "Mais". */
const MOBILE_ITEMS = DOCK_ITEMS.filter((item) =>
  ['chat', 'overview', 'projects', 'automations'].includes(item.id),
)
const MOBILE_MORE = DOCK_ITEMS.filter((item) => ['usage', 'memory'].includes(item.id))

/** Split view always pairs chat with a workspace view — never chat with chat. */
function workspaceSection(section: NavSection): Exclude<NavSection, 'chat'> {
  return section === 'chat' ? 'overview' : section
}

const OPEN_TASK_STATES = new Set(['todo', 'in_progress', 'blocked'])

export function AppShell({ header, chat, dashboard, overlays }: ShellProps) {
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
              {isMobile ? <MobilePanes chat={chat} dashboard={dashboard} /> : <DesktopPanes split={split} chat={chat} dashboard={dashboard} />}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>

      {!isMobile && <SplitToggle />}

      {isMobile && <MobileNav />}

      <ConnectionBanner />
      {overlays}
    </div>
  )
}

function DesktopPanes({
  split,
  chat,
  dashboard,
}: {
  split: boolean
  chat: React.ReactNode
  dashboard: React.ReactNode
}) {
  const navSection = useApp((s) => s.navSection)
  const reduceMotion = useReducedMotion()
  // Split: chat pinned left, the selected dock view right (draggable divider).
  // Single: whichever destination the dock last selected owns the screen.
  const single = navSection === 'chat' ? 'chat' : 'dashboard'

  if (split) {
    return (
      <div className="desktop-stage">
        <SplitPane
          left={<div className="pane-inner">{chat}</div>}
          right={<div className="pane-inner">{dashboard}</div>}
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

function MobilePanes({ chat, dashboard }: { chat: React.ReactNode; dashboard: React.ReactNode }) {
  const mobileTab = useApp((s) => s.mobileTab)
  return (
    <div className="mobile-panes">
      <div className="mobile-pane" data-active={mobileTab === 'chat'}>
        <div className="pane-inner">{chat}</div>
      </div>
      <div className="mobile-pane" data-active={mobileTab === 'dashboard'}>
        <div className="pane-inner">{dashboard}</div>
      </div>
    </div>
  )
}

/** Left vertical dock — a liquid-glass capsule. */
function SideDock() {
  const { t } = useI18n()
  const navSection = useApp((s) => s.navSection)
  const goNav = useApp((s) => s.goNav)
  const openTasks = useApp((s) => s.tasks.filter((task) => OPEN_TASK_STATES.has(task.status)).length)
  const activeRuns = useApp((s) => s.liveRuns)
  const running = Object.values(activeRuns).filter(
    (run) => run.state !== 'completed' && run.state !== 'failed' && run.state !== 'cancelled',
  ).length
  const active = navSection === 'chat' ? 'chat' : workspaceSection(navSection)

  return (
    <nav className="side-dock glass glass-sheen" aria-label={t('common:nav.main')} title={t('common:nav.dockHelp')}>
      <div className="side-dock-items">
        {DOCK_ITEMS.map((item) => {
          const Icon = item.icon
          const isActive = item.id === active
          const badge = item.id === 'overview' ? openTasks : 0
          return (
            <button
              key={item.id}
              type="button"
              className={`glass-control glass-item side-dock-item${isActive ? ' active' : ''}`}
              onClick={() => goNav(item.id)}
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

/** Split-view shortcut: floats in the top-right corner, tucked just under the
    header line. Kept out of the utility capsule so it reads as a mode switch. */
function SplitToggle() {
  const { t } = useI18n()
  const splitMode = useApp((s) => s.splitMode)
  const toggleSplitMode = useApp((s) => s.toggleSplitMode)
  return (
    <button
      type="button"
      className={`glass glass-control split-toggle${splitMode ? ' active' : ''}`}
      onClick={toggleSplitMode}
      aria-pressed={splitMode}
      title={splitMode ? t('common:header.splitExit') : t('common:header.splitView')}
      aria-label={splitMode ? t('common:header.splitExit') : t('common:header.splitView')}
    >
      <SplitGlyph size={17} active={splitMode} />
    </button>
  )
}

/** Bottom dock — the same glass capsule, floating over mobile content. */
function MobileNav() {
  const { t } = useI18n()
  const navSection = useApp((s) => s.navSection)
  const mobileTab = useApp((s) => s.mobileTab)
  const goNav = useApp((s) => s.goNav)
  const setMobileTab = useApp((s) => s.setMobileTab)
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

  const activeMore = navSection === 'usage' || navSection === 'memory'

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
            {MOBILE_MORE.map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.id}
                  role="menuitem"
                  className={`mobile-more-item glass-control${navSection === item.id ? ' active' : ''}`}
                  onClick={() => {
                    setMobileTab('dashboard')
                    goNav(item.id)
                    setMoreOpen(false)
                  }}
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
        {MOBILE_ITEMS.map((item) => {
          const Icon = item.icon
          const isActive = navSection === item.id || (mobileTab === 'chat' && item.id === 'chat')
          return (
            <button
              key={item.id}
              type="button"
              className={`glass-control mobile-nav-item${isActive ? ' active' : ''}`}
              onClick={() => {
                setMoreOpen(false)
                if (item.id === 'chat') {
                  setMobileTab('chat')
                  if (navSection === 'chat') return
                }
                goNav(item.id)
              }}
              aria-current={isActive ? 'page' : undefined}
            >
              <span className="mobile-nav-icon">
                <Icon size={19} strokeWidth={1.9} aria-hidden />
                {item.id === 'overview' && openTasks > 0 && (
                  <span className="mobile-nav-badge">{openTasks > 9 ? '9+' : openTasks}</span>
                )}
              </span>
              <span className="mobile-nav-label">{t(item.labelKey)}</span>
            </button>
          )
        })}
        <button
          type="button"
          className={`glass-control mobile-nav-item${activeMore ? ' active' : ''}`}
          onClick={() => setMoreOpen((value) => !value)}
          aria-expanded={moreOpen}
        >
          <span className="mobile-nav-icon">
            <Ellipsis size={19} strokeWidth={1.9} aria-hidden />
          </span>
          <span className="mobile-nav-label">{t('common:nav.more')}</span>
        </button>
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
