// Integrations tab: connect MCP servers in two obvious ways — remote (URL) or
// local (command) — with one-click presets and a visible connection test.
//
// Token economy is a product rule here: connections are lazy, only allow-listed
// tools enter the model context, and results are truncated server-side. The UI
// says so, because it changes how users should configure servers.
//
// Servers come from the store, not local state: Aya can add/connect servers by
// chat or voice, and `integration.updated` over WS updates this page live.

import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle,
  Cable,
  Check,
  ChevronRight,
  Globe,
  Loader2,
  Plug,
  Plus,
  RefreshCw,
  Terminal,
  Trash2,
  Unplug,
} from 'lucide-react'
import { useI18n } from '../../i18n'
import { useApp } from '../../store/app'
import { api } from '../../lib/api'
import type { Integration } from '../../lib/types'
import { Section } from './SettingsPanel'

interface Preset {
  name: string
  label: string
  description: string
  transport: 'stdio' | 'http'
  command?: string
  args?: string[]
  allow_tools?: string[]
  env_hint?: string
}

interface Draft {
  id?: string
  name: string
  transport: 'stdio' | 'http'
  command: string
  args: string
  url: string
  allow_tools: string
  autoload: boolean
  env: string
  header: string // auth header value for HTTP servers, stored in env JSON
}

const EMPTY: Draft = {
  name: '',
  transport: 'stdio',
  command: '',
  args: '',
  url: '',
  allow_tools: '',
  autoload: false,
  env: '',
  header: '',
}

