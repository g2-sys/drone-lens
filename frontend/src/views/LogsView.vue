<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import 'hammerjs' // enables touch pinch/pan for the zoom plugin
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
import zoomPlugin from 'chartjs-plugin-zoom'

Chart.register(LineController, LineElement, PointElement, LinearScale, Title, Tooltip, Legend, Filler, zoomPlugin)

const api = useApi()
const toast = useToast()

// Flight logs streamed live to the Jetson (one .BIN per flight). Local-only —
// they're already on disk, so listing, graphing and saving are all instant.
interface LogRow {
  filename: string       // local .BIN filename (unique key)
  label: string          // short flight number shown in the avatar
  name: string           // display name
  size_mb: number
  time_utc: number       // file mtime (0 if unknown)
}

const logs = ref<LogRow[]>([])
const isLoading = ref(false)

// Live companion-capture status (recording indicator).
const stream = ref<{ recording: boolean; armed: boolean; blocks: number }>(
  { recording: false, armed: false, blocks: 0 },
)
let streamTimer: ReturnType<typeof setInterval> | null = null

// Graph state.
const showGraph = ref(false)
const graphRow = ref<LogRow | null>(null)
const isParsing = ref(false)
const noData = ref(false)
const chartContainer = ref<HTMLCanvasElement | null>(null)
let chartInstance: Chart | null = null

// Fixed, purpose-built graph types. Each maps to specific DataFlash fields.
interface GraphType { label: string; unit: string; fields: string[] }
const graphTypes: GraphType[] = [
  { label: 'Altitude', unit: 'm', fields: ['BARO.Alt'] },
  { label: 'Ground Speed', unit: 'm/s', fields: ['GPS.Spd'] },
  { label: 'PRY', unit: '°', fields: ['ATT.Roll', 'ATT.Pitch', 'ATT.Yaw'] },
  { label: 'Battery', unit: 'V', fields: ['BAT.Volt'] },
]
const selectedType = ref(0)

async function fetchLogs() {
  isLoading.value = true
  try {
    const local = (await api.get('/api/logs/local')).logs ?? []
    logs.value = local
      .map((l: any): LogRow => ({
        filename: l.filename,
        label: /^(\d+)-/.exec(l.filename)?.[1] ?? '≡',
        name: l.filename,
        size_mb: l.size_mb,
        time_utc: l.mtime ?? 0,
      }))
      .sort((a: LogRow, b: LogRow) => (b.time_utc || 0) - (a.time_utc || 0))
  } catch (e: any) {
    toast.error(`Couldn't load logs: ${e.message}`)
    logs.value = []
  } finally {
    isLoading.value = false
  }
}

async function pollStreamStatus() {
  try {
    const s = await api.get('/api/logs/stream/status')
    stream.value = { recording: !!s.recording, armed: !!s.armed, blocks: s.blocks ?? 0 }
  } catch {
    stream.value = { recording: false, armed: false, blocks: 0 }
  }
}

function parseUrl(row: LogRow): string {
  return `/api/logs/local/${encodeURIComponent(row.filename)}/parse`
}
function fileUrl(row: LogRow): string {
  return `/api/logs/local/${encodeURIComponent(row.filename)}/file`
}

function saveBin(row: LogRow) {
  const a = document.createElement('a')
  a.href = fileUrl(row)
  a.download = row.filename
  document.body.appendChild(a)
  a.click()
  a.remove()
}

async function deleteLog(row: LogRow) {
  if (!confirm(`Delete flight log "${row.filename}"? This cannot be undone.`)) return
  try {
    await api.del(`/api/logs/local/${encodeURIComponent(row.filename)}`)
    toast.success('Log deleted')
    fetchLogs()
  } catch (e: any) {
    toast.error(`Delete failed: ${e.message}`)
  }
}

function cssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v ? `rgb(${v})` : fallback
}

const SERIES = ['#3b82f6', '#ef4444', '#22c55e', '#f59e0b', '#a855f7', '#ec4899', '#14b8a6', '#eab308']

