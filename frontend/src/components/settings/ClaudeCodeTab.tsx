// Claude Code tab: the machines Aya can drive headlessly with `claude -p`.
//
// Hosts are installation state (settings key `claude_hosts`), so the list here
// is the source of truth for the agent too: Aya reads the same hosts through
// `claude_list_hosts` / `claude_run`. The form exposes only what actually
// controls a run: transport (this Mac / SSH alias), working directory,
// permission mode, tool allow-list, model, effort, budget and timeout.

import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Check, Loader2, Plus, Terminal, Trash2 } from 'lucide-react'
import { useI18n } from '../../i18n'
import type { ClaudeHost } from '../../lib/types'
import { Section } from './SettingsPanel'

interface HostsPayload {
  hosts: ClaudeHost[]
  busy: string[]
  cli_available: boolean
  modes: string[]
}

interface Draft {
  id?: string
  name: string
  transport: 'local' | 'ssh'
  ssh_alias: string
  cwd: string
  claude_bin: string
  permission_mode: string
  allowed_tools: string
  model: string
  effort: string
  max_budget_usd: string
  timeout_s: string
}

const EMPTY: Draft = {
  name: '',
  transport: 'local',
  ssh_alias: '',
  cwd: '',
  claude_bin: 'claude',
  permission_mode: 'plan',
  allowed_tools: '',
  model: '',
  effort: '',
  max_budget_usd: '',
  timeout_s: '1800',
}

