<script setup lang="ts">
import { ref, computed } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'

const t = useTelemetry()

interface Metric {
  id: string
  label: string
  value: () => string
  unit?: string
  sub?: () => string
  color?: () => string
  // Two equally-prominent readings shown side by side instead of value/sub.
  split?: { label: string; value: () => string; unit?: string }[]
}

function fmtTime(s: number): string {
  const m = Math.floor(s / 60)
  const sec = Math.floor(s % 60)
  return `${m}:${sec.toString().padStart(2, '0')}`
}
function batteryColor(): string {
  const p = t.remaining
  if (p < 0) return 'text-drone-muted'
  if (p < 20) return 'text-drone-danger'
  if (p < 40) return 'text-drone-warning'
  return 'text-drone-text'
}
function gpsColor(): string {
  return t.fixType >= 3 ? 'text-drone-success' : t.fixType >= 2 ? 'text-drone-warning' : 'text-drone-danger'
}
function linkColor(): string {
  const ms = t.linkLatency
  if (ms < 0) return 'text-drone-danger' // no reply / disconnected
  if (ms < 120) return 'text-drone-success'
  if (ms < 300) return 'text-drone-warning'
  return 'text-drone-danger'
}

// Catalog of in-flight data points a cell can show.
const catalog: Metric[] = [
  { id: 'alt', label: 'Alt', unit: 'm', value: () => t.altRel.toFixed(1),
    sub: () => `${t.climbRate >= 0 ? '▲' : '▼'}${Math.abs(t.climbRate).toFixed(1)} m/s` },
  { id: 'altMsl', label: 'MSL', unit: 'm', value: () => t.altMsl.toFixed(1) },
  { id: 'gndSpeed', label: 'Gnd Spd', unit: 'm/s', value: () => t.groundspeed.toFixed(1) },
  { id: 'airSpeed', label: 'Air Spd', unit: 'm/s', value: () => t.airspeed.toFixed(1) },
  { id: 'climb', label: 'Climb', unit: 'm/s', value: () => t.climbRate.toFixed(1),
    color: () => (t.climbRate >= 0 ? 'text-drone-success' : 'text-drone-warning') },
  { id: 'heading', label: 'HDG', unit: '°', value: () => String(Math.round(t.heading)) },
  { id: 'distHome', label: 'Dist Home', unit: 'm', value: () => t.distanceToHome.toFixed(0) },
  { id: 'throttle', label: 'Throttle', unit: '%', value: () => String(Math.round(t.throttle)) },
  { id: 'battPct', label: 'Batt', unit: 'V', color: batteryColor,
    value: () => t.voltage.toFixed(1),
    sub: () => `${t.remaining >= 0 ? t.remaining + '%' : '--'} ${t.current.toFixed(1)}A` },
  { id: 'power', label: 'Power', unit: 'W', value: () => (t.voltage * t.current).toFixed(0),
    split: [
      { label: 'Drone', unit: 'W', value: () => (t.voltage * t.current).toFixed(0) },
      { label: 'Jetson', unit: 'W', value: () => t.jetsonPower.toFixed(1) },
    ] },
  { id: 'current', label: 'Current', unit: 'A', value: () => t.current.toFixed(1) },
  { id: 'gps', label: 'GPS', color: gpsColor, value: () => t.gpsStatus,
    sub: () => `${t.satellites}sat HDOP${t.hdop.toFixed(1)}` },
  { id: 'sats', label: 'Sats', value: () => String(t.satellites), sub: () => `HDOP ${t.hdop.toFixed(1)}` },
  { id: 'rssi', label: 'RSSI', value: () => String(t.rssi) },
  { id: 'link', label: 'Link', unit: 'ms', color: linkColor,
    value: () => (t.linkLatency >= 0 ? String(Math.round(t.linkLatency)) : '--'),
    sub: () => `${Math.round(t.linkMsgRate)} msg/s` },
  { id: 'time', label: 'Time', value: () => fmtTime(t.flightTime) },
  { id: 'mode', label: 'Mode', value: () => t.mode },
]
const byId: Record<string, Metric> = Object.fromEntries(catalog.map((m) => [m.id, m]))
function metric(id: string): Metric {
  return byId[id] ?? catalog[0]
}

