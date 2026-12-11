// Backup tab: one export button, one import path, and a preview before any
// restore. Nothing here is profile-specific — the server packages the data
// dir generically, so personal integrations travel as installation state.
//
// Two product rules show up in the UI:
//  - exports never include API keys unless the person explicitly opts in;
//  - a restore is preceded by a visible summary (what is inside, how old) and
//    by the server keeping a rollback copy of the current data dir.

import { useCallback, useRef, useState } from 'react'
import {
  AlertTriangle,
  Archive,
  Check,
  Download,
  FolderDown,
  Loader2,
  ShieldAlert,
  Upload,
} from 'lucide-react'
import { useI18n } from '../../i18n'
import { useApp } from '../../store/app'
import { api } from '../../lib/api'
import type { BackupExport, BackupPreview } from '../../lib/types'
import { Section } from './SettingsPanel'

function errorText(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}

function formatBytes(bytes: number): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  const value = bytes / 1024 ** idx
  return `${value.toFixed(value >= 10 || idx === 0 ? 0 : 1)} ${units[idx]}`
}

export function BackupTab() {
  const { t } = useI18n()
  const reloadSettings = useApp((s) => s.reloadSettings)
  const refreshIntegrations = useApp((s) => s.refreshIntegrations)

  const [includeSecrets, setIncludeSecrets] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exported, setExported] = useState<BackupExport | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [preview, setPreview] = useState<BackupPreview | null>(null)
  const [inspecting, setInspecting] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [restored, setRestored] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const runExport = useCallback(async () => {
    setExporting(true)
    setError(null)
    setExported(null)
    try {
      const result = await api.backup.export(includeSecrets)
      setExported(result)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setExporting(false)
    }
  }, [includeSecrets])

  const inspectPath = useCallback(async (path: string) => {
    setInspecting(true)
    setError(null)
    setPreview(null)
    setRestored(null)
    try {
      setPreview(await api.backup.inspect(path))
    } catch (err) {
      setError(errorText(err))
    } finally {
      setInspecting(false)
    }
  }, [])

  const runRestore = useCallback(async () => {
    if (!preview) return
    setRestoring(true)
    setError(null)
    try {
      const result = await api.backup.restore(preview.archive)
      setRestored(result.rollback || t('dash:settings.backupRestoredNoRollback'))
      setPreview(null)
      // The restore rewrote state the rest of the UI is showing.
      await Promise.all([reloadSettings(), refreshIntegrations()])
    } catch (err) {
      setError(errorText(err))
    } finally {
      setRestoring(false)
    }
  }, [preview, reloadSettings, refreshIntegrations, t])

  return (
    <>
      <Section title={t('dash:settings.backupExport')} hint={t('dash:settings.backupExportHint')}>
        <label className="settings-toggle">
          <span className="settings-toggle-text">
            <span className="settings-toggle-label">{t('dash:settings.backupSecrets')}</span>
            <span className="hint">{t('dash:settings.backupSecretsHint')}</span>
          </span>
          <input
            type="checkbox"
            role="switch"
            checked={includeSecrets}
            onChange={(event) => setIncludeSecrets(event.target.checked)}
          />
          <span className="settings-switch" aria-hidden>
            <span className="settings-switch-thumb" />
          </span>
        </label>

        <div className="settings-actions-row">
          <button className="btn primary" disabled={exporting} onClick={() => void runExport()}>
            {exporting ? <Loader2 size={14} className="spin" /> : <Archive size={14} />}
            {exporting ? t('dash:settings.backupExporting') : t('dash:settings.backupExportNow')}
          </button>
        </div>

        {exported && (
          <div className="settings-key set">
            <div className="settings-key-main">
              <div className="settings-key-title">
                <Check size={14} />
                <span>{exported.name}</span>
                <span className="chip success">{formatBytes(exported.bytes)}</span>
                {exported.secrets && (
                  <span className="chip warning">
                    <ShieldAlert size={11} /> {t('dash:settings.backupHasSecrets')}
                  </span>
                )}
              </div>
              <code>{exported.path}</code>
              <span className="hint">{t('dash:settings.backupCounts', {
                sessions: exported.sessions,
                messages: exported.messages,
                automations: exported.automations,
              })}</span>
            </div>
            <div className="settings-key-actions">
              <button className="btn sm" onClick={() => void inspectPath(exported.path)}>
                {t('dash:settings.backupPreview')}
              </button>
            </div>
          </div>
        )}
      </Section>

      <Section title={t('dash:settings.backupImport')} hint={t('dash:settings.backupImportHint')}>
        <div className="settings-actions-row">
          <button className="btn" disabled={inspecting} onClick={() => fileRef.current?.click()}>
            {inspecting ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
            {t('dash:settings.backupChoose')}
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".tar.gz,.tgz,.zip,application/gzip,application/zip"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (!file) return
              // The browser only gives a name: the server opens files by path,
              // so upload it to the data-dir backups folder first.
              void (async () => {
                setInspecting(true)
                setError(null)
                try {
                  const uploaded = await api.backup.upload(file)
                  await inspectPath(uploaded.archive)
                } catch (err) {
                  setError(errorText(err))
                  setInspecting(false)
                }
              })()
            }}
          />
        </div>

        {preview && (
          <div className="settings-key">
            <div className="settings-key-main">
              <div className="settings-key-title">
                <FolderDown size={14} />
                <span>{preview.archive.split('/').pop()}</span>
                {preview.secrets && (
                  <span className="chip warning">
                    <ShieldAlert size={11} /> {t('dash:settings.backupHasSecrets')}
                  </span>
                )}
              </div>
              <span className="hint">
                {t('dash:settings.backupPreviewDetail', {
                  date: preview.created_at ?? '?',
                  sessions: preview.sessions,
                  messages: preview.messages,
                  notes: preview.notes,
                  skills: preview.skills,
                })}
              </span>
              <span className="hint">{t('dash:settings.backupRestoreWarn')}</span>
            </div>
            <div className="settings-key-actions">
              <button
                className="btn sm primary"
                disabled={restoring}
                onClick={() => void runRestore()}
              >
                {restoring ? <Loader2 size={13} className="spin" /> : <Download size={13} />}
                {restoring ? t('dash:settings.backupRestoring') : t('dash:settings.backupRestore')}
              </button>
            </div>
          </div>
        )}

        {restored && (
          <div className="settings-inline-error" role="status">
            <Check size={13} /> {t('dash:settings.backupRestored', { path: restored })}
          </div>
        )}
      </Section>

      {error && (
        <div className="settings-inline-error" role="alert">
          <AlertTriangle size={13} /> {error}
        </div>
      )}
    </>
  )
}
