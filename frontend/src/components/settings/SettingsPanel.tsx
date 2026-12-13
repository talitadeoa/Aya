// Settings drawer. Every control is backed by the REST API. Secrets are
// write-only: the server returns presence (`secrets`) and never the value, so
// inputs here are always empty and only used to set/update a key.

import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import type { MotionProps } from 'framer-motion'
import {
  AlertTriangle,
  BookOpen,
  Bot,
  Brain,
  Cable,
  Check,
  Compass,
  Cpu,
  DatabaseBackup,
  Eye,
  EyeOff,
  KeyRound,
  LayoutGrid,
  Mic,
  Moon,
  Plus,
  Send,
  SlidersHorizontal,
  Terminal,
  Trash2,
  User,
  X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { api } from '../../lib/api'
import type {
  Catalog,
  Effort,
  SettingsPayload,
  SettingsState,
  Skill,
  SubagentInfo,
  TelegramSender,
  TelegramStatus,
  VoiceConfig,
} from '../../lib/types'
import { LANGUAGES, useI18n } from '../../i18n'
import { DOCK_SECTIONS, useApp } from '../../store/app'
import { SECTION_META } from '../SplitPicker'
import { IntegrationsTab } from './IntegrationsTab'
import type { Lang, ThemeName } from '../../store/app'
import { ProvidersTab } from './ProvidersTab'
import { BackupTab } from './BackupTab'
import { ClaudeCodeTab } from './ClaudeCodeTab'
import './SettingsPanel.css'
type TabKey =
  | 'profile'
  | 'providers'
  | 'voice'
  | 'proactivity'
  | 'dreaming'
  | 'telegram'
  | 'integrations'
  | 'claude'
  | 'skills'
  | 'subagents'
  | 'memory'
  | 'dock'
  | 'backup'
  | 'advanced'

const TABS: Array<{ key: TabKey; icon: LucideIcon; labelKey: string }> = [
  { key: 'profile', icon: User, labelKey: 'settings.profile' },
  { key: 'providers', icon: Cpu, labelKey: 'settings.providersTitle' },
  { key: 'voice', icon: Mic, labelKey: 'settings.voice' },
  { key: 'proactivity', icon: Compass, labelKey: 'settings.proactivity' },
  { key: 'dreaming', icon: Moon, labelKey: 'settings.dreaming' },
  { key: 'telegram', icon: Send, labelKey: 'settings.telegram' },
  { key: 'integrations', icon: Cable, labelKey: 'settings.integrations' },
  { key: 'claude', icon: Terminal, labelKey: 'settings.claude' },
  { key: 'skills', icon: BookOpen, labelKey: 'settings.skills' },
  { key: 'subagents', icon: Bot, labelKey: 'settings.subagents' },
  { key: 'memory', icon: Brain, labelKey: 'settings.memory' },
  { key: 'dock', icon: LayoutGrid, labelKey: 'settings.dock' },
  { key: 'backup', icon: DatabaseBackup, labelKey: 'settings.backup' },
  { key: 'advanced', icon: SlidersHorizontal, labelKey: 'settings.advanced' },
]

const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh']
const THEMES: ThemeName[] = ['aya', 'dawn', 'noir', 'aurora']

type SaveResult = 'saved' | 'error'

function splitModel(value: string | undefined): { provider: string; model: string } {
  const raw = value || ''
  const idx = raw.indexOf(':')
  if (idx < 0) return { provider: '', model: raw }
  return { provider: raw.slice(0, idx), model: raw.slice(idx + 1) }
}

function joinModel(provider: string, model: string): string {
  return provider ? `${provider}:${model}` : model
}

function errorText(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}

function parseIds(raw: string): number[] {
  return raw
    .split(/[,\s]+/)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => Number(part))
    .filter((value) => Number.isFinite(value))
}

