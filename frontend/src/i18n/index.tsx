// i18n: namespaced JSON dictionaries + a tiny hook. Missing keys fall back to
// pt, then to the key itself, so a half-translated namespace never crashes UI.

import { createContext, useCallback, useContext, useMemo } from 'react'
import ptCommon from './locales/pt/common.json'
import enCommon from './locales/en/common.json'
import esCommon from './locales/es/common.json'
import frCommon from './locales/fr/common.json'
import zhCommon from './locales/zh/common.json'
import ptChat from './locales/pt/chat.json'
import enChat from './locales/en/chat.json'
import esChat from './locales/es/chat.json'
import frChat from './locales/fr/chat.json'
import zhChat from './locales/zh/chat.json'
import ptDash from './locales/pt/dash.json'
import enDash from './locales/en/dash.json'
import esDash from './locales/es/dash.json'
import frDash from './locales/fr/dash.json'
import zhDash from './locales/zh/dash.json'
import ptOnboarding from './locales/pt/onboarding.json'
import enOnboarding from './locales/en/onboarding.json'
import esOnboarding from './locales/es/onboarding.json'
import frOnboarding from './locales/fr/onboarding.json'
import zhOnboarding from './locales/zh/onboarding.json'

export const LANGUAGES = [
  { code: 'pt', label: 'Português', flag: 'BR' },
  { code: 'en', label: 'English', flag: 'EN' },
  { code: 'es', label: 'Español', flag: 'ES' },
  { code: 'fr', label: 'Français', flag: 'FR' },
  { code: 'zh', label: '中文', flag: 'ZH' },
] as const

export type LangCode = (typeof LANGUAGES)[number]['code']

type Dict = Record<string, string>

const DICTS: Record<LangCode, Record<string, Dict>> = {
  pt: { common: ptCommon, chat: ptChat, dash: ptDash, onboarding: ptOnboarding },
  en: { common: enCommon, chat: enChat, dash: enDash, onboarding: enOnboarding },
  es: { common: esCommon, chat: esChat, dash: esDash, onboarding: esOnboarding },
  fr: { common: frCommon, chat: frChat, dash: frDash, onboarding: frOnboarding },
  zh: { common: zhCommon, chat: zhChat, dash: zhDash, onboarding: zhOnboarding },
}

interface I18nValue {
  lang: LangCode
  setLang: (lang: LangCode) => void
  t: (key: string, vars?: Record<string, string | number>) => string
}

const I18nContext = createContext<I18nValue | null>(null)

export function I18nProvider({
  lang,
  setLang,
  children,
}: {
  lang: LangCode
  setLang: (lang: LangCode) => void
  children: React.ReactNode
}) {
  const t = useCallback(
    (key: string, vars?: Record<string, string | number>) => {
      const [ns, ...rest] = key.split(':')
      const path = rest.join(':') || ns
      const lookup = (code: LangCode) => DICTS[code]?.[ns]?.[path] ?? DICTS[code]?.common?.[`${ns}.${path}`]
      let value = lookup(lang) ?? lookup('pt') ?? key
      if (vars) {
        for (const [name, replacement] of Object.entries(vars)) {
          value = value.replaceAll(`{${name}}`, String(replacement))
        }
      }
      return value
    },
    [lang],
  )

  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext)
  if (!value) throw new Error('useI18n outside I18nProvider')
  return value
}
