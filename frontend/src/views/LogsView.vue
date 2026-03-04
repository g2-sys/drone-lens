<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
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

Chart.register(
  LineController, LineElement, PointElement,
  LinearScale,
  Title, Tooltip, Legend, Filler,
)

const api = useApi()
const toast = useToast()

interface LogEntry {
  id: number
  size: number
  size_mb: number
  time_utc: number
}

const logs = ref<LogEntry[]>([])
const isLoading = ref(false)
const isDownloading = ref(false)
const downloadingId = ref<number | null>(null)

const showGraph = ref(false)
const graphLogId = ref<number | null>(null)
const isParsing = ref(false)
const chartContainer = ref<HTMLCanvasElement | null>(null)
let chartInstance: Chart | null = null

const fieldPresets = [
  { label: 'Attitude', fields: ['ATT.Roll', 'ATT.Pitch', 'ATT.Yaw'] },
  { label: 'Altitude', fields: ['BARO.Alt', 'GPS.Alt'] },
  { label: 'PID Roll', fields: ['PIDR.P', 'PIDR.I', 'PIDR.D', 'PIDR.Tar', 'PIDR.Act'] },
  { label: 'PID Pitch', fields: ['PIDP.P', 'PIDP.I', 'PIDP.D', 'PIDP.Tar', 'PIDP.Act'] },
  { label: 'PID Yaw', fields: ['PIDY.P', 'PIDY.I', 'PIDY.D', 'PIDY.Tar', 'PIDY.Act'] },
  { label: 'Vibration', fields: ['VIBE.VibeX', 'VIBE.VibeY', 'VIBE.VibeZ'] },
  { label: 'Battery', fields: ['BAT.Volt', 'BAT.Curr'] },
  { label: 'Speed', fields: ['GPS.Spd'] },
]

const selectedPreset = ref(0)

async function fetchLogs() {
  isLoading.value = true
  try {
    const res = await api.get('/api/logs')
    logs.value = res.logs
  } catch (e: any) {
    toast.error(`Failed to fetch logs: ${e.message}`)
  } finally {
    isLoading.value = false
  }
}

async function downloadLog(logId: number) {
  isDownloading.value = true
  downloadingId.value = logId
  try {
    const res = await api.post(`/api/logs/${logId}/download`)
    toast.success(`Log ${logId} downloaded (${(res.size / 1024 / 1024).toFixed(1)} MB)`)
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
  } finally {
    isDownloading.value = false
    downloadingId.value = null
  }
}

