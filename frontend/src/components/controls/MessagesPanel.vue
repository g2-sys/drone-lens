<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import { useApi } from '@/composables/useApi'
import { useTelemetry } from '@/composables/useTelemetry'

interface Msg {
  seq: number
  time: number
  severity: number
  severity_name: string
  text: string
}

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const api = useApi()
const telemetry = useTelemetry()

// Stored seq-ascending; displayed newest-first.
const messages = ref<Msg[]>([])
const ordered = computed(() => [...messages.value].reverse())
const listEl = ref<HTMLElement | null>(null)
let haveSeq = 0

async function loadAll() {
  try {
    const res: { messages?: Msg[] } = await api.get('/api/messages')
    messages.value = res.messages ?? []
    haveSeq = messages.value.length ? messages.value[messages.value.length - 1].seq : 0
    await nextTick()
    if (listEl.value) listEl.value.scrollTop = 0 // newest is at the top
  } catch {
    // ignore — panel just stays with what it has
  }
}

async function loadNew() {
  try {
    const res: { messages?: Msg[] } = await api.get(`/api/messages?since=${haveSeq}`)
    const incoming = res.messages ?? []
    if (!incoming.length) return
    const el = listEl.value
    const atTop = !el || el.scrollTop < 8
    const oldHeight = el ? el.scrollHeight : 0
    messages.value.push(...incoming)
    if (messages.value.length > 200) messages.value = messages.value.slice(-200)
    haveSeq = incoming[incoming.length - 1].seq
    await nextTick()
    if (!el) return
    // New messages render at the top. Stay pinned to the top if already there;
    // otherwise keep the older message the user is reading in place.
    if (atTop) el.scrollTop = 0
    else el.scrollTop += el.scrollHeight - oldHeight
  } catch {
    // ignore
  }
}

function severityClass(sev: number): string {
  if (sev <= 3) return 'text-drone-danger'
  if (sev === 4) return 'text-drone-warning'
  return 'text-drone-text/80'
}

function fmtTime(t: number): string {
  return new Date(t * 1000).toLocaleTimeString([], { hour12: false })
}

// Load the full buffer when the panel opens.
watch(() => props.open, (open) => {
  if (open) loadAll()
})

// Append live whenever the backend reports new STATUSTEXT (10 Hz telemetry seq).
watch(() => telemetry.lastStatusSeq, () => {
  if (props.open) loadNew()
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed left-2 top-36 z-[1400] w-[280px] max-w-[calc(100vw-1rem)] h-[400px] max-h-[calc(100vh-8rem)] flex flex-col bg-drone-surface/95 backdrop-blur-sm border border-drone-border rounded-xl shadow-2xl"
    >
      <!-- Header -->
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border shrink-0">
        <h3 class="text-sm font-bold text-drone-text">Messages</h3>
        <button
          class="w-7 h-7 flex items-center justify-center rounded-lg text-drone-muted hover:text-drone-text"
          aria-label="Close messages"
          @click="emit('close')"
        >
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </div>

      <!-- Scrollable log (newest at bottom) -->
      <div ref="listEl" class="flex-1 overflow-y-auto px-3 py-2 space-y-1 font-mono text-xs">
        <p v-if="!messages.length" class="text-drone-muted text-center py-6">No messages</p>
        <div v-for="m in ordered" :key="m.seq" class="flex gap-2 leading-snug">
          <span class="text-drone-muted/70 shrink-0 tabular-nums">{{ fmtTime(m.time) }}</span>
          <span :class="severityClass(m.severity)" class="break-words min-w-0">{{ m.text }}</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>