export function SettingsPanel() {
  const { t } = useI18n()
  const open = useApp((s) => s.settingsOpen)
  const storeSettings = useApp((s) => s.settings)
  const reloadSettings = useApp((s) => s.reloadSettings)
  const setTheme = useApp((s) => s.setTheme)
  const setLang = useApp((s) => s.setLang)
  const setSettingsOpen = useApp((s) => s.setSettingsOpen)
  const skills = useApp((s) => s.skills)
  const reduceMotion = useReducedMotion()

  const [tab, setTab] = useState<TabKey>('profile')
  const requestedTab = useApp((s) => s.settingsTab)
  const [draft, setDraft] = useState<SettingsState | null>(
    storeSettings ? (structuredClone(storeSettings) as SettingsState) : null,
  )
  const [payload, setPayload] = useState<SettingsPayload | null>(null)
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [bootstrapped, setBootstrapped] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveStatus, setSaveStatus] = useState<'idle' | SaveResult>('idle')
  const [loadError, setLoadError] = useState<string | null>(null)

  const [skillsList, setSkillsList] = useState<Skill[]>(skills)
  const [subagents, setSubagents] = useState<SubagentInfo[]>([])
  const [voiceConfig, setVoiceConfig] = useState<VoiceConfig | null>(null)
  const [telegram, setTelegram] = useState<TelegramStatus | null>(null)
  const [telegramBusy, setTelegramBusy] = useState(false)
  const [telegramError, setTelegramError] = useState<string | null>(null)
  const [telegramDetecting, setTelegramDetecting] = useState(false)
  const [telegramNotice, setTelegramNotice] = useState<string | null>(null)

  const panelRef = useRef<HTMLDivElement>(null)
  const saveTimer = useRef<number | null>(null)
  const initialFocus = useRef(true)
  const returnFocus = useRef<HTMLElement | null>(null)

  const close = useCallback(() => setSettingsOpen(false), [setSettingsOpen])

  const flashSaved = useCallback((status: SaveResult) => {
    setSaveStatus(status)
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => setSaveStatus('idle'), 2400)
  }, [])

  const tRef = useRef(t)
  tRef.current = t

  const bootstrap = useCallback(async () => {
    setBootstrapped(false)
    const fresh = await api.settings.get().catch(() => null)
    if (fresh) {
      setPayload(fresh)
      setDraft(structuredClone(fresh.settings))
      setLoadError(null)
    } else {
      setLoadError(tRef.current('dash:settings.loadFailed'))
      setBootstrapped(true)
      return
    }
    const [cat, voice, tg, subs, skillList] = await Promise.all([
      api.settings.catalog().catch(() => null),
      api.voice.config().catch(() => null),
      api.telegram.status().catch(() => null),
      api.subagents().catch(() => []),
      api.skills.list().catch(() => null),
    ])
    if (cat) setCatalog(cat)
    if (voice) setVoiceConfig(voice)
    if (tg) setTelegram(tg)
    if (skillList) setSkillsList(skillList)
    setSubagents(subs)
    setBootstrapped(true)
  }, [])

  useEffect(() => {
    if (open) void bootstrap()
  }, [open, bootstrap])

  // Deep link: when something opens Settings with a target tab (e.g. the agent
  // connected an MCP server), land on that tab instead of Profile.
  useEffect(() => {
    if (open && requestedTab && TABS.some((entry) => entry.key === requestedTab)) {
      setTab(requestedTab as TabKey)
    }
  }, [open, requestedTab])

  useEffect(() => {
    setSkillsList(skills)
  }, [skills])

  const refreshSkills = useCallback(async () => {
    const list = await api.skills.list().catch(() => null)
    if (list) {
      setSkillsList(list)
      useApp.setState({ skills: list })
    }
  }, [])

  // Escape closes; Tab cycles inside the dialog.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        close()
        return
      }
      if (event.key !== 'Tab' || !panelRef.current) return
      const focusables = panelRef.current.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )
      if (focusables.length === 0) {
        panelRef.current.focus()
        return
      }
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      const active = document.activeElement
      const outside = !panelRef.current.contains(active) || active === panelRef.current
      if (event.shiftKey && (active === first || outside)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (active === last || outside)) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [close])

  useEffect(() => {
    if (initialFocus.current && panelRef.current) {
      initialFocus.current = false
      returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      panelRef.current.focus()
    }
  }, [])

  useEffect(() => {
    return () => {
      if (saveTimer.current !== null) window.clearTimeout(saveTimer.current)
      returnFocus.current?.focus?.()
    }
  }, [])

  const setField = useCallback(<K extends keyof SettingsState>(key: K, value: SettingsState[K]) => {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
  }, [])

  const save = useCallback(
    async (patch: Record<string, unknown>): Promise<boolean> => {
      setSaving(true)
      try {
        await api.settings.patch(patch)
        await reloadSettings()
        flashSaved('saved')
        return true
      } catch (error) {
        setLoadError(errorText(error))
        flashSaved('error')
        return false
      } finally {
        setSaving(false)
      }
    },
    [reloadSettings, flashSaved],
  )

  const secretSet = useCallback(
    async (name: string, value: string): Promise<boolean> => {
      setSaving(true)
      try {
        const result = await api.settings.setSecret(name, value)
        setPayload((current) => (current ? { ...current, secrets: result.secrets } : current))
        await Promise.all([
          reloadSettings(),
          api.settings
            .get()
            .then((fresh) => setPayload(fresh))
            .catch(() => {}),
          api.voice.config().then(setVoiceConfig).catch(() => {}),
          api.telegram
            .status()
            .then(setTelegram)
            .catch(() => {}),
        ])
        flashSaved('saved')
        return true
      } catch (error) {
        setLoadError(errorText(error))
        flashSaved('error')
        return false
      } finally {
        setSaving(false)
      }
    },
    [reloadSettings, flashSaved],
  )

  const secretRemove = useCallback(
    async (name: string) => {
      if (!window.confirm(t('dash:settings.confirmRemove', { name }))) return
      setSaving(true)
      try {
        const result = await api.settings.deleteSecret(name)
        setPayload((current) => (current ? { ...current, secrets: result.secrets } : current))
        await Promise.all([
          api.settings
            .get()
            .then((fresh) => setPayload(fresh))
            .catch(() => {}),
          api.voice.config().then(setVoiceConfig).catch(() => {}),
          api.telegram
            .status()
            .then(setTelegram)
            .catch(() => {}),
        ])
        flashSaved('saved')
      } catch (error) {
        setLoadError(errorText(error))
        flashSaved('error')
      } finally {
        setSaving(false)
      }
    },
    [t, flashSaved],
  )

  // ------------------------------------------------------------ telegram
  const refreshTelegram = useCallback(async () => {
    const status = await api.telegram.status().catch(() => null)
    if (status) setTelegram(status)
    return status
  }, [])

  const telegramAction = useCallback(
    async (kind: 'start' | 'stop') => {
      setTelegramBusy(true)
      setTelegramError(null)
      setTelegramNotice(null)
      try {
        const status = kind === 'start' ? await api.telegram.start() : await api.telegram.stop()
        setTelegram(status)
        if (kind === 'start' && status.seen.length === 0) {
          setTelegramNotice(tRef.current('dash:settings.telegramNothingSeenYet'))
        }
      } catch (error) {
        setTelegramError(errorText(error))
      } finally {
        // Always re-poll once after the action (start can fail server-side
        // while partially running, e.g. a bad token).
        await refreshTelegram()
        setTelegramBusy(false)
      }
    },
    [refreshTelegram],
  )

  const telegramDetect = useCallback(async () => {
    setTelegramDetecting(true)
    setTelegramError(null)
    setTelegramNotice(null)
    try {
      const before = new Set((telegram?.seen ?? []).map((entry) => entry.user_id))
      const status = await api.telegram.detect(25)
      setTelegram(status)
      const fresh = status.seen.filter(
        (entry) => !entry.authorized && !before.has(entry.user_id),
      )
      if (fresh.length > 0 && draft) {
        // A new person just messaged the bot: authorize them without the user
        // having to copy the id out of Telegram by hand.
        const known = status.allowed_user_ids.map((value) => Number(value))
        const merged = Array.from(new Set([...known, ...fresh.map((entry) => Number(entry.user_id))]))
        const next = { ...draft.telegram, allowed_user_ids: merged }
        setField('telegram', next)
        const ok = await save({ telegram: next })
        setTelegramNotice(
          ok
            ? tRef.current('dash:settings.telegramAutoAuthorized', { name: fresh[0].name || fresh[0].user_id })
            : tRef.current('dash:settings.telegramAutoAuthorizeFailed'),
        )
      } else if (status.seen.length > 0) {
        setTelegramNotice(tRef.current('dash:settings.telegramNoNewSenders'))
      } else {
        setTelegramNotice(tRef.current('dash:settings.telegramDetectTimeout'))
      }
    } catch (error) {
      setTelegramError(errorText(error))
    } finally {
      await refreshTelegram()
      setTelegramDetecting(false)
    }
  }, [draft, save, refreshTelegram, setField, telegram])

  const telegramAuthorize = useCallback(
    async (user: TelegramSender) => {
      if (!draft) return
      const id = Number(user.user_id)
      const known = draft.telegram.allowed_user_ids.map((value) => Number(value))
      if (known.includes(id)) return
      const next = { ...draft.telegram, allowed_user_ids: [...known, id] }
      setField('telegram', next)
      await save({ telegram: next })
      await refreshTelegram()
    },
    [draft, save, refreshTelegram, setField],
  )

  const telegramRevoke = useCallback(
    async (user: TelegramSender) => {
      if (!draft) return
      const id = Number(user.user_id)
      const next = {
        ...draft.telegram,
        allowed_user_ids: draft.telegram.allowed_user_ids
          .map((value) => Number(value))
          .filter((value) => value !== id),
      }
      setField('telegram', next)
      await save({ telegram: next })
      await refreshTelegram()
    },
    [draft, save, refreshTelegram, setField],
  )

  // ------------------------------------------------------------ transitions
  const motionProps: MotionProps = reduceMotion
    ? {}
    : {
        initial: { opacity: 0, x: 46 },
        animate: { opacity: 1, x: 0 },
        exit: { opacity: 0, x: 46 },
        transition: { duration: 0.26, ease: [0.22, 1, 0.36, 1] },
      }

  const overlayMotion: MotionProps = reduceMotion
    ? {}
    : {
        initial: { opacity: 0 },
        animate: { opacity: 1 },
        exit: { opacity: 0 },
        transition: { duration: 0.2 },
      }

  const current = draft
  const tabLabel = TABS.find((entry) => entry.key === tab)?.labelKey ?? 'settings.title'

  if (!open) return null

  return (
    <motion.div
      className="settings-overlay"
      {...overlayMotion}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close()
      }}
    >
      <motion.div
        ref={panelRef}
        className="settings-panel"
        role="dialog"
        aria-modal="true"
        aria-label={t('dash:settings.title')}
        tabIndex={-1}
        {...motionProps}
      >
        <header className="settings-head">
          <div className="settings-head-title">
            <h2>{t('dash:settings.title')}</h2>
            <span className="settings-head-sub">{t(`dash:${tabLabel}`)}</span>
          </div>
          <div className="settings-head-actions">
            <AnimatePresence initial={false}>
              {saveStatus === 'saved' && (
                <motion.span
                  key="saved"
                  className="settings-save-pill"
                  initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                >
                  <Check size={12} /> {t('dash:settings.savedShort')}
                </motion.span>
              )}
              {saveStatus === 'error' && (
                <motion.span
                  key="error"
                  className="settings-save-pill error"
                  initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                >
                  <AlertTriangle size={12} /> {t('dash:settings.saveFailed')}
                </motion.span>
              )}
            </AnimatePresence>
            {saving && <span className="spinner" />}
            <button className="settings-close" onClick={close} aria-label={t('common:action.close')}>
              <X size={17} />
            </button>
          </div>
        </header>

        <div className="settings-main">
          <nav className="settings-tabs" aria-label={t('dash:settings.sections')}>
            {TABS.map((entry) => {
              const Icon = entry.icon
              return (
                <button
                  key={entry.key}
                  className={`settings-tab ${tab === entry.key ? 'active' : ''}`}
                  onClick={() => setTab(entry.key)}
                  aria-current={tab === entry.key ? 'page' : undefined}
                >
                  <Icon size={15} />
                  <span>{t(`dash:${entry.labelKey}`)}</span>
                </button>
              )
            })}
          </nav>

          <div className="settings-body">
            {loadError && (
              <div className="settings-alert" role="alert">
                <AlertTriangle size={14} />
                <span>{loadError}</span>
                {!bootstrapped && (
                  <button className="btn sm" onClick={() => void bootstrap()}>
                    {t('common:action.retry')}
                  </button>
                )}
                <button className="settings-alert-close" onClick={() => setLoadError(null)} aria-label={t('common:action.close')}>
                  <X size={13} />
                </button>
              </div>
            )}

            {!current || !bootstrapped ? (
              <div className="settings-loading">
                <span className="spinner" /> {t('common:status.loading')}
              </div>
            ) : (
              <AnimatePresence mode="wait" initial={false}>
                <motion.div
                  key={tab}
                  className="settings-content"
                  initial={reduceMotion ? false : { opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduceMotion ? undefined : { opacity: 0, y: -6 }}
                  transition={{ duration: reduceMotion ? 0 : 0.18, ease: [0.22, 1, 0.36, 1] }}
                >
                  {tab === 'profile' && (
                    <ProfileTab
                      draft={current}
                      saving={saving}
                      onSave={save}
                      setField={setField}
                      onTheme={(theme) => {
                        setField('theme', theme)
                        setTheme(theme)
                        flashSaved('saved')
                      }}
                      onLang={(language) => {
                        setField('language', language)
                        setLang(language as Lang)
                        flashSaved('saved')
                      }}
                    />
                  )}
                  {tab === 'providers' && (
                    <ProvidersTab
                      draft={current}
                      catalog={catalog}
                      loaded={bootstrapped}
                      payload={payload}
                      saving={saving}
                      onSave={save}
                      onSetSecret={secretSet}
                      onRemoveSecret={secretRemove}
                      setField={setField}
                    />
                  )}
                  {tab === 'voice' && (
                    <VoiceTab
                      draft={current}
                      voiceConfig={voiceConfig}
                      saving={saving}
                      onSave={save}
                      setField={setField}
                    />
                  )}
                  {tab === 'proactivity' && (
                    <ProactivityTab draft={current} saving={saving} onSave={save} setField={setField} />
                  )}
                  {tab === 'dreaming' && (
                    <DreamingTab draft={current} saving={saving} onSave={save} setField={setField} />
                  )}
                  {tab === 'telegram' && (
                    <TelegramTab
                      draft={current}
                      secrets={payload?.secrets ?? {}}
                      status={telegram}
                      busy={telegramBusy}
                      detecting={telegramDetecting}
                      error={telegramError}
                      notice={telegramNotice}
                      saving={saving}
                      onSave={save}
                      onSetSecret={secretSet}
                      onRemoveSecret={secretRemove}
                      onTelegram={telegramAction}
                      onDetect={telegramDetect}
                      onAuthorize={telegramAuthorize}
                      onRevoke={telegramRevoke}
                      setField={setField}
                    />
                  )}
                  {tab === 'integrations' && <IntegrationsTab />}
                  {tab === 'claude' && <ClaudeCodeTab />}
                  {tab === 'skills' && (
                    <SkillsTab
                      skills={skillsList}
                      onChange={(next) => {
                        setSkillsList(next)
                      }}
                      refresh={() => void refreshSkills()}
                    />
                  )}
                  {tab === 'subagents' && <SubagentsTab subagents={subagents} loaded={bootstrapped} />}
                  {tab === 'memory' && (
                    <MemoryTab draft={current} saving={saving} onSave={save} setField={setField} />
                  )}
                  {tab === 'dock' && <DockTab onSaved={flashSaved} />}
                  {tab === 'backup' && <BackupTab />}
                  {tab === 'advanced' && (
                    <AdvancedTab
                      draft={current}
                      catalog={catalog}
                      saving={saving}
                      onSave={save}
                      setField={setField}
                    />
                  )}
                </motion.div>
              </AnimatePresence>
            )}
          </div>
        </div>
      </motion.div>
    </motion.div>
  )
}