async function graphLog(logId: number, fields?: string[]) {
  graphLogId.value = logId
  showGraph.value = true
  isParsing.value = true

  const fieldsToFetch = fields || fieldPresets[selectedPreset.value].fields

  try {
    const res = await api.post(`/api/logs/${logId}/parse`, { fields: fieldsToFetch })
    await nextTick()
    if (!chartContainer.value) return

    if (chartInstance) { chartInstance.destroy(); chartInstance = null }

    const colors = ['#3b82f6', '#ef4444', '#22c55e', '#f59e0b', '#a855f7', '#ec4899']

    const datasets = Object.entries(res.fields)
      .filter(([, data]: [string, any]) => data.count > 0)
      .map(([name, data]: [string, any], i: number) => {
        let points = data.data
        if (points.length > 2000) {
          const step = Math.ceil(points.length / 2000)
          points = points.filter((_: any, idx: number) => idx % step === 0)
        }
        return {
          label: name,
          data: points.map((p: number[]) => ({ x: p[0], y: p[1] })),
          borderColor: colors[i % colors.length],
          borderWidth: 1.5,
          pointRadius: 0,
          fill: false,
          tension: 0.1,
        }
      })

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
            title: { display: true, text: 'Time (s)', color: '#8b8fa3' },
            ticks: { color: '#8b8fa3', maxTicksLimit: 10 },
            grid: { color: '#2a2d3a' },
          },
          y: {
            ticks: { color: '#8b8fa3' },
            grid: { color: '#2a2d3a' },
          },
        },
        plugins: {
          legend: {
            labels: { color: '#e2e8f0', boxWidth: 12, padding: 8, font: { size: 11 } },
          },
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

function closeGraph() {
  showGraph.value = false
  graphLogId.value = null
  if (chartInstance) { chartInstance.destroy(); chartInstance = null }
}

function formatDate(utc: number): string {
  if (!utc || utc === 0) return 'Unknown'
  return new Date(utc * 1000).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

onMounted(() => fetchLogs())
</script>

<template>
  <div class="h-full flex flex-col bg-drone-bg">
    <!-- Header -->
    <div class="shrink-0 px-4 py-3 border-b border-drone-border flex items-center justify-between">
      <div>
        <h1 class="text-lg font-bold text-drone-text">Flight Logs</h1>
        <p class="text-xs text-drone-muted">{{ logs.length }} logs on vehicle</p>
      </div>
      <button
        class="px-3 py-1.5 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
        :disabled="isLoading"
        @click="fetchLogs"
      >{{ isLoading ? 'Loading...' : 'Refresh' }}</button>
    </div>

    <!-- Graph view -->
    <div v-if="showGraph" class="flex-1 flex flex-col">
      <div class="shrink-0 px-4 py-2 border-b border-drone-border flex items-center justify-between">
        <span class="text-sm font-bold text-drone-text">Log #{{ graphLogId }}</span>
        <button class="text-xs text-drone-muted" @click="closeGraph">Close</button>
      </div>
      <div class="shrink-0 px-4 py-2 border-b border-drone-border overflow-x-auto">
        <div class="flex gap-1.5 min-w-max">
          <button
            v-for="(preset, i) in fieldPresets" :key="i"
            class="px-2 py-1 rounded text-[10px] font-bold whitespace-nowrap"
            :class="selectedPreset === i ? 'bg-drone-accent text-white' : 'bg-drone-surface border border-drone-border text-drone-muted'"
            @click="selectedPreset = i; graphLog(graphLogId!, preset.fields)"
          >{{ preset.label }}</button>
        </div>
      </div>
      <div class="flex-1 p-2 min-h-0 relative">
        <div v-if="isParsing" class="absolute inset-0 flex items-center justify-center bg-drone-bg/80 z-10">
          <div class="text-sm text-drone-muted animate-pulse">Parsing log data...</div>
        </div>
        <canvas ref="chartContainer" class="w-full h-full" />
      </div>
    </div>

    <!-- Log list -->
    <div v-else class="flex-1 overflow-y-auto">
      <div v-if="isLoading && logs.length === 0" class="p-8 text-center text-drone-muted text-sm">
        <div class="animate-pulse">Fetching log list from vehicle...</div>
      </div>
      <div v-else-if="logs.length === 0" class="p-8 text-center text-drone-muted text-sm">No logs found on vehicle</div>
      <div
        v-for="log in logs" :key="log.id"
        class="flex items-center gap-3 px-4 py-3 border-b border-drone-border/50"
      >
        <div class="w-10 h-10 rounded-lg bg-drone-surface border border-drone-border flex items-center justify-center text-sm font-bold text-drone-accent shrink-0">
          {{ log.id }}
        </div>
        <div class="flex-1 min-w-0">
          <div class="text-sm font-medium text-drone-text">Log #{{ log.id }}</div>
          <div class="text-xs text-drone-muted">{{ log.size_mb }} MB &middot; {{ formatDate(log.time_utc) }}</div>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <button
            class="px-2.5 py-1.5 rounded text-[10px] font-bold bg-drone-surface border border-drone-border text-drone-text"
            :disabled="isDownloading && downloadingId === log.id"
            @click="downloadLog(log.id)"
          >{{ isDownloading && downloadingId === log.id ? 'DL...' : 'Download' }}</button>
          <button class="px-2.5 py-1.5 rounded text-[10px] font-bold bg-blue-500/20 text-blue-400 border border-blue-500/50" @click="graphLog(log.id)">Graph</button>
        </div>
      </div>
    </div>
  </div>
</template>
