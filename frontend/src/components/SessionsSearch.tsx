// Full-text search across conversations, inside the sessions menu.
// Queries the backend (`sessions_fts_idx` — titles + message bodies), groups
// message hits by session, and opens the conversation on the chosen message.

import { useCallback, useEffect, useRef, useState } from 'react'
import { Search, X } from 'lucide-react'
import { api } from '../lib/api'
import type { SessionSearchHit } from '../lib/types'
import { useApp } from '../store/app'
import { BOTTOM_TARGET } from './chat/ChatPane'
import { useI18n } from '../i18n'

type Filter = 'all' | 'user' | 'assistant'

/** Lowercase without diacritics, so "sessões" and "sessoes" fold together. */
function fold(text: string): string {
  return text.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

/** Highlight words whose prefix matches a query term (the index is prefix-based). */
function Highlight({ text, terms }: { text: string; terms: string[] }) {
  const cleaned = terms.map((term) => fold(term.trim())).filter(Boolean)
  if (!cleaned.length || !text) return <>{text}</>
  const parts = text.split(/([\p{L}\p{N}]+)/gu)
  return (
    <>
      {parts.map((part, index) => {
        if (!/[\p{L}\p{N}]/u.test(part)) return <span key={index}>{part}</span>
        if (!cleaned.some((term) => fold(part).startsWith(term))) return <span key={index}>{part}</span>
        return (
          <mark key={index} className="search-mark">
            {part}
          </mark>
        )
      })}
    </>
  )
}

function timeLabel(iso: string | null, lang: string, t: (key: string, vars?: Record<string, string | number>) => string): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const diff = Date.now() - date.getTime()
  const minutes = Math.floor(diff / 60_000)
  if (minutes < 1) return t('common:time.now')
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days}d`
  return date.toLocaleDateString(lang, { day: '2-digit', month: 'short' })
}

export function SessionsSearch({
  autoFocus = false,
  onClose,
}: {
  autoFocus?: boolean
  onClose: () => void
}) {
  const { t, lang } = useI18n()
  const openMessage = useApp((s) => s.openMessage)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [hits, setHits] = useState<SessionSearchHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const requestRef = useRef(0)

  useEffect(() => {
    if (autoFocus) inputRef.current?.focus()
  }, [autoFocus])

  // Debounced search; stale responses are dropped by request id.
  useEffect(() => {
    const trimmed = query.trim()
    const id = ++requestRef.current
    if (!trimmed) {
      setHits(null)
      setSearching(false)
      setError(null)
      return
    }
    setSearching(true)
    setError(null)
    const timer = window.setTimeout(async () => {
      try {
        const results = await api.sessions.search(trimmed, 30)
        if (requestRef.current === id) setHits(results)
      } catch (err) {
        if (requestRef.current === id) {
          setHits([])
          setError(err instanceof Error ? err.message : String(err))
        }
      } finally {
        if (requestRef.current === id) setSearching(false)
      }
    }, 200)
    return () => window.clearTimeout(timer)
  }, [query])

  const terms = query.trim().split(/\s+/).filter(Boolean)

  const open = useCallback(
    async (hit: SessionSearchHit) => {
      onClose()
      // A title hit opens the conversation at its latest message.
      await openMessage(hit.session_id, hit.message_id || BOTTOM_TARGET)
    },
    [onClose, openMessage],
  )

  // Group message hits by session, keeping backend rank order for the groups
  // and for the hits inside each group (top hit first).
  const groups = useCallback(
    (list: SessionSearchHit[]) => {
      const visible = list.filter((hit) => {
        if (hit.message_id && filter !== 'all' && hit.role !== filter) return false
        return true
      })
      const bySession = new Map<string, SessionSearchHit[]>()
      for (const hit of visible) {
        const bucket = bySession.get(hit.session_id)
        if (bucket) bucket.push(hit)
        else bySession.set(hit.session_id, [hit])
      }
      return Array.from(bySession.entries()).map(([sessionId, entries]) => ({
        sessionId,
        title: entries[0].session_title,
        entries,
      }))
    },
    [filter],
  )

  const grouped = hits ? groups(hits) : []
  const showEmpty = !searching && !error && hits !== null && grouped.length === 0

  return (
    <div className="sessions-search">
      <div className="search-field">
        <Search size={14} className="search-icon" aria-hidden />
        <input
          ref={inputRef}
          className="search-input"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              // Stop before the window handler that cancels a streaming run.
              event.preventDefault()
              event.stopPropagation()
              if (query) setQuery('')
              else onClose()
            }
            if (event.key === 'Enter' && grouped[0]?.entries[0]) {
              event.preventDefault()
              event.stopPropagation()
              void open(grouped[0].entries[0])
            }
          }}
          placeholder={t('common:header.searchSessions')}
          aria-label={t('common:header.searchSessions')}
          spellCheck={false}
          autoComplete="off"
        />
        {query ? (
          <button
            className="icon-btn search-clear"
            onClick={() => {
              setQuery('')
              inputRef.current?.focus()
            }}
            aria-label={t('common:header.searchClear')}
          >
            <X size={13} />
          </button>
        ) : (
          <span className="search-hint" aria-hidden>
            {typeof navigator !== 'undefined' && /Mac/i.test(navigator.platform)
              ? t('common:header.searchHint')
              : t('common:header.searchHintWin')}
          </span>
        )}
      </div>

      <div className="search-filters" role="group" aria-label={t('common:header.searchSessions')}>
        {(['all', 'user', 'assistant'] as const).map((value) => (
          <button
            key={value}
            className={`search-filter ${filter === value ? 'active' : ''}`}
            onClick={() => setFilter(value)}
            aria-pressed={filter === value}
          >
            {value === 'all'
              ? t('common:header.searchAll')
              : value === 'user'
                ? t('common:header.searchRoleUser')
                : t('common:header.searchRoleAssistant')}
          </button>
        ))}
      </div>

      <div className="search-results" aria-label={t('common:header.searchSessions')}>
        {searching && (
          <div className="search-status">
            <span className="spinner" /> {t('common:header.searching')}
          </div>
        )}
        {!searching && error && <div className="search-status error">{error}</div>}
        {showEmpty && <div className="search-status">{t('common:header.searchEmpty')}</div>}

        {!searching &&
          grouped.map((group) => (
            <div key={group.sessionId} className="search-group">
              <div className="search-group-head">
                <span className="search-group-title">
                  <Highlight text={group.title} terms={terms} />
                </span>
                {group.entries.length > 1 && <span className="search-group-count">{group.entries.length}</span>}
              </div>
              {group.entries.map((hit, index) => (
                <button
                  key={`${hit.session_id}:${hit.message_id || 'title'}:${index}`}
                  className="search-hit"
                  onClick={() => void open(hit)}
                >
                  <span className="search-hit-meta">
                    {hit.message_id ? (
                      <span className={`search-role role-${hit.role || 'other'}`}>
                        {hit.role === 'user'
                          ? t('common:header.searchRoleUser')
                          : hit.role === 'assistant'
                            ? t('common:header.searchRoleAssistant')
                            : hit.role}
                      </span>
                    ) : (
                      <span className="search-role role-title">{t('common:header.searchTitleMatch')}</span>
                    )}
                    <span className="search-hit-time">{timeLabel(hit.created_at, lang, t)}</span>
                  </span>
                  {hit.excerpt ? (
                    <span className="search-hit-excerpt">
                      <Highlight text={hit.excerpt} terms={terms} />
                    </span>
                  ) : (
                    <span className="search-hit-excerpt search-hit-open">{t('common:header.searchOpenSession')}</span>
                  )}
                </button>
              ))}
            </div>
          ))}
      </div>
    </div>
  )
}

/** True when a keyboard event belongs to the platform's "open search" shortcut. */
export function isSearchShortcut(event: KeyboardEvent): boolean {
  if (event.isComposing) return false
  const target = event.target as HTMLElement | null
  const typing =
    !!target &&
    (target.tagName === 'INPUT' ||
      target.tagName === 'TEXTAREA' ||
      target.tagName === 'SELECT' ||
      target.isContentEditable)
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') return true
  if (!typing && event.key === '/') return true
  return false
}
