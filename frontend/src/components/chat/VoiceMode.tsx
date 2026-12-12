// Voice mode. Explicit flow: idle → requesting-permission → listening →
// transcribing → thinking → speaking → listening… plus a dedicated `error`
// state with retry. Server STT/TTS are used when an engine exists on the
// server (local or keyed); otherwise the Web Speech API handles recognition
// and speechSynthesis speaks. One AudioContext per activation drives the mic
// level ring and the silence watch.
//
// Devices change under a long session (headphones plugged in, a call started),
// so each listening turn re-acquires the mic when the stream is no longer
// live. That is what keeps the conversation from going deaf on turn two.

import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, AudioLines, Loader2, Mic, RefreshCw, Square } from 'lucide-react'
import { api } from '../../lib/api'
import type { VoiceConfig } from '../../lib/types'
import { useI18n } from '../../i18n'

type VoiceState =
  | 'idle'
  | 'requesting'
  | 'listening'
  | 'transcribing'
  | 'thinking'
  | 'speaking'
  | 'error'

type Mode = 'server' | 'webspeech' | null

interface Props {
  /** Called with a final transcript; the pane sends it and streams back. */
  onUtterance: (text: string) => Promise<string | null>
  /** Stops the in-flight run, if any. */
  onInterrupt: () => void
}

const DEFAULT_CONFIG: VoiceConfig = {
  silence_end_s: 2.2,
  silence_exit_s: 25,
  stt_provider: null,
  tts_provider: null,
  stt_available: [],
  tts_available: [],
  voice: '',
  rate: 1,
  server_available: false,
  local_stt: false,
  local_tts: false,
  local_stt_model: 'small',
  browser_fallback: true,
}

const MIN_BLOB_BYTES = 1200
/** Mic RMS (0..1) that counts as speech. Background noise sits well below. */
const VOICE_THRESHOLD = 0.035
const MIN_SPEECH_PEAK = 0.06
/** A quiet gap before speech starts never ends the turn on its own. */
const PRE_SPEECH_GRACE_MS = 1000
/** Longest reply read aloud: beyond this the mic would stay shut too long. */
const MAX_SPOKEN_CHARS = 700
/**
 * A permission prompt the user dismissed (or that macOS never showed) leaves
 * getUserMedia pending forever; without this the overlay asks for the mic
 * indefinitely and there is nothing to click but "close".
 */
const MIC_PROMPT_TIMEOUT_MS = 20000