export function ClaudeCodeTab() {
  const { t } = useI18n()
  const [payload, setPayload] = useState<HostsPayload | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [check, setCheck] = useState<Record<string, { ok: boolean; detail: string }>>({})
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    try {
      const res = await fetch('/api/claude/hosts')
      if (!res.ok) throw new Error(await res.text())
      setPayload((await res.json()) as HostsPayload)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
    const id = window.setInterval(() => void load(), 5000)
    return () => window.clearInterval(id)
  }, [load])

  function edit(host: ClaudeHost) {
    setDraft({
      id: host.id,
      name: host.name,
      transport: host.transport,
      ssh_alias: host.ssh_alias || '',
      cwd: host.cwd || '',
      claude_bin: host.claude_bin || 'claude',
      permission_mode: host.permission_mode,
      allowed_tools: (host.allowed_tools || []).join(', '),
      model: host.model || '',
      effort: host.effort || '',
      max_budget_usd: host.max_budget_usd ? String(host.max_budget_usd) : '',
      timeout_s: String(host.timeout_s || 1800),
    })
  }

  async function save() {
    if (!draft) return
    setError(null)
    if (!draft.name.trim()) return setError(t('dash:claude.nameRequired'))
    if (draft.transport === 'ssh' && !draft.ssh_alias.trim()) {
      return setError(t('dash:claude.aliasRequired'))
    }
    setBusy('save')
    try {
      const res = await fetch('/api/claude/hosts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: draft.id,
          name: draft.name.trim(),
          transport: draft.transport,
          ssh_alias: draft.ssh_alias.trim(),
          cwd: draft.cwd.trim(),
          claude_bin: draft.claude_bin.trim() || 'claude',
          permission_mode: draft.permission_mode,
          allowed_tools: draft.allowed_tools.split(/[,\s]+/).filter(Boolean),
          model: draft.model.trim(),
          effort: draft.effort,
          max_budget_usd: draft.max_budget_usd ? Number(draft.max_budget_usd) : 0,
          timeout_s: draft.timeout_s ? Number(draft.timeout_s) : 1800,
          enabled: true,
        }),
      })
      if (!res.ok) throw new Error(await res.text())
      setDraft(null)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(null)
    }
  }

  async function remove(id: string) {
    if (!confirm(t('dash:claude.removeConfirm'))) return
    const res = await fetch(`/api/claude/hosts/${id}`, { method: 'DELETE' })
    if (!res.ok) setError(await res.text())
    await load()
  }

  async function probe(id: string) {
    setBusy(id)
    setError(null)
    try {
      const res = await fetch(`/api/claude/hosts/${id}/check`, { method: 'POST' })
      const body = (await res.json()) as { ok: boolean; version?: string; error?: string }
      setCheck((prev) => ({
        ...prev,
        [id]: { ok: body.ok, detail: body.version || body.error || '' },
      }))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(null)
    }
  }

  const hosts = payload?.hosts || []
  const busyHosts = new Set(payload?.busy || [])
  const modes = payload?.modes || ['plan']

  return (
    <div className="claude-tab">
      <Section title={t('dash:claude.title')} hint={t('dash:claude.hint')}>
        {payload && (
          <div className={`integrations-econ-note${payload.cli_available ? '' : ' warn'}`}>
            {payload.cli_available ? <Terminal size={14} /> : <AlertTriangle size={14} />}
            <span>{payload.cli_available ? t('dash:claude.cliOk') : t('dash:claude.cliMissing')}</span>
          </div>
        )}

        {loading && !payload && (
          <div className="empty">
            <Loader2 size={18} className="spin" />
          </div>
        )}

        {!draft && (
          <div className="integration-start">
            <button className="integration-start-card" onClick={() => setDraft({ ...EMPTY, transport: 'local' })}>
              <span className="integration-start-icon">
                <Terminal size={18} />
              </span>
              <span className="integration-start-text">
                <strong>{t('dash:claude.addLocal')}</strong>
                <span>{t('dash:claude.addLocalHint')}</span>
              </span>
            </button>
            <button className="integration-start-card" onClick={() => setDraft({ ...EMPTY, transport: 'ssh' })}>
              <span className="integration-start-icon">
                <Plus size={18} />
              </span>
              <span className="integration-start-text">
                <strong>{t('dash:claude.addRemote')}</strong>
                <span>{t('dash:claude.addRemoteHint')}</span>
              </span>
            </button>
          </div>
        )}

        {draft && (
          <form
            className="integration-form"
            onSubmit={(event) => {
              event.preventDefault()
              void save()
            }}
          >
            <div className="field">
              <label>{t('dash:claude.name')}</label>
              <input
                className="input"
                autoFocus
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                placeholder="Este Mac"
              />
            </div>

            <div className="field">
              <label>{t('dash:claude.transport')}</label>
              <div className="segmented">
                <button
                  type="button"
                  className={`segmented-item ${draft.transport === 'local' ? 'active' : ''}`}
                  onClick={() => setDraft({ ...draft, transport: 'local' })}
                >
                  <Terminal size={12} /> {t('dash:claude.transport.local')}
                </button>
                <button
                  type="button"
                  className={`segmented-item ${draft.transport === 'ssh' ? 'active' : ''}`}
                  onClick={() => setDraft({ ...draft, transport: 'ssh' })}
                >
                  <Plus size={12} /> {t('dash:claude.transport.ssh')}
                </button>
              </div>
            </div>

            {draft.transport === 'ssh' && (
              <div className="field">
                <label>{t('dash:claude.alias')}</label>
                <input
                  className="input"
                  value={draft.ssh_alias}
                  onChange={(e) => setDraft({ ...draft, ssh_alias: e.target.value })}
                  placeholder="gaia"
                />
                <span className="hint">{t('dash:claude.aliasHint')}</span>
              </div>
            )}

            <div className="field">
              <label>{t('dash:claude.cwd')}</label>
              <input
                className="input"
                value={draft.cwd}
                onChange={(e) => setDraft({ ...draft, cwd: e.target.value })}
                placeholder="~/projects/app"
              />
            </div>

            <div className="field">
              <label>{t('dash:claude.permissionMode')}</label>
              <select
                className="input"
                value={draft.permission_mode}
                onChange={(e) => setDraft({ ...draft, permission_mode: e.target.value })}
              >
                {modes.map((mode) => (
                  <option key={mode} value={mode}>
                    {mode}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label>{t('dash:claude.allowedTools')}</label>
              <input
                className="input"
                value={draft.allowed_tools}
                onChange={(e) => setDraft({ ...draft, allowed_tools: e.target.value })}
                placeholder="Read, Edit, Bash(git *)"
              />
              <span className="hint">{t('dash:claude.allowedToolsHint')}</span>
            </div>

            <div className="field">
              <label>{t('dash:claude.model')}</label>
              <input
                className="input"
                value={draft.model}
                onChange={(e) => setDraft({ ...draft, model: e.target.value })}
                placeholder="sonnet"
              />
            </div>

            <div className="field">
              <label>{t('dash:claude.effort')}</label>
              <select
                className="input"
                value={draft.effort}
                onChange={(e) => setDraft({ ...draft, effort: e.target.value })}
              >
                <option value="">{t('dash:claude.effortDefault')}</option>
                {['low', 'medium', 'high', 'xhigh', 'max'].map((level) => (
                  <option key={level} value={level}>
                    {level}
                  </option>
                ))}
              </select>
            </div>

            <details className="integration-advanced">
              <summary>{t('dash:claude.advanced')}</summary>
              <div className="field">
                <label>{t('dash:claude.budget')}</label>
                <input
                  className="input"
                  type="number"
                  min="0"
                  step="0.5"
                  value={draft.max_budget_usd}
                  onChange={(e) => setDraft({ ...draft, max_budget_usd: e.target.value })}
                  placeholder="0"
                />
              </div>
              <div className="field">
                <label>{t('dash:claude.timeout')}</label>
                <input
                  className="input"
                  type="number"
                  min="30"
                  step="30"
                  value={draft.timeout_s}
                  onChange={(e) => setDraft({ ...draft, timeout_s: e.target.value })}
                />
              </div>
              <div className="field">
                <label>{t('dash:claude.bin')}</label>
                <input
                  className="input"
                  value={draft.claude_bin}
                  onChange={(e) => setDraft({ ...draft, claude_bin: e.target.value })}
                  placeholder="claude"
                />
              </div>
            </details>

            {error && <span className="settings-inline-error" role="alert">{error}</span>}

            <div className="integration-form-actions">
              <button type="button" className="btn ghost" onClick={() => setDraft(null)}>
                {t('common:action.cancel')}
              </button>
              <button type="submit" className="btn primary" disabled={busy === 'save'}>
                {busy === 'save' ? <Loader2 size={14} className="spin" /> : null}
                {t('dash:claude.save')}
              </button>
            </div>
          </form>
        )}

        {error && !draft && <span className="settings-inline-error" role="alert">{error}</span>}

        <ul className="integrations-list">
          {hosts.map((host) => {
            const verdict = check[host.id]
            return (
              <li key={host.id} className="integration-card" data-status={verdict ? (verdict.ok ? 'ready' : 'error') : undefined}>
                <div className="integration-main">
                  <span className="integration-name">
                    {host.name}
                    <span className="chip">{host.transport === 'ssh' ? host.ssh_alias : 'local'}</span>
                    {host.id === 'local' && <span className="chip accent">{t('dash:claude.builtIn')}</span>}
                    {busyHosts.has(host.id) && (
                      <span className="chip success">
                        <Loader2 size={10} className="spin" /> {t('dash:claude.running')}
                      </span>
                    )}
                    {verdict && (
                      <span className={`chip ${verdict.ok ? 'success' : 'danger'}`}>
                        {verdict.ok ? <Check size={10} /> : <AlertTriangle size={10} />}
                        {verdict.detail.slice(0, 60)}
                      </span>
                    )}
                  </span>
                  <span className="hint integration-endpoint">
                    {host.cwd || '~'} · {host.permission_mode}
                    {host.model ? ` · ${host.model}` : ''}
                    {host.effort ? ` · ${host.effort}` : ''}
                    {host.max_budget_usd ? ` · $${host.max_budget_usd}` : ''}
                  </span>
                  {host.allowed_tools.length > 0 && (
                    <span className="hint">{host.allowed_tools.join(', ')}</span>
                  )}
                </div>
                <div className="integration-actions">
                  <button className="btn ghost sm" onClick={() => void probe(host.id)} disabled={busy === host.id}>
                    {busy === host.id ? <Loader2 size={13} className="spin" /> : <Terminal size={13} />}
                    {t('dash:claude.test')}
                  </button>
                  <button className="btn ghost sm" onClick={() => edit(host)}>
                    {t('dash:claude.edit')}
                  </button>
                  {host.id !== 'local' && (
                    <button className="btn ghost sm danger" onClick={() => void remove(host.id)}>
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>

        <p className="hint">{t('dash:claude.remoteNote')}</p>
      </Section>
    </div>
  )
}
