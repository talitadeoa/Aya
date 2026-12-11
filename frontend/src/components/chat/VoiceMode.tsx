// Voice mode. Records with MediaRecorder, splits utterances on silence, sends to
// server STT when available (else Web Speech API), then speaks the reply with
// server TTS (else speechSynthesis). Button states: idle → listening → thinking
// → speaking (interrupt). Silence thresholds come from /voice/config.

import { useCallback, useEffect, useRef, useState } from 'react'
import { AudioLines, Loader2, Mic, Square } from 'lucide-react'
import { api } from '../../lib/api'
import type { VoiceConfig } from '../../lib/types'
import { useI18n } from '../../i18n'
import { useApp } from '../../store/app'

type VoiceState = 'idle' | 'listening' | 'thinking' | 'speaking'

interface Props {
  /** Called with a final transcript; the pane sends it and streams back. */
  onUtterance: (text: string) => Promise<string | null>
  /** Stops the in-flight run, if any. */
  onInterrupt: () => void
}

const DEFAULT_CONFIG: VoiceConfig = {
  silence_end_s: 4.5,
  silence_exit_s: 15,
  stt_provider: null,
  tts_provider: null,
  stt_available: [],
  tts_available: [],
  voice: '',
  rate: 1,
  server_available: false,
  browser_fallback: true,
}

