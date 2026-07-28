<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useTelemetry } from '@/composables/useTelemetry'
import {
  Chart,
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  Title,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js'

Chart.register(LineController, LineElement, PointElement, LinearScale, Title, Tooltip, Legend, Filler)

const api = useApi()
const toast = useToast()
const telemetry = useTelemetry()

interface LogRow {
  key: string            // stable unique row key
  id: number | null      // FC log id (null for Jetson-streamed-only logs)
  filename: string | null // local filename (for streamed logs / instant graph)
  label: string          // short id shown in the avatar
  name: string           // display name
  size_mb: number
  time_utc: number       // 0 if unknown
  local: boolean         // already on the Jetson
  streamed: boolean      // captured live on the Jetson (no download needed)
}

const logs = ref<LogRow[]>([])
const localIds = ref<Set<number>>(new Set())
const isLoading = ref(false)
const fcError = ref('')

// Live companion-capture status (recording indicator).
const stream = ref<{ recording: boolean; armed: boolean; blocks: number }>(
  { recording: false, armed: false, blocks: 0 },
)
let streamTimer: ReturnType<typeof setInterval> | null = null

// Download progress (shared — one FC download at a time).
const dl = ref<{ key: string | null; active: boolean; percent: number; received: number; total: number }>(
  { key: null, active: false, percent: 0, received: 0, total: 0 },
)
let pollTimer: ReturnType<typeof setInterval> | null = null

// Graph state.
const showGraph = ref(false)
const graphRow = ref<LogRow | null>(null)
const isParsing = ref(false)
const chartContainer = ref<HTMLCanvasElement | null>(null)
let chartInstance: Chart | null = null

const fieldPresets = [
  { label: 'Attitude', fields: ['ATT.Roll', 'ATT.Pitch', 'ATT.Yaw'] },
  { label: 'Altitude', fields: ['BARO.Alt', 'GPS.Alt'] },
  { label: 'PID Roll', fields: ['PIDR.Tar', 'PIDR.Act', 'PIDR.P', 'PIDR.I', 'PIDR.D'] },
  { label: 'PID Pitch', fields: ['PIDP.Tar', 'PIDP.Act', 'PIDP.P', 'PIDP.I', 'PIDP.D'] },
  { label: 'PID Yaw', fields: ['PIDY.Tar', 'PIDY.Act', 'PIDY.P', 'PIDY.I', 'PIDY.D'] },
  { label: 'Vibration', fields: ['VIBE.VibeX', 'VIBE.VibeY', 'VIBE.VibeZ'] },
  { label: 'Battery', fields: ['BAT.Volt', 'BAT.Curr'] },
  { label: 'Speed', fields: ['GPS.Spd'] },
]
const selectedPreset = ref(0)
const customField = ref('')

function mb(bytes: number): number {
  return Math.round((bytes / (1024 * 1024)) * 10) / 10
}

async function fetchLogs() {
  isLoading.value = true
  fcError.value = ''
  // Local logs first — always available, independent of the link.
  let local: any[] = []
  try {
    local = (await api.get('/api/logs/local')).logs ?? []
  } catch {
    local = []
  }
  localIds.value = new Set(local.filter((l: any) => l.log_id != null).map((l: any) => l.log_id))

  // Flight-controller list (may fail when disconnected / not recording to SD).
  let fc: any[] = []
  try {
    fc = (await api.get('/api/logs')).logs ?? []
  } catch (e: any) {
    fcError.value = e.message
  }

  const rows = new Map<string, LogRow>()
  // FC logs (integer id, pulled on demand over MAVLink).
  for (const l of fc) {
    const key = `fc:${l.id}`
    rows.set(key, {
      key, id: l.id, filename: null, label: String(l.id), name: `Log #${l.id}`,
      size_mb: l.size_mb, time_utc: l.time_utc, local: localIds.value.has(l.id), streamed: false,
    })
  }
  // Local files: downloaded FC logs (log_XXXX.bin) + Jetson-streamed .BIN.
  for (const l of local) {
    if (l.log_id != null) {
      const key = `fc:${l.log_id}`
      if (!rows.has(key)) {
        rows.set(key, {
          key, id: l.log_id, filename: null, label: String(l.log_id), name: `Log #${l.log_id}`,
          size_mb: l.size_mb, time_utc: 0, local: true, streamed: false,
        })
      }
    } else {
      // Jetson-streamed capture — instant graph, no download.
      const key = `local:${l.filename}`
      const num = /^(\d+)-/.exec(l.filename)?.[1] ?? ''
      rows.set(key, {
        key, id: null, filename: l.filename, label: num || '≡', name: l.filename,
        size_mb: l.size_mb, time_utc: l.mtime ?? 0, local: true, streamed: true,
      })
    }
  }
  logs.value = [...rows.values()].sort((a, b) => (b.time_utc || 0) - (a.time_utc || 0) || (b.id ?? 0) - (a.id ?? 0))
  isLoading.value = false
}

async function pollStreamStatus() {
  try {
    const s = await api.get('/api/logs/stream/status')
    stream.value = { recording: !!s.recording, armed: !!s.armed, blocks: s.blocks ?? 0 }
  } catch {
    stream.value = { recording: false, armed: false, blocks: 0 }
  }
}

function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

/** URLs for parsing/serving a row's .BIN (streamed = by filename, FC = by id). */
function parseUrl(row: LogRow): string {
  return row.streamed
    ? `/api/logs/local/${encodeURIComponent(row.filename!)}/parse`
    : `/api/logs/${row.id}/parse`
}
function fileUrl(row: LogRow): string {
  return row.streamed
    ? `/api/logs/local/${encodeURIComponent(row.filename!)}/file`
    : `/api/logs/${row.id}/file`
}

/** Ensure an FC log's .bin is on the Jetson; download it (with live progress) if not.
 *  Streamed logs are already local, so this is a no-op for them. */
async function ensureDownloaded(row: LogRow): Promise<boolean> {
  if (row.streamed || row.local || row.id == null) return true
  const logId = row.id
  dl.value = { key: row.key, active: true, percent: 0, received: 0, total: 0 }
  stopPoll()
  pollTimer = setInterval(async () => {
    try {
      const p = await api.get(`/api/logs/${logId}/progress`)
      if (dl.value.key === row.key) {
        dl.value.percent = p.percent
        dl.value.received = p.received_bytes
        dl.value.total = p.total_bytes
      }
    } catch {
      // ignore transient poll errors
    }
  }, 500)
  try {
    await api.post(`/api/logs/${logId}/download`)
    localIds.value.add(logId)
    row.local = true
    return true
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
    return false
  } finally {
    stopPoll()
    dl.value.active = false
  }
}

async function saveBin(row: LogRow) {
  const ok = await ensureDownloaded(row)
  if (!ok) return
  const a = document.createElement('a')
  a.href = fileUrl(row)
  a.download = row.streamed ? row.filename! : `log_${row.id}.bin`
  document.body.appendChild(a)
  a.click()
  a.remove()
}

function cssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v ? `rgb(${v})` : fallback
}