// ------------------------------------------------------------------ primitives

export function Section({
  title,
  hint,
  children,
}: {
  title: string
  hint?: string
  children: ReactNode
}) {
  return (
    <section className="settings-section">
      <div className="settings-section-head">
        <h3>{title}</h3>
        {hint && <p className="hint">{hint}</p>}
      </div>
      <div className="settings-section-body">{children}</div>
    </section>
  )
}

function Toggle({
  checked,
  onChange,
  label,
  hint,
  disabled,
}: {
  checked: boolean
  onChange: (value: boolean) => void
  label: string
  hint?: string
  disabled?: boolean
}) {
  return (
    <label className={`settings-toggle ${disabled ? 'disabled' : ''}`}>
      <span className="settings-toggle-text">
        <span className="settings-toggle-label">{label}</span>
        {hint && <span className="hint">{hint}</span>}
      </span>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="settings-switch" aria-hidden>
        <span className="settings-switch-thumb" />
      </span>
    </label>
  )
}

function NumberField({
  label,
  hint,
  value,
  min,
  max,
  step = 1,
  onChange,
  onCommit,
  unit,
}: {
  label: string
  hint?: string
  value: number
  min?: number
  max?: number
  step?: number
  unit?: string
  onChange: (value: number) => void
  onCommit?: () => void
}) {
  return (
    <div className="field settings-field">
      <label>{label}</label>
      <div className="settings-number">
        <input
          className="input"
          type="number"
          value={Number.isFinite(value) ? value : ''}
          min={min}
          max={max}
          step={step}
          onChange={(event) => {
            const parsed = Number(event.target.value)
            onChange(Number.isFinite(parsed) ? parsed : min ?? 0)
          }}
          onBlur={(event) => {
            let parsed = Number(event.target.value)
            if (!Number.isFinite(parsed)) parsed = min ?? 0
            if (min !== undefined) parsed = Math.max(min, parsed)
            if (max !== undefined) parsed = Math.min(max, parsed)
            if (parsed !== Number(event.target.value)) onChange(parsed)
            onCommit?.()
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter') (event.target as HTMLInputElement).blur()
          }}
        />
        {unit && <span className="settings-number-unit">{unit}</span>}
      </div>
      {hint && <span className="hint">{hint}</span>}
    </div>
  )
}

// ------------------------------------------------------------------ profile

function ProfileTab({
  draft,
  saving,
  onSave,
  setField,
  onTheme,
  onLang,
}: {
  draft: SettingsState
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
  onTheme: (theme: ThemeName) => void
  onLang: (lang: string) => void
}) {
  const { t } = useI18n()
  const [name, setName] = useState(draft.user_name)

  useEffect(() => {
    setName(draft.user_name)
  }, [draft.user_name])

  const saveName = () => {
    const trimmed = name.trim()
    if (trimmed !== draft.user_name) {
      setField('user_name', trimmed)
      void onSave({ user_name: trimmed })
    }
  }

  return (
    <>
      <Section title={t('dash:settings.profile')}>
        <div className="settings-grid">
          <div className="field settings-field">
            <label htmlFor="settings-user-name">{t('dash:settings.userName')}</label>
            <input
              id="settings-user-name"
              className="input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              onBlur={saveName}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  ;(event.target as HTMLInputElement).blur()
                }
              }}
              placeholder={t('dash:settings.userNamePlaceholder')}
            />
          </div>

          <div className="field settings-field">
            <label htmlFor="settings-language">{t('dash:settings.language')}</label>
            <select
              id="settings-language"
              className="select"
              value={draft.language}
              onChange={(event) => onLang(event.target.value)}
            >
              {LANGUAGES.map((language) => (
                <option key={language.code} value={language.code}>
                  {language.label}
                </option>
              ))}
            </select>
          </div>

          <div className="field settings-field">
            <label htmlFor="settings-theme">{t('dash:settings.theme')}</label>
            <select
              id="settings-theme"
              className="select"
              value={draft.theme}
              onChange={(event) => onTheme(event.target.value as ThemeName)}
            >
              {THEMES.map((theme) => (
                <option key={theme} value={theme}>
                  {t(`common:theme.${theme}`)}
                </option>
              ))}
            </select>
          </div>

          <div className="field settings-field">
            <label htmlFor="settings-effort">{t('dash:settings.defaultEffort')}</label>
            <select
              id="settings-effort"
              className="select"
              value={draft.default_effort}
              onChange={(event) => {
                const effort = event.target.value as Effort
                setField('default_effort', effort)
                void onSave({ default_effort: effort })
              }}
            >
              {EFFORTS.map((effort) => (
                <option key={effort} value={effort}>
                  {t(`common:effort.${effort}`)} — {t(`common:effort.${effort}.hint`)}
                </option>
              ))}
            </select>
            <span className="hint">{t(`common:effort.${draft.default_effort}.hint`)}</span>
          </div>
        </div>
      </Section>
      <p className="settings-footnote">{saving ? t('common:status.saving') : t('dash:settings.autosaveHint')}</p>
    </>
  )
}

