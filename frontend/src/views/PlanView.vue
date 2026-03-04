<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()

const mapContainer = ref<HTMLElement | null>(null)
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

let map: L.Map | null = null
let waypointMarkers: L.Marker[] = []
let waypointLine: L.Polyline | null = null
let droneMarker: L.CircleMarker | null = null

const commandOptions = ['WAYPOINT', 'TAKEOFF', 'LAND', 'RTL', 'LOITER']

function createWpIcon(seq: number, active = false): L.DivIcon {
  const bg = active ? '#f59e0b' : '#3b82f6'
  return L.divIcon({
    className: 'wp-marker',
    html: `<div style="
      width: 28px; height: 28px; border-radius: 50%;
      background: ${bg}; border: 2px solid white;
      display: flex; align-items: center; justify-content: center;
      font-size: 12px; font-weight: bold; color: white;
      box-shadow: 0 2px 6px rgba(0,0,0,0.4);
    ">${seq}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  })
}

function initMap() {
  if (!mapContainer.value) return

  map = L.map(mapContainer.value, {
    center: [telemetry.lat || 32.0, telemetry.lng || 34.8],
    zoom: 16,
    zoomControl: false,
    attributionControl: false,
  })

  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
  }).addTo(map)

  L.control.zoom({ position: 'bottomright' }).addTo(map)

  waypointLine = L.polyline([], {
    color: '#f59e0b',
    weight: 2,
    opacity: 0.8,
    dashArray: '8 4',
  }).addTo(map)

  // Tap to add waypoint
  map.on('click', (e: L.LeafletMouseEvent) => {
    addWaypoint(e.latlng.lat, e.latlng.lng)
  })

  updateDroneOnMap()
}

function addWaypoint(lat: number, lng: number) {
  const seq = waypoints.value.length
  const cmd = seq === 0 ? 'TAKEOFF' : 'WAYPOINT'
  waypoints.value.push({ lat, lng, alt: defaultAlt.value, command: cmd })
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
}

function clearAll() {
  waypoints.value = []
  editingIndex.value = null
  renderWaypoints()
}

function renderWaypoints() {
  if (!map) return

  waypointMarkers.forEach(m => m.remove())
  waypointMarkers = []

  const latlngs: L.LatLng[] = []

  waypoints.value.forEach((wp, i) => {
    const pos = L.latLng(wp.lat, wp.lng)
    latlngs.push(pos)

    const marker = L.marker(pos, {
      icon: createWpIcon(i + 1, i === editingIndex.value),
      draggable: true,
    }).addTo(map!)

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

function updateDroneOnMap() {
  if (!map) return
  const lat = telemetry.lat
  const lng = telemetry.lng
  if (lat === 0 && lng === 0) return

  const pos = L.latLng(lat, lng)
  if (!droneMarker) {
    droneMarker = L.circleMarker(pos, {
      radius: 6, color: '#22c55e', fillColor: '#22c55e', fillOpacity: 0.8, weight: 2,
    }).addTo(map)
  } else {
    droneMarker.setLatLng(pos)
  }
}

async function uploadMission() {
  if (waypoints.value.length === 0) {
    toast.warning('No waypoints to upload')
    return
  }
  isUploading.value = true
  try {
    await api.post('/api/mission', {
      items: waypoints.value.map(wp => ({
        command: wp.command, lat: wp.lat, lng: wp.lng, alt: wp.alt,
      })),
    })
    toast.success(`Uploaded ${waypoints.value.length} waypoints`)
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
    waypoints.value = res.items.map((item: any) => ({
      lat: item.lat, lng: item.lng, alt: item.alt,
      command: item.command_name || 'WAYPOINT',
    }))
    renderWaypoints()
    toast.success(`Downloaded ${res.count} waypoints`)
    if (waypoints.value.length > 0 && map) {
      const bounds = L.latLngBounds(waypoints.value.map(wp => [wp.lat, wp.lng]))
      map.fitBounds(bounds, { padding: [40, 40] })
    }
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
  } finally {
    isDownloading.value = false
  }
}

watch(() => [telemetry.lat, telemetry.lng], () => updateDroneOnMap())

onMounted(() => { nextTick(() => initMap()) })
onUnmounted(() => { map?.remove(); map = null })
</script>

<template>
  <div class="h-full flex flex-col relative">
    <!-- Map -->
    <div ref="mapContainer" class="flex-1" />

    <!-- Instruction overlay -->
    <div
      v-if="waypoints.length === 0"
      class="absolute top-3 left-1/2 -translate-x-1/2 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg px-4 py-2 text-sm text-drone-muted"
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
        type="number"
        min="5"
        max="500"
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
        <span class="text-sm font-bold">Waypoints</span>
        <button class="text-drone-muted text-xs" @click="showWaypointList = false">Close</button>
      </div>
      <div
        v-for="(wp, i) in waypoints"
        :key="i"
        class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/50 text-sm"
        :class="i === editingIndex ? 'bg-drone-accent/10' : ''"
      >
        <span class="w-7 h-7 rounded-full bg-drone-accent flex items-center justify-center text-white text-xs font-bold shrink-0">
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
          <span class="text-xs text-drone-muted ml-2">
            {{ wp.lat.toFixed(5) }}, {{ wp.lng.toFixed(5) }}
          </span>
        </div>
        <div class="flex items-center gap-1">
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