export function VoiceMode({ onUtterance, onInterrupt }: Props) {
  const { t, lang } = useI18n()
  const [state, setState] = useState<VoiceState>('idle')
  const [config, setConfig] = useState<VoiceConfig>(DEFAULT_CONFIG)
  const [transcript, setTranscript] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [level, setLevel] = useState(0)
  const [error, setError] = useState<string | null>(null)

  // Capture
  const mediaRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const rafRef = useRef<number | null>(null)
  const levelRef = useRef(0)
  const peakRef = useRef(0)
  const silenceStartRef = useRef<number | null>(null)
  const speechStartRef = useRef<number | null>(null)
  const spokeRef = useRef(false)
  const sessionStartRef = useRef(0)
  const sendOnStopRef = useRef(false)
  const activatingRef = useRef(false)
  const listeningRef = useRef(false)
  const modeRef = useRef<Mode>(null)
  const sessionRef = useRef(0)
  const streamPromiseRef = useRef<Promise<MediaStream> | null>(null)

  // Recognition
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const webFinalRef = useRef('')
  const webInterimRef = useRef('')
  const webStopForSendRef = useRef(false)
  const webRestartTimerRef = useRef<number | null>(null)
  const webDebounceRef = useRef<number | null>(null)

  // Playback
  const audioElRef = useRef<HTMLAudioElement | null>(null)
  const audioUrlRef = useRef<string | null>(null)
  const playResolveRef = useRef<(() => void) | null>(null)
  const speechResolveRef = useRef<(() => void) | null>(null)
  const speakTokenRef = useRef(0)
  const utteranceTokenRef = useRef(0)

  const mountedRef = useRef(true)
  const configRef = useRef(config)
  configRef.current = config
  const langRef = useRef(lang)
  langRef.current = lang
  const tRef = useRef(t)
  tRef.current = t

  // ---------------------------------------------------------------- cleanup

  const stopSpeaking = useCallback(() => {
    speakTokenRef.current += 1
    const element = audioElRef.current
    audioElRef.current = null
    if (element) {
      element.onended = null
      element.onerror = null
      try {
        element.pause()
      } catch {
        /* ignore */
      }
    }
    if (audioUrlRef.current) {
      try {
        URL.revokeObjectURL(audioUrlRef.current)
      } catch {
        /* ignore */
      }
      audioUrlRef.current = null
    }
    playResolveRef.current?.()
    playResolveRef.current = null
    if (speechSynthesisAvailable()) {
      try {
        window.speechSynthesis.cancel()
      } catch {
        /* ignore */
      }
    }
    speechResolveRef.current?.()
    speechResolveRef.current = null
  }, [])

  const stopWatch = useCallback(() => {
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    rafRef.current = null
    silenceStartRef.current = null
    speechStartRef.current = null
  }, [])

  const clearTimers = useCallback(() => {
    if (webRestartTimerRef.current !== null) window.clearTimeout(webRestartTimerRef.current)
    if (webDebounceRef.current !== null) window.clearTimeout(webDebounceRef.current)
    webRestartTimerRef.current = null
    webDebounceRef.current = null
  }, [])

  /** Drop the mic, recorder and recognition without touching UI state. */
  const releaseCapture = useCallback(() => {
    listeningRef.current = false
    modeRef.current = null
    stopWatch()
    clearTimers()

    const recorder = recorderRef.current
    recorderRef.current = null
    if (recorder) {
      recorder.ondataavailable = null
      recorder.onstop = null
      if (recorder.state === 'recording') {
        try {
          recorder.stop()
        } catch {
          /* ignore */
        }
      }
    }
    const recognition = recognitionRef.current
    recognitionRef.current = null
    if (recognition) {
      recognition.onresult = null
      recognition.onerror = null
      recognition.onend = null
      try {
        recognition.stop()
      } catch {
        /* ignore */
      }
    }
    analyserRef.current = null
    mediaRef.current?.getTracks().forEach((track) => {
      try {
        track.stop()
      } catch {
        /* ignore */
      }
    })
    mediaRef.current = null
    const ctx = audioCtxRef.current
    audioCtxRef.current = null
    if (ctx && ctx.state !== 'closed') void ctx.close().catch(() => {})
  }, [clearTimers, stopWatch])

  const activeRef = useRef(false)

  const teardown = useCallback(() => {
    sessionRef.current += 1
    utteranceTokenRef.current += 1
    activeRef.current = false
    releaseCapture()
    stopSpeaking()
  }, [releaseCapture, stopSpeaking])

  // ---------------------------------------------------------------- config / unmount

  // Transient notices ("did not hear", "no reply") fade on their own.
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(null), 6000)
    return () => window.clearTimeout(timer)
  }, [notice])

  useEffect(() => {
    mountedRef.current = true
    api.voice
      .config()
      .then((value) => {
        if (mountedRef.current) setConfig(value)
      })
      .catch(() => {
        if (mountedRef.current) setConfig(DEFAULT_CONFIG)
      })
    return () => {
      mountedRef.current = false
      teardown()
    }
  }, [teardown])

  // ---------------------------------------------------------------- speaking

  const speak = useCallback(async (text: string): Promise<void> => {
    const clean = stripMarkdown(text)
    if (!clean || !activeRef.current) return
    const token = ++speakTokenRef.current
    setState('speaking')

    const current = configRef.current
    if (current.tts_available.length > 0) {
      try {
        // A long answer read aloud holds the mic shut for minutes. Read the
        // opening, then do it again on request (say "continua") instead.
        const spoken = clean.length > MAX_SPOKEN_CHARS ? `${clean.slice(0, MAX_SPOKEN_CHARS)}…` : clean
        const blob = await api.voice.tts(spoken)
        if (token !== speakTokenRef.current || !activeRef.current) return
        const url = URL.createObjectURL(blob)
        audioUrlRef.current = url
        const element = new Audio(url)
        audioElRef.current = element
        await new Promise<void>((resolve) => {
          playResolveRef.current = resolve
          element.onended = () => resolve()
          element.onerror = () => resolve()
          void element.play().catch(() => resolve())
        })
        if (token !== speakTokenRef.current) return
        // Playback finished or aborted: release the element and URL.
        element.onended = null
        element.onerror = null
        audioElRef.current = null
        if (audioUrlRef.current) {
          URL.revokeObjectURL(audioUrlRef.current)
          audioUrlRef.current = null
        }
        playResolveRef.current = null
        return
      } catch {
        if (token !== speakTokenRef.current || !activeRef.current) return
        // Server TTS failed: fall through to browser speech, once.
      }
    }

    if (!speechSynthesisAvailable()) return
    const synthesis = window.speechSynthesis
    try {
      synthesis.cancel()
    } catch {
      /* ignore */
    }
    await new Promise<void>((resolve) => {
      const utterance = new SpeechSynthesisUtterance(clean)
      utterance.lang = SPEECH_LANG[langRef.current] || 'pt-BR'
      utterance.rate = current.rate || 1
      const voice = pickBrowserVoice(current.voice, langRef.current)
      if (voice) utterance.voice = voice
      speechResolveRef.current = resolve
      utterance.onend = () => resolve()
      utterance.onerror = () => resolve()
      try {
        synthesis.speak(utterance)
      } catch {
        resolve()
      }
    })
    speechResolveRef.current = null
  }, [])

  // ---------------------------------------------------------------- watch

  const finishUtterance = useCallback(() => {
    if (!listeningRef.current) return
    setNotice(null)
    stopWatch()
    if (modeRef.current === 'webspeech') {
      webStopForSendRef.current = true
      const recognition = recognitionRef.current
      if (recognition) {
        try {
          recognition.stop() // onend delivers
        } catch {
          /* ignore */
        }
      } else {
        // Recognition already ended: keep listening and try again.
        startListeningRef.current()
      }
      return
    }
    listeningRef.current = false
    sendOnStopRef.current = true
    const recorder = recorderRef.current
    if (recorder && recorder.state === 'recording') {
      try {
        recorder.stop()
      } catch {
        /* ignore */
      }
    } else {
      // Nothing to send: resume listening.
      startListeningRef.current()
    }
  }, [stopWatch])

  const deactivateRef = useRef<() => void>(() => {})
  const contributionRef = useRef(false)

  const startWatch = useCallback(() => {
    // The mic level is shared state; a new session always starts quiet.
    setLevel(0)
    levelRef.current = 0
    if (rafRef.current !== null) return
    const tick = () => {
      rafRef.current = requestAnimationFrame(tick)
      const analyser = analyserRef.current
      if (!analyser) return
      const data = new Uint8Array(analyser.fftSize)
      analyser.getByteTimeDomainData(data)
      // RMS, not peak: a single sample spike (a door, a key click) must not
      // read as speech, and steady room noise must not read as silence.
      let sum = 0
      for (const value of data) {
        const sample = (value - 128) / 128
        sum += sample * sample
      }
      const rms = Math.sqrt(sum / data.length)
      const normalized = Math.min(1, rms / 0.125)
      if (Math.abs(normalized - levelRef.current) > 0.03) {
        levelRef.current = normalized
        setLevel(normalized)
      }
      const now = Date.now()
      if (rms > VOICE_THRESHOLD) {
        silenceStartRef.current = null
        if (!spokeRef.current) speechStartRef.current = now
        spokeRef.current = true
        if (rms > peakRef.current) peakRef.current = rms
      } else if (silenceStartRef.current === null) {
        silenceStartRef.current = now
      }
      // Only while genuinely listening: during playback the mic also hears Aya.
      if (!listeningRef.current) return
      // The first turn starts on silence, so the send threshold needs a real
      // reason: speech must have begun, and the pause must be measured from
      // its end (not from a gap before it did).
      const silentFor = silenceStartRef.current ? (now - silenceStartRef.current) / 1000 : 0
      const startedAt = speechStartRef.current ?? sessionStartRef.current
      if (
        spokeRef.current &&
        !contributionRef.current &&
        silentFor >= configRef.current.silence_end_s
      ) {
        spokeRef.current = false
        silenceStartRef.current = null
        speechStartRef.current = null
        contributionRef.current = true
        finishUtterance()
      } else if (
        !spokeRef.current &&
        now - sessionStartRef.current >= PRE_SPEECH_GRACE_MS &&
        now - startedAt >= PRE_SPEECH_GRACE_MS &&
        (now - sessionStartRef.current) / 1000 >= configRef.current.silence_exit_s
      ) {
        deactivateRef.current()
      }
    }
    rafRef.current = requestAnimationFrame(tick)
  }, [finishUtterance])

  // ---------------------------------------------------------------- deliver

  const startListeningRef = useRef<() => void>(() => {})

  const deliver = useCallback(
    async (text: string) => {
      const trimmed = text.trim()
      if (!trimmed || !activeRef.current) return
      const session = sessionRef.current
      const utterance = ++utteranceTokenRef.current
      setNotice(null)
      setTranscript(trimmed)
      setState('thinking')
      try {
        const reply = await onUtterance(trimmed)
        if (session !== sessionRef.current || !activeRef.current) return
        // Interrupted while waiting: do not speak a reply the user cancelled.
        if (utterance !== utteranceTokenRef.current) return
        if (reply && reply.trim()) {
          await speak(reply)
        } else if (session === sessionRef.current && activeRef.current) {
          setNotice(tRef.current('chat:voice.noReply'))
        }
      } catch {
        if (session !== sessionRef.current || !activeRef.current) return
        setNotice(tRef.current('chat:voice.error.reply'))
      } finally {
        if (session === sessionRef.current && activeRef.current) {
          startListeningRef.current()
        } else if (session === sessionRef.current && mountedRef.current) {
          setState('idle')
        }
      }
    },
    [onUtterance, speak],
  )

  // ---------------------------------------------------------------- recording

  const handleRecording = useCallback(
    async (blob: Blob) => {
      if (!activeRef.current) return
      if (blob.size < MIN_BLOB_BYTES || peakRef.current < MIN_SPEECH_PEAK) {
        setNotice(tRef.current('chat:voice.notHeard'))
        startListeningRef.current()
        return
      }
      setState('transcribing')
      try {
        const result = await api.voice.stt(blob)
        if (!activeRef.current) return
        const text = (result.text || '').trim()
        if (!text) {
          setNotice(tRef.current('chat:voice.notHeard'))
          startListeningRef.current()
          return
        }
        await deliver(text)
      } catch {
        if (!activeRef.current) return
        setNotice(tRef.current('chat:voice.error.stt'))
        startListeningRef.current()
      }
    },
    [deliver],
  )

  // The device under a live track can disappear (headset unplugged, a call
  // started). Keep the analyser bound to whatever track is actually live.
  const bindAnalyser = useCallback((stream: MediaStream) => {
    const ctx = audioCtxRef.current
    if (!ctx || ctx.state === 'closed') return
    if (!stream.getAudioTracks().some((track) => track.readyState === 'live')) return
    try {
      const source = ctx.createMediaStreamSource(stream)
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 1024
      source.connect(analyser)
      analyserRef.current = analyser
    } catch {
      /* level meter unavailable; capture still works */
    }
  }, [])

  /** The current mic stream, re-acquired only when it is no longer live. */
  const ensureStream = useCallback(async (): Promise<MediaStream> => {
    const existing = mediaRef.current
    if (existing && existing.getAudioTracks().some((track) => track.readyState === 'live')) {
      bindAnalyser(existing)
      return existing
    }
    if (streamPromiseRef.current) return streamPromiseRef.current
    const request = navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    })
    // Race the prompt against a deadline: a permission dialog that is dismissed
    // (or a device that never answers) must surface as an error, not as a
    // request state that never ends.
    const promise = Promise.race([
      request,
      new Promise<never>((_, reject) => {
        window.setTimeout(
          () => reject(new DOMException('Microphone prompt timed out', 'TimeoutError')),
          MIC_PROMPT_TIMEOUT_MS,
        )
      }),
    ])
    streamPromiseRef.current = promise
    try {
      const stream = await promise
      streamPromiseRef.current = null
      // Replace the old stream only once the new one is in hand, so a denied
      // re-acquire leaves a still-working capture untouched.
      if (mediaRef.current && mediaRef.current !== stream) {
        mediaRef.current.getTracks().forEach((track) => {
          try {
            track.stop()
          } catch {
            /* ignore */
          }
        })
      }
      mediaRef.current = stream
      bindAnalyser(stream)
      return stream
    } catch (err) {
      streamPromiseRef.current = null
      // The late grant of a timed-out request must not leak a live mic.
      void request.then((stream) => stream.getTracks().forEach((track) => track.stop())).catch(() => {})
      throw err
    }
  }, [bindAnalyser])

  const startListening = useCallback(() => {
    if (!activeRef.current || listeningRef.current) return
    if (typeof MediaRecorder === 'undefined') {
      failRef.current(tRef.current('chat:voice.unsupported'))
      return
    }
    listeningRef.current = true
    modeRef.current = 'server'
    setState('listening')
    setTranscript('')
    spokeRef.current = false
    silenceStartRef.current = null
    speechStartRef.current = null
    sessionStartRef.current = Date.now()
    peakRef.current = 0
    contributionRef.current = false
    sendOnStopRef.current = false

    const begin = (media: MediaStream) => {
      if (!listeningRef.current || !activeRef.current) return
      const chunks: Blob[] = []
      let recorder: MediaRecorder
      try {
        const mime = pickMime()
        recorder = new MediaRecorder(media, mime ? { mimeType: mime } : undefined)
      } catch {
        listeningRef.current = false
        failRef.current(tRef.current('chat:voice.unsupported'))
        return
      }
      recorderRef.current = recorder
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.push(event.data)
      }
      recorder.onstop = () => {
        const type = recorder.mimeType || 'audio/webm'
        const blob = new Blob(chunks, { type })
        const shouldSend = sendOnStopRef.current
        sendOnStopRef.current = false
        recorderRef.current = null
        if (!shouldSend || !activeRef.current) return
        void handleRecording(blob)
      }
      try {
        recorder.start(250)
      } catch {
        recorderRef.current = null
        listeningRef.current = false
        failRef.current(tRef.current('chat:voice.unsupported'))
        return
      }
      startWatch()
    }

    // Reuse the stream when it is still live; re-acquire when the device moved.
    ensureStream()
      .then((media) => begin(media))
      .catch((err) => {
        if (!activeRef.current) return
        listeningRef.current = false
        failRef.current(describeMicError(err, tRef.current))
      })
  }, [ensureStream, handleRecording, startWatch])

  // ---------------------------------------------------------------- web speech

  const startWebSpeech = useCallback(() => {
    if (!activeRef.current) return
    if (listeningRef.current && recognitionRef.current) return
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) {
      failRef.current(tRef.current('chat:voice.unsupported'))
      return
    }
    listeningRef.current = true
    modeRef.current = 'webspeech'
    setState('listening')
    setTranscript('')
    spokeRef.current = false
    peakRef.current = 0
    silenceStartRef.current = null
    speechStartRef.current = null
    sessionStartRef.current = Date.now()
    webFinalRef.current = ''
    webInterimRef.current = ''
    webStopForSendRef.current = false
    contributionRef.current = false

    const recognition = new Recognition()
    recognition.continuous = true
    recognition.interimResults = true
    recognition.lang = SPEECH_LANG[langRef.current] || 'pt-BR'

    recognition.onresult = (event) => {
      let final = ''
      let interim = ''
      for (let i = 0; i < event.results.length; i += 1) {
        const result = event.results[i]
        if (result.isFinal) final += result[0].transcript
        else interim += result[0].transcript
      }
      webFinalRef.current = final
      webInterimRef.current = interim
      setTranscript((final + interim).trim())
      spokeRef.current = true
      // The analyser (when present) drives the silence threshold; without it,
      // send on a pause in the transcript instead.
      if (!analyserRef.current) {
        silenceStartRef.current = null
        if (webDebounceRef.current !== null) window.clearTimeout(webDebounceRef.current)
        webDebounceRef.current = window.setTimeout(() => {
          webDebounceRef.current = null
          if (!activeRef.current || !listeningRef.current) return
          if ((webFinalRef.current || webInterimRef.current).trim()) finishUtterance()
        }, 1200)
      }
    }

    recognition.onerror = (event) => {
      const code = event.error
      if (code === 'no-speech' || code === 'aborted') return
      if (code === 'not-allowed' || code === 'service-not-allowed') {
        failRef.current(tRef.current('chat:voice.error.denied'))
      } else if (code === 'network') {
        failRef.current(tRef.current('chat:voice.error.network'))
      } else if (code === 'audio-capture') {
        failRef.current(tRef.current('chat:voice.error.noDevice'))
      } else {
        failRef.current(tRef.current('chat:voice.error.generic'))
      }
    }

    recognition.onend = () => {
      recognitionRef.current = null
      if (!activeRef.current) return
      const wasSending = webStopForSendRef.current
      webStopForSendRef.current = false
      const spoken = (webFinalRef.current || webInterimRef.current).trim()
      if (spoken) {
        listeningRef.current = false
        stopWatch()
        void deliver(spoken)
        return
      }
      if (wasSending && listeningRef.current) {
        // Asked to send but no words arrived: keep the mic open without a delay.
        startWebSpeechRef.current()
      } else if (listeningRef.current) {
        // Chrome ends the session every so often: restart while still listening.
        if (webRestartTimerRef.current !== null) window.clearTimeout(webRestartTimerRef.current)
        webRestartTimerRef.current = window.setTimeout(() => {
          webRestartTimerRef.current = null
          if (activeRef.current && listeningRef.current) startWebSpeechRef.current()
        }, 350)
      }
    }

    recognitionRef.current = recognition
    try {
      recognition.start()
    } catch {
      recognitionRef.current = null
      listeningRef.current = false
      failRef.current(tRef.current('chat:voice.error.generic'))
      return
    }
    // Only the level ring/silence watch need an analyser; on an insecure
    // origin there is none, and the pause debounce handles sending.
    if (analyserRef.current) startWatch()
  }, [deliver, finishUtterance, startWatch, stopWatch])

  const startWebSpeechRef = useRef(startWebSpeech)
  startWebSpeechRef.current = startWebSpeech

  /** Resume in whichever mode is configured (server STT or Web Speech). */
  const resumeListening = useCallback(() => {
    if (!activeRef.current) return
    if (configRef.current.stt_available.length > 0) {
      startListening()
    } else {
      startWebSpeechRef.current()
    }
  }, [startListening])
  startListeningRef.current = resumeListening

  // ---------------------------------------------------------------- errors

  const failRef = useRef<(message: string) => void>(() => {})
  const fail = useCallback(
    (message: string) => {
      sessionRef.current += 1
      activeRef.current = false
      releaseCapture()
      stopSpeaking()
      if (!mountedRef.current) return
      setError(message)
      setNotice(null)
      setState('error')
      setLevel(0)
    },
    [releaseCapture, stopSpeaking],
  )
  failRef.current = fail

  // ---------------------------------------------------------------- activate / stop

  const activate = useCallback(async () => {
    // Guard only a request in flight. A permission prompt that never resolves
    // must not swallow every later click: the stale flag is cleared on
    // teardown and when the same click is retried.
    if (activatingRef.current) return
    activatingRef.current = true
    const guardTimer = window.setTimeout(() => {
      activatingRef.current = false
    }, 15000)
    const releaseGuard = () => {
      window.clearTimeout(guardTimer)
      activatingRef.current = false
    }
    sessionRef.current += 1
    const session = sessionRef.current
    activeRef.current = true
    setError(null)
    setNotice(null)
    setTranscript('')
    setLevel(0)
    setState('requesting')

    const serverStt = configRef.current.stt_available.length > 0
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    const media = navigator.mediaDevices
    if (!media?.getUserMedia) {
      // `navigator.mediaDevices` is undefined on insecure origins.
      if (!serverStt && Recognition) {
        startWebSpeech()
      } else {
        fail(
          !window.isSecureContext
            ? tRef.current('chat:voice.error.insecure')
            : serverStt
              ? tRef.current('chat:voice.error.noDevice')
              : tRef.current('chat:voice.unsupported'),
        )
      }
      releaseGuard()
      return
    }

    try {
      const Ctx = window.AudioContext || window.webkitAudioContext
      if (Ctx && !audioCtxRef.current) {
        const ctx = new Ctx()
        audioCtxRef.current = ctx
        if (ctx.state === 'suspended') void ctx.resume().catch(() => {})
      }
      const stream = await ensureStream()
      // A stop or unmount may have happened while the permission prompt was open.
      if (session !== sessionRef.current || !activeRef.current) {
        releaseGuard()
        if (mediaRef.current === stream) {
          stream.getTracks().forEach((track) => {
            try {
              track.stop()
            } catch {
              /* ignore */
            }
          })
          mediaRef.current = null
        }
        return
      }
      releaseGuard()
      if (serverStt && typeof MediaRecorder !== 'undefined') {
        startListening()
      } else if (Recognition) {
        startWebSpeech()
      } else {
        fail(tRef.current('chat:voice.unsupported'))
      }
    } catch (err) {
      releaseGuard()
      if (session !== sessionRef.current) return
      // Web Speech can recognise without a local capture stream; only a server
      // recorder truly needs the microphone.
      if (!serverStt && Recognition) {
        startWebSpeech()
        return
      }
      fail(describeMicError(err, tRef.current))
    }
  }, [ensureStream, fail, startListening, startWebSpeech])

  const deactivate = useCallback(() => {
    activatingRef.current = false
    teardown()
    if (!mountedRef.current) return
    setState('idle')
    setTranscript('')
    setNotice(null)
    setError(null)
    setLevel(0)
    levelRef.current = 0
    peakRef.current = 0
  }, [teardown])
  deactivateRef.current = deactivate

  const interrupt = useCallback(() => {
    utteranceTokenRef.current += 1
    stopSpeaking()
    onInterrupt()
    if (activeRef.current) {
      startListeningRef.current()
    } else if (mountedRef.current) {
      setState('idle')
    }
  }, [onInterrupt, stopSpeaking])

  const retry = useCallback(() => {
    deactivate()
    void activate()
  }, [activate, deactivate])

  // ---------------------------------------------------------------- render

  const statusLabel =
    state === 'requesting'
      ? t('chat:voice.requesting')
      : state === 'listening'
        ? t('chat:voice.listening')
        : state === 'transcribing'
          ? t('chat:voice.transcribing')
          : state === 'thinking'
            ? t('chat:voice.processing')
            : state === 'speaking'
              ? t('chat:voice.speaking')
              : t('chat:voice.error.title')

  const buttonLabel =
    state === 'idle'
      ? t('chat:voice.toggle')
      : state === 'speaking'
        ? t('chat:voice.interrupt')
        : state === 'error'
          ? t('chat:voice.retry')
          : t('chat:voice.stop')

  const busy = state === 'requesting' || state === 'transcribing' || state === 'thinking'
  const showOverlay = state !== 'idle'

  return (
    <div className="voice" data-state={state}>
      <button
        className="voice-btn"
        data-state={state}
        onClick={() => {
          if (state === 'idle' || state === 'error') void activate()
          else if (state === 'speaking') interrupt()
          else deactivate()
        }}
        title={buttonLabel}
        aria-label={buttonLabel}
        style={{ '--level': level } as React.CSSProperties}
      >
        {state === 'idle' && <Mic size={17} />}
        {state === 'error' && <AlertTriangle size={17} />}
        {state === 'listening' && <AudioLines size={17} className="voice-wave" />}
        {busy && <Loader2 size={17} className="spin" />}
        {state === 'speaking' && <Square size={14} fill="currentColor" />}
        <span className="voice-ring" aria-hidden />
      </button>

      {showOverlay && (
        <div
          className="voice-overlay"
          data-tone={state === 'error' ? 'error' : 'normal'}
          role={state === 'error' ? 'alert' : 'status'}
        >
          <span className="voice-state">{statusLabel}</span>
          {state === 'error' ? (
            <span className="voice-error-msg">{error}</span>
          ) : notice ? (
            <span className="voice-notice">{notice}</span>
          ) : (
            transcript && <span className="voice-transcript">{transcript}</span>
          )}
          {state === 'error' && (
            <button
              className="voice-retry"
              onClick={retry}
              title={t('chat:voice.retry')}
              aria-label={t('chat:voice.retry')}
            >
              <RefreshCw size={12} />
            </button>
          )}
          <button
            className="voice-exit"
            onClick={deactivate}
            title={t('common:action.close')}
            aria-label={t('common:action.close')}
          >
            ✕
          </button>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- helpers

const SPEECH_LANG: Record<string, string> = {
  pt: 'pt-BR',
  en: 'en-US',
  es: 'es-ES',
  fr: 'fr-FR',
  zh: 'zh-CN',
}

function speechSynthesisAvailable(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window
}

function pickBrowserVoice(preferred: string, lang: string): SpeechSynthesisVoice | null {
  if (!speechSynthesisAvailable()) return null
  let voices: SpeechSynthesisVoice[] = []
  try {
    voices = window.speechSynthesis.getVoices()
  } catch {
    return null
  }
  if (!voices.length) return null
  if (preferred) {
    const exact = voices.find((voice) => voice.name === preferred)
    if (exact) return exact
  }
  const code = SPEECH_LANG[lang] || 'pt-BR'
  const base = code.split('-')[0]
  return (
    voices.find((voice) => voice.lang === code) ||
    voices.find((voice) => voice.lang?.toLowerCase().startsWith(base.toLowerCase())) ||
    null
  )
}

function describeMicError(err: unknown, t: (key: string) => string): string {
  const name = err instanceof Error ? err.name : ''
  switch (name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
    case 'SecurityError':
      return t('chat:voice.error.denied')
    case 'NotFoundError':
    case 'DevicesNotFoundError':
    case 'OverconstrainedError':
      return t('chat:voice.error.noDevice')
    case 'NotReadableError':
    case 'TrackStartError':
      return t('chat:voice.error.busy')
    case 'TimeoutError':
      return t('chat:voice.error.promptTimeout')
    default:
      return t('chat:voice.error.generic')
  }
}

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
    webkitAudioContext?: typeof AudioContext
  }
}
