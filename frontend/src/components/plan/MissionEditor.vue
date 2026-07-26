<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useTelemetry } from '@/composables/useTelemetry'
import L from 'leaflet'

const props = defineProps<{ map: L.Map }>()

const api = useApi()
const toast = useToast()
const telemetry = useTelemetry()

// Home slot (ArduPilot mission item 0) is GPS-managed and handled by the backend.
// This toggle only controls whether we surface it read-only in the UI.
const showHome = ref(localStorage.getItem('plan_show_home') === 'true')
watch(showHome, (v) => {
  localStorage.setItem('plan_show_home', String(v))
  renderHome()
})

const showWaypointList = ref(false)
const defaultAlt = ref(30)
const editingIndex = ref<number | null>(null)
const editAlt = ref(30)
const isUploading = ref(false)
const isDownloading = ref(false)

interface Waypoint {
  lat: number
  lng: number
  alt: number
  command: string
}

const waypoints = ref<Waypoint[]>([])

// Command catalog: fetched from the backend (/api/mission/commands), with a
// sensible fallback ordering so TAKEOFF / WAYPOINT / LAND stay prominent.
const FALLBACK_COMMANDS = ['WAYPOINT', 'TAKEOFF', 'LAND', 'RTL', 'LOITER']
const PREFERRED_ORDER = ['TAKEOFF', 'WAYPOINT', 'LOITER', 'RTL', 'LAND']
const commandOptions = ref<string[]>([...FALLBACK_COMMANDS])

let waypointMarkers: L.Marker[] = []
let waypointLine: L.Polyline | null = null
let homeMarker: L.Marker | null = null
const onMapClick = (e: L.LeafletMouseEvent) => addWaypoint(e.latlng.lat, e.latlng.lng)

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
  TAKEOFF: '#22c55e',  // green
  WAYPOINT: '#3b82f6', // blue
  LOITER: '#f59e0b',   // amber
  RTL: '#a855f7',      // purple
  LAND: '#ef4444',     // red
}
function cmdColor(command: string): string {
  return COMMAND_COLORS[command] || '#3b82f6'
}

// An RTL row is a placed "final point" (fly there, then return to launch). Anything
// that has no coordinate (0,0) — e.g. a bare RTL from another GCS — is non-positional.
function isPositional(wp: Waypoint): boolean {
  return !(wp.lat === 0 && wp.lng === 0)
}

function createWpIcon(seq: number, command: string, active = false): L.DivIcon {
  const bg = cmdColor(command)
  const border = active ? '#fbbf24' : 'white'
  const bw = active ? 3 : 2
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
    // First point defaults to TAKEOFF.
    waypoints.value.push({ lat, lng, alt: defaultAlt.value, command: 'TAKEOFF' })
  } else {
    // With 2+ points, the last point defaults to RTL (still user-changeable).
    // Demote the previous auto-RTL to a waypoint so only the new last is RTL.
    const last = waypoints.value[n - 1]
    if (last.command === 'RTL') last.command = 'WAYPOINT'
    waypoints.value.push({ lat, lng, alt: defaultAlt.value, command: 'RTL' })
  }
  showWaypointList.value = true
  renderWaypoints()
}

function removeWaypoint(index: number) {
  waypoints.value.splice(index, 1)
  editingIndex.value = null
  renderWaypoints()
}

function startEditAlt(index: number) {
  editingIndex.value = index
  editAlt.value = waypoints.value[index].alt
}

function saveEditAlt() {
  if (editingIndex.value !== null) {
    waypoints.value[editingIndex.value].alt = editAlt.value
    editingIndex.value = null
    renderWaypoints()
  }
}

function updateWaypointCommand(index: number, cmd: string) {
  waypoints.value[index].command = cmd
  renderWaypoints()
}

function clearAll() {
  waypoints.value = []
  editingIndex.value = null
  renderWaypoints()
}

