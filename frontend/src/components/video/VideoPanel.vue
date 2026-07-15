<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useApi } from '@/composables/useApi'

interface VideoInfo {
  enabled: boolean
  source_type: string
  webrtc_endpoint?: string
  external_url?: string
  gst_available?: boolean
  gst_error?: string
}

const props = withDefaults(defineProps<{
  compact?: boolean
}>(), {
  compact: false,
})

const api = useApi()
const videoEl = ref<HTMLVideoElement | null>(null)
const info = ref<VideoInfo | null>(null)
const status = ref<'idle' | 'connecting' | 'connected' | 'external' | 'disabled' | 'error'>('idle')
const errorText = ref('')

let pc: RTCPeerConnection | null = null
let ws: WebSocket | null = null

async function loadInfo() {
  info.value = await api.get('/api/video/info')
}

function websocketUrl(endpoint = '/ws/video') {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}${endpoint}`
}

async function connect() {
  disconnect()
  errorText.value = ''
  status.value = 'connecting'

  try {
    await loadInfo()
    if (!info.value?.enabled) {
      status.value = 'disabled'
      return
    }
    if (info.value.source_type === 'webrtc' && info.value.external_url) {
      status.value = 'external'
      return
    }
    if (!info.value.gst_available) {
      throw new Error(info.value.gst_error || 'GStreamer WebRTC is unavailable')
    }

    // No STUN/TURN: the Jetson and ground station share the Microhard
    // 192.168.2.x network, so host ICE candidates carry the stream directly.
    // Keeps the video path self-contained (no internet dependency over RF).
    pc = new RTCPeerConnection({
      iceServers: [],
    })

    pc.ontrack = (event) => {
      if (videoEl.value && event.streams[0]) {
        videoEl.value.srcObject = event.streams[0]
      }
    }
    pc.onconnectionstatechange = () => {
      if (pc?.connectionState === 'connected') status.value = 'connected'
      if (pc?.connectionState === 'failed') {
        status.value = 'error'
        errorText.value = 'WebRTC connection failed'
      }
    }

    ws = new WebSocket(websocketUrl(info.value.webrtc_endpoint))
    ws.onmessage = async (event) => {
      try {
        const message = JSON.parse(event.data)
        if (message.type === 'offer' && pc && ws) {
          await pc.setRemoteDescription({ type: 'offer', sdp: message.sdp })
          const answer = await pc.createAnswer()
          await pc.setLocalDescription(answer)
          ws.send(JSON.stringify({ type: 'answer', sdp: answer.sdp }))
        } else if (message.type === 'ice' && pc) {
          await pc.addIceCandidate(message.candidate)
        } else if (message.type === 'external') {
          info.value = { ...(info.value || {}), external_url: message.url, source_type: 'webrtc', enabled: true }
          status.value = 'external'
        } else if (message.type === 'error') {
          status.value = 'error'
          errorText.value = message.detail || 'Video signaling failed'
          disconnect(false)
        }
      } catch (e) {
        status.value = 'error'
        errorText.value = e instanceof Error ? e.message : 'Video signaling failed'
        disconnect(false)
      }
    }
    ws.onerror = () => {
      status.value = 'error'
      errorText.value = 'Video signaling socket failed'
    }

    pc.onicecandidate = (event) => {
      if (event.candidate && ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'ice', candidate: event.candidate.toJSON() }))
      }
    }
  } catch (e) {
    status.value = 'error'
    errorText.value = e instanceof Error ? e.message : 'Video connection failed'
    disconnect(false)
  }
}

function disconnect(resetStatus = true) {
  ws?.close()
  pc?.close()
  ws = null
  pc = null
  if (videoEl.value) {
    videoEl.value.srcObject = null
  }
  if (resetStatus) {
    status.value = 'idle'
    errorText.value = ''
  }
}

onMounted(() => {
  connect()
})

onUnmounted(() => {
  disconnect()
})
</script>

<template>
  <section class="w-full h-full bg-black relative overflow-hidden">
    <video
      ref="videoEl"
      class="w-full h-full object-cover"
      autoplay
      muted
      playsinline
    />

    <iframe
      v-if="status === 'external' && info?.external_url"
      :src="info.external_url"
      class="absolute inset-0 w-full h-full border-0 bg-black"
      allow="autoplay; fullscreen; camera; microphone"
    />

    <div
      v-if="status !== 'connected' && status !== 'external'"
      class="absolute inset-0 flex items-center justify-center bg-black text-center px-4"
    >
      <div>
        <p class="text-xs font-bold text-drone-muted uppercase tracking-wide">
          {{ status === 'connecting' ? 'Connecting' : status === 'disabled' ? 'Video Disabled' : status === 'error' ? 'Video Error' : 'Video' }}
        </p>
        <p v-if="errorText" class="mt-1 text-xs text-drone-danger max-w-xs">{{ errorText }}</p>
        <button
          v-if="status === 'error' || status === 'idle'"
          class="mt-3 px-3 py-1.5 rounded border border-drone-border bg-drone-surface text-xs font-bold text-drone-text"
          @click="connect"
        >
          Retry
        </button>
      </div>
    </div>

    <div class="absolute top-2 left-2 flex items-center gap-2">
      <span
        class="w-2 h-2 rounded-full"
        :class="status === 'connected' || status === 'external' ? 'bg-drone-success' : status === 'error' ? 'bg-drone-danger' : 'bg-drone-warning'"
      />
      <span v-if="!props.compact" class="text-[10px] font-bold uppercase text-white/80">
        {{ info?.source_type || 'video' }}
      </span>
    </div>
  </section>
</template>