export function VoiceMode({ onUtterance, onInterrupt }: Props) {
  const { t, lang } = useI18n()
  const [state, setState] = useState<VoiceState>('idle')
  const [config, setConfig] = useState<VoiceConfig>(DEFAULT_CONFIG)
  const [transcript, setTranscript] = useState('')
  const [level, setLevel] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const mediaRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const audioCtxRef = useRef<AudioContext | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const rafRef = useRef<number | null>(null)
  const silenceStartRef = useRef<number | null>(null)
  const spokeRef = useRef(false)
  const sessionStartRef = useRef<number>(0)
  const audioElRef = useRef<HTMLAudioElement | null>(null)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const activeRef = useRef(false)

  useEffect(() => {
    api.voice
      .config()
      .then(setConfig)
      .catch(() => setConfig(DEFAULT_CONFIG))
    return () => teardown()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function teardown() {
    activeRef.current = false
    if (rafRef.current) cancelAnimationFrame(rafRef.current)
    rafRef.current = null
    recorderRef.current?.state === 'recording' && recorderRef.current.stop()
    mediaRef.current?.getTracks().forEach((track) => track.stop())
    mediaRef.current = null
    void audioCtxRef.current?.close().catch(() => {})
    audioCtxRef.current = null
    audioElRef.current?.pause()
    audioElRef.current = null
    window.speechSynthesis?.cancel()
    recognitionRef.current?.stop()
    recognitionRef.current = null
  }

  const speak = useCallback(
    async (text: string): Promise<void> => {
      const clean = stripMarkdown(text)
      if (!clean) return
      setState('speaking')
      if (config.tts_available.length > 0) {
        try {
          const blob = await api.voice.tts(clean)
          const element = new Audio(URL.createObjectURL(blob))
          audioElRef.current = element
          await new Promise<void>((resolve) => {
            element.onended = () => resolve()
            element.onerror = () => resolve()
            void element.play().catch(() => resolve())
          })
          return
        } catch {
          /* fall through to browser speech */
        }
      }
      if (!('speechSynthesis' in window)) return
      await new Promise<void>((resolve) => {
        const utterance = new SpeechSynthesisUtterance(clean)
        utterance.lang = SPEECH_LANG[lang] || 'pt-BR'
        utterance.rate = config.rate || 1
        if (config.voice) {
          const match = window.speechSynthesis.getVoices().find((voice) => voice.name === config.voice)
          if (match) utterance.voice = match
        }
        utterance.onend = () => resolve()
        utterance.onerror = () => resolve()
        window.speechSynthesis.speak(utterance)
      })
    },
    [config, lang],
  )

  const deliver = useCallback(
    async (text: string) => {
      const trimmed = text.trim()
      if (!trimmed) return
      setTranscript(trimmed)
      setState('thinking')
      try {
        const reply = await onUtterance(trimmed)
        if (reply) await speak(reply)
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err))
      } finally {
        if (activeRef.current) {
          setState('listening')
          startListening()
        } else {
          setState('idle')
        }
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [onUtterance, speak],
  )

  function stopRecordingAndSend() {
    const recorder = recorderRef.current
    if (recorder && recorder.state === 'recording') {
      recorder.stop() // onstop → STT → deliver
    }
  }

  function startListening() {
    if (!activeRef.current) return
    setState('listening')
    setTranscript('')
    sessionStartRef.current = Date.now()
    if (!navigator.mediaDevices?.getUserMedia) {
      // No capture API at all: fall back to Web Speech streaming.
      startWebSpeech()
      return
    }
    recorderRef.current?.state === 'recording' && recorderRef.current.stop()
    chunksRef.current = []
    const recorder = new MediaRecorder(mediaRef.current!, { mimeType: pickMime() })
    recorderRef.current = recorder
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunksRef.current.push(event.data)
    }
    recorder.onstop = async () => {
      const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' })
      chunksRef.current = []
      if (!activeRef.current || blob.size < 1500) return
      if (config.stt_available.length === 0) {
        startWebSpeech()
        return
      }
      setState('thinking')
      try {
        const result = await api.voice.stt(blob)
        await deliver(result.text)
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err))
        if (activeRef.current) startListening()
      }
    }
    recorder.start(250)
  }

  function startWebSpeech() {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) {
      setError(t('chat:voice.unsupported'))
      activeRef.current = false
      setState('idle')
      return
    }
    const recognition = new Recognition()
    recognition.continuous = true
    recognition.interimResults = true
    recognition.lang = SPEECH_LANG[lang] || 'pt-BR'
    let finalText = ''
    recognition.onresult = (event) => {
      let interim = ''
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i]
        if (result.isFinal) finalText += result[0].transcript
        else interim += result[0].transcript
      }
      setTranscript((finalText + interim).trim())
      silenceStartRef.current = null
    }
    recognition.onerror = (event) => {
      if (event.error !== 'no-speech' && event.error !== 'aborted') setError(event.error)
    }
    recognition.onend = () => {
      if (activeRef.current && stateRef.current === 'listening') {
        const spoken = finalText.trim() || transcriptRef.current
        if (spoken) void deliver(spoken)
      }
    }
    recognitionRef.current = recognition
    recognition.start()
  }

  // Silence watch: drives auto-send (end) and auto-exit (exit) thresholds.
  useEffect(() => {
    const tick = () => {
      rafRef.current = requestAnimationFrame(tick)
      const analyser = analyserRef.current
      if (!analyser) return
      const data = new Uint8Array(analyser.frequencyBinCount)
      analyser.getByteTimeDomainData(data)
      let peak = 0
      for (const value of data) peak = Math.max(peak, Math.abs(value - 128))
      const normalized = Math.min(1, peak / 80)
      setLevel(normalized)
      const now = Date.now()
      if (normalized > 0.06) {
        silenceStartRef.current = null
        spokeRef.current = true
      } else if (silenceStartRef.current === null) {
        silenceStartRef.current = now
      }
      const silentFor = silenceStartRef.current ? (now - silenceStartRef.current) / 1000 : 0
      if (spokeRef.current && silentFor >= config.silence_end_s) {
        spokeRef.current = false
        silenceStartRef.current = null
        stopRecordingAndSend()
      } else if (!spokeRef.current && (now - sessionStartRef.current) / 1000 >= config.silence_exit_s) {
        activeRef.current = false
        teardown()
        setState('idle')
        setTranscript('')
      }
    }
    if (state === 'listening') {
      rafRef.current = requestAnimationFrame(tick)
    }
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
  }, [state, config.silence_end_s, config.silence_exit_s])

  // Refs mirror state for the async speech callbacks.
  const stateRef = useRef(state)
  stateRef.current = state
  const transcriptRef = useRef(transcript)
  transcriptRef.current = transcript

  async function activate() {
    setError(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      mediaRef.current = stream
      const audioCtx = new AudioContext()
      audioCtxRef.current = audioCtx
      const source = audioCtx.createMediaStreamSource(stream)
      const analyser = audioCtx.createAnalyser()
      analyser.fftSize = 512
      source.connect(analyser)
      analyserRef.current = analyser
    } catch (err) {
      if (config.stt_available.length === 0) {
        setError(t('chat:voice.unsupported'))
        return
      }
      setError(err instanceof Error ? err.message : String(err))
      return
    }
    activeRef.current = true
    spokeRef.current = false
    silenceStartRef.current = null
    startListening()
  }

  function deactivate() {
    activeRef.current = false
    teardown()
    setState('idle')
    setTranscript('')
    setLevel(0)
  }

  function interrupt() {
    audioElRef.current?.pause()
    audioElRef.current = null
    window.speechSynthesis?.cancel()
    onInterrupt()
    if (activeRef.current) startListening()
  }

  const label =
    state === 'idle'
      ? t('chat:voice.toggle')
      : state === 'listening'
        ? t('chat:voice.listening')
        : state === 'thinking'
          ? t('chat:voice.processing')
          : t('chat:voice.interrupt')

  return (
    <div className="voice" data-state={state}>
      <button
        className="voice-btn"
        data-state={state}
        onClick={() => {
          if (state === 'idle') void activate()
          else if (state === 'speaking') interrupt()
          else deactivate()
        }}
        title={label}
        aria-label={label}
        style={{ '--level': level } as React.CSSProperties}
      >
        {state === 'idle' && <Mic size={17} />}
        {state === 'listening' && <AudioLines size={17} className="voice-wave" />}
        {state === 'thinking' && <Loader2 size={17} className="spin" />}
        {state === 'speaking' && <Square size={14} fill="currentColor" />}
        <span className="voice-ring" aria-hidden />
      </button>
      {(state !== 'idle' || transcript) && (
        <div className="voice-overlay" role="status">
          <span className="voice-state">{label}</span>
          {transcript && <span className="voice-transcript">{transcript}</span>}
          <button className="voice-exit" onClick={deactivate} aria-label={t('common:action.close')}>
            ✕
          </button>
        </div>
      )}
      {error && <span className="voice-error">{error}</span>}
    </div>
  )
}

const SPEECH_LANG: Record<string, string> = { pt: 'pt-BR', en: 'en-US', es: 'es-ES', fr: 'fr-FR', zh: 'zh-CN' }

function pickMime(): string {
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
  for (const mime of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(mime)) return mime
  }
  return ''
}

function stripMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[#>*_~|-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

// Minimal Web Speech typings (not in lib.dom for all TS versions).
interface SpeechRecognitionLike {
  continuous: boolean
  interimResults: boolean
  lang: string
  onresult: ((event: SpeechRecognitionEventLike) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}
interface SpeechRecognitionEventLike {
  resultIndex: number
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>
}
declare global {
  interface Window {
    SpeechRecognition?: new () => SpeechRecognitionLike
    webkitSpeechRecognition?: new () => SpeechRecognitionLike
  }
}
