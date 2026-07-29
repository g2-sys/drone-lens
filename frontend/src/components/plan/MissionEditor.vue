<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useTelemetry } from '@/composables/useTelemetry'
import { usePlan, type Waypoint } from '@/composables/usePlan'
import L from 'leaflet'

const props = defineProps<{ map: L.Map; active: boolean }>()

const api = useApi()
const telemetry = useTelemetry()
const { waypoints, clearAll, showEraseConfirm } = usePlan()

// Home slot (ArduPilot mission item 0) is GPS-managed; this toggle only surfaces it read-only.
const showHome = ref(localStorage.getItem('plan_show_home') === 'true')
watch(showHome, (v) => {
  localStorage.setItem('plan_show_home', String(v))
  renderHome()
})

const showWaypointList = ref(false)
const defaultAlt = ref(30)
const editingIndex = ref<number | null>(null)
const editAlt = ref(30)

const ALT_MIN = 5
const ALT_MAX = 500
const ALT_STEP = 5
function stepAlt(delta: number) {
  const v = (defaultAlt.value || 0) + delta
  defaultAlt.value = Math.min(ALT_MAX, Math.max(ALT_MIN, v))
}

// Press-and-hold to change altitude continuously: one step immediately, then
// repeat after a short delay.
let holdDelay: ReturnType<typeof setTimeout> | null = null
let holdTimer: ReturnType<typeof setInterval> | null = null
function startHold(delta: number) {
  stopHold()
  stepAlt(delta)
  holdDelay = setTimeout(() => {
    holdTimer = setInterval(() => stepAlt(delta), 90)
  }, 350)
}
function stopHold() {
  if (holdDelay) { clearTimeout(holdDelay); holdDelay = null }
  if (holdTimer) { clearInterval(holdTimer); holdTimer = null }
}

const FALLBACK_COMMANDS = ['WAYPOINT', 'TAKEOFF', 'LAND', 'RTL', 'LOITER']
const PREFERRED_ORDER = ['TAKEOFF', 'WAYPOINT', 'LOITER', 'RTL', 'LAND']
const commandOptions = ref<string[]>([...FALLBACK_COMMANDS])

let waypointMarkers: L.Marker[] = []
let waypointLine: L.Polyline | null = null
let homeMarker: L.Marker | null = null
const onMapClick = (e: L.LeafletMouseEvent) => {
  if (!props.active) return
  addWaypoint(e.latlng.lat, e.latlng.lng)
}

function homeValid(): boolean {
  return !!(telemetry.homeLat && telemetry.homeLng)
}

