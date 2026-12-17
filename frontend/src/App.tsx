// Root composition. Modules are imported here and nowhere else.

import { useEffect, useMemo } from 'react'
import { useApp } from './store/app'
import { I18nProvider, useI18n, type LangCode } from './i18n'
import { AppShell, HeaderBar } from './components/AppShell'
import { ChatPane } from './components/chat/ChatPane'
import { Dashboard } from './components/dashboard/Dashboard'
import { SettingsPanel } from './components/settings/SettingsPanel'
import { Onboarding } from './components/onboarding/Onboarding'
import { Logo } from './components/Logo'
import { HolidaySnow } from './components/chat/HolidaySnow'

/** Boot failure screen; lives inside the provider so it follows the language. */
function BootError({ detail, onRetry }: { detail: string; onRetry: () => void }) {
  const { t } = useI18n()
  return (
    <div className="boot-screen">
      <Logo size={40} />
      <p className="boot-error">{t('common:boot.error')}</p>
      <code className="boot-error-detail">{detail}</code>
      <button className="btn" onClick={onRetry}>
        {t('common:boot.retry')}
      </button>
    </div>
  )
}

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
    // The provider is not mounted yet (boot failed before settings loaded), so
    // this screen uses a standalone translator seeded with the stored language.
    return (
      <I18nProvider {...i18nValue}>
        <BootError detail={bootError} onRetry={() => void boot()} />
      </I18nProvider>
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
        overlays={
          <>
            {settingsOpen && <SettingsPanel />}
            <OverlayPane />
          </>
        }
        renderDashboard={(pane) => <Dashboard paneOverride={pane} />}
      />
      <HolidaySnow />
    </I18nProvider>
  )
}

/** Header-opened panes (notifications, skills) that have no dashboard to host
    them — e.g. while split view already mounts its own panes. */
function OverlayPane() {
  const { t } = useI18n()
  const pane = useApp((s) => s.overlayPane)
  const openOverlayPane = useApp((s) => s.openOverlayPane)
  if (!pane) return null
  const label = pane === 'skills' ? t('dash:nav.skills') : t('common:nav.notifications')
  return (
    <div className="overlay-sheet" role="dialog" aria-modal="true" aria-label={label}>
      <button
        type="button"
        className="overlay-sheet-backdrop"
        onClick={() => openOverlayPane(null)}
        aria-label={t('common:action.close')}
      />
      <div className="overlay-sheet-panel" data-pane={pane}>
        <div className="overlay-sheet-head">
          <span>{label}</span>
          <button
            type="button"
            className="overlay-sheet-close"
            onClick={() => openOverlayPane(null)}
            aria-label={t('common:action.close')}
          >
            ✕
          </button>
        </div>
        <div className="overlay-sheet-body">
          <Dashboard paneOverride={pane} onNavigate={() => openOverlayPane(null)} />
        </div>
      </div>
    </div>
  )
}
