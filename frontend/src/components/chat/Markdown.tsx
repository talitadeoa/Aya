// Markdown wrapper for chat. Safe links, a copy button on every code block, and
// the shared `.md` typography from base.css. No extra plugins.

import { useCallback, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import type { Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, Copy } from 'lucide-react'
import { useI18n } from '../../i18n'

function extractText(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractText).join('')
  if (typeof node === 'object' && 'props' in node) {
    return extractText((node as { props: { children?: React.ReactNode } }).props.children)
  }
  return ''
}

function CopyButton({ text, className }: { text: string; className?: string }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | null>(null)

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current)
    },
    [],
  )

  const copy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // Older browsers: fall back to a hidden textarea.
      const area = document.createElement('textarea')
      area.value = text
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      document.execCommand('copy')
      area.remove()
    }
    setCopied(true)
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopied(false), 1600)
  }, [text])

  return (
    <button
      type="button"
      className={className ? `md-copy ${className}` : 'md-copy'}
      onClick={() => void copy()}
      aria-label={copied ? t('chat:copied') : t('chat:copy')}
      title={copied ? t('chat:copied') : t('chat:copy')}
    >
      {copied ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
      <span>{copied ? t('chat:copied') : t('chat:copy')}</span>
    </button>
  )
}

function CodeBlock({ children }: { children?: React.ReactNode }) {
  const preRef = useRef<HTMLPreElement>(null)
  const [code, setCode] = useState('')

  // The `<pre>` owns the text; reading textContent keeps this independent of
  // how react-markdown nests children inside `code`.
  useEffect(() => {
    setCode(preRef.current?.textContent ?? '')
  }, [children])

  const language = (() => {
    const child = Array.isArray(children) ? children[0] : children
    const props = (child as { props?: { className?: string } } | null)?.props
    const match = /language-([\w-]+)/.exec(props?.className || '')
    return match?.[1] ?? ''
  })()

  return (
    <div className="md-codeblock">
      <div className="md-codeblock-bar">
        <span className="md-codeblock-lang">{language || 'code'}</span>
        <CopyButton text={code} />
      </div>
      <pre ref={preRef}>{children}</pre>
    </div>
  )
}

const components: Components = {
  a: ({ href, children, ...rest }) => (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" {...rest}>
      {children}
    </a>
  ),
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  img: ({ src, alt, ...rest }) => <img src={src} alt={alt || ''} loading="lazy" {...rest} />,
  table: ({ children }) => (
    <div className="md-table-wrap">
      <table>{children}</table>
    </div>
  ),
}

export function Markdown({ content, className }: { content: string; className?: string }) {
  return (
    <div className={className ? `md ${className}` : 'md'}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {content}
      </ReactMarkdown>
    </div>
  )
}

/** Copy button reused by message meta footers. */
export function CopyAction({ text, label }: { text: string; label?: string }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | null>(null)

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current)
    },
    [],
  )

  return (
    <button
      type="button"
      className="msg-action"
      title={copied ? t('chat:copied') : t('chat:copy')}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
        } catch {
          const area = document.createElement('textarea')
          area.value = text
          document.body.appendChild(area)
          area.select()
          document.execCommand('copy')
          area.remove()
        }
        setCopied(true)
        if (timer.current !== null) window.clearTimeout(timer.current)
        timer.current = window.setTimeout(() => setCopied(false), 1600)
      }}
    >
      {copied ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
      <span>{label ?? (copied ? t('chat:copied') : t('chat:copy'))}</span>
    </button>
  )
}

export { extractText, CopyButton }
