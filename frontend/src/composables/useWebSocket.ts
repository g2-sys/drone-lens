import { ref, onUnmounted } from 'vue'

export interface UseWebSocketOptions {
  url: string
  onMessage?: (data: any) => void
  reconnectInterval?: number
}

export function useWebSocket(options: UseWebSocketOptions) {
  const connected = ref(false)
  let ws: WebSocket | null = null
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null
  let intentionalClose = false

  function connect() {
    if (ws?.readyState === WebSocket.OPEN) return

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.host
    const url = options.url.startsWith('ws')
      ? options.url
      : `${protocol}//${host}${options.url}`

    ws = new WebSocket(url)

    ws.onopen = () => {
      connected.value = true
    }

    ws.onclose = () => {
      connected.value = false
      if (!intentionalClose) {
        scheduleReconnect()
      }
    }

    ws.onerror = () => {
      connected.value = false
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        options.onMessage?.(data)
      } catch {
        // Non-JSON message, ignore
      }
    }
  }

  function disconnect() {
    intentionalClose = true
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    ws?.close()
    ws = null
    connected.value = false
  }

  function send(data: any) {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(data))
    }
  }

  function scheduleReconnect() {
    if (reconnectTimer) return
    const interval = options.reconnectInterval ?? 2000
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null
      connect()
    }, interval)
  }

  onUnmounted(() => {
    disconnect()
  })

  return { connected, connect, disconnect, send }
}