function homeIcon(): L.DivIcon {
  return L.divIcon({
    className: 'wp-marker',
    html: `<div style="
      width: 26px; height: 26px; border-radius: 6px;
      background: #22c55e; border: 2px solid white; color: white;
      display: flex; align-items: center; justify-content: center;
      font-size: 13px; font-weight: bold; box-shadow: 0 2px 6px rgba(0,0,0,0.4);
    ">H</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  })
}

function renderHome() {
  if (showHome.value && homeValid()) {
    const pos = L.latLng(telemetry.homeLat, telemetry.homeLng)
    if (!homeMarker) {
      homeMarker = L.marker(pos, { icon: homeIcon(), interactive: false })
        .addTo(props.map)
        .bindTooltip('Home (GPS)', { direction: 'top', className: 'wp-tooltip' })
    } else {
      homeMarker.setLatLng(pos)
    }
  } else if (homeMarker) {
    homeMarker.remove()
    homeMarker = null
  }
}

// Color coding per command type — shared by the map markers and the list rows.
const COMMAND_COLORS: Record<string, string> = {
  TAKEOFF: '#22c55e', WAYPOINT: '#3b82f6', LOITER: '#f59e0b', RTL: '#a855f7', LAND: '#ef4444',
}
function cmdColor(command: string): string {
  return COMMAND_COLORS[command] || '#3b82f6'
}

// An RTL row is a placed "final point". Anything with no coordinate (0,0) is non-positional.
function isPositional(wp: Waypoint): boolean {
  return !(wp.lat === 0 && wp.lng === 0)
}

function createWpIcon(seq: number, command: string, editing = false): L.DivIcon {
  const bg = cmdColor(command)
  const border = editing ? '#fbbf24' : 'white'
  const bw = editing ? 3 : 2
  return L.divIcon({
    className: 'wp-marker',
    html: `<div style="
      width: 28px; height: 28px; border-radius: 50%;
      background: ${bg}; border: ${bw}px solid ${border};
      display: flex; align-items: center; justify-content: center;
      font-size: 12px; font-weight: bold; color: white;
      box-shadow: 0 2px 6px rgba(0,0,0,0.4);
    ">${seq}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  })
}

function addWaypoint(lat: number, lng: number) {
  const n = waypoints.value.length
  if (n === 0) {
    waypoints.value.push({ lat, lng, alt: defaultAlt.value, command: 'TAKEOFF' })
  } else {
    // With 2+ points the last defaults to RTL (demote the previous auto-RTL).
    const last = waypoints.value[n - 1]
    if (last.command === 'RTL') last.command = 'WAYPOINT'
    waypoints.value.push({ lat, lng, alt: defaultAlt.value, command: 'RTL' })
  }
  showWaypointList.value = true
}

function removeWaypoint(index: number) {
  waypoints.value.splice(index, 1)
  editingIndex.value = null
}

function startEditAlt(index: number) {
  editingIndex.value = index
  editAlt.value = waypoints.value[index].alt
}

function saveEditAlt() {
  if (editingIndex.value !== null) {
    waypoints.value[editingIndex.value].alt = editAlt.value
    editingIndex.value = null
  }
}

function updateWaypointCommand(index: number, cmd: string) {
  waypoints.value[index].command = cmd
}

function clearWaypoints() {
  waypoints.value = []
  editingIndex.value = null
}

function renderWaypoints() {
  waypointMarkers.forEach(m => m.remove())
  waypointMarkers = []

  const latlngs: L.LatLng[] = []

  waypoints.value.forEach((wp, i) => {
    if (!isPositional(wp)) return // e.g. RTL — no map location

    const pos = L.latLng(wp.lat, wp.lng)
    latlngs.push(pos)

    const marker = L.marker(pos, {
      icon: createWpIcon(i + 1, wp.command, props.active && i === editingIndex.value),
      draggable: props.active,
    }).addTo(props.map)

    if (props.active) {
      marker.on('dragend', () => {
        const newPos = marker.getLatLng()
        waypoints.value[i].lat = newPos.lat
        waypoints.value[i].lng = newPos.lng
      })
      marker.on('click', (e: L.LeafletMouseEvent) => {
        L.DomEvent.stopPropagation(e)
        startEditAlt(i)
        showWaypointList.value = true
      })
    }

    marker.bindTooltip(`#${i + 1} ${wp.command} ${wp.alt}m`, {
      direction: 'top', className: 'wp-tooltip',
    })

    waypointMarkers.push(marker)
  })

  waypointLine?.setLatLngs(latlngs)
}

async function loadCommands() {
  try {
    const res = await api.get('/api/mission/commands')
    const names = Object.values(res.commands || {}) as string[]
    if (names.length) {
      commandOptions.value = [...names].sort((a, b) => {
        const ia = PREFERRED_ORDER.indexOf(a)
        const ib = PREFERRED_ORDER.indexOf(b)
        return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
      })
    }
  } catch { /* keep fallback list */ }
}

// Re-render layers whenever the shared mission data, edit state, or active mode changes.
watch(waypoints, renderWaypoints, { deep: true })
watch(editingIndex, renderWaypoints)
watch(() => props.active, renderWaypoints)
watch(() => [telemetry.homeLat, telemetry.homeLng], renderHome)

onMounted(() => {
  waypointLine = L.polyline([], {
    color: '#f59e0b', weight: 2, opacity: 0.8, dashArray: '8 4',
  }).addTo(props.map)
  props.map.on('click', onMapClick)
  loadCommands()
  renderWaypoints()
  renderHome()
})

onUnmounted(() => {
  stopHold()
  props.map.off('click', onMapClick)
  waypointMarkers.forEach(m => m.remove())
  waypointMarkers = []
  waypointLine?.remove()
  waypointLine = null
  homeMarker?.remove()
  homeMarker = null
})
</script>

<template>
  <!-- All UI is shown only in the active mode; the Leaflet layers render regardless. -->
  <template v-if="active">
    <!-- Instruction overlay -->
    <div
      v-if="waypoints.length === 0"
      class="absolute top-16 left-1/2 -translate-x-1/2 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg px-4 py-2 text-sm text-drone-muted"
    >
      Tap map to add waypoints
    </div>

    <!-- Waypoint count badge -->
    <div
      v-if="waypoints.length > 0"
      class="absolute top-3 left-3 z-[1000] bg-drone-accent text-white rounded-full px-3 py-1 text-xs font-bold"
    >
      {{ waypoints.length }} WP
    </div>

    <!-- Default altitude control -->
    <div class="absolute top-3 right-3 z-[1000] bg-drone-surface/90 border border-drone-border rounded-2xl px-3 py-2.5 flex flex-col items-center gap-1.5 shadow-lg">
      <span class="text-[10px] font-bold uppercase tracking-wide text-drone-muted">Altitude</span>
      <div class="flex items-center gap-2.5">
        <button
          class="w-11 h-11 rounded-full bg-drone-bg border border-drone-border text-drone-text text-2xl font-bold flex items-center justify-center active:bg-drone-accent/30 disabled:opacity-40 touch-none select-none"
          :disabled="defaultAlt <= ALT_MIN"
          aria-label="Lower altitude"
          @pointerdown.prevent="startHold(-ALT_STEP)"
          @pointerup="stopHold" @pointerleave="stopHold" @pointercancel="stopHold"
        >−</button>
        <div class="flex items-baseline gap-0.5 w-[72px] justify-center">
          <input
            v-model.number="defaultAlt"
            type="number" :min="ALT_MIN" :max="ALT_MAX"
            class="w-12 bg-transparent text-center text-2xl font-bold text-drone-text focus:outline-none appearance-none [-moz-appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:m-0"
          />
          <span class="text-xs text-drone-muted">m</span>
        </div>
        <button
          class="w-11 h-11 rounded-full bg-drone-bg border border-drone-border text-drone-text text-2xl font-bold flex items-center justify-center active:bg-drone-accent/30 disabled:opacity-40 touch-none select-none"
          :disabled="defaultAlt >= ALT_MAX"
          aria-label="Raise altitude"
          @pointerdown.prevent="startHold(ALT_STEP)"
          @pointerup="stopHold" @pointerleave="stopHold" @pointercancel="stopHold"
        >+</button>
      </div>
    </div>

    <!-- Command list panel -->
    <div
      v-if="showWaypointList && waypoints.length > 0"
      class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[40vh] overflow-y-auto"
    >
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
        <span class="text-sm font-bold">Command List</span>
        <button class="text-drone-muted text-xs" @click="showWaypointList = false">Close</button>
      </div>
      <!-- Read-only HOME row -->
      <div
        v-if="showHome"
        class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/50 text-sm bg-drone-bg/40"
      >
        <span class="w-7 h-7 rounded-md bg-drone-success flex items-center justify-center text-white text-xs font-bold shrink-0">H</span>
        <div class="flex-1 min-w-0">
          <span class="text-xs font-bold text-drone-text">Home</span>
          <span class="text-xs text-drone-muted ml-2">
            {{ homeValid() ? telemetry.homeLat.toFixed(5) + ', ' + telemetry.homeLng.toFixed(5) : 'waiting for GPS home' }}
          </span>
        </div>
        <span class="text-[10px] text-drone-muted uppercase">GPS</span>
      </div>
      <div
        v-for="(wp, i) in waypoints"
        :key="i"
        class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/50 text-sm"
        :class="i === editingIndex ? 'bg-drone-accent/10' : ''"
      >
        <span
          class="w-7 h-7 rounded-full flex items-center justify-center text-white text-xs font-bold shrink-0"
          :style="{ backgroundColor: cmdColor(wp.command) }"
        >{{ i + 1 }}</span>
        <div class="flex-1 min-w-0">
          <select
            :value="wp.command"
            class="bg-drone-bg border border-drone-border rounded px-1 py-0.5 text-xs text-drone-text"
            @change="updateWaypointCommand(i, ($event.target as HTMLSelectElement).value)"
          >
            <option v-for="cmd in commandOptions" :key="cmd" :value="cmd">{{ cmd }}</option>
          </select>
          <span v-if="isPositional(wp)" class="text-xs text-drone-muted ml-2">
            {{ wp.lat.toFixed(5) }}, {{ wp.lng.toFixed(5) }}
          </span>
          <span v-else class="text-xs text-drone-muted ml-2 italic">no location</span>
        </div>
        <div class="flex items-center gap-1">
          <template v-if="isPositional(wp)">
            <input
              v-if="editingIndex === i"
              v-model.number="editAlt"
              type="number"
              class="w-14 bg-drone-bg border border-drone-accent rounded px-1 py-0.5 text-xs text-center text-drone-text"
              @keyup.enter="saveEditAlt"
              @blur="saveEditAlt"
            />
            <button v-else class="text-xs text-drone-accent px-1" @click="startEditAlt(i)">{{ wp.alt }}m</button>
          </template>
          <span v-else class="text-xs text-drone-muted px-1">—</span>
        </div>
        <button class="text-drone-danger text-xs p-1" @click="removeWaypoint(i)">&#10005;</button>
      </div>
    </div>

    <!-- Mission mode toolbar (secondary; unified Upload/Download live in the shell bar) -->
    <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
      <span class="text-xs text-drone-muted mr-auto">Mission</span>
      <button
        class="py-2 px-3 rounded-lg text-xs font-bold border"
        :class="showHome ? 'bg-drone-success/20 text-drone-success border-drone-success/50' : 'text-drone-muted border-drone-border'"
        @click="showHome = !showHome"
      >Home</button>
      <button
        v-if="waypoints.length > 0"
        class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border"
        @click="showWaypointList = !showWaypointList"
      >List</button>
      <button
        v-if="waypoints.length > 0"
        class="py-2 px-3 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30"
        @click="clearWaypoints"
      >Clear</button>
      <button
        class="py-2 px-3 rounded-lg text-xs font-bold bg-drone-danger/20 text-drone-danger border border-drone-danger/50"
        @click="clearAll"
      >Clear All</button>
      <button
        class="py-2 px-3 rounded-lg text-xs font-bold bg-drone-danger text-white"
        @click="showEraseConfirm = true"
      >ERASE PLAN</button>
    </div>
  </template>
</template>

<style>
.wp-marker { background: none !important; border: none !important; }
.wp-tooltip {
  background: #1a1d27 !important; color: #e2e8f0 !important;
  border: 1px solid #2a2d3a !important; border-radius: 4px !important;
  padding: 2px 6px !important; font-size: 11px !important;
}
</style>