export function IntegrationsTab() {
  const { t } = useI18n()
  const servers = useApp((s) => s.integrations)
  const refreshIntegrations = useApp((s) => s.refreshIntegrations)
  const [presets, setPresets] = useState<Preset[]>([])
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<{ id: string; tools: string[] } | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    try {
      await refreshIntegrations()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [refreshIntegrations])

  useEffect(() => {
    void load()
    fetch('/api/integrations/presets')
      .then((r) => r.json())
      .then(setPresets)
      .catch(() => setPresets([]))
  }, [load])

  function startPreset(preset: Preset) {
    setDraft({
      ...EMPTY,
      name: preset.name,
      transport: preset.transport,
      command: preset.command || '',
      args: (preset.args || []).join(' '),
      allow_tools: (preset.allow_tools || []).join(', '),
      env: preset.env_hint || '',
    })
  }

  function startBlank(transport: 'stdio' | 'http') {
    setDraft({ ...EMPTY, transport })
  }

  function edit(server: Integration) {
    setDraft({
      id: server.id,
      name: server.name,
      transport: server.transport,
      command: server.command || '',
      args: (server.args || []).join(' '),
      url: server.url || '',
      allow_tools: server.allow_tools.join(', '),
      autoload: server.autoload,
      env: '',
      header: '',
    })
  }

  async function test(id: string) {
    setBusy(id)
    setError(null)
    setTestResult(null)
    try {
      const result = await api.integrations.test(id)
      setTestResult({ id, tools: result.tools || [] })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      await load()
      setBusy(null)
    }
  }

  async function disconnect(id: string) {
    await api.integrations.disconnect(id).catch(() => {})
    setTestResult(null)
    await load()
  }

  async function toggle(id: string, enabled: boolean) {
    await api.integrations.toggle(id, enabled)
    if (!enabled) await disconnect(id)
    await load()
  }

  async function remove(id: string) {
    if (!confirm(t('dash:integrations.removeConfirm'))) return
    await api.integrations.remove(id)
    await load()
  }

  async function save(connect: boolean) {
    if (!draft) return
    setError(null)
    if (!draft.name.trim()) return setError(t('dash:integrations.nameRequired'))
    if (draft.transport === 'stdio' && !draft.command.trim()) return setError(t('dash:integrations.commandRequired'))
    if (draft.transport === 'http' && !draft.url.trim()) return setError(t('dash:integrations.urlRequired'))
    setBusy('save')
    try {
      let env: Record<string, string> | undefined
      if (draft.env.trim()) {
        env = JSON.parse(draft.env) as Record<string, string>
      }
      if (draft.transport === 'http' && draft.header.trim()) {
        env = { ...(env || {}), Authorization: draft.header.trim().startsWith('Bearer') ? draft.header.trim() : `Bearer ${draft.header.trim()}` }
      }
      const saved = await api.integrations.upsert({
        id: draft.id,
        name: draft.name.trim(),
        transport: draft.transport,
        command: draft.command.trim(),
        args: draft.args.split(/\s+/).filter(Boolean),
        url: draft.url.trim(),
        allow_tools: draft.allow_tools.split(/[,\s]+/).filter(Boolean),
        autoload: draft.autoload,
        env,
        enabled: true,
        connect,
      })
      setDraft(null)
      await load()
      if (connect && saved.status === 'error') {
        setError(saved.error || t('dash:integrations.connectFailed'))
      } else if (connect && saved.status === 'ready') {
        await test(saved.id)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="integrations-tab">
      <Section title={t('dash:integrations.title')} hint={t('dash:integrations.hint')}>
        <div className="integrations-econ-note">
          <Cable size={14} />
          <span>{t('dash:integrations.economyNote')}</span>
        </div>

        {/* Two obvious entry paths — remote or local. */}
        {!draft && (
          <div className="integration-start">
            <button className="integration-start-card" onClick={() => startBlank('http')}>
              <span className="integration-start-icon">
                <Globe size={18} />
              </span>
              <span className="integration-start-text">
                <strong>{t('dash:integrations.addRemote')}</strong>
                <span>{t('dash:integrations.addRemoteHint')}</span>
              </span>
              <ChevronRight size={15} />
            </button>
            <button className="integration-start-card" onClick={() => startBlank('stdio')}>
              <span className="integration-start-icon">
                <Terminal size={18} />
              </span>
              <span className="integration-start-text">
                <strong>{t('dash:integrations.addLocal')}</strong>
                <span>{t('dash:integrations.addLocalHint')}</span>
              </span>
              <ChevronRight size={15} />
            </button>
          </div>
        )}

        {loading && (
          <div className="empty">
            <Loader2 size={18} className="spin" />
          </div>
        )}

        {!loading && servers.length === 0 && !draft && presets.length > 0 && (
          <div className="integrations-presets-block">
            <span className="hint">{t('dash:integrations.presets')}</span>
            <div className="integrations-presets">
              {presets.map((preset) => (
                <button key={preset.name} className="integration-preset" onClick={() => startPreset(preset)}>
                  <strong>{preset.label}</strong>
                  <span>{preset.description}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <ul className="integrations-list">
          {servers.map((server) => (
            <li key={server.id} className="integration-card" data-status={server.status}>
              <div className="integration-main">
                <span className="integration-name">
                  {server.name}
                  <span className="chip">{server.transport === 'http' ? 'HTTP' : 'stdio'}</span>
                  <span
                    className={`chip ${
                      server.status === 'ready' ? 'success' : server.status === 'error' ? 'danger' : ''
                    }`}
                  >
                    {server.status === 'ready' && <Check size={10} />}
                    {server.status === 'error' && <AlertTriangle size={10} />}
                    {t(`dash:integrations.status.${server.status}`)}
                  </span>
                  {server.autoload && <span className="chip accent">{t('dash:integrations.autoload')}</span>}
                </span>
                <span className="hint integration-endpoint">
                  {server.transport === 'http' ? server.url : [server.command, ...(server.args || [])].join(' ')}
                </span>
                {server.allow_tools.length > 0 && (
                  <span className="hint">
                    {t('dash:integrations.allowlist', { n: server.allow_tools.length })}:{' '}
                    {server.allow_tools.join(', ')}
                  </span>
                )}
                {server.error && <span className="integration-error">{server.error}</span>}
                {testResult?.id === server.id && (
                  <span className="integration-test-ok">
                    <Check size={11} /> {t('dash:integrations.testOk', { n: testResult.tools.length })}:{' '}
                    {testResult.tools.slice(0, 8).join(', ')}
                    {testResult.tools.length > 8 ? '…' : ''}
                  </span>
                )}
              </div>
              <div className="integration-actions">
                <label className="switch">
                  <input
                    type="checkbox"
                    checked={server.enabled}
                    onChange={(event) => void toggle(server.id, event.target.checked)}
                    aria-label={t('dash:integrations.enabled')}
                  />
                  <span />
                </label>
                <button
                  className="btn sm"
                  disabled={busy === server.id || !server.enabled}
                  onClick={() => void test(server.id)}
                >
                  {busy === server.id ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />}
                  {t('dash:integrations.connect')}
                </button>
                <button
                  className="btn sm ghost"
                  onClick={() => void disconnect(server.id)}
                  title={t('dash:integrations.disconnect')}
                >
                  <Unplug size={12} />
                </button>
                <button className="btn sm ghost" onClick={() => edit(server)}>
                  {t('common:action.edit')}
                </button>
                <button className="btn sm danger" onClick={() => void remove(server.id)}>
                  <Trash2 size={12} />
                </button>
              </div>
            </li>
          ))}
        </ul>

        {error && (
          <p className="settings-inline-error" role="alert">
            <AlertTriangle size={13} /> {error}
          </p>
        )}
      </Section>

      {draft && (
        <Section
          title={draft.id ? t('dash:integrations.edit') : t('dash:integrations.add')}
          hint={draft.transport === 'http' ? t('dash:integrations.remoteFormHint') : t('dash:integrations.localFormHint')}
        >
          <div className="field">
            <label>{t('dash:integrations.name')}</label>
            <input
              className="input"
              autoFocus
              value={draft.name}
              placeholder="github, filesystem, notion…"
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            />
          </div>

          <div className="field">
            <label>{t('dash:integrations.transport')}</label>
            <div className="segmented">
              <button
                className={`segmented-item ${draft.transport === 'http' ? 'active' : ''}`}
                onClick={() => setDraft({ ...draft, transport: 'http' })}
              >
                <Globe size={12} /> {t('dash:integrations.remote')}
              </button>
              <button
                className={`segmented-item ${draft.transport === 'stdio' ? 'active' : ''}`}
                onClick={() => setDraft({ ...draft, transport: 'stdio' })}
              >
                <Terminal size={12} /> {t('dash:integrations.local')}
              </button>
            </div>
          </div>

          {draft.transport === 'http' ? (
            <>
              <div className="field">
                <label>{t('dash:integrations.url')}</label>
                <input
                  className="input"
                  value={draft.url}
                  placeholder="https://server.example.com/mcp"
                  onChange={(event) => setDraft({ ...draft, url: event.target.value })}
                />
              </div>
              <div className="field">
                <label>{t('dash:integrations.authHeader')}</label>
                <input
                  className="input"
                  type="password"
                  value={draft.header}
                  placeholder="Bearer sk-…"
                  onChange={(event) => setDraft({ ...draft, header: event.target.value })}
                />
                <span className="hint">{t('dash:integrations.authHeaderHint')}</span>
              </div>
            </>
          ) : (
            <>
              <div className="field">
                <label>{t('dash:integrations.command')}</label>
                <input
                  className="input"
                  value={draft.command}
                  placeholder="npx"
                  onChange={(event) => setDraft({ ...draft, command: event.target.value })}
                />
              </div>
              <div className="field">
                <label>{t('dash:integrations.args')}</label>
                <input
                  className="input"
                  value={draft.args}
                  placeholder="-y @modelcontextprotocol/server-filesystem /Users/you"
                  onChange={(event) => setDraft({ ...draft, args: event.target.value })}
                />
                <span className="hint">{t('dash:integrations.argsHint')}</span>
              </div>
            </>
          )}

          <div className="field">
            <label>{t('dash:integrations.allowTools')}</label>
            <input
              className="input"
              value={draft.allow_tools}
              placeholder="search, read_file, create_issue"
              onChange={(event) => setDraft({ ...draft, allow_tools: event.target.value })}
            />
            <span className="hint">{t('dash:integrations.allowToolsHint')}</span>
          </div>

          <details className="integration-advanced">
            <summary>{t('dash:integrations.advanced')}</summary>
            <div className="field">
              <label>{t('dash:integrations.env')}</label>
              <textarea
                className="textarea"
                rows={3}
                value={draft.env}
                placeholder='{"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_…"}'
                onChange={(event) => setDraft({ ...draft, env: event.target.value })}
              />
              <span className="hint">{t('dash:integrations.envHint')}</span>
            </div>
            <label className="row integrations-check">
              <input
                type="checkbox"
                checked={draft.autoload}
                onChange={(event) => setDraft({ ...draft, autoload: event.target.checked })}
              />
              <span>{t('dash:integrations.autoloadHint')}</span>
            </label>
          </details>

          <div className="row settings-actions">
            <button className="btn primary" disabled={busy === 'save'} onClick={() => void save(true)}>
              {busy === 'save' ? <Loader2 size={14} className="spin" /> : <Plug size={14} />}
              {t('dash:integrations.saveConnect')}
            </button>
            <button className="btn" disabled={busy === 'save'} onClick={() => void save(false)}>
              {t('dash:integrations.saveOnly')}
            </button>
            <button className="btn ghost" onClick={() => setDraft(null)}>
              {t('common:action.cancel')}
            </button>
          </div>
        </Section>
      )}
    </div>
  )
}
