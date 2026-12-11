// Reusable skills grid, shared by the dashboard and the settings drawer.
// Each card toggles via api.skills.setEnabled, expands docs on demand and a
// compact composer creates a new skill from a name, a "when to use" line and
// Markdown instructions.

import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { BookOpen, ChevronDown, Loader2, Plus, Shield, Wrench, X } from 'lucide-react'
import { api } from '../../lib/api'
import { useApp } from '../../store/app'
import { useI18n } from '../../i18n'
import type { Skill } from '../../lib/types'

export function SkillsList({ compact = false }: { compact?: boolean }) {
  const { t } = useI18n()
  const skills = useApp((s) => s.skills)
  const [showForm, setShowForm] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = async () => {
    try {
      const fresh = await api.skills.list()
      useApp.setState({ skills: fresh })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const toggle = async (skill: Skill) => {
    setError(null)
    // Optimistic flip; revert on failure.
    const next = skill.enabled ? 0 : 1
    useApp.setState((state) => ({
      skills: state.skills.map((item) => (item.id === skill.id ? { ...item, enabled: next } : item)),
    }))
    try {
      const updated = await api.skills.setEnabled(skill.id, Boolean(next))
      useApp.setState((state) => ({
        skills: state.skills.map((item) => (item.id === skill.id ? updated : item)),
      }))
    } catch (err) {
      useApp.setState((state) => ({
        skills: state.skills.map((item) => (item.id === skill.id ? { ...item, enabled: skill.enabled } : item)),
      }))
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className={`skills-list${compact ? ' compact' : ''}`}>
      <div className="skills-toolbar">
        <span className="skills-count">
          {skills.length > 0
            ? t('dash:settings.skillCount', { n: skills.filter((skill) => skill.enabled).length, total: skills.length })
            : ''}
        </span>
        <span className="grow" />
        <button className="btn sm" onClick={() => setShowForm((value) => !value)}>
          {showForm ? <X size={12} /> : <Plus size={12} />}
          {t('dash:settings.skill.new')}
        </button>
      </div>

      {error && <p className="form-error banner">{error}</p>}

      <AnimatePresence initial={false}>
        {showForm && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="form-reveal"
          >
            <SkillForm
              onCreated={async () => {
                setShowForm(false)
                await refresh()
              }}
              onCancel={() => setShowForm(false)}
            />
          </motion.div>
        )}
      </AnimatePresence>

      {skills.length === 0 ? (
        <div className="empty empty-card">
          <BookOpen size={24} aria-hidden />
          <p>{t('dash:settings.noSkills')}</p>
        </div>
      ) : (
        <div className="skill-grid">
          {skills.map((skill) => (
            <SkillCard key={skill.id} skill={skill} onToggle={() => void toggle(skill)} />
          ))}
        </div>
      )}
    </div>
  )
}

function SkillCard({ skill, onToggle }: { skill: Skill; onToggle: () => void }) {
  const { t } = useI18n()
  const [docsOpen, setDocsOpen] = useState(false)
  const [docs, setDocs] = useState<string | null>(null)
  const [docsError, setDocsError] = useState<string | null>(null)
  const [docsLoading, setDocsLoading] = useState(false)

  useEffect(() => {
    if (!docsOpen || docs !== null) return
    let cancelled = false
    setDocsLoading(true)
    setDocsError(null)
    api.skills
      .docs(skill.name)
      .then((result) => {
        if (!cancelled) setDocs(result.content)
      })
      .catch((err) => {
        if (!cancelled) setDocsError(err instanceof Error ? err.message : String(err))
      })
      .finally(() => {
        if (!cancelled) setDocsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [docsOpen, docs, skill.name])

  return (
    <article className={`skill-card${skill.enabled ? '' : ' off'}`}>
      <header className="skill-head">
        <div className="skill-heading">
          <span className="skill-name">
            {skill.name}
            <span className="skill-version">v{skill.version}</span>
          </span>
          <span className="skill-desc">{skill.description || '—'}</span>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={Boolean(skill.enabled)}
          className={`switch sm${skill.enabled ? ' on' : ''}`}
          onClick={onToggle}
          title={t('dash:settings.skill.enabled')}
        >
          <span className="switch-thumb" />
        </button>
      </header>

      {(skill.tools.length > 0 || skill.permissions.length > 0) && (
        <div className="skill-chips">
          {skill.tools.length > 0 && (
            <span className="skill-chip-group">
              <Wrench size={11} aria-hidden />
              {skill.tools.map((tool) => (
                <span key={tool} className="chip mono-chip">
                  {tool}
                </span>
              ))}
            </span>
          )}
          {skill.permissions.length > 0 && (
            <span className="skill-chip-group">
              <Shield size={11} aria-hidden />
              {skill.permissions.map((permission) => (
                <span key={permission} className="chip warning">
                  {permission}
                </span>
              ))}
            </span>
          )}
        </div>
      )}

      <button className="skill-docs-toggle" onClick={() => setDocsOpen((value) => !value)} aria-expanded={docsOpen}>
        <BookOpen size={12} aria-hidden /> {t('dash:settings.skill.docs')}
        <ChevronDown size={12} className={docsOpen ? 'flip' : ''} aria-hidden />
      </button>
      <AnimatePresence initial={false}>
        {docsOpen && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="skill-docs"
          >
            {docsLoading ? (
              <div className="skel-rows">
                <span className="skeleton skel-line" />
                <span className="skeleton skel-line short" />
              </div>
            ) : docsError ? (
              <p className="form-error">{docsError}</p>
            ) : (
              <pre className="note-raw">{docs ?? ''}</pre>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </article>
  )
}

function SkillForm({
  onCreated,
  onCancel,
}: {
  onCreated: () => Promise<void>
  onCancel: () => void
}) {
  const { t } = useI18n()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [instructions, setInstructions] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim()) return
    setSaving(true)
    setError(null)
    try {
      await api.skills.create({
        name: name.trim(),
        description: description.trim(),
        instructions: instructions.trim() || `# ${name.trim()}\n`,
      })
      await onCreated()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setSaving(false)
    }
  }

  return (
    <form className="inline-form card skill-form" onSubmit={submit}>
      <div className="form-row">
        <div className="field grow">
          <label htmlFor="sk-name">{t('dash:settings.skill.name')}</label>
          <input
            id="sk-name"
            className="input mono"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t('dash:settings.skill.namePlaceholder')}
            autoFocus
            pattern="[a-z0-9][a-z0-9-]*"
          />
        </div>
        <div className="field grow">
          <label htmlFor="sk-desc">{t('dash:settings.skill.description')}</label>
          <input
            id="sk-desc"
            className="input"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor="sk-instructions">{t('dash:settings.skill.instructions')}</label>
        <textarea
          id="sk-instructions"
          className="textarea mono"
          rows={5}
          value={instructions}
          onChange={(event) => setInstructions(event.target.value)}
          placeholder={`# ${name || 'minha-skill'}\n\n1. …`}
        />
      </div>
      {error && <p className="form-error">{error}</p>}
      <div className="form-actions">
        <button type="button" className="btn ghost sm" onClick={onCancel}>
          {t('common:action.cancel')}
        </button>
        <button type="submit" className="btn primary sm" disabled={saving || !name.trim()}>
          {saving ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
          {t('common:action.create')}
        </button>
      </div>
    </form>
  )
}
