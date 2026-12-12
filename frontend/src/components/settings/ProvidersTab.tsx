// Providers-first configuration. The panel only ever shows the providers this
// person added (onboarding choice, a saved key, or the "+ Novo provedor" menu),
// so it never turns into a wall of every integration the app knows about.
//
// Every model choice is made from the provider's own model list — fetched live
// from that account — never typed from memory.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import type { Catalog, ModelOption, ProviderModels, SettingsPayload, SettingsState } from '../../lib/types'
import { useI18n } from '../../i18n'
import { api } from '../../lib/api'
import { useConfirm } from '../ConfirmDialog'
import { ModelMenu } from './ModelMenu'

type SlotKey = 'main' | 'economical' | 'complex' | 'subagent' | 'classifier'
const SLOTS: SlotKey[] = ['main', 'economical', 'complex', 'subagent', 'classifier']

const SLOT_SHORT: Record<SlotKey, string> = {
  main: 'principal',
  economical: 'econômico',
  complex: 'complexo',
  subagent: 'subagent',
  classifier: 'classificação',
}

const EXTRA_KEYS = [
  { name: 'TELEGRAM_BOT_TOKEN', label: 'Telegram', hintKey: 'settings.telegram' },
  { name: 'DEEPGRAM_API_KEY', label: 'Deepgram (STT)', hintKey: 'settings.voice' },
  { name: 'ELEVENLABS_API_KEY', label: 'ElevenLabs (TTS)', hintKey: 'settings.voice' },
  { name: 'GITHUB_TOKEN', label: 'GitHub (sync)', hintKey: 'settings.providers' },
]

function splitModel(value: string | undefined): { provider: string; model: string } {
  const raw = value || ''
  const idx = raw.indexOf(':')
  if (idx < 0) return { provider: raw, model: '' }
  return { provider: raw.slice(0, idx), model: raw.slice(idx + 1) }
}

function joinModel(provider: string, model: string): string {
  return provider ? `${provider}:${model}` : model
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

const SLOT_FAMILY: Record<SlotKey, RegExp> = {
  main: /opus|sonnet|pro|max|gpt-5|gpt-6|kimi|glm|qwen/i,
  complex: /opus|pro|max|thinking|reason/i,
  economical: /haiku|mini|flash|lite|eco|fast|small|nano/i,
  classifier: /haiku|mini|flash|lite|eco|fast|small|nano/i,
  subagent: /sonnet|pro|balanced|flash/i,
}

/**
 * Closest live model to a value the provider no longer lists.
 * Order matters: an exact match ignoring punctuation (`opus-5-5` → `opus-5.5`),
 * then the same family (`gemini-2.5-pro` → a Gemini, never a Claude), then the
 * slot's own preference (cheap slots stay cheap), then the first chat model.
 */
function replacementFor(stale: string, slot: SlotKey, chat: ModelOption[]): string {
  const normalise = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, '')
  const target = normalise(stale)
  const exact = target && chat.find((entry) => normalise(entry.id) === target)
  if (exact) return exact.id

  const brand = stale.toLowerCase().split(/[-._/:]/)[0]
  const sameFamily = brand
    ? chat.filter((entry) => entry.id.toLowerCase().startsWith(brand))
    : []
  const family = sameFamily.find((entry) => SLOT_FAMILY[slot].test(entry.id)) ?? sameFamily[0]
  if (family) return family.id

  const preferred = chat.find((entry) => SLOT_FAMILY[slot].test(entry.id))
  if (preferred) return preferred.id

  const prefix = target && chat.filter((entry) => normalise(entry.id).startsWith(target))
  if (prefix && prefix.length) {
    return prefix.sort((a, b) => normalise(a.id).length - normalise(b.id).length)[0].id
  }
  return chat[0].id
}

type ModelLists = Record<string, { models: ModelOption[]; source: 'live' | 'catalog' | 'unknown' }>

interface Props {
  draft: SettingsState
  catalog: Catalog | null
  loaded: boolean
  payload: SettingsPayload | null
  saving: boolean
  onSave: (patch: Record<string, unknown>) => Promise<boolean>
  onSetSecret: (name: string, value: string) => Promise<boolean>
  onRemoveSecret: (name: string) => Promise<void>
  setField: <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => void
}

