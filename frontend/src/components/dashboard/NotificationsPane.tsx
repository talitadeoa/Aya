// Notifications list: level-tinted icons, unread emphasis, mark-read on click
// and expandable full text (long digests are clamped in the preview).

import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  BellRing,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronUp,
  Info,
  MessageSquare,
  XCircle,
} from 'lucide-react'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import { Markdown } from '../chat/Markdown'
import type { Notification } from '../../lib/types'

type Translate = (key: string, vars?: Record<string, string | number>) => string

/** Tiny relative-time helper shared with the overview and automations panes. */
export function timeAgo(iso: string, t: Translate): string {
  const date = new Date(iso)
  const then = date.getTime()
  if (Number.isNaN(then)) return iso
  const seconds = Math.max(0, Math.round((Date.now() - then) / 1000))
  if (seconds < 60) return t('common:time.now')
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return t('common:time.minutes', { n: minutes })
  const hours = Math.round(minutes / 60)
  if (hours < 24) return t('common:time.hours', { n: hours })
  const days = Math.round(hours / 24)
  if (days < 30) return t('common:time.days', { n: days })
  return new Intl.DateTimeFormat(undefined, { day: '2-digit', month: 'short' }).format(date)
}

function LevelIcon({ level }: { level: Notification['level'] }) {
  switch (level) {
    case 'success':
      return <Check size={14} aria-hidden />
    case 'warning':
      return <AlertTriangle size={14} aria-hidden />
    case 'error':
      return <XCircle size={14} aria-hidden />
    default:
      return <Info size={14} aria-hidden />
  }
}

export function NotificationsPane({ onBack }: { onBack?: () => void }) {
  const { t } = useI18n()
  const notifications = useApp((s) => s.notifications)
  const markRead = useApp((s) => s.markNotificationRead)
  const markAllRead = useApp((s) => s.markAllNotificationsRead)
  const openNotificationChat = useApp((s) => s.openNotificationChat)
  const unread = notifications.filter((note) => !note.read).length
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const [openingId, setOpeningId] = useState<string | null>(null)

  const openChat = async (id: string) => {
    setOpeningId(id)
    try {
      await openNotificationChat(id)
    } finally {
      setOpeningId(null)
    }
  }

  const toggleExpanded = (id: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  return (
    <div className="dash-pane notifications-pane">
      <header className="pane-head">
        <div>
          {onBack && (
            <button className="back-link" onClick={onBack}>
              <ArrowLeft size={13} aria-hidden /> {t('dash:common.backOverview')}
            </button>
          )}
          <span className="pane-eyebrow">{t('dash:notifications.eyebrow')}</span>
          <h2 className="pane-title">
            {t('dash:notifications.title')}
            {unread > 0 && <span className="title-badge">{unread}</span>}
          </h2>
          <p className="pane-sub">{t('dash:notifications.subtitle')}</p>
        </div>
        <button
          className="btn sm"
          onClick={() => void markAllRead().catch(() => {})}
          disabled={unread === 0}
        >
          <CheckCheck size={13} aria-hidden /> {t('dash:notifications.markAll')}
        </button>
      </header>

      {notifications.length === 0 ? (
        <div className="empty empty-card">
          <BellRing size={26} aria-hidden />
          <p>{t('dash:notifications.empty')}</p>
        </div>
      ) : (
        <ul className="notification-list">
          <AnimatePresence initial={false}>
            {notifications.map((note) => {
              const isOpen = expanded.has(note.id)
              return (
                <motion.li
                  key={note.id}
                  layout
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  className={`notification-row${note.read ? '' : ' unread'} level-${note.level}${isOpen ? ' expanded' : ''}`}
                >
                  <button
                    type="button"
                    className="notification-btn"
                    onClick={() => {
                      if (!note.read) void markRead(note.id).catch(() => {})
                      if (note.body) toggleExpanded(note.id)
                    }}
                    aria-label={note.read ? note.title : t('dash:notifications.markRead')}
                    aria-expanded={note.body ? isOpen : undefined}
                  >
                    <span className="notification-icon">
                      <LevelIcon level={note.level} />
                    </span>
                    <span className="notification-main">
                      <span className="notification-top">
                        <span className="notification-title">{note.title}</span>
                        {!note.read && <span className="unread-pip" aria-hidden />}
                      </span>
                      {note.body && !isOpen && (
                        <span className="notification-body">{note.body}</span>
                      )}
                      <span className="notification-meta">
                        <span className="notification-source">{note.source}</span>
                        <span>{timeAgo(note.created_at, t)}</span>
                        {note.source === 'proactive' && (
                          <span className="chip accent">{t('dash:notifications.proactive')}</span>
                        )}
                        {note.body && (
                          <span className="notification-toggle">
                            {isOpen
                              ? t('dash:notifications.collapse')
                              : t('dash:notifications.expand')}
                            {isOpen ? (
                              <ChevronUp size={12} aria-hidden />
                            ) : (
                              <ChevronDown size={12} aria-hidden />
                            )}
                          </span>
                        )}
                      </span>
                    </span>
                  </button>
                  {isOpen && note.body && (
                    <div className="notification-full">
                      <Markdown content={note.body} />
                    </div>
                  )}
                  <div className="notification-actions">
                    <button
                      type="button"
                      className="notification-chat-btn"
                      disabled={openingId === note.id}
                      onClick={() => void openChat(note.id).catch(() => {})}
                    >
                      <MessageSquare size={12} aria-hidden />
                      {note.session_id
                        ? t('dash:notifications.openChat')
                        : t('dash:notifications.turnIntoChat')}
                    </button>
                  </div>
                </motion.li>
              )
            })}
          </AnimatePresence>
        </ul>
      )}

      {notifications.length > 0 && (
        <footer className="notification-foot">
          <Bell size={12} aria-hidden /> {t('dash:notifications.footHint')}
        </footer>
      )}
    </div>
  )
}
