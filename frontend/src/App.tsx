// Root composition. Modules are imported here and nowhere else.

import { useEffect, useMemo } from 'react'
import { useApp } from './store/app'
import { I18nProvider, type LangCode } from './i18n'
import { AppShell, HeaderBar } from './components/AppShell'
import { ChatPane } from './components/chat/ChatPane'
import { Dashboard } from './components/dashboard/Dashboard'
import { SettingsPanel } from './components/settings/SettingsPanel'
import { Onboarding } from './components/onboarding/Onboarding'
import { Logo } from './components/Logo'

export default function App() {
  const booted = useApp((s) => s.booted)
  const bootError = useApp((s) => s.bootError)
  const onboarding = useApp((s) => s.onboarding)
  const lang = useApp((s) => s.lang)
  const settingsOpen = useApp((s) => s.settingsOpen)
  const setSettingsOpen = useApp((s) => s.setSettingsOpen)
  const setLang = useApp((s) => s.setLang)
  const boot = useApp((s) => s.boot)

  useEffect(() => {
    void boot()
  }, [boot])

  const i18nValue = useMemo(() => ({ lang: lang as LangCode, setLang: (l: LangCode) => setLang(l) }), [lang, setLang])

  if (!booted) {
    return (
      <div className="boot-screen">
        <Logo size={40} />
        <span className="spinner" />
      </div>
    )
  }

  if (bootError) {
    return (
      <div className="boot-screen">
        <Logo size={40} />
        <p className="boot-error">Aya não conseguiu iniciar.</p>
        <code className="boot-error-detail">{bootError}</code>
        <button className="btn" onClick={() => void boot()}>
          Tentar de novo
        </button>
      </div>
    )
  }

  if (!onboarding?.complete) {
    return (
      <I18nProvider {...i18nValue}>
        <Onboarding onComplete={() => void boot()} />
      </I18nProvider>
    )
  }

  return (
    <I18nProvider {...i18nValue}>
      <AppShell
        header={<HeaderBar />}
        chat={<ChatPane />}
        dashboard={<Dashboard />}
        overlays={settingsOpen ? <SettingsPanel /> : null}
      />
    </I18nProvider>
  )
}