async function renderChart(row: LogRow, type: GraphType) {
  isParsing.value = true
  noData.value = false
  try {
    const res = await api.post(parseUrl(row), { fields: type.fields })
    await nextTick()
    if (!chartContainer.value) return
    if (chartInstance) { chartInstance.destroy(); chartInstance = null }

    // Collect present series and the global time/value extents for default framing.
    let minX = Infinity, maxX = -Infinity, yMin = Infinity, yMax = -Infinity
    const raw = Object.entries(res.fields).filter(([, d]: [string, any]) => d.count > 0)
    for (const [, d] of raw) {
      for (const p of (d as any).data as number[][]) {
        if (p[0] < minX) minX = p[0]
        if (p[0] > maxX) maxX = p[0]
        if (p[1] < yMin) yMin = p[1]
        if (p[1] > yMax) yMax = p[1]
      }
    }

    if (raw.length === 0 || !isFinite(minX)) {
      noData.value = true
      return
    }

    // X: rebase so the flight starts at t=0 and ends at its duration.
    const datasets = raw.map(([name, d]: [string, any], i: number) => {
      let pts: number[][] = d.data
      if (pts.length > 2000) {
        const step = Math.ceil(pts.length / 2000)
        pts = pts.filter((_, idx) => idx % step === 0)
      }
      return {
        label: name,
        data: pts.map((p) => ({ x: p[0] - minX, y: p[1] })),
        borderColor: SERIES[i % SERIES.length],
        borderWidth: 1.5,
        pointRadius: 0,
        fill: false,
        tension: 0.1,
      }
    })

    const duration = maxX - minX
    // Y: hug the data min→max (guard the flat/single-value case).
    if (yMin === yMax) { yMin -= 1; yMax += 1 }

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
            min: 0,
            max: duration,
            title: { display: true, text: 'Time (s)', color: muted },
            ticks: { color: muted, maxTicksLimit: 10 },
            grid: { color: grid },
          },
          y: {
            min: yMin,
            max: yMax,
            grace: 0,
            title: { display: true, text: type.unit, color: muted },
            ticks: { color: muted },
            grid: { color: grid },
          },
        },
        plugins: {
          legend: { display: datasets.length > 1, labels: { color: text, boxWidth: 12, padding: 8, font: { size: 11 } } },
          tooltip: { mode: 'index', intersect: false },
          zoom: {
            pan: { enabled: true, mode: 'xy' },
            zoom: {
              wheel: { enabled: true },
              pinch: { enabled: true },
              mode: 'x',
            },
          },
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

function resetZoom() {
  chartInstance?.resetZoom()
}

function graphLog(row: LogRow) {
  graphRow.value = row
  showGraph.value = true
  selectedType.value = 0
  renderChart(row, graphTypes[0])
}

function selectType(i: number) {
  selectedType.value = i
  if (graphRow.value) renderChart(graphRow.value, graphTypes[i])
}

function closeGraph() {
  showGraph.value = false
  graphRow.value = null
  if (chartInstance) { chartInstance.destroy(); chartInstance = null }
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
          class="px-3 py-1.5 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
          :disabled="isLoading"
          @click="fetchLogs"
        >{{ isLoading ? 'Loading…' : 'Refresh' }}</button>
      </div>
    </div>

    <!-- Graph view -->
    <div v-if="showGraph" class="flex-1 flex flex-col min-h-0">
      <div class="shrink-0 px-4 py-2 border-b border-drone-border flex items-center justify-between gap-2">
        <span class="text-sm font-bold text-drone-text truncate">{{ graphRow?.name }}</span>
        <div class="flex items-center gap-3 shrink-0">
          <button class="text-xs text-drone-muted" @click="resetZoom">Reset zoom</button>
          <button class="text-xs text-drone-muted" @click="closeGraph">Close</button>
        </div>
      </div>

      <!-- Graph-type selector -->
      <div class="shrink-0 px-3 py-2 border-b border-drone-border overflow-x-auto">
        <div class="flex gap-1.5 min-w-max items-center">
          <button
            v-for="(t, i) in graphTypes" :key="t.label"
            class="px-3 py-1 rounded text-[11px] font-bold whitespace-nowrap"
            :class="selectedType === i ? 'bg-drone-accent text-white' : 'bg-drone-surface border border-drone-border text-drone-muted'"
            @click="selectType(i)"
          >{{ t.label }}</button>
        </div>
      </div>

      <div class="flex-1 p-2 min-h-0 relative">
        <div
          v-if="isParsing"
          class="absolute inset-0 flex items-center justify-center bg-drone-bg/85 z-10 px-6 text-center"
        >
          <div class="text-sm text-drone-muted animate-pulse">Parsing log data…</div>
        </div>
        <div
          v-else-if="noData"
          class="absolute inset-0 flex items-center justify-center px-6 text-center pointer-events-none"
        >
          <div class="text-sm text-drone-muted">
            {{ graphTypes[selectedType].label }} not recorded in this log.
          </div>
        </div>
        <canvas ref="chartContainer" class="w-full h-full" />
      </div>
    </div>

    <!-- Log list -->
    <div v-else class="flex-1 overflow-y-auto">
      <div v-if="isLoading && logs.length === 0" class="p-8 text-center text-drone-muted text-sm animate-pulse">
        Fetching logs…
      </div>
      <div v-else-if="logs.length === 0" class="p-8 text-center text-drone-muted text-sm">
        No flights recorded yet — logs capture automatically when you arm.
      </div>

      <button
        v-for="log in logs" :key="log.filename"
        class="w-full text-left flex items-center gap-3 px-4 py-3 border-b border-drone-border/50 active:bg-drone-surface/60"
        @click="graphLog(log)"
      >
        <div class="w-10 h-10 rounded-lg bg-drone-surface border border-drone-border flex items-center justify-center text-sm font-bold text-drone-accent shrink-0">
          {{ log.label }}
        </div>
        <div class="flex-1 min-w-0">
          <div class="text-sm font-medium text-drone-text flex items-center gap-1.5 truncate">
            {{ log.name }}
            <span class="text-[9px] font-bold px-1.5 py-0.5 rounded bg-drone-accent/15 text-drone-accent border border-drone-accent/40">JETSON</span>
          </div>
          <div class="text-xs text-drone-muted truncate">
            {{ log.size_mb }} MB<span v-if="formatDate(log.time_utc)"> · {{ formatDate(log.time_utc) }}</span>
          </div>
        </div>
        <div class="flex gap-1 shrink-0">
          <button
            class="w-8 h-8 flex items-center justify-center rounded bg-drone-surface border border-drone-border text-drone-muted"
            title="Save .bin"
            @click.stop="saveBin(log)"
          >
            <svg viewBox="0 0 24 24" class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></svg>
          </button>
          <button
            class="w-8 h-8 flex items-center justify-center rounded bg-drone-danger/10 border border-drone-danger/40 text-drone-danger"
            title="Delete log"
            @click.stop="deleteLog(log)"
          >
            <svg viewBox="0 0 24 24" class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /></svg>
          </button>
        </div>
      </button>
    </div>
  </div>
</template>
