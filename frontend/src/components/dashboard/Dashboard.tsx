// Dashboard pane: renders whichever view the shell dock selected. The pane key
// lives in the global store (`rightPane`) so the header bell can open
// notifications from anywhere; cross-pane deep links stay local.

import { useCallback, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useApp, type NavSection } from '../../store/app'
import { useI18n } from '../../i18n'
import { OverviewPane } from './OverviewPane'
import { PendingPane } from './PendingPane'
import { ProjectsPane } from './ProjectsPane'
import { AutomationsPane } from './AutomationsPane'
import { MemoryPane } from './MemoryPane'
import { UsagePane } from './UsagePane'
import { NotificationsPane } from './NotificationsPane'
import { SkillsList } from './SkillsList'
import { TaskThreadView, PendingFullView, TaskBoardView } from './FullScreen'
import { AnimatePresence as AnimPresence } from 'framer-motion'
import './Dashboard.css'

const NAV_SECTIONS = new Set<string>(['overview', 'pending', 'projects', 'automations', 'usage', 'memory'])

interface DashboardProps {
  /** Fix this instance to one pane (split view); falls back to `rightPane`. */
  paneOverride?: string
  /** Report in-pane navigation so a split side keeps its own destination. */
  onNavigate?: (pane: string) => void
}

export function Dashboard(props: DashboardProps) {
  const { paneOverride, onNavigate } = props
  const { t } = useI18n()
  const storePane = useApp((s) => s.rightPane)
  const pane = paneOverride ?? storePane
  const setRightPane = useApp((s) => s.setRightPane)
  const goNav = useApp((s) => s.goNav)
  const reduceMotion = useReducedMotion()

  // Cross-pane deep links (overview → project, overview → dreams).
  const [focusProject, setFocusProject] = useState<string | null>(null)
  const [focusDreams, setFocusDreams] = useState(false)
  // Full-screen expansions (desktop: sheet; mobile: page). Legacy deep links
  // may still ask for the grouped pending sheet, so keep it reachable.
  const [expanded, setExpanded] = useState<'pending' | 'board' | null>(null)
  const [openTaskId, setOpenTaskId] = useState<string | null>(null)
  const tasks = useApp((s) => s.tasks)
  const openTask = tasks.find((task) => task.id === openTaskId) || null

  const go = useCallback(
    (next: string) => {
      setFocusProject(null)
      setFocusDreams(false)
      // Keep the dock in sync when jumping to a primary destination.
      if (NAV_SECTIONS.has(next)) goNav(next as NavSection)
      else setRightPane(next)
      onNavigate?.(next)
    },
    [goNav, setRightPane, onNavigate],
  )

  const openProject = useCallback(
    (projectId: string) => {
      setFocusDreams(false)
      setFocusProject(projectId)
      setRightPane('projects')
      onNavigate?.('projects')
    },
    [setRightPane, onNavigate],
  )

  const openDreams = useCallback(() => {
    setFocusProject(null)
    setFocusDreams(true)
    setRightPane('memory')
    onNavigate?.('memory')
  }, [setRightPane, onNavigate])

  const consumeProjectFocus = useCallback(() => setFocusProject(null), [])
  const consumeDreamFocus = useCallback(() => setFocusDreams(false), [])

  const transition = reduceMotion
    ? { duration: 0.12 }
    : { duration: 0.26, ease: 'easeOut' as const }

  const renderPane = () => {
    switch (pane) {
      case 'pending':
        return <PendingPane onOpenTask={(task) => setOpenTaskId(task.id)} />
      case 'projects':
        return (
          <ProjectsPane focusProjectId={focusProject} onFocusHandled={consumeProjectFocus} />
        )
      case 'automations':
        return <AutomationsPane />
      case 'memory':
        return (
          <MemoryPane openDreams={focusDreams} onOpenDreamsHandled={consumeDreamFocus} />
        )
      case 'usage':
        return <UsagePane />
      case 'notifications':
        return <NotificationsPane onBack={() => go('overview')} />
      case 'skills':
        return (
          <div className="dash-pane">
            <header className="pane-head">
              <div>
                <span className="pane-eyebrow">{t('dash:nav.skills')}</span>
                <h2 className="pane-title">{t('dash:settings.skills')}</h2>
                <p className="pane-sub">{t('dash:settings.skillsHint')}</p>
              </div>
              <button className="btn sm ghost" onClick={() => go('overview')}>
                {t('dash:common.backOverview')}
              </button>
            </header>
            <SkillsList />
          </div>
        )
      case 'overview':
      default:
        return (
          <OverviewPane
            onOpenProject={openProject}
            onOpenDreams={openDreams}
            onExpandPending={() => go('pending')}
            onExpandBoard={() => setExpanded('board')}
            onOpenAutomations={() => go('automations')}
            onOpenTask={(task) => setOpenTaskId(task.id)}
          />
        )
    }
  }

  return (
    <div className="dash">
      <div className="dash-content scroll">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={pane}
            className="dash-pane-wrap"
            initial={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: -8 }}
            transition={transition}
          >
            {renderPane()}
          </motion.div>
        </AnimatePresence>
      </div>

      <AnimPresence>
        {expanded === 'pending' && (
          <PendingFullView
            onClose={() => setExpanded(null)}
            onOpenTask={(task) => setOpenTaskId(task.id)}
          />
        )}
        {expanded === 'board' && (
          <TaskBoardView
            onClose={() => setExpanded(null)}
            onOpenTask={(task) => setOpenTaskId(task.id)}
          />
        )}
        {openTask && (
          <TaskThreadView task={openTask} onClose={() => setOpenTaskId(null)} />
        )}
      </AnimPresence>
    </div>
  )
}