// ------------------------------------------------------------------ voice

function VoiceTab({
  draft,
  voiceConfig,
  saving,
  onSave,
  setField,
}: {
  draft: SettingsState
  voiceConfig: VoiceConfig | null
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()

  const savedVoice = useRef(JSON.stringify(draft.voice))
  const commitTimer = useRef<number | null>(null)

  const commitVoice = (changes?: Partial<SettingsState['voice']>) => {
    const next = { ...draft.voice, ...(changes ?? {}) }
    setField('voice', next)
    const serialized = JSON.stringify(next)
    if (serialized === savedVoice.current) return Promise.resolve(true)
    savedVoice.current = serialized
    return onSave({ voice: next })
  }

  // Sliders fire onChange per tick; commit on release but debounce repeated
  // mouseup/keyup events. A short delay keeps the request count sane.
  const commitVoiceDebounced = () => {
    if (commitTimer.current !== null) window.clearTimeout(commitTimer.current)
    commitTimer.current = window.setTimeout(() => {
      commitTimer.current = null
      void commitVoice()
    }, 260)
  }

  useEffect(() => {
    return () => {
      if (commitTimer.current !== null) window.clearTimeout(commitTimer.current)
    }
  }, [])

  const sttOptions = ['auto', 'local', 'openai', 'deepgram']
  const ttsOptions = ['auto', 'macos', 'openai', 'elevenlabs']
  const sttAvailable = voiceConfig?.stt_available ?? []
  const ttsAvailable = voiceConfig?.tts_available ?? []
  const localModel = draft.voice.stt_model || voiceConfig?.local_stt_model || 'small'

  return (
    <>
      <Section title={t('dash:settings.voice')} hint={t('dash:settings.voiceHint')}>
        <div className="settings-grid">
          <div className="field settings-field">
            <label htmlFor="voice-stt">{t('dash:settings.sttProvider')}</label>
            <select
              id="voice-stt"
              className="select"
              value={draft.voice.stt_provider}
              onChange={(event) => void commitVoice({ stt_provider: event.target.value })}
            >
              {sttOptions.map((option) => (
                <option key={option} value={option}>
                  {option === 'auto' ? t('dash:settings.auto') : option}
                  {option !== 'auto' && !sttAvailable.includes(option)
                    ? ` — ${t('dash:settings.unavailable')}`
                    : ''}
                </option>
              ))}
            </select>
            <span className="hint">
              {sttAvailable.length > 0
                ? t('dash:settings.availableProviders', { list: sttAvailable.join(', ') })
                : t('dash:settings.noSttKey')}
            </span>
          </div>

          {voiceConfig?.local_stt && (
            <div className="field settings-field">
              <label htmlFor="voice-model">{t('dash:settings.localModel')}</label>
              <select
                id="voice-model"
                className="select"
                value={localModel}
                onChange={(event) => void commitVoice({ stt_model: event.target.value })}
              >
                {['tiny', 'base', 'small', 'medium', 'large-v3'].map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
              <span className="hint">{t('dash:settings.localModelHint')}</span>
            </div>
          )}

          <div className="field settings-field">
            <label htmlFor="voice-tts">{t('dash:settings.ttsProvider')}</label>
            <select
              id="voice-tts"
              className="select"
              value={draft.voice.tts_provider}
              onChange={(event) => void commitVoice({ tts_provider: event.target.value })}
            >
              {ttsOptions.map((option) => (
                <option key={option} value={option}>
                  {option === 'auto' ? t('dash:settings.auto') : option}
                  {option !== 'auto' && !ttsAvailable.includes(option)
                    ? ` — ${t('dash:settings.unavailable')}`
                    : ''}
                </option>
              ))}
            </select>
            <span className="hint">
              {ttsAvailable.length > 0
                ? t('dash:settings.availableProviders', { list: ttsAvailable.join(', ') })
                : t('dash:settings.noTtsKey')}
            </span>
          </div>

          <div className="full-row">
            <div className="field settings-field">
              <label htmlFor="voice-silence-end">
                {t('dash:settings.silenceEnd')} — {draft.voice.silence_end_s.toFixed(1)}s
              </label>
              <input
                id="voice-silence-end"
                type="range"
                className="settings-range"
                min={1}
                max={10}
                step={0.5}
                value={draft.voice.silence_end_s}
                onChange={(event) => setField('voice', { ...draft.voice, silence_end_s: Number(event.target.value) })}
                onMouseUp={commitVoiceDebounced}
                onTouchEnd={commitVoiceDebounced}
                onKeyUp={commitVoiceDebounced}
              />
              <span className="hint">{t('dash:settings.silenceEndHint')}</span>
            </div>
          </div>

          <div className="full-row">
            <div className="field settings-field">
              <label htmlFor="voice-silence-exit">
                {t('dash:settings.silenceExit')} — {draft.voice.silence_exit_s.toFixed(0)}s
              </label>
              <input
                id="voice-silence-exit"
                type="range"
                className="settings-range"
                min={5}
                max={60}
                step={1}
                value={draft.voice.silence_exit_s}
                onChange={(event) => setField('voice', { ...draft.voice, silence_exit_s: Number(event.target.value) })}
                onMouseUp={commitVoiceDebounced}
                onTouchEnd={commitVoiceDebounced}
                onKeyUp={commitVoiceDebounced}
              />
              <span className="hint">{t('dash:settings.silenceExitHint')}</span>
            </div>
          </div>

          <div className="field settings-field">
            <label htmlFor="voice-name">{t('dash:settings.voiceName')}</label>
            <input
              id="voice-name"
              className="input"
              value={draft.voice.voice}
              placeholder={t('dash:settings.voicePlaceholder')}
              onChange={(event) => setField('voice', { ...draft.voice, voice: event.target.value })}
              onBlur={() => void commitVoice()}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  ;(event.target as HTMLInputElement).blur()
                }
              }}
            />
          </div>

          <NumberField
            label={t('dash:settings.voiceRate')}
            value={draft.voice.rate}
            min={0.5}
            max={2}
            step={0.05}
            onChange={(rate) => setField('voice', { ...draft.voice, rate })}
            onCommit={() => void commitVoice()}
          />
        </div>

        <div className="settings-voice-status">
          <span className={`chip ${voiceConfig?.server_available ? 'success' : 'warning'}`}>
            <span className="dot" />
            {voiceConfig?.server_available
              ? t('dash:settings.voiceServerReady')
              : t('dash:settings.voiceServerMissing')}
          </span>
          {voiceConfig?.local_stt && voiceConfig?.local_tts && (
            <span className="chip success">{t('dash:settings.voiceLocalReady')}</span>
          )}
          {voiceConfig?.browser_fallback && (
            <span className="chip">{t('dash:settings.browserFallback')}</span>
          )}
          {saving && <span className="spinner" />}
        </div>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ proactivity

function ProactivityTab({
  draft,
  saving,
  onSave,
  setField,
}: {
  draft: SettingsState
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()
  const pro = draft.proactivity

  const patchPro = (changes: Partial<SettingsState['proactivity']>) => {
    const next = { ...pro, ...changes }
    setField('proactivity', next)
    return onSave({ proactivity: next })
  }

  return (
    <Section title={t('dash:settings.proactivity')} hint={t('dash:settings.proactivityHint')}>
      <Toggle
        label={t('dash:settings.proactivityEnabled')}
        checked={pro.enabled}
        onChange={(enabled) => void patchPro({ enabled })}
      />
      <div className={`settings-grid ${!pro.enabled ? 'settings-dim' : ''}`}>
        <NumberField
          label={t('dash:settings.minInterval')}
          value={pro.min_interval_min}
          min={5}
          max={1440}
          unit="min"
          onChange={(min_interval_min) => {
            setField('proactivity', { ...pro, min_interval_min })
          }}
          onCommit={() => void patchPro({})}
          hint={t('dash:settings.minIntervalHint')}
        />
        <NumberField
          label={t('dash:settings.maxPerDay')}
          value={pro.max_per_day}
          min={1}
          max={24}
          onChange={(max_per_day) => setField('proactivity', { ...pro, max_per_day })}
          onCommit={() => void patchPro({})}
        />
        <div className="field settings-field">
          <label htmlFor="quiet-start">{t('dash:settings.quietStart')}</label>
          <input
            id="quiet-start"
            className="input"
            type="time"
            value={pro.quiet_start}
            onChange={(event) => setField('proactivity', { ...pro, quiet_start: event.target.value })}
            onBlur={() => void patchPro({})}
          />
        </div>
        <div className="field settings-field">
          <label htmlFor="quiet-end">{t('dash:settings.quietEnd')}</label>
          <input
            id="quiet-end"
            className="input"
            type="time"
            value={pro.quiet_end}
            onChange={(event) => setField('proactivity', { ...pro, quiet_end: event.target.value })}
            onBlur={() => void patchPro({})}
          />
        </div>
      </div>
      <div className="settings-actions-row">
        <button className="btn primary" disabled={saving} onClick={() => void patchPro({})}>
          {saving ? <span className="spinner" /> : <Check size={14} />}
          {t('common:action.save')}
        </button>
      </div>
    </Section>
  )
}

// ------------------------------------------------------------------ dreaming

function DreamingTab({
  draft,
  saving,
  onSave,
  setField,
}: {
  draft: SettingsState
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()
  const [dreaming, setDreaming] = useState<'idle' | 'running' | 'ok' | 'skipped' | 'error'>('idle')
  const [dreamDetail, setDreamDetail] = useState<string>('')
  const dream = draft.dreaming

  const patchDream = (changes: Partial<SettingsState['dreaming']>) => {
    const next = { ...dream, ...changes }
    setField('dreaming', next)
    return onSave({ dreaming: next })
  }

  const runDream = async () => {
    setDreaming('running')
    setDreamDetail('')
    try {
      const result = await api.memory.dream()
      if (result.status === 'ok') {
        setDreaming('ok')
        setDreamDetail(result.path ? t('dash:settings.dreamWrote', { path: result.path }) : '')
      } else if (result.status === 'already-running') {
        setDreaming('skipped')
        setDreamDetail(t('dash:settings.dreamAlreadyRunning'))
      } else {
        setDreaming('skipped')
        setDreamDetail(t('dash:settings.dreamNothing'))
      }
    } catch (error) {
      setDreaming('error')
      setDreamDetail(errorText(error))
    }
  }

  return (
    <Section title={t('dash:settings.dreaming')} hint={t('dash:settings.dreamingHint')}>
      {!draft.memory.enabled && <p className="hint settings-memory-off">{t('dash:settings.dreamingMemoryOff')}</p>}
      <Toggle
        label={t('dash:settings.dreamingEnabled')}
        checked={dream.enabled}
        onChange={(enabled) => void patchDream({ enabled })}
      />
      <div className="settings-grid">
        <div className="field settings-field">
          <label htmlFor="dream-time">{t('dash:settings.dreamingTime')}</label>
          <input
            id="dream-time"
            className="input"
            type="time"
            value={dream.time}
            onChange={(event) => setField('dreaming', { ...dream, time: event.target.value })}
            onBlur={() => void patchDream({})}
          />
        </div>
      </div>
      <div className="settings-actions-row">
        <button
          className="btn primary"
          onClick={() => void runDream()}
          disabled={dreaming === 'running' || saving}
        >
          {dreaming === 'running' ? <span className="spinner" /> : <Moon size={14} />}
          {dreaming === 'running' ? t('dash:settings.dreamingNowBusy') : t('dash:settings.dreamNow')}
        </button>
        {dreaming === 'ok' && (
          <span className="settings-dream-result ok">
            <Check size={13} /> {t('dash:settings.dreamDone')} {dreamDetail}
          </span>
        )}
        {dreaming === 'skipped' && (
          <span className="settings-dream-result muted">{dreamDetail}</span>
        )}
        {dreaming === 'error' && (
          <span className="settings-dream-result error">
            <AlertTriangle size={13} /> {dreamDetail}
          </span>
        )}
      </div>
    </Section>
  )
}

// ------------------------------------------------------------------ telegram

function TelegramTab({
  draft,
  secrets,
  status,
  busy,
  detecting,
  error,
  notice,
  saving,
  onSave,
  onSetSecret,
  onRemoveSecret,
  onTelegram,
  onDetect,
  onAuthorize,
  onRevoke,
  setField,
}: {
  draft: SettingsState
  secrets: SettingsPayload['secrets']
  status: TelegramStatus | null
  busy: boolean
  detecting: boolean
  error: string | null
  notice: string | null
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  onSetSecret: (name: string, value: string) => Promise<boolean>
  onRemoveSecret: (name: string) => Promise<void>
  onTelegram: (kind: 'start' | 'stop') => Promise<void>
  onDetect: () => Promise<void>
  onAuthorize: (user: TelegramSender) => Promise<void>
  onRevoke: (user: TelegramSender) => Promise<void>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()
  const tokenSet = Boolean(secrets.TELEGRAM_BOT_TOKEN?.set)
  const [token, setToken] = useState('')
  const [ids, setIds] = useState(draft.telegram.allowed_user_ids.join(', '))
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [editingToken, setEditingToken] = useState(false)
  const [copied, setCopied] = useState<string | null>(null)

  useEffect(() => {
    setIds(draft.telegram.allowed_user_ids.join(', '))
  }, [draft.telegram.allowed_user_ids])

  const saveIds = () => {
    const next = parseIds(ids)
    if (JSON.stringify(next) !== JSON.stringify(draft.telegram.allowed_user_ids)) {
      setField('telegram', { ...draft.telegram, allowed_user_ids: next })
      void onSave({ telegram: { ...draft.telegram, allowed_user_ids: next } })
    }
  }

  const saveToken = async () => {
    if (!token.trim()) return
    const ok = await onSetSecret('TELEGRAM_BOT_TOKEN', token.trim())
    if (ok) {
      setToken('')
      setEditingToken(false)
    }
  }

  const copy = (value: string) => {
    void navigator.clipboard?.writeText(value).then(
      () => {
        setCopied(value)
        window.setTimeout(() => setCopied(null), 1600)
      },
      () => {},
    )
  }

  const running = status?.running ?? false
  const allowed = new Set(draft.telegram.allowed_user_ids.map((value) => String(value)))
  const seen = status?.seen ?? []
  const detected = seen.filter((entry) => !allowed.has(entry.user_id))
  const authorized = seen.filter((entry) => allowed.has(entry.user_id))
  const step = !tokenSet ? 1 : !running ? 2 : allowed.size === 0 ? 3 : 4

  return (
    <>
      <Section title={t('dash:settings.telegram')} hint={t('dash:settings.telegramHint')}>
        <div className="settings-telegram-status">
          <span className={`chip ${running ? 'success' : ''}`}>
            <span className={`dot ${running ? 'pulse' : ''}`} />
            {running
              ? status?.bot
                ? t('dash:settings.telegramRunning', { bot: status.bot })
                : t('dash:settings.telegramRunningNoBot')
              : t('dash:settings.telegramStopped')}
          </span>
          {!status?.configured && <span className="chip warning">{t('dash:settings.keyMissing')}</span>}
          {running && allowed.size === 0 && (
            <span className="chip warning">{t('dash:settings.telegramNoAllowedYet')}</span>
          )}
          <div className="settings-telegram-buttons">
            <button
              className="btn sm primary"
              disabled={busy || !tokenSet || running}
              onClick={() => void onTelegram('start')}
            >
              {busy ? <span className="spinner" /> : <Send size={13} />}
              {t('dash:settings.telegramStart')}
            </button>
            <button className="btn sm" disabled={busy || !running} onClick={() => void onTelegram('stop')}>
              {t('dash:settings.telegramStop')}
            </button>
          </div>
        </div>
        {error && (
          <div className="settings-inline-error" role="alert">
            <AlertTriangle size={13} /> {error}
          </div>
        )}
        {notice && !error && (
          <div className="settings-inline-note" role="status">
            <Check size={13} /> {notice}
          </div>
        )}

        <ol className="settings-telegram-steps">
          <li className={step > 1 ? 'done' : step === 1 ? 'current' : ''}>
            <span className="settings-telegram-step">
              <span className="settings-telegram-step-num">{step > 1 ? <Check size={11} /> : 1}</span>
              <span className="settings-telegram-step-text">
                <strong>{t('dash:settings.telegramStepToken')}</strong>
                <span className="hint">{t('dash:settings.telegramStepTokenHint')}</span>
              </span>
            </span>
          </li>
          <li className={step > 2 ? 'done' : step === 2 ? 'current' : ''}>
            <span className="settings-telegram-step">
              <span className="settings-telegram-step-num">{step > 2 ? <Check size={11} /> : 2}</span>
              <span className="settings-telegram-step-text">
                <strong>{t('dash:settings.telegramStepStart')}</strong>
                <span className="hint">{t('dash:settings.telegramStepStartHint')}</span>
              </span>
            </span>
          </li>
          <li className={step > 3 ? 'done' : step === 3 ? 'current' : ''}>
            <span className="settings-telegram-step">
              <span className="settings-telegram-step-num">{step > 3 ? <Check size={11} /> : 3}</span>
              <span className="settings-telegram-step-text">
                <strong>{t('dash:settings.telegramStepDetect')}</strong>
                <span className="hint">{t('dash:settings.telegramStepDetectHint')}</span>
              </span>
            </span>
          </li>
        </ol>
      </Section>

      <Section title={t('dash:settings.telegramAccess')} hint={t('dash:settings.telegramAccessHint')}>
        <div className="settings-telegram-detect">
          <button
            className="btn sm primary"
            disabled={detecting || !tokenSet}
            onClick={() => void onDetect()}
          >
            {detecting ? <span className="spinner" /> : <User size={13} />}
            {detecting ? t('dash:settings.telegramDetecting') : t('dash:settings.telegramDetect')}
          </button>
          <span className="hint">
            {detecting
              ? t('dash:settings.telegramDetectingHint')
              : allowed.size === 0
                ? t('dash:settings.telegramNoAllowedHint')
                : t('dash:settings.telegramAllowedHint', { n: allowed.size })}
          </span>
        </div>

        {detected.length > 0 && (
          <div className="settings-telegram-senders">
            <span className="settings-telegram-senders-label">{t('dash:settings.telegramDetected')}</span>
            {detected.map((entry) => (
              <div key={entry.user_id} className="settings-telegram-sender">
                <span className="settings-telegram-sender-main">
                  <strong>{entry.name || entry.username || t('dash:settings.telegramUnknownSender')}</strong>
                  {entry.username && <span className="settings-telegram-handle">@{entry.username}</span>}
                  <code>{entry.user_id}</code>
                  {entry.chat_type && entry.chat_type !== 'private' && (
                    <span className="chip warning">
                      {entry.chat_type === 'group'
                        ? t('dash:settings.telegramGroup')
                        : t('dash:settings.telegramChannel')}
                    </span>
                  )}
                  <button
                    className="settings-telegram-copy"
                    onClick={() => copy(entry.user_id)}
                    aria-label={t('dash:settings.telegramCopyId')}
                    title={t('dash:settings.telegramCopyId')}
                  >
                    {copied === entry.user_id ? <Check size={12} /> : t('dash:settings.telegramCopy')}
                  </button>
                </span>
                <button
                  className="btn sm primary"
                  disabled={saving}
                  onClick={() => void onAuthorize(entry)}
                >
                  {t('dash:settings.telegramAuthorize')}
                </button>
              </div>
            ))}
          </div>
        )}

        {allowed.size > 0 && (
          <div className="settings-telegram-senders">
            <span className="settings-telegram-senders-label">{t('dash:settings.telegramAuthorized')}</span>
            {draft.telegram.allowed_user_ids.map((value) => {
              const known = seen.find((entry) => entry.user_id === String(value))
              return (
                <div key={String(value)} className="settings-telegram-sender">
                  <span className="settings-telegram-sender-main">
                    <User size={13} />
                    <strong>
                      {known?.name || known?.username || t('dash:settings.telegramUnknownSender')}
                    </strong>
                    {known?.username && <span className="settings-telegram-handle">@{known.username}</span>}
                    <code>{String(value)}</code>
                  </span>
                  <button
                    className="btn sm ghost settings-danger"
                    disabled={saving}
                    onClick={() =>
                      void onRevoke(
                        known ?? {
                          user_id: String(value),
                          username: '',
                          name: '',
                          chat_id: '',
                          chat_type: '',
                          chat_title: '',
                          seen_at: '',
                          authorized: true,
                        },
                      )
                    }
                  >
                    <Trash2 size={12} /> {t('dash:settings.telegramRevoke')}
                  </button>
                </div>
              )
            })}
          </div>
        )}

        {detected.length === 0 && allowed.size === 0 && !detecting && (
          <p className="hint">{t('dash:settings.telegramEmpty')}</p>
        )}

        {authorized.length > 0 && (
          <p className="hint">{t('dash:settings.telegramSeenToast')}</p>
        )}

        <button className="settings-telegram-disclosure" onClick={() => setShowAdvanced((v) => !v)}>
          {showAdvanced ? t('dash:settings.telegramAdvancedHide') : t('dash:settings.telegramAdvanced')}
        </button>

        {showAdvanced && (
          <>
            <div className="settings-key">
              <div className="settings-key-main">
                <div className="settings-key-title">
                  <KeyRound size={14} />
                  <span>{t('dash:settings.telegramToken')}</span>
                  <code>TELEGRAM_BOT_TOKEN</code>
                  <span className={`chip ${tokenSet ? 'success' : 'warning'}`}>
                    {tokenSet ? t('dash:settings.keySet') : t('dash:settings.keyMissing')}
                  </span>
                </div>
                <span className="hint">{t('dash:settings.telegramTokenHint')}</span>
              </div>
              {editingToken ? (
                <div className="settings-key-edit">
                  <div className="settings-key-input">
                    <input
                      className="input"
                      type="password"
                      value={token}
                      autoFocus
                      autoComplete="off"
                      spellCheck={false}
                      placeholder={t('dash:settings.keyPlaceholder')}
                      onChange={(event) => setToken(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') void saveToken()
                        if (event.key === 'Escape') {
                          event.stopPropagation()
                          setEditingToken(false)
                        }
                      }}
                    />
                  </div>
                  <button className="btn sm primary" disabled={!token.trim() || saving} onClick={() => void saveToken()}>
                    {saving ? <span className="spinner" /> : <Check size={13} />} {t('common:action.save')}
                  </button>
                  <button className="btn sm ghost" onClick={() => setEditingToken(false)}>
                    {t('common:action.cancel')}
                  </button>
                </div>
              ) : (
                <div className="settings-key-actions">
                  <button className="btn sm" onClick={() => setEditingToken(true)}>
                    {tokenSet ? t('dash:settings.updateKey') : t('dash:settings.setKey')}
                  </button>
                  {tokenSet && (
                    <button
                      className="btn sm ghost settings-danger"
                      disabled={saving}
                      onClick={() => void onRemoveSecret('TELEGRAM_BOT_TOKEN')}
                    >
                      <Trash2 size={12} /> {t('dash:settings.removeKey')}
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="field settings-field">
              <label htmlFor="telegram-users">{t('dash:settings.telegramUsers')}</label>
              <input
                id="telegram-users"
                className="input"
                inputMode="numeric"
                value={ids}
                placeholder="123456789, 987654321"
                onChange={(event) => setIds(event.target.value)}
                onBlur={saveIds}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    ;(event.target as HTMLInputElement).blur()
                  }
                }}
              />
              <span className="hint">{t('dash:settings.telegramUsersHint')}</span>
            </div>
          </>
        )}

        <Toggle
          label={t('dash:settings.telegramVoice')}
          checked={draft.telegram.reply_with_voice}
          onChange={(reply_with_voice) => {
            setField('telegram', { ...draft.telegram, reply_with_voice })
            void onSave({ telegram: { ...draft.telegram, reply_with_voice } })
          }}
        />

        <p className="hint">{t('dash:settings.telegramRefusalHint')}</p>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ skills

function SkillsTab({
  skills,
  onChange,
  refresh,
}: {
  skills: Skill[]
  onChange: (skills: Skill[]) => void
  refresh: () => void
}) {
  const { t } = useI18n()
  const reduceMotion = useReducedMotion()
  const [docsFor, setDocsFor] = useState<string | null>(null)
  const [docs, setDocs] = useState<Record<string, string>>({})
  const [docsError, setDocsError] = useState<string | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({ name: '', description: '', instructions: '' })
  const [formBusy, setFormBusy] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [toggling, setToggling] = useState<string | null>(null)

  const toggle = async (skill: Skill, enabled: boolean) => {
    setToggling(skill.id)
    onChange(skills.map((entry) => (entry.id === skill.id ? { ...entry, enabled: enabled ? 1 : 0 } : entry)))
    try {
      await api.skills.setEnabled(skill.id, enabled)
      refresh()
    } catch (error) {
      setDocsError(errorText(error))
      onChange(skills)
    } finally {
      setToggling(null)
    }
  }

  const loadDocs = async (skill: Skill) => {
    if (docsFor === skill.name) {
      setDocsFor(null)
      return
    }
    setDocsFor(skill.name)
    setDocsError(null)
    if (docs[skill.name]) return
    try {
      const result = await api.skills.docs(skill.name)
      setDocs((current) => ({ ...current, [skill.name]: result.content }))
    } catch (error) {
      setDocsError(errorText(error))
    }
  }

  const create = async () => {
    setFormError(null)
    const name = form.name.trim()
    if (!/^[a-z0-9][a-z0-9-]{1,60}$/.test(name)) {
      setFormError(t('dash:settings.skillNameInvalid'))
      return
    }
    setFormBusy(true)
    try {
      await api.skills.create({
        name,
        description: form.description.trim(),
        instructions: form.instructions,
      })
      setForm({ name: '', description: '', instructions: '' })
      setShowForm(false)
      refresh()
    } catch (error) {
      setFormError(errorText(error))
    } finally {
      setFormBusy(false)
    }
  }

  return (
    <>
      <Section title={t('dash:settings.skills')} hint={t('dash:settings.skillsHint')}>
        {skills.length === 0 && <div className="empty">{t('dash:settings.noSkills')}</div>}
        <div className="settings-skills">
          {skills.map((skill) => {
            const docsOpen = docsFor === skill.name
            return (
              <div className={`settings-skill ${skill.enabled ? '' : 'off'}`} key={skill.id}>
                <div className="settings-skill-head">
                  <div className="settings-skill-title">
                    <span className="settings-skill-name">{skill.name}</span>
                    <span className="chip">v{skill.version}</span>
                    {toggling === skill.id && <span className="spinner" />}
                  </div>
                  <label className="settings-skill-toggle">
                    <span className="hint">{t('dash:settings.skill.enabled')}</span>
                    <input
                      type="checkbox"
                      role="switch"
                      checked={Boolean(skill.enabled)}
                      aria-label={t('dash:settings.skill.enabled')}
                      disabled={toggling === skill.id}
                      onChange={(event) => void toggle(skill, event.target.checked)}
                    />
                    <span className="settings-switch" aria-hidden>
                      <span className="settings-switch-thumb" />
                    </span>
                  </label>
                </div>
                {skill.description && <p className="settings-skill-desc">{skill.description}</p>}
                {(skill.tools.length > 0 || skill.permissions.length > 0) && (
                  <div className="settings-skill-chips">
                    {skill.tools.map((tool) => (
                      <span className="chip accent" key={`tool-${tool}`}>
                        {tool}
                      </span>
                    ))}
                    {skill.permissions.map((permission) => (
                      <span className="chip warning" key={`perm-${permission}`}>
                        {permission}
                      </span>
                    ))}
                  </div>
                )}
                <button className="settings-docs-toggle" onClick={() => void loadDocs(skill)}>
                  <BookOpen size={13} />
                  {docsOpen ? t('dash:settings.skill.hideDocs') : t('dash:settings.skill.viewDocs')}
                </button>
                <AnimatePresence initial={false}>
                  {docsOpen && (
                    <motion.pre
                      className="settings-docs"
                      initial={reduceMotion ? false : { height: 0, opacity: 0 }}
                      animate={{ height: 'auto', opacity: 1 }}
                      exit={reduceMotion ? undefined : { height: 0, opacity: 0 }}
                      transition={{ duration: reduceMotion ? 0 : 0.2, ease: [0.22, 1, 0.36, 1] }}
                    >
                      {docs[skill.name] ?? t('common:status.loading')}
                    </motion.pre>
                  )}
                </AnimatePresence>
              </div>
            )
          })}
        </div>
        {docsError && (
          <div className="settings-inline-error" role="alert">
            <AlertTriangle size={13} /> {docsError}
          </div>
        )}

        <div className="settings-actions-row">
          <button className="btn sm" onClick={() => setShowForm((current) => !current)}>
            <Plus size={13} /> {t('dash:settings.skill.new')}
          </button>
        </div>

        <AnimatePresence initial={false}>
          {showForm && (
            <motion.div
              className="settings-skill-form"
              initial={reduceMotion ? false : { height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={reduceMotion ? undefined : { height: 0, opacity: 0 }}
              transition={{ duration: reduceMotion ? 0 : 0.22, ease: [0.22, 1, 0.36, 1] }}
            >
              <div className="settings-grid">
                <div className="field settings-field">
                  <label htmlFor="skill-name">{t('dash:settings.skill.name')}</label>
                  <input
                    id="skill-name"
                    className="input"
                    value={form.name}
                    placeholder="minha-skill"
                    spellCheck={false}
                    onChange={(event) => setForm({ ...form, name: event.target.value })}
                  />
                </div>
                <div className="field settings-field">
                  <label htmlFor="skill-description">{t('dash:settings.skill.description')}</label>
                  <input
                    id="skill-description"
                    className="input"
                    value={form.description}
                    onChange={(event) => setForm({ ...form, description: event.target.value })}
                  />
                </div>
              </div>
              <div className="field settings-field">
                <label htmlFor="skill-instructions">{t('dash:settings.skill.instructions')}</label>
                <textarea
                  id="skill-instructions"
                  className="textarea"
                  rows={6}
                  value={form.instructions}
                  placeholder={t('dash:settings.skill.instructionsPlaceholder')}
                  onChange={(event) => setForm({ ...form, instructions: event.target.value })}
                />
              </div>
              {formError && (
                <div className="settings-inline-error" role="alert">
                  <AlertTriangle size={13} /> {formError}
                </div>
              )}
              <div className="settings-actions-row">
                <button className="btn primary sm" disabled={formBusy} onClick={() => void create()}>
                  {formBusy ? <span className="spinner" /> : <Check size={13} />}
                  {t('common:action.create')}
                </button>
                <button className="btn ghost sm" onClick={() => setShowForm(false)}>
                  {t('common:action.cancel')}
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ subagents

function SubagentsTab({ subagents, loaded }: { subagents: SubagentInfo[]; loaded: boolean }) {
  const { t } = useI18n()
  if (subagents.length === 0) {
    return (
      <Section title={t('dash:settings.subagents')} hint={t('dash:settings.subagentsHint')}>
        <div className="empty">
          {loaded ? t('dash:settings.noSubagents') : t('common:status.loading')}
        </div>
      </Section>
    )
  }
  return (
    <Section title={t('dash:settings.subagents')} hint={t('dash:settings.subagentsHint')}>
      <div className="settings-subagents">
        {subagents.map((agent) => (
          <div className="settings-subagent" key={agent.key}>
            <div className="settings-subagent-head">
              <Bot size={14} />
              <span className="settings-subagent-title">{agent.title}</span>
              <code>{agent.key}</code>
              <span className="chip">
                {agent.steps} {t('dash:settings.steps')}
              </span>
            </div>
            <div className="settings-skill-chips">
              {agent.tools.map((tool) => (
                <span className="chip" key={tool}>
                  {tool}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Section>
  )
}

// ------------------------------------------------------------------ dock

function DockTab({ onSaved }: { onSaved: (status: SaveResult) => void }) {
  const { t } = useI18n()
  const dockHidden = useApp((s) => s.dockHidden)
  const toggleDockSection = useApp((s) => s.toggleDockSection)
  const reloadDockPrefs = useApp((s) => s.reloadDockPrefs)
  const [busy, setBusy] = useState(false)

  const restore = async () => {
    setBusy(true)
    try {
      // Persist the default, then re-read it so every surface (dock, mobile
      // bar, shell) updates from one source of truth.
      await api.settings.patch({ dock: { hidden: [] } })
      const fresh = await api.settings.get().catch(() => null)
      if (fresh) useApp.setState({ settings: fresh.settings })
      reloadDockPrefs()
      onSaved('saved')
    } catch {
      onSaved('error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Section title={t('dash:settings.dock')} hint={t('dash:settings.dockHint')}>
        <div className="dock-settings-list">
          {DOCK_SECTIONS.map((section) => {
            const { icon: Icon, labelKey } = SECTION_META[section]
            const visible = !dockHidden.includes(section)
            return (
              <div key={section} className="dock-settings-row">
                <span className="dock-settings-icon" data-hidden={!visible || undefined} aria-hidden>
                  <Icon size={17} strokeWidth={1.9} />
                </span>
                <div className="dock-settings-toggle">
                  <Toggle
                    checked={visible}
                    onChange={() => void toggleDockSection(section)}
                    label={t(labelKey)}
                  />
                </div>
              </div>
            )
          })}
        </div>
        <div className="dock-settings-actions">
          <button
            type="button"
            className="btn sm ghost"
            onClick={() => void restore()}
            disabled={busy || dockHidden.length === 0}
          >
            {t('dash:settings.dockReset')}
          </button>
        </div>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ advanced

function MemoryTab({
  draft,
  saving,
  onSave,
  setField,
}: {
  draft: SettingsState
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()
  return (
    <>
      <Section title={t('dash:settings.memory')} hint={t('dash:settings.memoryHint')}>
        <Toggle
          label={t('dash:settings.memoryEnabled')}
          hint={t('dash:settings.memoryEnabledHint')}
          checked={draft.memory.enabled !== false}
          onChange={(enabled) => {
            setField('memory', { ...draft.memory, enabled })
            void onSave({ memory: { ...draft.memory, enabled } })
          }}
        />
        {draft.memory.enabled === false ? (
          <p className="hint settings-memory-off">{t('dash:settings.memoryOffHint')}</p>
        ) : (
          <div className="settings-grid">
            <NumberField
              label={t('dash:settings.recallLimit')}
              value={draft.memory.recall_limit}
              min={1}
              max={50}
              onChange={(recall_limit) => setField('memory', { ...draft.memory, recall_limit })}
              onCommit={() => void onSave({ memory: draft.memory })}
              hint={t('dash:settings.recallLimitHint')}
            />
            <NumberField
              label={t('dash:settings.contextChars')}
              value={draft.memory.context_chars}
              min={2000}
              max={200000}
              step={1000}
              onChange={(context_chars) => setField('memory', { ...draft.memory, context_chars })}
              onCommit={() => void onSave({ memory: draft.memory })}
              hint={t('dash:settings.contextCharsHint')}
            />
          </div>
        )}
        <p className="hint settings-memory-note">{t('dash:settings.memoryWhere')}</p>
      </Section>
      {saving && (
        <p className="settings-footnote">
          <span className="spinner" /> {t('common:status.saving')}
        </p>
      )}
    </>
  )
}

function AdvancedTab({
  draft,
  catalog,
  saving,
  onSave,
  setField,
}: {
  draft: SettingsState
  catalog: Catalog | null
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}) {
  const { t } = useI18n()
  const [urls, setUrls] = useState<Record<string, string>>({ ...draft.provider_base_urls })
  const providerKeys = catalog ? Object.keys(catalog.providers) : Object.keys(urls)

  // Follow the saved value when the store reloads after a save elsewhere.
  const savedUrls = JSON.stringify(draft.provider_base_urls)
  useEffect(() => {
    setUrls({ ...draft.provider_base_urls })
  }, [savedUrls])

  const saveUrls = () => {
    const cleaned: Record<string, string> = {}
    for (const [key, value] of Object.entries(urls)) {
      const trimmed = value.trim()
      if (trimmed) cleaned[key] = trimmed
    }
    if (JSON.stringify(cleaned) === savedUrls) return
    setField('provider_base_urls', cleaned)
    void onSave({ provider_base_urls: cleaned })
  }

  return (
    <>
      <Section title={t('dash:settings.advanced')} hint={t('dash:settings.baseUrlHint')}>
        <div className="settings-grid">
          {providerKeys.map((key) => (
            <div className="field settings-field" key={key}>
              <label htmlFor={`base-url-${key}`}>
                {catalog?.providers[key]?.label ?? key}
              </label>
              <input
                id={`base-url-${key}`}
                className="input"
                value={urls[key] ?? ''}
                placeholder="https://…"
                spellCheck={false}
                onChange={(event) => setUrls({ ...urls, [key]: event.target.value })}
                onBlur={saveUrls}
              />
            </div>
          ))}
        </div>
      </Section>

      <Section title={t('dash:settings.runtime')}>
        <Toggle
          label={t('dash:settings.fallbacks')}
          hint={t('dash:settings.fallbacksHint')}
          checked={draft.server_fallbacks}
          onChange={(server_fallbacks) => {
            setField('server_fallbacks', server_fallbacks)
            void onSave({ server_fallbacks })
          }}
        />
        <Toggle
          label={t('dash:settings.checkpointsEnabled')}
          checked={draft.checkpoints.enabled}
          onChange={(enabled) => {
            setField('checkpoints', { ...draft.checkpoints, enabled })
            void onSave({ checkpoints: { ...draft.checkpoints, enabled } })
          }}
        />
        <div className="field settings-field">
          <label htmlFor="workspace-dir">{t('dash:settings.workspace')}</label>
          <input
            id="workspace-dir"
            className="input"
            value={draft.workspaces.default_dir}
            placeholder="~/Projects"
            spellCheck={false}
            onChange={(event) => setField('workspaces', { ...draft.workspaces, default_dir: event.target.value })}
            onBlur={() => {
              const trimmed = draft.workspaces.default_dir.trim()
              setField('workspaces', { ...draft.workspaces, default_dir: trimmed })
              void onSave({ workspaces: { ...draft.workspaces, default_dir: trimmed } })
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                ;(event.target as HTMLInputElement).blur()
              }
            }}
          />
          <span className="hint">{t('dash:settings.workspaceHint')}</span>
        </div>
      </Section>

      <Section title={t('dash:settings.server')}>
        <div className="settings-kv">
          <span>{t('dash:settings.chatMaxTokens')}</span>
          <code>{draft.chat_max_tokens.toLocaleString()}</code>
          <span>{t('dash:settings.agentMaxTokens')}</span>
          <code>{draft.agent_max_tokens.toLocaleString()}</code>
          <span>{t('dash:settings.automationTick')}</span>
          <code>{draft.automations.tick_seconds}s</code>
        </div>
      </Section>

      {saving && (
        <p className="settings-footnote">
          <span className="spinner" /> {t('common:status.saving')}
        </p>
      )}
    </>
  )
}

export default SettingsPanel

// Re-exported for tests that want to drive the pure helpers.
export { parseIds, splitModel, joinModel }
