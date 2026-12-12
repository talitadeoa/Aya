// ConfirmDialog: the in-app replacement for `window.confirm`. Same contract
// (title, message, confirm/cancel) but a real glass sheet that follows the
// theme, supports Escape, focus, and screen readers. `useConfirm()` renders
// the dialog from state so callers can await a boolean anywhere.

import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { AlertTriangle, X } from 'lucide-react'
import { useI18n } from '../i18n'

export interface ConfirmOptions {
  title: string
  message?: string
  confirmLabel?: string
  cancelLabel?: string
  /** Renders the confirm button with the destructive tone. */
  danger?: boolean
}

interface PendingConfirm extends ConfirmOptions {
  resolve: (value: boolean) => void
}

export function ConfirmDialog({
  options,
  onResolve,
}: {
  options: ConfirmOptions
  onResolve: (value: boolean) => void
}) {
  const { t } = useI18n()
  const reduce = useReducedMotion()
  const cancelRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    cancelRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onResolve(false)
      }
      if (event.key !== 'Tab' || !panelRef.current) return
      const focusables = panelRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )
      if (focusables.length === 0) return
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      previous?.focus?.()
    }
  }, [onResolve])

  return (
    <motion.div
      className="confirm-overlay"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: reduce ? 0 : 0.16 }}
      onClick={() => onResolve(false)}
    >
      <motion.div
        ref={panelRef}
        className="confirm-card"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby={options.message ? 'confirm-message' : undefined}
        initial={reduce ? false : { opacity: 0, y: 10, scale: 0.985 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={reduce ? undefined : { opacity: 0, y: 8, scale: 0.99 }}
        transition={{ duration: reduce ? 0 : 0.2, ease: [0.22, 1, 0.36, 1] }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="confirm-head">
          <span className="confirm-icon" aria-hidden>
            <AlertTriangle size={16} />
          </span>
          <h2 id="confirm-title">{options.title}</h2>
          <button
            type="button"
            className="confirm-close"
            onClick={() => onResolve(false)}
            aria-label={t('common:action.close')}
          >
            <X size={15} />
          </button>
        </div>
        {options.message && (
          <p id="confirm-message" className="confirm-message">
            {options.message}
          </p>
        )}
        <div className="confirm-actions">
          <button ref={cancelRef} type="button" className="btn sm ghost" onClick={() => onResolve(false)}>
            {options.cancelLabel ?? t('common:action.cancel')}
          </button>
          <button
            type="button"
            className={`btn sm${options.danger ? ' danger' : ' primary'}`}
            onClick={() => onResolve(true)}
          >
            {options.confirmLabel ?? t('common:action.confirm')}
          </button>
        </div>
      </motion.div>
    </motion.div>
  )
}

/** Imperative confirm: `const confirm = useConfirm(); await confirm({...})`. */
export function useConfirm() {
  const [pending, setPending] = useState<PendingConfirm | null>(null)

  const confirm = useCallback(
    (options: ConfirmOptions) =>
      new Promise<boolean>((resolve) => {
        setPending({ ...options, resolve })
      }),
    [],
  )

  const resolve = useCallback(
    (value: boolean) => {
      pending?.resolve(value)
      setPending(null)
    },
    [pending],
  )

  const dialog = createPortal(
    <AnimatePresence>
      {pending && <ConfirmDialog options={pending} onResolve={resolve} />}
    </AnimatePresence>,
    document.body,
  )

  return { confirm, dialog }
}
