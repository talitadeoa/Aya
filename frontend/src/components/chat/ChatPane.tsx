// Chat pane: persisted history + live run streaming + composer + voice mode.
// Everything reads from the store; sending goes through `sendChat` (WS), so the
// same conversation is shared with mobile, Telegram and the terminal.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  ArrowDown,
  Check,
  ChevronDown,
  Copy,
  Heart,
  ListChecks,
  Loader2,
  Play,
  Send,
  Sparkles,
  Square,
  Wrench,
} from 'lucide-react'
import { api } from '../../lib/api'
import type { Effort, LiveRun, Message } from '../../lib/types'
import { useI18n } from '../../i18n'
import { useApp } from '../../store/app'
import { Markdown } from './Markdown'
import { VoiceMode } from './VoiceMode'
import './ChatPane.css'

const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh']
/** Focus target meaning "latest message" — a session-title search hit. */
export const BOTTOM_TARGET = '__bottom__'

export function ChatPane() {
  const { t, lang } = useI18n()
  const reduceMotion = useReducedMotion()
  const activeSessionId = useApp((s) => s.activeSessionId)
  const sessions = useApp((s) => s.sessions)
  const messagesMap = useApp((s) => s.messages)
  const liveRuns = useApp((s) => s.liveRuns)
  const projects = useApp((s) => s.projects)
  const settings = useApp((s) => s.settings)
  const sendChat = useApp((s) => s.sendChat)
  const stopRun = useApp((s) => s.stopRun)
  const selectSession = useApp((s) => s.selectSession)
  const focusMessageId = useApp((s) => s.focusMessageId)
  const setFocusMessage = useApp((s) => s.setFocusMessage)

  // Draft, effort and target project live in the store: the shell remounts the
  // chat when the layout changes (split/single/mobile), so component state here
  // would silently drop whatever the user had typed.
  const draft = useApp((s) => s.chatDraft)
  const setDraft = useApp((s) => s.setChatDraft)
  const [effort, setEffort] = useState<Effort>((settings?.default_effort as Effort) || 'medium')
  const [projectId, setProjectId] = useState<string | null>(null)
  const [effortOpen, setEffortOpen] = useState(false)
  const [projectOpen, setProjectOpen] = useState(false)
  const [pinned, setPinned] = useState(true)
  const [translations, setTranslations] = useState<Record<string, string>>({})
  const [translating, setTranslating] = useState<string | null>(null)
  // Declarative so a re-render never wipes the highlight mid-animation.
  const [flashId, setFlashId] = useState<string | null>(null)

  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const voiceWaiterRef = useRef<((text: string) => void) | null>(null)
  const effortRef = useRef<HTMLDivElement>(null)
  const projectRef = useRef<HTMLDivElement>(null)

  // Composer menus close on any pointer press outside them (mouse and touch).
  // Clicking an option inside still selects it — this only handles "outside".
  useEffect(() => {
    if (!effortOpen && !projectOpen) return
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (!effortRef.current?.contains(target)) setEffortOpen(false)
      if (!projectRef.current?.contains(target)) setProjectOpen(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [effortOpen, projectOpen])

  const session = sessions.find((entry) => entry.id === activeSessionId) ?? null
  const messages = activeSessionId ? messagesMap[activeSessionId] || [] : []
  const sessionRuns = useMemo(
    () =>
      Object.values(liveRuns)
        .filter((run) => run.sessionId === activeSessionId && (run.kind === 'chat' || run.kind === 'claude'))
        .sort((a, b) => a.startedAt - b.startedAt),
    [liveRuns, activeSessionId],
  )
  const streaming = sessionRuns.find((run) => isLive(run.state)) ?? null
  const activeProject = projects.find((p) => p.id === (projectId || session?.project_id))

  // ---------------------------------------------------------------- scroll

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'smooth') => {
    bottomRef.current?.scrollIntoView({ behavior, block: 'end' })
  }, [])

  useEffect(() => {
    // Landing on a searched message owns the scroll; don't snap back to bottom.
    if (pinned && !focusMessageId) scrollToBottom('auto')
  }, [messages.length, streaming?.text.length, pinned, focusMessageId, scrollToBottom])

  // Open the conversation at a message found in search (flash + scroll).
  // Retries across frames: the target's session loads on a later render, and
  // the message list (and the pane's entrance animation) can move the scroll
  // afterwards. Keep landing until the position stays put, then stop.
  useEffect(() => {
    if (!focusMessageId) return
    setPinned(false)
    const toBottom = focusMessageId === BOTTOM_TARGET
    let attempts = 0
    let timer = 0
    const place = () => {
      const container = scrollRef.current
      if (!container) return false
      const composer = container.parentElement?.querySelector<HTMLElement>('.chat-composer-wrap')
      const strip = container.clientHeight - (composer?.offsetHeight ?? 0)
      const containerTop = container.getBoundingClientRect().top
      // Title hit: aim at the latest message (the conversation's own end).
      const element = toBottom
        ? container.querySelector<HTMLElement>('.chat-thread .msg:last-of-type')
        : document.getElementById(`msg-${focusMessageId}`)
      if (!element || !container.contains(element)) return false
      const rect = element.getBoundingClientRect()
      const elementTop = rect.top - containerTop
      const taller = rect.height > strip * 0.8
      const outOfView = elementTop < 8 || elementTop + rect.height > strip
      // A message taller than the strip shows its beginning; a short one is
      // centred in the strip (not the container: the composer floats over it).
      // Opening "at the latest message" means its end, however tall it is.
      let delta = 0
      if (toBottom) delta = elementTop + rect.height - strip + 12
      else if (taller) delta = outOfView ? elementTop - 16 : 0
      else if (outOfView) delta = elementTop - strip / 2 + rect.height / 2
      if (delta !== 0) container.scrollTop += delta
      return true
    }
    let lastTop: number | null = null
    let stable = 0
    let ticks = 0
    const placeUntilStable = () => {
      if (!place()) {
        if (++attempts < 90) timer = window.setTimeout(placeUntilStable, 16)
        else setFocusMessage(null)
        return
      }
      const position = scrollRef.current?.scrollTop ?? 0
      stable = lastTop !== null && Math.abs(position - lastTop) < 1 ? stable + 1 : 0
      lastTop = position
      if (stable >= 4 || ++ticks > 60) {
        setPinned(false)
        if (!toBottom) setFlashId(focusMessageId)
        setFocusMessage(null)
        return
      }
      timer = window.setTimeout(placeUntilStable, 16)
    }
    placeUntilStable()
    return () => window.clearTimeout(timer)
  }, [focusMessageId, messages, setFocusMessage])

  useEffect(() => {
    if (!flashId) return
    const timer = window.setTimeout(() => setFlashId(null), 1700)
    return () => window.clearTimeout(timer)
  }, [flashId])

  const onScroll = () => {
    const el = scrollRef.current
    if (!el) return
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight
    setPinned(distance < 80)
  }

  // ---------------------------------------------------------------- composer

  const autoGrow = () => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  }

  useEffect(autoGrow, [draft])

  const send = useCallback(
    async (text?: string) => {
      const value = (text ?? draft).trim()
      if (!value || streaming) return null
      setDraft('')
      setPinned(true)
      const pending = await sendChat(value, { effort, projectId })
      window.setTimeout(() => scrollToBottom('smooth'), 60)
      return pending
    },
    [draft, streaming, sendChat, effort, projectId, scrollToBottom],
  )

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && streaming) {
        void stopRun(streaming.runId)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [streaming, stopRun])

  // Voice: resolve the spoken utterance with the assistant reply text.
  // The reply belongs to the run this utterance started — pinning to "the
  // newest live run" could read a stale run that just finished, or a run from
  // another conversation. Wait for a run on this session created after the
  // send, then follow it to its end.
  const voiceSend = useCallback(
    async (text: string): Promise<string | null> => {
      const sessionId = useApp.getState().activeSessionId
      const sentAt = Date.now()
      const pending = await send(text)
      if (!pending) return null
      return new Promise<string | null>((resolve) => {
        const started = Date.now()
        let matched: string | null = null
        const poll = () => {
          const state = useApp.getState()
          const runs = Object.values(state.liveRuns).filter(
            (run) => run.kind === 'chat' && (!sessionId || run.sessionId === sessionId),
          )
          // The first run that appears after the send is this turn's; keep
          // following exactly that one (by id) until it finishes.
          const run = matched
            ? runs.find((candidate) => candidate.runId === matched)
            : runs
                .filter((candidate) => candidate.startedAt >= sentAt)
                .sort((a, b) => b.startedAt - a.startedAt)[0]
          if (run && !matched) matched = run.runId
          if (run && !isLive(run.state)) {
            resolve(run.text || null)
            return
          }
          if (!run && matched) {
            // Swept from liveRuns right after completing: read the persisted turn.
            const current = useApp.getState()
            const list = sessionId ? current.messages[sessionId] || [] : []
            const last = [...list].reverse().find((m) => m.role === 'assistant')
            resolve(last?.content ?? null)
            return
          }
          if (Date.now() - started > 180000) {
            resolve(null)
            return
          }
          window.setTimeout(poll, 350)
        }
        window.setTimeout(poll, 350)
      })
    },
    [send],
  )

  const interruptVoice = useCallback(() => {
    const current = Object.values(liveRuns).filter((r) => isLive(r.state)).sort((a, b) => b.startedAt - a.startedAt)[0]
    if (current) void stopRun(current.runId)
  }, [liveRuns, stopRun])

  // ---------------------------------------------------------------- render

  const userName = settings?.user_name && settings.user_name !== 'there' ? settings.user_name : ''
  const suggestions = [
    t('chat:empty.suggest1'),
    t('chat:empty.suggest2'),
    t('chat:empty.suggest3'),
    t('chat:empty.suggest4'),
  ]

  return (
    <div className="chat">
      <div className="chat-scroll scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="chat-thread">
          {messages.length === 0 && !streaming && (
            <div className="chat-empty">
              <div className="chat-empty-mark">
                <Sparkles size={22} />
              </div>
              <h2 className="display">{t('chat:empty.title', { name: userName || '…' })}</h2>
              <p>{t('chat:empty.subtitle')}</p>
              <div className="chat-suggestions">
                {suggestions.map((suggestion) => (
                  <button key={suggestion} className="chat-suggestion" onClick={() => void send(suggestion)}>
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((message) => (
            <MessageBubble
              key={message.id}
              message={message}
              translation={translations[message.id]}
              translating={translating === message.id}
              onTranslate={async () => {
                if (translations[message.id]) {
                  setTranslations((current) => {
                    const next = { ...current }
                    delete next[message.id]
                    return next
                  })
                  return
                }
                setTranslating(message.id)
                try {
                  const target = lang === (message.lang || 'pt') ? (lang === 'en' ? 'es' : 'en') : lang
                  const result = await api.translate(message.content, target)
                  setTranslations((current) => ({ ...current, [message.id]: result.translation }))
                } catch {
                  /* surfaced by the button resetting */
                } finally {
                  setTranslating(null)
                }
              }}
              hasTranslation={Boolean(translations[message.id])}
              flash={flashId === message.id}
            />
          ))}

          {sessionRuns
            .filter((run) => isLive(run.state))
            .map((run) => (
              <LiveRunBubble key={run.runId} run={run} reducedMotion={Boolean(reduceMotion)} />
            ))}

          <div ref={bottomRef} />
        </div>
      </div>

      {!pinned && (
        <button className="chat-scroll-pill" onClick={() => scrollToBottom()}>
          <ArrowDown size={14} /> {t('chat:empty.subtitle') ? '' : ''}
        </button>
      )}

      <div className="chat-composer-wrap">
        <div className="chat-composer" data-busy={Boolean(streaming) || undefined}>
          <textarea
            ref={textareaRef}
            className="chat-input"
            rows={1}
            value={draft}
            placeholder={
              activeProject
                ? t('chat:placeholder.project', { project: activeProject.name })
                : t('chat:placeholder')
            }
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                void send()
              }
            }}
            aria-label={t('chat:placeholder')}
          />
          <div className="chat-composer-row">
            <div className="chat-composer-left">
              <div className="menu-wrap">
                <button
                  className="composer-chip"
                  onClick={() => {
                    setEffortOpen((v) => !v)
                    setProjectOpen(false)
                  }}
                >
                  <Sparkles size={12} />
                  {t(`common:effort.${effort}`)}
                  <ChevronDown size={11} />
                </button>
                {effortOpen && (
                  <div className="menu up">
                    {EFFORTS.map((level) => (
                      <button
                        key={level}
                        className={`menu-option ${level === effort ? 'active' : ''}`}
                        onClick={() => {
                          setEffort(level)
                          setEffortOpen(false)
                        }}
                      >
                        <span className="grow">{t(`common:effort.${level}`)}</span>
                        <span className="hint">{t(`common:effort.${level}.hint`)}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div className="menu-wrap">
                <button
                  className="composer-chip"
                  onClick={() => {
                    setProjectOpen((v) => !v)
                    setEffortOpen(false)
                  }}
                >
                  {activeProject ? activeProject.name : t('chat:project.none')}
                  <ChevronDown size={11} />
                </button>
                {projectOpen && (
                  <div className="menu up">
                    <button
                      className={`menu-option ${!projectId ? 'active' : ''}`}
                      onClick={() => {
                        setProjectId(null)
                        setProjectOpen(false)
                      }}
                    >
                      {t('chat:project.none')}
                    </button>
                    {projects.map((project) => (
                      <button
                        key={project.id}
                        className={`menu-option ${project.id === projectId ? 'active' : ''}`}
                        onClick={() => {
                          setProjectId(project.id)
                          setProjectOpen(false)
                        }}
                      >
                        {project.name}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
            <div className="chat-composer-right">
              <VoiceMode onUtterance={voiceSend} onInterrupt={interruptVoice} />
              {streaming ? (
                <button className="chat-send stop" onClick={() => void stopRun(streaming.runId)} title={t('chat:stop')}>
                  <Square size={14} fill="currentColor" />
                </button>
              ) : (
                <button className="chat-send" disabled={!draft.trim()} onClick={() => void send()} title={t('chat:send')}>
                  <Send size={15} />
                </button>
              )}
            </div>
          </div>
        </div>
        <div className="chat-meta">
          <span>{t('chat:effort.label')}: {t(`common:effort.${effort}`)}</span>
          {session && (
            <button className="chat-meta-link" onClick={() => void selectSession(session.id)}>
              {session.title}
            </button>
          )}
        </div>
      </div>
      {/* keep TS from flagging the unused imperative helper */}
      <span hidden ref={() => voiceWaiterRef.current} />
    </div>
  )
}

function isLive(state: LiveRun['state']) {
  return state !== 'completed' && state !== 'failed' && state !== 'cancelled'
}

function MessageBubble({
  message,
  translation,
  translating,
  onTranslate,
  hasTranslation,
  flash = false,
}: {
  message: Message
  translation?: string
  translating: boolean
  onTranslate: () => Promise<void>
  hasTranslation: boolean
  flash?: boolean
}) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const isUser = message.role === 'user'
  const meta = message.meta as { model?: string; tools?: string[]; steps?: number }
  const toolCount = meta.tools?.length || 0

  return (
    <article
      id={`msg-${message.id}`}
      className={`msg ${isUser ? 'user' : 'aya'}${flash ? ' msg-flash' : ''}`}
    >
      {!isUser && <div className="msg-avatar"><Sparkles size={13} /></div>}
      <div className="msg-content">
        <div className="msg-body">
          {isUser ? <p className="msg-user-text">{message.content}</p> : <Markdown content={message.content} />}
          {translation && (
            <div className="msg-translation">
              <Markdown content={translation} />
            </div>
          )}
        </div>
        {!isUser && (
          <div className="msg-actions">
            {meta.model && <span className="msg-tag">{meta.model}</span>}
            {message.run_id && meta.steps ? <span className="msg-tag">{meta.steps} passos</span> : null}
            {toolCount > 0 && (
              <span className="msg-tag">
                <Wrench size={10} /> {toolCount}
              </span>
            )}
            <button
              className="msg-action"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(message.content)
                  setCopied(true)
                  window.setTimeout(() => setCopied(false), 1200)
                } catch {
                  /* clipboard blocked */
                }
              }}
              title={t('chat:copy')}
            >
              {copied ? <Check size={12} /> : <Copy size={12} />}
            </button>
            <button className="msg-action" onClick={() => void onTranslate()} disabled={translating} title={t('chat:translate')}>
              {translating ? <Loader2 size={12} className="spin" /> : <Heart size={12} />}
              <span>{hasTranslation ? t('chat:showTranslation') : t('chat:translate')}</span>
            </button>
          </div>
        )}
      </div>
    </article>
  )
}

function LiveRunBubble({ run, reducedMotion }: { run: LiveRun; reducedMotion: boolean }) {
  const { t } = useI18n()
  const resumeRun = useApp((s) => s.resumeRun)
  const [showThinking, setShowThinking] = useState(false)
  const plan = run.plan
  const stateLabel = run.error
    ? t('common:status.error')
    : run.state === 'planning'
      ? t('common:effort.high.hint')
      : run.state === 'validating'
        ? t('common:effort.high.hint')
        : t('chat:thinking')

  return (
    <article className="msg aya live">
      <div className="msg-avatar">
        <Sparkles size={13} className={reducedMotion ? '' : 'breathe'} />
      </div>
      <div className="msg-content">
        {run.tools.length > 0 && (
          <div className="run-tools">
            {run.tools.map((tool) => (
              <span key={tool.id} className={`run-tool ${tool.status}`}>
                {tool.status === 'running' ? (
                  <Loader2 size={10} className="spin" />
                ) : tool.status === 'ok' ? (
                  <Check size={10} />
                ) : (
                  '✕'
                )}
                {tool.tool}
              </span>
            ))}
          </div>
        )}
        {plan && (
          <div className="run-plan">
            <div className="run-plan-head">
              <ListChecks size={13} />
              <span>{t('chat:plan')}</span>
              {plan.summary && <span className="hint">{plan.summary}</span>}
            </div>
            <ul>
              {plan.steps.map((step, index) => (
                <motion.li
                  key={`${step.title}-${index}`}
                  initial={reducedMotion ? false : { opacity: 0, x: -6 }}
                  animate={{ opacity: 1, x: 0 }}
                  className={step.status}
                >
                  {step.status === 'done' ? (
                    <Check size={11} />
                  ) : step.status === 'running' ? (
                    <Loader2 size={11} className="spin" />
                  ) : (
                    <span className="plan-dot" />
                  )}
                  {step.title}
                </motion.li>
              ))}
            </ul>
          </div>
        )}
        {run.thinking && (
          <div className="run-thinking">
            <button onClick={() => setShowThinking((v) => !v)} className="run-thinking-toggle">
              {t('chat:thinking')} <ChevronDown size={11} className={showThinking ? 'flip' : ''} />
            </button>
            <AnimatePresence>
              {showThinking && (
                <motion.pre
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  className="run-thinking-body"
                >
                  {run.thinking}
                </motion.pre>
              )}
            </AnimatePresence>
          </div>
        )}
        {run.text ? (
          <div className="msg-body">
            <Markdown content={run.text} />
            <span className="stream-cursor" />
          </div>
        ) : (
          !run.thinking &&
          !plan && (
            <div className="run-waiting">
              <span className="typing"><i /><i /><i /></span>
              <span>{stateLabel}</span>
            </div>
          )
        )}
        {run.error && <p className="run-error">{run.error}</p>}
        {run.state === 'interrupted' && (
          <button
            type="button"
            className="run-resume"
            onClick={() => void resumeRun(run.runId)}
          >
            <Play size={11} />
            <span>{t('chat:resume')}</span>
          </button>
        )}
      </div>
    </article>
  )
}
