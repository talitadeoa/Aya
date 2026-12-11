// First-run onboarding. Four steps: identity -> provider/model -> credential ->
// finish. All persistence happens in `api.onboarding.complete`; the credential
// is only *verified* here (the backend stores + removes it during verify).

import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ArrowLeft, ArrowRight, Check, ExternalLink, KeyRound, Sparkles, ShieldCheck, X } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import type { Catalog } from '../../lib/types'
import { useApp } from '../../store/app'
import { LANGUAGES, useI18n, type LangCode } from '../../i18n'
import { Logo } from '../Logo'
import './Onboarding.css'

type Step = 1 | 2 | 3 | 4
type Effort = 'low' | 'medium' | 'high' | 'xhigh'

const THEMES = ['aya', 'dawn', 'noir', 'aurora'] as const

// Fallback when /settings/catalog is unreachable: only well-known entries.
const FALLBACK_CATALOG: Catalog = {
  providers: {
    anthropic: {
      label: 'Anthropic',
      models: [
        { id: 'claude-opus-5-5', label: 'Claude Opus 5.5', tier: 'flagship' },
        { id: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5', tier: 'balanced' },
        { id: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', tier: 'fast' },
      ],
      secret: 'ANTHROPIC_API_KEY',
      docs: 'https://platform.claude.com/docs',
    },
  },
  efforts: ['low', 'medium', 'high', 'xhigh'],
  languages: ['pt', 'en', 'es', 'fr', 'zh'],
  themes: [...THEMES],
  agent_kinds: ['schedule', 'watch', 'prompt'],
}

interface Props {
  onComplete: () => void
}

export function Onboarding({ onComplete }: Props) {
  const { t, lang, setLang } = useI18n()
  const reduceMotion = useReducedMotion()
  const setTheme = useApp((s) => s.setTheme)
  const completeOnboarding = useApp((s) => s.completeOnboarding)

  const [step, setStep] = useState<Step>(1)
  const [name, setName] = useState('')
  const [catalog, setCatalog] = useState<Catalog>(FALLBACK_CATALOG)
  const [provider, setProvider] = useState('anthropic')
  const [model, setModel] = useState('claude-opus-5-5')
  const [apiKey, setApiKey] = useState('')
  const [verified, setVerified] = useState<null | { ok: boolean; message: string }>(null)
  const [skipVerification, setSkipVerification] = useState(false)
  const [verifying, setVerifying] = useState(false)
  const [effort, setEffort] = useState<Effort>('medium')
  const [theme, setThemeLocal] = useState<'aya' | 'dawn' | 'noir' | 'aurora'>('aya')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [catalogFailed, setCatalogFailed] = useState(false)

  const info = catalog.providers[provider]
  const needsKey = Boolean(info?.secret)
  const isLocal = Boolean(info?.local)

  // Catalog: derived single source of providers/models.
  useEffect(() => {
    let alive = true
    api.settings
      .catalog()
      .then((value) => {
        if (!alive) return
        setCatalog(value)
        const first = Object.keys(value.providers)[0]
        if (first) {
          setProvider((current) => (value.providers[current] ? current : first))
          const models = value.providers[first]?.models ?? []
          setModel((current) => (models.some((m) => m.id === current) ? current : models[0]?.id ?? ''))
        }
      })
      .catch(() => alive && setCatalogFailed(true))
    return () => {
      alive = false
    }
  }, [])

  // When provider changes, reset model/verification state.
  useEffect(() => {
    const info = catalog.providers[provider]
    const models = info?.models ?? []
    if (info?.allow_custom_model) {
      setVerified(null)
      setSkipVerification(false)
      return
    }
    if (!models.some((m) => m.id === model)) setModel(models[0]?.id ?? '')
    setVerified(null)
    setSkipVerification(false)
  }, [provider, catalog, model])

  // Theme preview is live but reverted if the wizard is abandoned.
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  const canAdvance = useMemo(() => {
    if (step === 1) return name.trim().length > 0
    if (step === 2) return Boolean(model) && Boolean(provider)
    if (step === 3) return !needsKey || isLocal || Boolean(verified?.ok) || skipVerification
    return true
  }, [step, name, model, provider, needsKey, isLocal, verified, skipVerification])

  async function verify() {
    if (!needsKey || isLocal) {
      setStep(4)
      return
    }
    if (!apiKey.trim()) {
      setError(t('onboarding:error.key'))
      return
    }
    setVerifying(true)
    setError(null)
    try {
      const result = await api.onboarding.verify({ provider, model, api_key: apiKey.trim() })
      setVerified({ ok: Boolean(result.ok), message: result.message || t('onboarding:step3.verified') })
      if (result.ok) setStep(4)
    } catch (err) {
      const message = err instanceof ApiError ? err.message : String(err)
      setVerified({ ok: false, message })
    } finally {
      setVerifying(false)
    }
  }

  async function finish() {
    setSubmitting(true)
    setError(null)
    try {
      const result = await api.onboarding.complete({
        user_name: name.trim(),
        provider,
        model,
        api_key: needsKey ? apiKey.trim() : undefined,
        language: lang,
        theme,
        effort,
        skip_verification: skipVerification,
      })
      await completeOnboarding(result.session_id)
      onComplete()
    } catch (err) {
      const message = err instanceof ApiError ? err.message : String(err)
      setError(message)
      // Credential problems send the user back to the key step.
      if (/credential|api key|auth/i.test(message)) setStep(3)
    } finally {
      setSubmitting(false)
    }
  }

  function next() {
    setError(null)
    if (step === 1 && !name.trim()) {
      setError(t('onboarding:error.name'))
      return
    }
    if (step === 2 && !model) {
      setError(t('onboarding:error.model'))
      return
    }
    if (step === 3) {
      void verify()
      return
    }
    setStep((current) => Math.min(4, current + 1) as Step)
  }

  function back() {
    setError(null)
    setStep((current) => Math.max(1, current - 1) as Step)
  }

  const transition = reduceMotion
    ? { initial: { opacity: 1 }, animate: { opacity: 1 }, exit: { opacity: 1 } }
    : { initial: { opacity: 0, x: 24 }, animate: { opacity: 1, x: 0 }, exit: { opacity: 0, x: -24 } }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'Enter' && !event.shiftKey && canAdvance && !submitting && !verifying) {
      event.preventDefault()
      if (step === 4) void finish()
      else next()
    }
  }

  return (
    <div className="onboarding" onKeyDown={onKeyDown}>
      <div className="onboarding-backdrop" aria-hidden />
      <main className="onboarding-card">
        <header className="onboarding-head">
          <Logo size={30} />
          <div className="onboarding-progress" aria-label={`passo ${step} de 4`}>
            {[1, 2, 3, 4].map((dot) => (
              <span key={dot} className="onboarding-dot" data-state={dot === step ? 'active' : dot < step ? 'done' : ''} />
            ))}
          </div>
        </header>

        <AnimatePresence mode="wait" initial={false}>
          <motion.section key={step} className="onboarding-body" {...transition} transition={{ duration: 0.24 }}>
            {step === 1 && (
              <div className="step">
                <p className="step-eyebrow">
                  <Sparkles size={13} /> {t('onboarding:welcome.title')}
                </p>
                <h1 className="step-title display">{t('onboarding:step1.title')}</h1>
                <p className="step-subtitle">{t('onboarding:welcome.subtitle')}</p>

                <div className="field">
                  <label htmlFor="ob-name">{t('onboarding:step1.name')}</label>
                  <input
                    id="ob-name"
                    className="input"
                    autoFocus
                    autoComplete="given-name"
                    placeholder={t('onboarding:step1.namePlaceholder')}
                    value={name}
                    maxLength={60}
                    onChange={(event) => setName(event.target.value)}
                  />
                </div>

                <div className="field">
                  <label>{t('onboarding:step1.language')}</label>
                  <div className="lang-grid">
                    {LANGUAGES.map((language) => (
                      <button
                        key={language.code}
                        type="button"
                        className={`lang-pill ${language.code === lang ? 'selected' : ''}`}
                        onClick={() => setLang(language.code as LangCode)}
                      >
                        <span className="lang-flag">{language.flag}</span>
                        {language.label}
                      </button>
                    ))}
                  </div>
                </div>
                <p className="hint">{t('onboarding:step1.note')}</p>
              </div>
            )}

            {step === 2 && (
              <div className="step">
                <h1 className="step-title display">{t('onboarding:step2.title')}</h1>
                <p className="step-subtitle">{t('onboarding:step2.subtitle')}</p>

                <div className="provider-grid">
                  {Object.entries(catalog.providers).map(([id, providerInfo]) => (
                    <button
                      key={id}
                      type="button"
                      className={`provider-card ${provider === id ? 'selected' : ''}`}
                      onClick={() => setProvider(id)}
                      aria-pressed={provider === id}
                    >
                      <span className="provider-name">
                        {providerInfo.label}
                        {id === 'anthropic' && <span className="chip accent">{t('onboarding:step2.recommended')}</span>}
                      </span>
                      <span className="provider-meta">
                        {providerInfo.models.length} modelos
                        {providerInfo.local ? ' · local' : ''}
                      </span>
                    </button>
                  ))}
                </div>

                <div className="field">
                  <label>{t('onboarding:step2.model')}</label>
                  {info?.allow_custom_model ? (
                    <input
                      className="input"
                      placeholder={t('onboarding:step2.customModelPlaceholder')}
                      value={model}
                      onChange={(event) => setModel(event.target.value.trim())}
                    />
                  ) : (
                  <div className="model-list" role="radiogroup" aria-label={t('onboarding:step2.model')}>
                    {(catalog.providers[provider]?.models ?? []).map((entry) => (
                      <button
                        key={entry.id}
                        type="button"
                        role="radio"
                        aria-checked={model === entry.id}
                        className={`model-row ${model === entry.id ? 'selected' : ''}`}
                        onClick={() => setModel(entry.id)}
                      >
                        <span className="model-radio" />
                        <span className="model-label">{entry.label}</span>
                        <span className="chip">{entry.tier}</span>
                      </button>
                    ))}
                  </div>
                  )}
                </div>

                {provider === 'anthropic' && <p className="hint">{t('onboarding:step2.anthropicHint')}</p>}
                {isLocal && <p className="hint">{t('onboarding:step2.ollamaHint')}</p>}
                {catalogFailed && <p className="hint">{t('onboarding:error.generic')}</p>}
              </div>
            )}

            {step === 3 && (
              <div className="step">
                <h1 className="step-title display">{t('onboarding:step3.title')}</h1>
                <p className="step-subtitle">{t('onboarding:step3.subtitle')}</p>

                {needsKey && !isLocal ? (
                  <>
                    <div className="field">
                      <label htmlFor="ob-key">{t('onboarding:step3.key')}</label>
                      <div className="key-row">
                        <KeyRound size={15} className="key-icon" />
                        <input
                          id="ob-key"
                          className="input"
                          type="password"
                          autoFocus
                          autoComplete="off"
                          spellCheck={false}
                          placeholder={t('onboarding:step3.keyPlaceholder')}
                          value={apiKey}
                          onChange={(event) => {
                            setApiKey(event.target.value)
                            setVerified(null)
                            setSkipVerification(false)
                          }}
                        />
                      </div>
                      {info?.docs && (
                        <a className="docs-link" href={info.docs} target="_blank" rel="noreferrer noopener">
                          {info.label} docs <ExternalLink size={12} />
                        </a>
                      )}
                    </div>

                    {verified && (
                      <p className={`verify-state ${verified.ok ? 'ok' : 'fail'}`} role="status">
                        {verified.ok ? <Check size={14} /> : <X size={14} />}
                        {verified.ok ? t('onboarding:step3.verified') : t('onboarding:step3.failed')}
                        <span className="verify-message">{verified.message}</span>
                      </p>
                    )}

                    <div className="row step-row">
                      <button className="btn primary" type="button" onClick={() => void verify()} disabled={verifying || !apiKey.trim()}>
                        {verifying ? <span className="spinner" /> : <ShieldCheck size={15} />}
                        {verifying ? t('onboarding:step3.verifying') : t('onboarding:step3.verify')}
                      </button>
                      <button
                        className="btn ghost"
                        type="button"
                        onClick={() => {
                          setSkipVerification(true)
                          setVerified(null)
                          setStep(4)
                        }}
                      >
                        {t('onboarding:step3.skip')}
                      </button>
                    </div>
                    <p className="security-note">
                      <ShieldCheck size={13} /> {t('onboarding:step3.security')}
                    </p>
                  </>
                ) : (
                  <>
                    <p className="verify-state ok">
                      <Check size={14} /> {t('onboarding:step3.noKeyNeeded')}
                    </p>
                    <button className="btn primary" type="button" onClick={() => setStep(4)}>
                      {t('common:action.next')} <ArrowRight size={15} />
                    </button>
                  </>
                )}
              </div>
            )}

            {step === 4 && (
              <div className="step">
                <h1 className="step-title display">{t('onboarding:step4.title')}</h1>
                <p className="step-subtitle">
                  {t('onboarding:step4.summary', { name: name.trim(), provider: info?.label ?? provider, model })}
                </p>

                <div className="field">
                  <label>{t('onboarding:step4.effort')}</label>
                  <div className="effort-grid">
                    {(['low', 'medium', 'high', 'xhigh'] as Effort[]).map((level) => (
                      <button
                        key={level}
                        type="button"
                        className={`effort-card ${effort === level ? 'selected' : ''}`}
                        onClick={() => setEffort(level)}
                      >
                        <span className="effort-name">{t(`common:effort.${level}`)}</span>
                        <span className="effort-hint">{t(`common:effort.${level}.hint`)}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="field">
                  <label>{t('onboarding:step4.theme')}</label>
                  <div className="theme-grid">
                    {THEMES.map((name) => (
                      <button
                        key={name}
                        type="button"
                        className={`theme-card ${theme === name ? 'selected' : ''}`}
                        onClick={() => {
                          setThemeLocal(name)
                          setTheme(name)
                        }}
                      >
                        <span className={`theme-swatch-preview theme-${name}`} />
                        <span>{t(`common:theme.${name}`)}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <button className="btn primary finish-btn" type="button" onClick={() => void finish()} disabled={submitting}>
                  {submitting ? <span className="spinner" /> : <Sparkles size={16} />}
                  {submitting ? t('onboarding:step4.finishing') : t('onboarding:step4.finish')}
                </button>
              </div>
            )}

            {error && (
              <p className="onboarding-error" role="alert">
                {error}
              </p>
            )}
          </motion.section>
        </AnimatePresence>

        <footer className="onboarding-foot">
          <button className="btn ghost" type="button" onClick={back} disabled={step === 1 || submitting}>
            <ArrowLeft size={15} /> {t('common:action.back')}
          </button>
          <span className="step-count">{step} / 4</span>
          {step < 4 && (
            <button className="btn" type="button" onClick={next} disabled={!canAdvance || verifying}>
              {t('common:action.next')} <ArrowRight size={15} />
            </button>
          )}
        </footer>
      </main>
    </div>
  )
}

export default Onboarding