const DEFAULTS = ['alt', 'gndSpeed', 'battPct', 'gps']
// Migrate the removed 'jetsonPower' metric onto 'power' (now shows Jetson watts
// on its sub-line). If 'power' is already in the layout, the freed slot falls
// back to 'current' so the four slots stay distinct.
function migrate(arr: string[]): string[] {
  const out = arr.map((id) => (id === 'jetsonPower' ? 'power' : id))
  if (out.filter((id) => id === 'power').length > 1) {
    const dupe = out.lastIndexOf('power')
    out[dupe] = out.includes('current') ? 'throttle' : 'current'
  }
  return out
}
function loadSelected(): string[] {
  try {
    const raw = localStorage.getItem('telemetry_slots')
    if (raw) {
      const arr = JSON.parse(raw)
      if (Array.isArray(arr) && arr.length === 4) {
        const migrated = migrate(arr)
        if (migrated.every((id) => byId[id])) {
          if (JSON.stringify(migrated) !== raw) {
            localStorage.setItem('telemetry_slots', JSON.stringify(migrated))
          }
          return migrated
        }
      }
    }
  } catch {
    // ignore malformed storage
  }
  return [...DEFAULTS]
}

const selected = ref<string[]>(loadSelected())
const cells = computed(() => selected.value.map(metric))

const pickerOpen = ref(false)
const pickerSlot = ref(0)
function openPicker(i: number) {
  pickerSlot.value = i
  pickerOpen.value = true
}
function choose(id: string) {
  const next = [...selected.value]
  next[pickerSlot.value] = id
  selected.value = next
  localStorage.setItem('telemetry_slots', JSON.stringify(next))
  pickerOpen.value = false
}
</script>

<template>
  <div class="grid grid-cols-4 gap-px bg-drone-border">
    <button
      v-for="(m, i) in cells"
      :key="i"
      class="bg-drone-surface px-2 py-1.5 text-center active:bg-drone-border/40 min-w-0"
      @click="openPicker(i)"
    >
      <div class="text-[10px] text-drone-muted uppercase tracking-wider truncate">{{ m.label }}</div>
      <template v-if="m.split">
        <div class="flex items-start justify-center gap-1.5">
          <div v-for="(s, si) in m.split" :key="si" class="min-w-0 flex-1">
            <div class="text-sm font-bold font-mono text-drone-text truncate">
              {{ s.value() }}<span v-if="s.unit" class="text-[10px] text-drone-muted">{{ s.unit }}</span>
            </div>
            <div class="text-[9px] text-drone-muted uppercase tracking-wide truncate">{{ s.label }}</div>
          </div>
        </div>
      </template>
      <template v-else>
        <div class="text-sm font-bold font-mono truncate" :class="m.color ? m.color() : 'text-drone-text'">
          {{ m.value() }}<span v-if="m.unit" class="text-[10px] text-drone-muted">{{ m.unit }}</span>
        </div>
        <div class="text-[10px] text-drone-muted font-mono truncate min-h-[13px]">
          {{ m.sub ? m.sub() : '' }}
        </div>
      </template>
    </button>
  </div>

  <!-- Data-point picker -->
  <Teleport to="body">
    <div
      v-if="pickerOpen"
      class="fixed inset-0 bg-black/60 flex items-center justify-center z-[9998]"
      @click="pickerOpen = false"
    >
      <div
        class="bg-drone-surface border border-drone-border rounded-2xl w-full max-w-md mx-4 max-h-[70vh] flex flex-col shadow-2xl"
        @click.stop
      >
        <div class="flex items-center justify-between px-4 py-3 border-b border-drone-border shrink-0">
          <h3 class="text-sm font-bold text-drone-text">Select data point</h3>
          <button
            class="w-7 h-7 flex items-center justify-center rounded-lg text-drone-muted"
            aria-label="Close"
            @click="pickerOpen = false"
          >
            <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </div>
        <div class="overflow-y-auto p-2 grid grid-cols-2 gap-1.5">
          <button
            v-for="m in catalog"
            :key="m.id"
            class="text-left px-3 py-2 rounded-lg border"
            :class="selected[pickerSlot] === m.id
              ? 'border-drone-accent bg-drone-accent/10'
              : 'border-drone-border bg-drone-bg'"
            @click="choose(m.id)"
          >
            <div class="text-xs font-bold text-drone-text">{{ m.label }}</div>
            <div class="text-[10px] text-drone-muted font-mono truncate">
              <template v-if="m.split">{{ m.split.map((s) => `${s.label} ${s.value()}${s.unit || ''}`).join(' · ') }}</template>
              <template v-else>{{ m.value() }}{{ m.unit || '' }}</template>
            </div>
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