function renderWaypoints() {
  waypointMarkers.forEach(m => m.remove())
  waypointMarkers = []

  const latlngs: L.LatLng[] = []

  waypoints.value.forEach((wp, i) => {
    if (!isPositional(wp)) return  // e.g. RTL — no map location

    const pos = L.latLng(wp.lat, wp.lng)
    latlngs.push(pos)

    const marker = L.marker(pos, {
      icon: createWpIcon(i + 1, wp.command, i === editingIndex.value),
      draggable: true,
    }).addTo(props.map)

    marker.on('dragend', () => {
      const newPos = marker.getLatLng()
      waypoints.value[i].lat = newPos.lat
      waypoints.value[i].lng = newPos.lng
      renderWaypoints()
    })

    marker.on('click', (e: L.LeafletMouseEvent) => {
      L.DomEvent.stopPropagation(e)
      startEditAlt(i)
      showWaypointList.value = true
    })

    marker.bindTooltip(`#${i + 1} ${wp.command} ${wp.alt}m`, {
      permanent: false,
      direction: 'top',
      className: 'wp-tooltip',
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

// Expand editor rows to wire commands. An RTL "point" becomes a WAYPOINT at that
// location immediately followed by a locationless RETURN_TO_LAUNCH, so the drone
// flies to the point, reaches it, then returns to launch.
function buildUploadItems() {
  const out: { command: string; lat: number; lng: number; alt: number }[] = []
  for (const wp of waypoints.value) {
    if (wp.command === 'RTL') {
      out.push({ command: 'WAYPOINT', lat: wp.lat, lng: wp.lng, alt: wp.alt })
      out.push({ command: 'RTL', lat: 0, lng: 0, alt: 0 })
    } else {
      out.push({ command: wp.command, lat: wp.lat, lng: wp.lng, alt: wp.alt })
    }
  }
  return out
}

async function uploadMission() {
  if (waypoints.value.length === 0) {
    toast.warning('No waypoints to upload')
    return
  }
  isUploading.value = true
  try {
    await api.post('/api/mission', { items: buildUploadItems() })
    toast.success(`Uploaded ${waypoints.value.length} commands`)
  } catch (e: any) {
    toast.error(`Upload failed: ${e.message}`)
  } finally {
    isUploading.value = false
  }
}

async function downloadMission() {
  isDownloading.value = true
  try {
    const res = await api.get('/api/mission')
    // Collapse the WAYPOINT-then-RTL pattern back into a single RTL "point".
    const raw = res.items as any[]
    const rows: Waypoint[] = []
    for (let i = 0; i < raw.length; i++) {
      const it = raw[i]
      const next = raw[i + 1]
      if (it.command_name === 'WAYPOINT' && next && next.command_name === 'RTL') {
        rows.push({ command: 'RTL', lat: it.lat, lng: it.lng, alt: it.alt })
        i++ // consume the RTL
      } else {
        rows.push({
          command: it.command_name || 'WAYPOINT',
          lat: it.lat, lng: it.lng, alt: it.alt,
        })
      }
    }
    waypoints.value = rows
    renderWaypoints()
    toast.success(`Downloaded ${rows.length} commands`)
    const located = waypoints.value.filter(isPositional)
    if (located.length > 0) {
      const bounds = L.latLngBounds(located.map(wp => [wp.lat, wp.lng]))
      props.map.fitBounds(bounds, { padding: [40, 40] })
    }
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
  } finally {
    isDownloading.value = false
  }
}

watch(() => [telemetry.homeLat, telemetry.homeLng], () => renderHome())

onMounted(() => {
  waypointLine = L.polyline([], {
    color: '#f59e0b', weight: 2, opacity: 0.8, dashArray: '8 4',
  }).addTo(props.map)
  props.map.on('click', onMapClick)
  loadCommands()
  renderHome()
})

onUnmounted(() => {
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
  <div class="absolute top-3 right-3 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg px-3 py-1.5 flex items-center gap-2 text-xs">
    <span class="text-drone-muted">Alt:</span>
    <input
      v-model.number="defaultAlt"
      type="number" min="5" max="500"
      class="w-14 bg-drone-bg border border-drone-border rounded px-1 py-0.5 text-center text-drone-text"
    />
    <span class="text-drone-muted">m</span>
  </div>

  <!-- Waypoint list panel (slide up) -->
  <div
    v-if="showWaypointList && waypoints.length > 0"
    class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[40vh] overflow-y-auto"
  >
    <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
      <span class="text-sm font-bold">Command List</span>
      <button class="text-drone-muted text-xs" @click="showWaypointList = false">Close</button>
    </div>
    <!-- Read-only HOME row (GPS-managed slot 0) -->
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
      >
        {{ i + 1 }}
      </span>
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
          <button v-else class="text-xs text-drone-accent px-1" @click="startEditAlt(i)">
            {{ wp.alt }}m
          </button>
        </template>
        <span v-else class="text-xs text-drone-muted px-1">—</span>
      </div>
      <button class="text-drone-danger text-xs p-1" @click="removeWaypoint(i)">&#10005;</button>
    </div>
  </div>

  <!-- Action bar -->
  <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
    <button
      class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
      :disabled="isUploading"
      @click="uploadMission"
    >
      {{ isUploading ? 'Uploading...' : 'Upload' }}
    </button>
    <button
      class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text"
      :disabled="isDownloading"
      @click="downloadMission"
    >
      {{ isDownloading ? 'Loading...' : 'Download' }}
    </button>
    <button
      class="py-2 px-3 rounded-lg text-xs font-bold border"
      :class="showHome ? 'bg-drone-success/20 text-drone-success border-drone-success/50' : 'text-drone-muted border-drone-border'"
      title="Show/hide GPS home"
      @click="showHome = !showHome"
    >
      Home
    </button>
    <button
      v-if="waypoints.length > 0"
      class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border"
      @click="showWaypointList = !showWaypointList"
    >
      List
    </button>
    <button
      v-if="waypoints.length > 0"
      class="py-2 px-3 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30"
      @click="clearAll"
    >
      Clear
    </button>
  </div>
</template>

<style>
.wp-marker { background: none !important; border: none !important; }
.wp-tooltip {
  background: #1a1d27 !important; color: #e2e8f0 !important;
  border: 1px solid #2a2d3a !important; border-radius: 4px !important;
  padding: 2px 6px !important; font-size: 11px !important;
}
</style>
