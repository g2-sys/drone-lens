/**
 * Singleton MSE video stream.
 *
 * Owns ONE WebSocket + MediaSource for the whole app, independent of the
 * router. The persistent <video> element is provided once by VideoPlayer via
 * attach(); navigation never tears this down, so the camera is never
 * reconnected when switching pages.
 *
 * Protocol (see backend/api/routes_video.py):
 *   text  {type:"init", mime}         -> create MediaSource + SourceBuffer(mime)
 *   binary <init segment> (first)     -> append
 *   binary <media fragment> (rest)    -> append (keyframe-gated by the server)
 */
import { ref } from 'vue'

export type VideoStatus =
  | 'idle'
  | 'connecting'
  | 'live'
  | 'stalled'
  | 'reconnecting'
  | 'error'
  | 'unsupported'

const status = ref<VideoStatus>('idle')
const errorText = ref('')
const latencyMs = ref(0)

// Tunables
const MAX_BUFFER_SECONDS = 20 // trim anything older than this behind currentTime
const LATENCY_CATCHUP_SECONDS = 3 // if we fall this far behind live, jump forward
const STALL_TIMEOUT_MS = 4000 // no progress this long while live -> recover
const RECONNECT_MIN_MS = 500
const RECONNECT_MAX_MS = 8000

let videoEl: HTMLVideoElement | null = null
let ws: WebSocket | null = null
let mediaSource: MediaSource | null = null
let sourceBuffer: SourceBuffer | null = null
let objectUrl: string | null = null
let mime = ''

let initReceived = false // first binary (init segment) consumed for this connection
const pending: ArrayBuffer[] = [] // fragments awaiting append
let started = false // start() called once
let intentionalClose = false
let reconnectDelay = RECONNECT_MIN_MS
let reconnectTimer: ReturnType<typeof setTimeout> | null = null
let watchdog: ReturnType<typeof setInterval> | null = null
let lastProgressTime = 0
let lastVideoTime = 0

function wsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}/ws/video`
}

/** Attach the persistent <video> element (called once by VideoPlayer). */
export function useVideoStream() {
  return {
    status,
    errorText,
    latencyMs,
    start,
    stop,
    reconnectNow,
  }
}

function start(el: HTMLVideoElement) {
  videoEl = el
  if (!('MediaSource' in window)) {
    status.value = 'unsupported'
    errorText.value = 'MediaSource not supported in this browser'
    return
  }
  if (started) {
    // Re-attach only (e.g. HMR); ensure the element has our source.
    if (objectUrl) videoEl.src = objectUrl
    return
  }
  started = true
  connect()
  startWatchdog()
}

function stop() {
  intentionalClose = true
  teardownConnection()
  if (watchdog) {
    clearInterval(watchdog)
    watchdog = null
  }
  status.value = 'idle'
}

function reconnectNow() {
  reconnectDelay = RECONNECT_MIN_MS
  scheduleReconnect(0)
}

function connect() {
  if (intentionalClose) return
  status.value = status.value === 'reconnecting' ? 'reconnecting' : 'connecting'
  errorText.value = ''
  initReceived = false
  pending.length = 0

  try {
    ws = new WebSocket(wsUrl())
    ws.binaryType = 'arraybuffer'
  } catch (e) {
    onConnectionError(e instanceof Error ? e.message : 'WebSocket failed')
    return
  }

  ws.onmessage = onWsMessage
  ws.onerror = () => {
    /* close handler drives reconnect */
  }
  ws.onclose = () => {
    if (intentionalClose) return
    if (status.value !== 'reconnecting') status.value = 'reconnecting'
    scheduleReconnect()
  }
}

function onWsMessage(event: MessageEvent) {
  // Text control frame (only "init" / "error").
  if (typeof event.data === 'string') {
    let msg: any
    try {
      msg = JSON.parse(event.data)
    } catch {
      return
    }
    if (msg.type === 'init' && msg.mime) {
      mime = msg.mime
      setupMediaSource()
    } else if (msg.type === 'error') {
      onConnectionError(msg.detail || 'Stream error')
    }
    return
  }

  // Binary: init segment (first) then media fragments.
  const chunk = event.data as ArrayBuffer
  if (!initReceived) {
    initReceived = true
    enqueue(chunk)
  } else {
    enqueue(chunk)
  }
}

function setupMediaSource() {
  // Fresh MediaSource each (re)connection — a MediaSource that has errored
  // can't be reused, and this keeps reconnection logic simple. The <video>
  // element itself persists.
  teardownMediaSourceOnly()

  mediaSource = new MediaSource()
  objectUrl = URL.createObjectURL(mediaSource)
  if (videoEl) videoEl.src = objectUrl

  mediaSource.addEventListener(
    'sourceopen',
    () => {
      if (!mediaSource) return
      try {
        sourceBuffer = mediaSource.addSourceBuffer(mime)
      } catch (e) {
        onConnectionError('Unsupported codec: ' + mime)
        return
      }
      sourceBuffer.mode = 'segments'
      sourceBuffer.addEventListener('updateend', pump)
      pump()
    },
    { once: true },
  )
}

function enqueue(buf: ArrayBuffer) {
  pending.push(buf)
  pump()
}

function pump() {
  if (!sourceBuffer || sourceBuffer.updating || pending.length === 0) return
  const buf = pending.shift() as ArrayBuffer
  try {
    sourceBuffer.appendBuffer(buf)
  } catch (e: any) {
    if (e && e.name === 'QuotaExceededError') {
      // Buffer full: evict everything well behind the playhead and retry.
      pending.unshift(buf)
      evict(true)
    } else {
      onConnectionError('Append failed: ' + (e?.message || e))
    }
    return
  }
  // After a successful append: trim, catch up to live, ensure playing.
  requestAnimationFrame(afterAppend)
}

function afterAppend() {
  if (!videoEl || !sourceBuffer) return
  evict(false)
  catchUpToLive()
  if (videoEl.paused) videoEl.play().catch(() => {})
  if (status.value !== 'live') {
    status.value = 'live'
    reconnectDelay = RECONNECT_MIN_MS
  }
}

function evict(aggressive: boolean) {
  if (!sourceBuffer || !videoEl || sourceBuffer.updating) return
  const buffered = sourceBuffer.buffered
  if (buffered.length === 0) return
  const start = buffered.start(0)
  const cutoff = (videoEl.currentTime || buffered.end(buffered.length - 1)) -
    (aggressive ? 2 : MAX_BUFFER_SECONDS)
  if (cutoff > start + 1) {
    try {
      sourceBuffer.remove(start, cutoff)
    } catch {
      /* ignore */
    }
  }
}

function catchUpToLive() {
  if (!videoEl || !sourceBuffer) return
  const buffered = sourceBuffer.buffered
  if (buffered.length === 0) return
  const liveEdge = buffered.end(buffered.length - 1)
  const behind = liveEdge - videoEl.currentTime
  latencyMs.value = Math.max(0, Math.round(behind * 1000))
  // If we've drifted too far behind (buffering after a stall), jump to live.
  if (behind > LATENCY_CATCHUP_SECONDS || videoEl.currentTime < buffered.start(0)) {
    videoEl.currentTime = Math.max(buffered.start(0), liveEdge - 0.3)
  }
}

function startWatchdog() {
  lastProgressTime = Date.now()
  watchdog = setInterval(() => {
    if (!videoEl) return
    const t = videoEl.currentTime
    if (t !== lastVideoTime) {
      lastVideoTime = t
      lastProgressTime = Date.now()
      if (status.value === 'stalled') status.value = 'live'
      return
    }
    // No progress.
    if (status.value === 'live' && Date.now() - lastProgressTime > STALL_TIMEOUT_MS) {
      status.value = 'stalled'
      // Try a live-edge jump first; if still stuck next tick, reconnect.
      catchUpToLive()
      if (videoEl.paused) videoEl.play().catch(() => {})
    } else if (status.value === 'stalled' && Date.now() - lastProgressTime > STALL_TIMEOUT_MS * 2) {
      // Hard stall — rebuild the connection.
      scheduleReconnect(0)
    }
  }, 1000)
}

function onConnectionError(detail: string) {
  errorText.value = detail
  if (!intentionalClose) {
    status.value = 'reconnecting'
    scheduleReconnect()
  } else {
    status.value = 'error'
  }
}

function scheduleReconnect(delay?: number) {
  teardownConnection()
  if (intentionalClose) return
  const wait = delay ?? reconnectDelay
  if (reconnectTimer) clearTimeout(reconnectTimer)
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null
    connect()
  }, wait)
  reconnectDelay = Math.min(reconnectDelay * 2, RECONNECT_MAX_MS)
}

function teardownConnection() {
  if (ws) {
    ws.onmessage = null
    ws.onerror = null
    ws.onclose = null
    try {
      ws.close()
    } catch {
      /* ignore */
    }
    ws = null
  }
  teardownMediaSourceOnly()
}

function teardownMediaSourceOnly() {
  if (sourceBuffer) {
    try {
      sourceBuffer.removeEventListener('updateend', pump)
    } catch {
      /* ignore */
    }
    sourceBuffer = null
  }
  if (mediaSource) {
    try {
      if (mediaSource.readyState === 'open') mediaSource.endOfStream()
    } catch {
      /* ignore */
    }
    mediaSource = null
  }
  if (objectUrl) {
    try {
      URL.revokeObjectURL(objectUrl)
    } catch {
      /* ignore */
    }
    objectUrl = null
  }
  pending.length = 0
  initReceived = false
}