export function ProvidersTab({
  draft,
  catalog,
  loaded,
  payload,
  saving,
  onSave,
  onSetSecret,
  onRemoveSecret,
  setField,
}: Props) {
  const { t } = useI18n()
  const { confirm, dialog } = useConfirm()
  const reduceMotion = useReducedMotion()
  const [editing, setEditing] = useState<string | null>(null)
  const [value, setValue] = useState('')
  const [revealed, setRevealed] = useState(false)
  const [testing, setTesting] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<Record<string, { ok: boolean; message: string }>>({})
  const [lists, setLists] = useState<ModelLists>({})
  const [loadingLists, setLoadingLists] = useState<Record<string, boolean>>({})
  const [showAdd, setShowAdd] = useState(false)
  const addRef = useRef<HTMLDivElement>(null)
  const [busyProvider, setBusyProvider] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  // Close the "add provider" menu on an outside tap / Escape.
  useEffect(() => {
    if (!showAdd) return
    const onPointerDown = (event: PointerEvent) => {
      if (!addRef.current?.contains(event.target as Node)) setShowAdd(false)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        setShowAdd(false)
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [showAdd])

  // The curated set: whatever onboarding/settings registered as the user's.
  const added = useMemo(() => {
    const fromSettings = draft.providers_added ?? []
    const fromStatus = Object.entries(payload?.providers ?? {})
      .filter(([, entry]) => entry.added)
      .map(([key]) => key)
    return Array.from(new Set([...fromSettings, ...fromStatus]))
  }, [draft.providers_added, payload?.providers])

  const available = catalog ? Object.keys(catalog.providers) : []
  const notAdded = available.filter((key) => !added.includes(key))

  const loadModels = useCallback(async (provider: string, refresh = false) => {
    setLoadingLists((current) => ({ ...current, [provider]: true }))
    try {
      const result: ProviderModels = await api.providers.models(provider, refresh)
      if (!result.error) {
        setLists((current) => ({
          ...current,
          [provider]: { models: result.models, source: result.source },
        }))
      }
      return result
    } catch {
      // Provider unreachable: the trigger still shows the saved value.
      return null
    } finally {
      setLoadingLists((current) => ({ ...current, [provider]: false }))
    }
  }, [])

  useEffect(() => {
    for (const provider of added) {
      if (!lists[provider]) void loadModels(provider)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [added.join(','), loadModels])

  // Legacy values (typed ids, stale names) are not in the provider's live list.
  // Point those slots at the model the account actually has, once per provider.
  // Matching keeps the original intent: `claude-opus-5-5` finds `claude-opus-5.5`
  // and a cheap slot stays cheap instead of jumping to the flagship.
  const repaired = useRef<Set<string>>(new Set())
  useEffect(() => {
    for (const provider of added) {
      const list = lists[provider]
      if (!list || list.source !== 'live' || repaired.current.has(provider)) continue
      const chat = list.models.filter((entry) => entry.kind === 'chat')
      if (chat.length === 0) continue
      repaired.current.add(provider)
      const nextModels = { ...draft.models }
      let changed = false
      for (const slot of SLOTS) {
        const parsed = splitModel(draft.models[slot])
        if (parsed.provider !== provider) continue
        if (chat.some((entry) => entry.id === parsed.model)) continue
        nextModels[slot] = joinModel(provider, replacementFor(parsed.model, slot, chat))
        changed = true
      }
      if (!changed) continue
      setField('models', nextModels)
      void onSave({ models: nextModels })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lists, added.join(',')])

  const startEdit = (name: string) => {
    setEditing(name)
    setValue('')
    setRevealed(false)
  }

  const submitKey = async (name: string, provider: string) => {
    const trimmed = value.trim()
    if (!trimmed) return
    const ok = await onSetSecret(name, trimmed)
    if (ok) {
      setEditing(null)
      setValue('')
      void loadModels(provider, true)
    }
  }

  const testProvider = async (providerKey: string) => {
    setTesting(providerKey)
    try {
      const secretName = catalog?.providers[providerKey]?.secret
      const result = await api.onboarding.verify({
        provider: providerKey,
        model: splitModel(draft.models.main).model,
        api_key: secretName ? '__stored__' : '',
      })
      setTestResult((current) => ({
        ...current,
        [providerKey]: { ok: Boolean(result.ok), message: result.message || '' },
      }))
      if (result.ok) void loadModels(providerKey, true)
    } catch (error) {
      setTestResult((current) => ({
        ...current,
        [providerKey]: { ok: false, message: errorText(error) },
      }))
    } finally {
      setTesting(null)
    }
  }

  const changeSlot = (slot: SlotKey, provider: string, model: string) => {
    const nextModels = { ...draft.models, [slot]: joinModel(provider, model) }
    setField('models', nextModels)
    void onSave({ models: nextModels })
  }

  const addProvider = async (provider: string) => {
    setBusyProvider(provider)
    setActionError(null)
    try {
      await api.providers.add(provider)
      const nextAdded = Array.from(new Set([...added, provider]))
      setField('providers_added', nextAdded)
      setShowAdd(false)
      await onSave({ providers_added: nextAdded })
      void loadModels(provider)
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusyProvider(null)
    }
  }

  const removeProvider = async (provider: string) => {
    const label = catalog?.providers[provider]?.label ?? provider
    if (
      !(await confirm({
        title: t('dash:settings.confirmRemoveProvider', { name: label }),
        confirmLabel: t('dash:settings.removeProvider'),
        danger: true,
      }))
    ) {
      return
    }
    setBusyProvider(provider)
    setActionError(null)
    try {
      const result = await api.providers.remove(provider)
      setField('providers_added', result.providers)
      if (result.moved_slots) setField('models', { ...draft.models, ...result.moved_slots })
      setLists((current) => {
        const next = { ...current }
        delete next[provider]
        return next
      })
      await onSave({})
    } catch (error) {
      setActionError(errorText(error))
    } finally {
      setBusyProvider(null)
    }
  }

  if (!catalog) {
    return (
      <div className="settings-loading">
        {loaded ? <span className="hint">{t('dash:settings.catalogFailed')}</span> : <><span className="spinner" /> {t('common:status.loading')}</>}
      </div>
    )
  }

  return (
    <div className="providers-tab">
      {dialog}
      <section className="settings-section">
        <div className="settings-section-head">
          <div className="settings-section-title-row">
            <h3>{t('dash:settings.providersTitle')}</h3>
            {notAdded.length > 0 && (
              <div className="add-provider" ref={addRef}>
                <button
                  className="btn sm"
                  onClick={() => setShowAdd((current) => !current)}
                  aria-expanded={showAdd}
                >
                  <Plus size={13} />
                  {t('dash:settings.addProvider')}
                  <ChevronDown size={12} className={showAdd ? 'flip' : undefined} />
                </button>
                <AnimatePresence>
                  {showAdd && (
                    <motion.div
                      className="add-provider-pop"
                      role="menu"
                      initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={reduceMotion ? undefined : { opacity: 0, y: -4 }}
                      transition={{ duration: reduceMotion ? 0 : 0.14 }}
                    >
                      {notAdded.map((key) => {
                        const info = catalog.providers[key]
                        return (
                          <button
                            key={key}
                            role="menuitem"
                            className="add-provider-option"
                            disabled={busyProvider === key}
                            onClick={() => void addProvider(key)}
                          >
                            <span className="add-provider-name">{info.label}</span>
                            {info.local && <span className="chip">{t('dash:settings.providerLocal')}</span>}
                            {busyProvider === key && <Loader2 size={12} className="spin" />}
                          </button>
                        )
                      })}
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            )}
          </div>
          <p className="hint">{t('dash:settings.providersFirstHint')}</p>
        </div>

        {actionError && (
          <div className="settings-inline-error" role="alert">
            <AlertTriangle size={13} /> {actionError}
          </div>
        )}

        {added.length === 0 && (
          <div className="empty">{t('dash:settings.noProviders')}</div>
        )}

        <div className="provider-grid">
          {added.map((key) => {
            const info = catalog.providers[key]
            if (!info) return null
            const configured = payload?.providers?.[key]?.configured ?? false
            const secretName = info.secret
            const secretState = secretName ? payload?.secrets?.[secretName] : null
            const hasKey = Boolean(secretState?.set) || configured
            const isEditing = editing === secretName
            const slots = SLOTS.filter((slot) => splitModel(draft.models[slot]).provider === key)
            const result = testResult[key]
            const isBusy = busyProvider === key
            return (
              <article className="provider-card" key={key} data-ready={configured || undefined}>
                <header className="provider-card-head">
                  <span className={`provider-dot ${configured ? 'ok' : 'off'}`} />
                  <span className="provider-card-name">{info.label}</span>
                  <span className={`chip ${configured ? 'success' : info.local ? '' : 'warning'}`}>
                    {configured ? t('dash:settings.providerReady') : info.local ? t('dash:settings.providerLocal') : t('dash:settings.providerMissing')}
                  </span>
                  <a className="provider-docs" href={info.docs} target="_blank" rel="noreferrer">
                    docs
                  </a>
                  <button
                    className="provider-remove"
                    title={t('dash:settings.removeProvider')}
                    aria-label={t('dash:settings.removeProvider')}
                    disabled={isBusy || saving}
                    onClick={() => void removeProvider(key)}
                  >
                    <Trash2 size={12} />
                  </button>
                </header>

                {slots.length > 0 && (
                  <div className="provider-slots" title={slots.map((slot) => t(`dash:settings.slot.${slot}`)).join(' · ')}>
                    {slots.map((slot) => (
                      <span key={slot} className="provider-slot-dot" title={t(`dash:settings.slot.${slot}`)}>
                        {SLOT_SHORT[slot]}
                      </span>
                    ))}
                  </div>
                )}

                {secretName ? (
                  <div className="provider-key">
                    {isEditing ? (
                      <div className="provider-key-edit">
                        <div className="provider-key-input">
                          <input
                            className="input"
                            type={revealed ? 'text' : 'password'}
                            value={value}
                            autoFocus
                            autoComplete="off"
                            spellCheck={false}
                            placeholder={key === 'anthropic' ? 'sk-ant-…' : secretName}
                            onChange={(event) => setValue(event.target.value)}
                            onKeyDown={(event) => {
                              if (event.key === 'Enter') void submitKey(secretName, key)
                              if (event.key === 'Escape') {
                                event.stopPropagation()
                                setEditing(null)
                              }
                            }}
                          />
                          <button
                            className="settings-icon-btn"
                            type="button"
                            onClick={() => setRevealed((current) => !current)}
                            aria-label={revealed ? t('dash:settings.hideKey') : t('dash:settings.showKey')}
                          >
                            {revealed ? <EyeOff size={14} /> : <Eye size={14} />}
                          </button>
                        </div>
                        <button className="btn sm primary" disabled={!value.trim() || saving} onClick={() => void submitKey(secretName, key)}>
                          {saving ? <span className="spinner" /> : <Check size={13} />}
                          {t('common:action.save')}
                        </button>
                        <button className="btn sm ghost" onClick={() => setEditing(null)}>
                          {t('common:action.cancel')}
                        </button>
                      </div>
                    ) : (
                      <div className="provider-key-row">
                        <span className={`provider-key-mask ${hasKey ? 'set' : ''}`}>
                          <KeyRound size={13} />
                          {hasKey ? '••••••••••••' : t('dash:settings.keyMissing')}
                        </span>
                        <button className="btn sm" onClick={() => startEdit(secretName)}>
                          {hasKey ? t('dash:settings.updateKey') : t('dash:settings.setKey')}
                        </button>
                        {hasKey && (
                          <button
                            className="btn sm ghost"
                            disabled={testing === key}
                            onClick={() => void testProvider(key)}
                            title={t('dash:settings.testProvider')}
                          >
                            {testing === key ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />}
                            {t('dash:settings.testProvider')}
                          </button>
                        )}
                      </div>
                    )}
                    {result && (
                      <span className={`provider-test ${result.ok ? 'ok' : 'fail'}`}>
                        {result.ok ? <Check size={11} /> : <AlertTriangle size={11} />}
                        {result.message}
                      </span>
                    )}
                  </div>
                ) : (
                  <span className="hint">{t('dash:settings.providerNoKey')}</span>
                )}
              </article>
            )
          })}
        </div>
        <p className="settings-security">
          <ShieldCheck size={13} /> {t('dash:settings.securityNote')}
        </p>
      </section>

      <section className="settings-section">
        <div className="settings-section-head">
          <h3>{t('dash:settings.modelsTitle')}</h3>
          <p className="hint">{t('dash:settings.modelsHint')}</p>
        </div>
        <div className="slot-list">
          {SLOTS.map((slot) => {
            const { provider, model } = splitModel(draft.models[slot])
            const info = provider ? catalog.providers[provider] : undefined
            const list = lists[provider]
            const models = list?.models ?? (info?.models ?? []).map((entry) => ({
              id: entry.id,
              label: entry.label,
              tier: entry.tier,
              kind: 'chat',
            }))
            return (
              <div className="slot-row" key={slot}>
                <span className="slot-name">{t(`dash:settings.slot.${slot}`)}</span>
                <select
                  className="select slot-provider"
                  value={provider}
                  aria-label={t('dash:settings.provider')}
                  onChange={(event) => {
                    const nextProvider = event.target.value
                    const nextList = lists[nextProvider]?.models ?? []
                    const firstChat = nextList.find((entry) => entry.kind === 'chat')?.id ?? ''
                    changeSlot(slot, nextProvider, firstChat)
                    if (nextProvider && !lists[nextProvider]) void loadModels(nextProvider)
                  }}
                >
                  {(!provider || !info || !added.includes(provider)) && (
                    <option value={provider}>{provider || t('dash:settings.pickProvider')}</option>
                  )}
                  {added.map((key) => (
                    <option key={key} value={key}>
                      {catalog.providers[key].label}
                    </option>
                  ))}
                </select>
                <ModelMenu
                  value={model}
                  models={models}
                  source={list?.source}
                  loading={Boolean(loadingLists[provider])}
                  disabled={!provider || !added.includes(provider)}
                  ariaLabel={t('dash:settings.model')}
                  onPick={(modelId) => changeSlot(slot, provider, modelId)}
                  onRefresh={() => provider && void loadModels(provider, true)}
                />
              </div>
            )
          })}
        </div>
      </section>

      <section className="settings-section">
        <div className="settings-section-head">
          <h3>{t('dash:settings.otherKeys')}</h3>
          <p className="hint">{t('dash:settings.otherKeysHint')}</p>
        </div>
        <div className="other-keys">
          {EXTRA_KEYS.map((def) => {
            const state = payload?.secrets?.[def.name]
            const isSet = Boolean(state?.set)
            const isEditing = editing === def.name
            return (
              <div className="other-key-row" key={def.name}>
                <span className="other-key-name">{def.label}</span>
                <code>{def.name}</code>
                <span className={`chip ${isSet ? 'success' : ''}`}>
                  {isSet ? t('dash:settings.keySet') : t('dash:settings.keyMissing')}
                </span>
                {isEditing ? (
                  <div className="other-key-edit">
                    <input
                      className="input"
                      type="password"
                      autoFocus
                      value={value}
                      placeholder={t('dash:settings.keyPlaceholder')}
                      onChange={(event) => setValue(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') void submitKey(def.name, '')
                        if (event.key === 'Escape') setEditing(null)
                      }}
                    />
                    <button className="btn sm primary" disabled={!value.trim() || saving} onClick={() => void submitKey(def.name, '')}>
                      {t('common:action.save')}
                    </button>
                    <button className="btn sm ghost" onClick={() => setEditing(null)}>
                      {t('common:action.cancel')}
                    </button>
                  </div>
                ) : (
                  <div className="other-key-actions">
                    <button className="btn sm" onClick={() => startEdit(def.name)}>
                      {isSet ? t('dash:settings.updateKey') : t('dash:settings.setKey')}
                    </button>
                    {isSet && (
                      <button className="btn sm ghost settings-danger" onClick={() => void onRemoveSecret(def.name)} disabled={saving}>
                        <Trash2 size={12} />
                      </button>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </section>
    </div>
  )
}
