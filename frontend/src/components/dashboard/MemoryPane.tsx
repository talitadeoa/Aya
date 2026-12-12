// Second Brain explorer: debounced FTS search, category tree, note reader/editor,
// new-note composer and the dreams (association layer) tab.

import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  ArrowLeft,
  Brain,
  ChevronDown,
  ChevronRight,
  FileText,
  Loader2,
  Moon,
  Pencil,
  Plus,
  Save,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Dream, MemoryHit, MemoryNote } from '../../lib/types'
import { useConfirm } from '../ConfirmDialog'

type Tab = 'notes' | 'dreams'

/** Translated category name with a raw-name fallback for unknown folders. */
function categoryLabel(t: (key: string) => string, category: string): string {
  const key = `dash:memory.category.${category}`
  const translated = t(key)
  return translated === key ? category : translated
}

export function MemoryPane({
  openDreams,
  onOpenDreamsHandled,
}: {
  openDreams?: boolean
  onOpenDreamsHandled?: () => void
}) {
  const { t } = useI18n()
  const memoryTree = useApp((s) => s.memoryTree)
  const refreshMemory = useApp((s) => s.refreshMemory)

  const [tab, setTab] = useState<Tab>('notes')
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<MemoryHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const requestRef = useRef(0)

  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [note, setNote] = useState<MemoryNote | null>(null)
  const [noteError, setNoteError] = useState<string | null>(null)
  const [noteLoading, setNoteLoading] = useState(false)
  const [creating, setCreating] = useState(false)

  useEffect(() => {
    if (openDreams) {
      setTab('dreams')
      onOpenDreamsHandled?.()
    }
    // `onOpenDreamsHandled` is a stable parent callback; openDreams drives this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openDreams])

  // Debounced FTS search; stale responses are dropped by request id.
  useEffect(() => {
    const trimmed = query.trim()
    if (!trimmed) {
      setHits(null)
      setSearching(false)
      setSearchError(null)
      return
    }
    const id = ++requestRef.current
    setSearching(true)
    setSearchError(null)
    const timer = window.setTimeout(async () => {
      try {
        const results = await api.memory.search(trimmed)
        if (requestRef.current === id) setHits(results)
      } catch (err) {
        if (requestRef.current === id) {
          setHits([])
          setSearchError(err instanceof Error ? err.message : String(err))
        }
      } finally {
        if (requestRef.current === id) setSearching(false)
      }
    }, 300)
    return () => window.clearTimeout(timer)
  }, [query])

  const loadNote = async (path: string) => {
    setNoteError(null)
    setNoteLoading(true)
    try {
      const loaded = await api.memory.file(path)
      setNote(loaded)
      setCreating(false)
    } catch (err) {
      setNoteError(err instanceof Error ? err.message : String(err))
    } finally {
      setNoteLoading(false)
    }
  }

  const openNote = (path: string) => {
    setQuery('')
    setHits(null)
    void loadNote(path)
  }

  const totalNotes = useMemo(
    () => memoryTree.reduce((sum, category) => sum + category.count, 0),
    [memoryTree],
  )

  return (
    <div className="dash-pane memory-pane">
      <header className="pane-head">
        <div>
          <span className="pane-eyebrow">{t('dash:memory.eyebrow')}</span>
          <h2 className="pane-title">{t('dash:memory.title')}</h2>
          <p className="pane-sub">{t('dash:memory.subtitle', { n: totalNotes })}</p>
        </div>
        <div className="segmented memory-tabs" role="tablist" aria-label={t('dash:memory.title')}>
          <button
            role="tab"
            aria-selected={tab === 'notes'}
            className={tab === 'notes' ? 'active' : ''}
            onClick={() => setTab('notes')}
          >
            <FileText size={12} aria-hidden /> {t('dash:memory.notesTab')}
          </button>
          <button
            role="tab"
            aria-selected={tab === 'dreams'}
            className={tab === 'dreams' ? 'active' : ''}
            onClick={() => setTab('dreams')}
          >
            <Moon size={12} aria-hidden /> {t('dash:memory.dreams')}
          </button>
        </div>
      </header>

      <AnimatePresence mode="wait" initial={false}>
        {tab === 'dreams' ? (
          <motion.div
            key="dreams"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            <DreamsTab onRefresh={() => void refreshMemory()} />
          </motion.div>
        ) : (
          <motion.div
            key="notes"
            className="memory-layout"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            <aside className="memory-side">
              <div className="memory-search">
                <Search size={14} className="search-icon" aria-hidden />
                <input
                  className="input"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder={t('dash:memory.search')}
                  aria-label={t('dash:memory.search')}
                />
                {query && (
                  <button className="icon-btn search-clear" onClick={() => setQuery('')} aria-label={t('common:action.close')}>
                    <X size={12} />
                  </button>
                )}
              </div>

              {query.trim() ? (
                <div className="search-results">
                  {searching && (
                    <div className="inline-status">
                      <span className="spinner" /> {t('dash:memory.searching')}
                    </div>
                  )}
                  {!searching && searchError && <p className="form-error">{searchError}</p>}
                  {!searching && hits && hits.length === 0 && <p className="empty-inline">{t('dash:memory.noResults')}</p>}
                  {hits?.map((hit) => (
                    <button key={hit.path} className="hit-row" onClick={() => openNote(hit.path)}>
                      <span className="hit-title">{hit.title}</span>
                      <span className="hit-path">{hit.path}</span>
                      <span className="hit-excerpt">{hit.excerpt}</span>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="tree">
                  {memoryTree.length === 0 ? (
                    <div className="skel-rows">
                      <span className="skeleton skel-row" />
                      <span className="skeleton skel-row" />
                      <span className="skeleton skel-row" />
                    </div>
                  ) : (
                    memoryTree.map((category) => {
                      const isOpen = Boolean(expanded[category.category])
                      return (
                        <div key={category.category} className="tree-category">
                          <button
                            className="tree-head"
                            onClick={() =>
                              setExpanded((prev) => ({ ...prev, [category.category]: !isOpen }))
                            }
                            aria-expanded={isOpen}
                          >
                            {isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                            <span className="tree-name">{categoryLabel(t, category.category)}</span>
                            <span className="tree-count">{category.count}</span>
                          </button>
                          <AnimatePresence initial={false}>
                            {isOpen && (
                              <motion.ul
                                className="tree-notes"
                                initial={{ opacity: 0, height: 0 }}
                                animate={{ opacity: 1, height: 'auto' }}
                                exit={{ opacity: 0, height: 0 }}
                              >
                                {category.notes.length === 0 ? (
                                  <li className="tree-empty">{t('dash:memory.categoryEmpty')}</li>
                                ) : (
                                  category.notes.map((entry) => (
                                    <li key={entry.path}>
                                      <button
                                        className={`tree-note${note?.path === entry.path ? ' active' : ''}`}
                                        onClick={() => openNote(entry.path)}
                                      >
                                        {entry.title}
                                      </button>
                                    </li>
                                  ))
                                )}
                              </motion.ul>
                            )}
                          </AnimatePresence>
                        </div>
                      )
                    })
                  )}
                  {memoryTree.length > 0 &&
                    memoryTree.every((category) => category.count === 0) && (
                      <p className="empty-inline">{t('dash:memory.empty')}</p>
                    )}
                </div>
              )}

              <button
                className="btn sm memory-new"
                onClick={() => {
                  setCreating(true)
                  setNote(null)
                  setNoteError(null)
                }}
              >
                <Plus size={12} aria-hidden /> {t('dash:memory.newNote')}
              </button>
            </aside>

            <section className="memory-main">
              {creating ? (
                <NoteComposer
                  onCancel={() => setCreating(false)}
                  onCreated={async (path) => {
                    setCreating(false)
                    await refreshMemory()
                    await loadNote(path)
                  }}
                />
              ) : noteLoading ? (
                <div className="note-shell">
                  <span className="skeleton skel-title" />
                  <span className="skeleton skel-line" />
                  <span className="skeleton skel-line" />
                  <span className="skeleton skel-line short" />
                </div>
              ) : note ? (
                <NoteViewer
                  note={note}
                  onSaved={async () => {
                    await refreshMemory()
                    await loadNote(note.path)
                  }}
                  onDeleted={() => {
                    setNote(null)
                    void refreshMemory()
                  }}
                />
              ) : noteError ? (
                <div className="empty empty-card">
                  <p className="form-error">{noteError}</p>
                </div>
              ) : (
                <div className="empty empty-card">
                  <Brain size={26} aria-hidden />
                  <p>{t('dash:memory.pickNote')}</p>
                </div>
              )}
            </section>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

// ------------------------------------------------------------------ viewer

function NoteViewer({
  note,
  onSaved,
  onDeleted,
}: {
  note: MemoryNote
  onSaved: () => Promise<void>
  onDeleted: () => void
}) {
  const { t } = useI18n()
  const { confirm, dialog } = useConfirm()
  const [content, setContent] = useState(note.content)
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setContent(note.content)
    setEditing(false)
    setError(null)
  }, [note.path])

  const save = async () => {
    setSaving(true)
    setError(null)
    try {
      await api.memory.write({ path: note.path, content })
      setSaved(true)
      setEditing(false)
      window.setTimeout(() => setSaved(false), 1600)
      await onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (
      !(await confirm({
        title: t('dash:memory.deleteConfirm'),
        confirmLabel: t('common:action.delete'),
        danger: true,
      }))
    ) {
      return
    }
    try {
      await api.memory.remove(note.path)
      onDeleted()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <article className="note-viewer">
      {dialog}
      <header className="note-head">
        <div className="note-heading">
          <span className="note-path">{note.path}</span>
          <h3 className="note-title">{note.title}</h3>
          {note.updated_at && (
            <span className="note-updated">
              {t('dash:memory.updated', {
                when: new Intl.DateTimeFormat(undefined, {
                  day: '2-digit',
                  month: 'short',
                  hour: '2-digit',
                  minute: '2-digit',
                }).format(new Date(note.updated_at)),
              })}
            </span>
          )}
        </div>
        <div className="row">
          <button className="btn sm" onClick={() => setEditing((value) => !value)}>
            {editing ? <X size={12} /> : <Pencil size={12} />}
            {editing ? t('dash:memory.preview') : t('dash:memory.edit')}
          </button>
          <button className="btn sm danger" onClick={() => void remove()}>
            <Trash2 size={12} />
          </button>
        </div>
      </header>
      {error && <p className="form-error">{error}</p>}
      {editing ? (
        <>
          <textarea
            className="textarea note-editor"
            value={content}
            onChange={(event) => setContent(event.target.value)}
            autoFocus
          />
          <div className="form-actions">
            <span className="hint">{t('dash:memory.markdownHint')}</span>
            <span className="grow" />
            <button
              className="btn sm ghost"
              onClick={() => {
                setContent(note.content)
                setEditing(false)
              }}
            >
              {t('common:action.cancel')}
            </button>
            <button className="btn sm primary" onClick={() => void save()} disabled={saving}>
              {saving ? <Loader2 size={12} className="spin" /> : <Save size={12} />}
              {saved ? t('common:status.saved') : t('dash:memory.saveNote')}
            </button>
          </div>
        </>
      ) : (
        <div className="note-body">
          <pre className="note-raw">{note.content}</pre>
        </div>
      )}
    </article>
  )
}

// ------------------------------------------------------------------ composer

function NoteComposer({
  onCancel,
  onCreated,
}: {
  onCancel: () => void
  onCreated: (path: string) => Promise<void>
}) {
  const { t } = useI18n()
  const memoryTree = useApp((s) => s.memoryTree)
  const [path, setPath] = useState('')
  const [content, setContent] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const categories = memoryTree.map((category) => category.category)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    const cleanPath = path.trim().replace(/\.md$/i, '')
    if (!cleanPath) return
    setSaving(true)
    setError(null)
    try {
      const result = await api.memory.write({ path: cleanPath, content })
      await onCreated(result.path)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setSaving(false)
    }
  }

  return (
    <form className="note-viewer note-composer" onSubmit={submit}>
      <header className="note-head">
        <div className="note-heading">
          <span className="note-path">{t('dash:memory.newNote')}</span>
          <h3 className="note-title">{t('dash:memory.composeTitle')}</h3>
        </div>
        <button type="button" className="icon-btn" onClick={onCancel} aria-label={t('common:action.cancel')}>
          <X size={14} />
        </button>
      </header>
      <div className="field">
        <label htmlFor="mn-path">{t('dash:memory.path')}</label>
        <input
          id="mn-path"
          className="input mono"
          value={path}
          onChange={(event) => setPath(event.target.value)}
          placeholder={t('dash:memory.pathPlaceholder')}
          autoFocus
        />
        <span className="hint">
          {t('dash:memory.pathHint', {
            categories: categories.slice(0, 4).join(', ') || 'knowledge, decisions, goals',
          })}
        </span>
      </div>
      <div className="field">
        <label htmlFor="mn-content">{t('dash:memory.content')}</label>
        <textarea
          id="mn-content"
          className="textarea note-editor"
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder={`# ${t('dash:memory.composeTitle')}\n\n${t('dash:memory.contentPlaceholder')}`}
        />
      </div>
      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn sm ghost" onClick={onCancel}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn sm primary" disabled={saving || !path.trim()}>
          {saving ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
          {t('common:action.create')}
        </button>
      </div>
    </form>
  )
}

// ------------------------------------------------------------------ dreams

function DreamsTab({ onRefresh }: { onRefresh: () => void }) {
  const { t } = useI18n()
  const dreams = useApp((s) => s.dreams)
  const [active, setActive] = useState<Dream | null>(null)
  const [dreaming, setDreaming] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (active && !dreams.some((dream) => dream.path === active.path)) setActive(null)
  }, [dreams, active])

  const dreamNow = async () => {
    setDreaming(true)
    setError(null)
    setMessage(null)
    try {
      const result = await api.memory.dream()
      if (result.status === 'ok') {
        setMessage(t('dash:memory.dreamDone'))
      } else if (result.status === 'already-running') {
        setMessage(t('dash:memory.dreamRunning'))
      } else {
        setMessage(t('dash:memory.dreamEmpty'))
      }
      onRefresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setDreaming(false)
    }
  }

  return (
    <div className="dreams-tab">
      <div className="dreams-head">
        <div>
          <h3 className="block-title">
            <Moon size={14} aria-hidden /> {t('dash:memory.dreams')}
          </h3>
          <p className="pane-sub">{t('dash:memory.dreamsSubtitle')}</p>
        </div>
        <button className="btn sm primary" onClick={() => void dreamNow()} disabled={dreaming}>
          {dreaming ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} aria-hidden />}
          {dreaming ? t('dash:memory.dreaming') : t('dash:memory.dreamNow')}
        </button>
      </div>
      {message && <p className="inline-note">{message}</p>}
      {error && <p className="form-error">{error}</p>}

      {dreams.length === 0 ? (
        <div className="empty empty-card">
          <Moon size={26} aria-hidden />
          <p>{t('dash:memory.noDreams')}</p>
        </div>
      ) : active ? (
        <article className="dream-full">
          <button className="back-link" onClick={() => setActive(null)}>
            <ArrowLeft size={13} aria-hidden /> {t('dash:memory.allDreams')}
          </button>
          <h3 className="dream-full-title">{active.title}</h3>
          <span className="dream-date">{active.date}</span>
          <pre className="dream-content">{active.content}</pre>
        </article>
      ) : (
        <div className="dream-list">
          {dreams.map((dream) => (
            <button key={dream.path} className="dream-item" onClick={() => setActive(dream)}>
              <span className="dream-item-date">{dream.date}</span>
              <span className="dream-item-title">{dream.title}</span>
              <span className="dream-item-excerpt">
                {dream.content.replace(/\s+/g, ' ').slice(0, 180)}
                {dream.content.length > 180 ? '…' : ''}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