const SERIES = ['#3b82f6', '#ef4444', '#22c55e', '#f59e0b', '#a855f7', '#ec4899', '#14b8a6', '#eab308']

async function renderChart(row: LogRow, fields: string[]) {
  isParsing.value = true
  try {
    const res = await api.post(parseUrl(row), { fields })
    await nextTick()
    if (!chartContainer.value) return
    if (chartInstance) { chartInstance.destroy(); chartInstance = null }

    const datasets = Object.entries(res.fields)
      .filter(([, d]: [string, any]) => d.count > 0)
      .map(([name, d]: [string, any], i: number) => {
        let pts = d.data
        if (pts.length > 2000) {
          const step = Math.ceil(pts.length / 2000)
          pts = pts.filter((_: any, idx: number) => idx % step === 0)
        }
        return {
          label: name,
          data: pts.map((p: number[]) => ({ x: p[0], y: p[1] })),
          borderColor: SERIES[i % SERIES.length],
          borderWidth: 1.5,
          pointRadius: 0,
          fill: false,
          tension: 0.1,
        }
      })

    if (datasets.length === 0) {
      toast.warning('No data for those fields in this log')
    }

    const muted = cssVar('--drone-muted', '#94a3b8')
    const grid = cssVar('--drone-border', '#2a2d3a')
    const text = cssVar('--drone-text', '#e2e8f0')

    chartInstance = new Chart(chartContainer.value, {
      type: 'line',
      data: { datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        scales: {
          x: {
            type: 'linear',
            title: { display: true, text: 'Time (s)', color: muted },
            ticks: { color: muted, maxTicksLimit: 10 },
            grid: { color: grid },
          },
          y: { ticks: { color: muted }, grid: { color: grid } },
        },
        plugins: {
          legend: { labels: { color: text, boxWidth: 12, padding: 8, font: { size: 11 } } },
          tooltip: { mode: 'index', intersect: false },
        },
        interaction: { mode: 'nearest', axis: 'x', intersect: false },
      },
    })
  } catch (e: any) {
    toast.error(`Parse failed: ${e.message}`)
  } finally {
    isParsing.value = false
  }
}

