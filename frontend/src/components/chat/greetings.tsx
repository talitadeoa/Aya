// Greetings for the empty chat state. Frontend-only, no API: a short phrase is
// picked once per mount and never repeats across reloads. The last chosen id is
// kept in localStorage so a refresh or a new app launch starts with a fresh
// line instead of the same one again.

import { useEffect, useRef, useState } from 'react'
import type { LangCode } from '../../i18n'

export interface Greeting {
  id: string
  /** Template; may contain `{name}`. */
  text: string
  /** Natural variant used when the user has no name configured. */
  plain?: string
}

interface Entry {
  text: string
  plain?: string
}

const LAST_KEY = 'aya.greeting.last'

// pt is the reference; the other languages keep the same warm, quiet tone.
const GREETINGS: Record<LangCode, Entry[]> = {
  pt: [
    { text: 'Oi, {name}. Por onde começamos?', plain: 'Oi! Por onde começamos?' },
    { text: 'Bom te ver, {name}. O que está na sua cabeça?', plain: 'Bom te ver. O que está na sua cabeça?' },
    { text: 'Oi! O que vamos tirar do papel hoje?' },
    { text: 'Em que posso ajudar agora?' },
    { text: '{name}, o que você quer resolver primeiro?', plain: 'O que você quer resolver primeiro?' },
    { text: 'Vamos fazer algo bom hoje?' },
    { text: 'Pronto para começar. Qual é o plano?' },
    { text: 'Oi, {name}. Onde colocamos a energia hoje?', plain: 'Oi! Onde colocamos a energia hoje?' },
    { text: 'Me conta: o que precisa acontecer?' },
    { text: 'Tudo pronto. O que vamos construir?' },
  ],
  en: [
    { text: 'Hi, {name}. Where should we start?', plain: 'Hi there. Where should we start?' },
    { text: 'Good to see you, {name}. What is on your mind?', plain: 'Good to see you. What is on your mind?' },
    { text: 'Hey there. What are we making happen today?' },
    { text: 'What can I help you with right now?' },
    { text: '{name}, what do you want to tackle first?', plain: 'What do you want to tackle first?' },
    { text: 'Let us make something good today.' },
    { text: 'Ready when you are. What is the plan?' },
    { text: 'Hi, {name}. Where should we put our energy today?', plain: 'Hi there. Where should we put our energy today?' },
    { text: 'Tell me: what needs to happen?' },
    { text: 'All set. What are we building?' },
  ],
  es: [
    { text: 'Hola, {name}. ¿Por dónde empezamos?', plain: '¡Hola! ¿Por dónde empezamos?' },
    { text: 'Qué bueno verte, {name}. ¿Qué tienes en mente?', plain: 'Qué bueno verte. ¿Qué tienes en mente?' },
    { text: '¡Hola! ¿Qué sacamos adelante hoy?' },
    { text: '¿En qué puedo ayudarte ahora?' },
    { text: '{name}, ¿qué quieres resolver primero?', plain: '¿Qué quieres resolver primero?' },
    { text: 'Hagamos algo bueno hoy.' },
    { text: 'Cuando quieras. ¿Cuál es el plan?' },
    { text: 'Hola, {name}. ¿Dónde ponemos la energía hoy?', plain: '¡Hola! ¿Dónde ponemos la energía hoy?' },
    { text: 'Cuéntame: ¿qué necesita pasar?' },
    { text: 'Todo listo. ¿Qué construimos?' },
  ],
  fr: [
    { text: 'Bonjour, {name}. On commence par quoi ?', plain: 'Bonjour. On commence par quoi ?' },
    { text: 'Ravi de te voir, {name}. Qu’est-ce que tu as en tête ?', plain: 'Ravi de te voir. Qu’est-ce que tu as en tête ?' },
    { text: 'Salut ! Qu’est-ce qu’on fait avancer aujourd’hui ?' },
    { text: 'Comment puis-je t’aider maintenant ?' },
    { text: '{name}, qu’est-ce que tu veux régler en premier ?', plain: 'Qu’est-ce que tu veux régler en premier ?' },
    { text: 'Faisons quelque chose de bien aujourd’hui.' },
    { text: 'Prêt quand tu l’es. C’est quoi le plan ?' },
    { text: 'Bonjour, {name}. Où met-on notre énergie aujourd’hui ?', plain: 'Bonjour. Où met-on notre énergie aujourd’hui ?' },
    { text: 'Dis-moi : qu’est-ce qui doit arriver ?' },
    { text: 'Tout est prêt. On construit quoi ?' },
  ],
  zh: [
    { text: '{name}，你好。我们从哪儿开始？', plain: '你好。我们从哪儿开始？' },
    { text: '很高兴见到你，{name}。你在想什么？', plain: '很高兴见到你。你在想什么？' },
    { text: '嗨，今天想做点什么？' },
    { text: '现在需要我帮你什么？' },
    { text: '准备好了。计划是什么？' },
    { text: '告诉我，需要发生什么？' },
  ],
}

function readLast(): string | null {
  try {
    return window.localStorage.getItem(LAST_KEY)
  } catch {
    return null
  }
}

export function rememberGreeting(id: string): void {
  try {
    window.localStorage.setItem(LAST_KEY, id)
  } catch {
    /* storage disabled: no-repeat is best effort only */
  }
}

/** Pick an entry different from the last one persisted for this language. */
export function pickGreeting(lang: LangCode): Greeting {
  const list = GREETINGS[lang] ?? GREETINGS.pt
  const last = readLast()
  const indices = list.map((_, index) => index).filter((index) => `${lang}:${index}` !== last)
  const pool = indices.length > 0 ? indices : list.map((_, index) => index)
  const index = pool[Math.floor(Math.random() * pool.length)] ?? 0
  const entry = list[index] ?? list[0]
  return { id: `${lang}:${index}`, text: entry.text, plain: entry.plain }
}

/** Resolve `{name}`; falls back to the natural name-less variant. */
export function resolveGreeting(greeting: Greeting, userName?: string | null): string {
  const name = (userName ?? '').trim()
  if (name) return greeting.text.replaceAll('{name}', name)
  if (greeting.plain) return greeting.plain
  return greeting.text
    .replace('{name}', '')
    .replace(/^[,，]\s*/, '')
    .replace(/\s{2,}/g, ' ')
    .trim()
}

/**
 * Choose once per mount, then re-pick whenever the language or the conversation
 * changes (opening a chat, starting a new one). The previous pick is persisted,
 * so the same line never appears twice in a row across reloads.
 */
export function useGreeting(lang: LangCode, key?: string | null): Greeting {
  const [greeting, setGreeting] = useState(() => pickGreeting(lang))
  const seenRef = useRef(`${lang}:${key ?? ''}`)

  useEffect(() => {
    const next = `${lang}:${key ?? ''}`
    if (seenRef.current === next) return
    seenRef.current = next
    setGreeting(pickGreeting(lang))
  }, [lang, key])

  useEffect(() => {
    rememberGreeting(greeting.id)
  }, [greeting.id])

  return greeting
}
