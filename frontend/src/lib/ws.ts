// Reconnecting WebSocket with typed frames and a small event-target API.

import type { WsEvent } from './types'

type Handler = (event: WsEvent) => void
type StatusHandler = (status: 'connecting' | 'open' | 'closed') => void

class WsClient {
  private socket: WebSocket | null = null
  private handlers = new Set<Handler>()
  private statusHandlers = new Set<StatusHandler>()
  private retry = 0
  private reconnectTimer: number | null = null
  private queue: unknown[] = []
  private manualClose = false
  status: 'connecting' | 'open' | 'closed' = 'closed'

  connect() {
    if (this.socket && this.socket.readyState <= WebSocket.OPEN) return
    this.manualClose = false
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const url = `${protocol}//${window.location.host}/ws`
    this.setStatus('connecting')
    const socket = new WebSocket(url)
    this.socket = socket
    socket.onopen = () => {
      this.retry = 0
      this.setStatus('open')
      for (const frame of this.queue.splice(0)) socket.send(JSON.stringify(frame))
    }
    socket.onmessage = (raw) => {
      let event: WsEvent
      try {
        event = JSON.parse(raw.data) as WsEvent
      } catch {
        return
      }
      for (const handler of this.handlers) handler(event)
    }
    socket.onclose = () => {
      this.setStatus('closed')
      this.socket = null
      if (!this.manualClose) this.scheduleReconnect()
    }
    socket.onerror = () => socket.close()
  }

  private scheduleReconnect() {
    if (this.reconnectTimer !== null) return
    const delay = Math.min(15000, 500 * 2 ** this.retry)
    this.retry += 1
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      this.connect()
    }, delay)
  }

  private setStatus(status: 'connecting' | 'open' | 'closed') {
    this.status = status
    for (const handler of this.statusHandlers) handler(status)
  }

  subscribe(handler: Handler): () => void {
    this.handlers.add(handler)
    return () => this.handlers.delete(handler)
  }

  onStatus(handler: StatusHandler): () => void {
    this.statusHandlers.add(handler)
    handler(this.status)
    return () => this.statusHandlers.delete(handler)
  }

  send(type: string, payload: Record<string, unknown> = {}) {
    const frame = { type, payload }
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(frame))
    else this.queue.push(frame)
  }

  disconnect() {
    this.manualClose = true
    this.socket?.close()
    this.socket = null
  }
}

export const ws = new WsClient()