async function graphLog(row: LogRow, fields?: string[]) {
  graphRow.value = row
  showGraph.value = true
  const ok = await ensureDownloaded(row)
  if (!ok) return
  await renderChart(row, fields ?? fieldPresets[selectedPreset.value].fields)
}

function selectPreset(i: number) {
  selectedPreset.value = i
  if (graphRow.value) renderChart(graphRow.value, fieldPresets[i].fields)
}

function plotCustom() {
  const fields = customField.value.split(/[\s,]+/).map((s) => s.trim()).filter((s) => s.includes('.'))
  if (!fields.length) {
    toast.error('Enter fields like "RATE.R, RATE.P"')
    return
  }
  if (graphRow.value) {
    selectedPreset.value = -1
    renderChart(graphRow.value, fields)
  }
}

function closeGraph() {
  showGraph.value = false
  graphRow.value = null
  if (chartInstance) { chartInstance.destroy(); chartInstance = null }
}

async function eraseAll() {
  if (!confirm('Erase ALL logs on the vehicle? This cannot be undone.')) return
  try {
    await api.del('/api/logs/erase')
    toast.success('Erase command sent')
    fetchLogs()
  } catch (e: any) {
    toast.error(`Erase failed: ${e.message}`)
  }
}

function formatDate(utc: number): string {
  if (!utc) return ''
  return new Date(utc * 1000).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

onMounted(() => {
  fetchLogs()
  pollStreamStatus()
  streamTimer = setInterval(pollStreamStatus, 2000)
})
onUnmounted(() => {
  stopPoll()
  if (streamTimer) clearInterval(streamTimer)
  if (chartInstance) chartInstance.destroy()
})
</script>

<template>
  <div class="h-full flex flex-col bg-drone-bg">
    <!-- Header -->
    <div class="shrink-0 px-4 py-3 border-b border-drone-border flex items-center justify-between gap-2">
      <div class="min-w-0">
        <h1 class="text-lg font-bold text-drone-text flex items-center gap-2">
          Flight Logs
          <span
            v-if="stream.recording"
            class="inline-flex items-center gap-1 text-[10px] font-bold px-1.5 py-0.5 rounded bg-drone-danger/15 text-drone-danger border border-drone-danger/40"
          >
            <span class="w-1.5 h-1.5 rounded-full bg-drone-danger animate-pulse" /> REC
          </span>
        </h1>
        <p class="text-xs text-drone-muted truncate">
          {{ logs.length }} logs<span v-if="stream.recording"> · capturing {{ stream.blocks }} blocks</span>
        </p>
      </div>
      <div class="flex gap-1.5 shrink-0">
        <button
          class="px-3 py-1.5 rounded-lg text-xs font-bold bg-drone-danger/15 text-drone-danger border border-drone-danger/40"
          @click="eraseAll"
        >Erase</button>
        <button
          class="px-3 py-1.5 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
          :disabled="isLoading"
          @click="fetchLogs"
        >{{ isLoading ? 'Loading…' : 'Refresh' }}</button>
      </div>
    </div>

    <!-- Graph view -->
    <div v-if="showGraph" class="flex-1 flex flex-col min-h-0">
      <div class="shrink-0 px-4 py-2 border-b border-drone-border flex items-center justify-between">
        <span class="text-sm font-bold text-drone-text truncate">{{ graphRow?.name }}</span>
        <button class="text-xs text-drone-muted" @click="closeGraph">Close</button>
      </div>
      <div class="shrink-0 px-3 py-2 border-b border-drone-border overflow-x-auto">
        <div class="flex gap-1.5 min-w-max items-center">
          <button
            v-for="(preset, i) in fieldPresets" :key="i"
            class="px-2 py-1 rounded text-[10px] font-bold whitespace-nowrap"
            :class="selectedPreset === i ? 'bg-drone-accent text-white' : 'bg-drone-surface border border-drone-border text-drone-muted'"
            @click="selectPreset(i)"
          >{{ preset.label }}</button>
          <input
            v-model="customField"
            placeholder="RATE.R, RATE.P"
            class="ml-1 w-32 bg-drone-bg border border-drone-border rounded px-2 py-1 text-[10px] font-mono text-drone-text"
            @keyup.enter="plotCustom"
          />
          <button
            class="px-2 py-1 rounded text-[10px] font-bold bg-drone-surface border border-drone-border text-drone-text"
            @click="plotCustom"
          >Plot</button>
        </div>
      </div>
      <div class="flex-1 p-2 min-h-0 relative">
        <div
          v-if="(dl.active && dl.key === graphRow?.key) || isParsing"
          class="absolute inset-0 flex flex-col items-center justify-center bg-drone-bg/85 z-10 px-6 text-center"
        >
          <template v-if="dl.active && dl.key === graphRow?.key">
            <div class="text-sm text-drone-text font-bold mb-2">Downloading log… {{ Math.round(dl.percent) }}%</div>
            <div class="w-full max-w-xs h-2 rounded-full bg-drone-surface border border-drone-border overflow-hidden">
              <div class="h-full bg-drone-accent transition-all" :style="{ width: dl.percent + '%' }" />
            </div>
            <div class="text-[10px] text-drone-muted mt-1 font-mono">{{ mb(dl.received) }} / {{ mb(dl.total) }} MB</div>
          </template>
          <div v-else class="text-sm text-drone-muted animate-pulse">Parsing log data…</div>
        </div>
        <canvas ref="chartContainer" class="w-full h-full" />
      </div>
    </div>

    <!-- Log list -->
    <div v-else class="flex-1 overflow-y-auto">
      <div v-if="fcError && logs.length === 0" class="px-4 py-3 text-xs text-drone-warning border-b border-drone-border">
        Can't reach the flight controller ({{ telemetry.connected ? 'no logs' : 'disconnected' }}). Showing downloaded logs only.
      </div>
      <div v-if="isLoading && logs.length === 0" class="p-8 text-center text-drone-muted text-sm animate-pulse">
        Fetching logs…
      </div>
      <div v-else-if="logs.length === 0" class="p-8 text-center text-drone-muted text-sm">No logs found</div>

      <div
        v-for="log in logs" :key="log.key"
        class="flex items-center gap-3 px-4 py-3 border-b border-drone-border/50"
      >
        <div class="w-10 h-10 rounded-lg bg-drone-surface border border-drone-border flex items-center justify-center text-sm font-bold text-drone-accent shrink-0">
          {{ log.label }}
        </div>
        <div class="flex-1 min-w-0">
          <div class="text-sm font-medium text-drone-text flex items-center gap-1.5 truncate">
            {{ log.name }}
            <span v-if="log.streamed" class="text-[9px] font-bold px-1.5 py-0.5 rounded bg-drone-accent/15 text-drone-accent border border-drone-accent/40">JETSON</span>
            <span v-else-if="log.local" class="text-[9px] font-bold px-1.5 py-0.5 rounded bg-drone-success/15 text-drone-success border border-drone-success/40">ON DEVICE</span>
          </div>
          <div class="text-xs text-drone-muted truncate">
            {{ log.size_mb }} MB<span v-if="formatDate(log.time_utc)"> · {{ formatDate(log.time_utc) }}</span>
          </div>
          <!-- inline row download progress -->
          <div v-if="dl.active && dl.key === log.key" class="mt-1 h-1 rounded-full bg-drone-border overflow-hidden">
            <div class="h-full bg-drone-accent transition-all" :style="{ width: dl.percent + '%' }" />
          </div>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <button
            class="px-2.5 py-1.5 rounded text-[10px] font-bold bg-drone-surface border border-drone-border text-drone-text"
            :disabled="dl.active"
            @click="saveBin(log)"
          >Save .bin</button>
          <button
            class="px-2.5 py-1.5 rounded text-[10px] font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
            :disabled="dl.active"
            @click="graphLog(log)"
          >Graph</button>
        </div>
      </div>
    </div>
  </div>
</template>
