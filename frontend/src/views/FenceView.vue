<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()

const mapContainer = ref<HTMLElement | null>(null)
const showConfig = ref(false)

// Fence config
const fenceEnabled = ref(false)
const altMax = ref(100)
const altMin = ref(0)
const circleRadius = ref(300)
const fenceAction = ref('RTL')
const fenceType = ref(7)

// Polygon editing
interface FenceVertex {
  lat: number
  lng: number
}
const polygonVertices = ref<FenceVertex[]>([])
const isDrawing = ref(false)

let map: L.Map | null = null
let droneMarker: L.CircleMarker | null = null
let fencePolygon: L.Polygon | null = null
let fenceCircle: L.Circle | null = null
let vertexMarkers: L.CircleMarker[] = []

const actionOptions = ['REPORT', 'GUIDED', 'RTL', 'LAND']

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

  map.on('click', (e: L.LeafletMouseEvent) => {
    if (isDrawing.value) {
      polygonVertices.value.push({ lat: e.latlng.lat, lng: e.latlng.lng })
      renderFence()
    }
  })

  updateDroneOnMap()
  renderFence()
}

function renderFence() {
  if (!map) return

  vertexMarkers.forEach(m => m.remove())
  vertexMarkers = []

  if (fencePolygon) { fencePolygon.remove(); fencePolygon = null }
  if (polygonVertices.value.length >= 3) {
    fencePolygon = L.polygon(
      polygonVertices.value.map(v => [v.lat, v.lng]),
      {
        color: fenceEnabled.value ? '#ef4444' : '#f59e0b',
        weight: 2,
        fillOpacity: 0.1,
        dashArray: fenceEnabled.value ? '' : '6 4',
      }
    ).addTo(map!)
  }

  polygonVertices.value.forEach((v, i) => {
    const marker = L.circleMarker([v.lat, v.lng], {
      radius: 8, color: '#f59e0b', fillColor: '#f59e0b', fillOpacity: 0.8, weight: 2,
    }).addTo(map!)

    marker.bindTooltip(`V${i + 1}`, { permanent: false, direction: 'top' })
    marker.on('contextmenu', () => {
      polygonVertices.value.splice(i, 1)
      renderFence()
    })
    vertexMarkers.push(marker)
  })

  if (fenceCircle) { fenceCircle.remove(); fenceCircle = null }
  const homeLat = telemetry.homeLat || telemetry.lat
  const homeLng = telemetry.homeLng || telemetry.lng
  if (homeLat && homeLng && circleRadius.value > 0 && (fenceType.value & 2)) {
    fenceCircle = L.circle([homeLat, homeLng], {
      radius: circleRadius.value,
      color: fenceEnabled.value ? '#ef4444' : '#3b82f6',
      weight: 2, fillOpacity: 0.05,
      dashArray: fenceEnabled.value ? '' : '6 4',
    }).addTo(map!)
  }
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

function toggleDrawing() {
  isDrawing.value = !isDrawing.value
  toast.info(isDrawing.value ? 'Tap map to add fence vertices' : 'Drawing stopped')
}

function clearPolygon() {
  polygonVertices.value = []
  isDrawing.value = false
  renderFence()
}

async function loadFenceConfig() {
  try {
    const cfg = await api.get('/api/fence/config')
    fenceEnabled.value = cfg.enabled
    altMax.value = cfg.alt_max
    altMin.value = cfg.alt_min
    circleRadius.value = cfg.radius
    const actionMap: Record<number, string> = { 0: 'REPORT', 1: 'GUIDED', 3: 'RTL', 4: 'LAND' }
    fenceAction.value = actionMap[cfg.action] || 'RTL'
    fenceType.value = cfg.fence_type
  } catch (e: any) {
    toast.error(`Load config failed: ${e.message}`)
  }
}

async function saveFenceConfig() {
  try {
    await api.put('/api/fence/config', {
      alt_max: altMax.value, alt_min: altMin.value,
      radius: circleRadius.value, action: fenceAction.value,
      fence_type: fenceType.value,
    })
    toast.success('Fence config saved')
    renderFence()
  } catch (e: any) {
    toast.error(`Save failed: ${e.message}`)
  }
}

async function toggleFence() {
  try {
    if (fenceEnabled.value) {
      await api.post('/api/fence/disable')
      fenceEnabled.value = false
      toast.info('Fence disabled')
    } else {
      await api.post('/api/fence/enable', { types: fenceType.value })
      fenceEnabled.value = true
      toast.success('Fence enabled')
    }
    renderFence()
  } catch (e: any) {
    toast.error(`Toggle failed: ${e.message}`)
  }
}

async function uploadFence() {
  if (polygonVertices.value.length < 3) {
    toast.warning('Need at least 3 vertices')
    return
  }
  try {
    const items = polygonVertices.value.map(v => ({
      type: 'polygon_inclusion', lat: v.lat, lng: v.lng,
      radius: 0, vertex_count: polygonVertices.value.length,
    }))
    await api.post('/api/fence', { items })
    toast.success(`Uploaded ${items.length} fence vertices`)
  } catch (e: any) {
    toast.error(`Upload failed: ${e.message}`)
  }
}

async function downloadFence() {
  try {
    const res = await api.get('/api/fence')
    polygonVertices.value = res.items
      .filter((item: any) => item.type.includes('polygon'))
      .map((item: any) => ({ lat: item.lat, lng: item.lng }))
    renderFence()
    toast.success(`Downloaded ${res.count} fence items`)
    if (polygonVertices.value.length > 0 && map) {
      const bounds = L.latLngBounds(polygonVertices.value.map(v => [v.lat, v.lng]))
      map.fitBounds(bounds, { padding: [40, 40] })
    }
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
  }
}

watch(() => [telemetry.lat, telemetry.lng], () => updateDroneOnMap())
watch(() => circleRadius.value, () => renderFence())

onMounted(() => { nextTick(() => initMap()); loadFenceConfig() })
onUnmounted(() => { map?.remove(); map = null })
</script>

<template>
  <div class="h-full flex flex-col relative">
    <div ref="mapContainer" class="flex-1" />

    <!-- Status badges -->
    <div class="absolute top-3 left-3 z-[1000] flex gap-2">
      <div
        class="px-3 py-1 rounded-full text-xs font-bold"
        :class="fenceEnabled ? 'bg-red-500/90 text-white' : 'bg-drone-surface/90 text-drone-muted border border-drone-border'"
      >
        {{ fenceEnabled ? 'FENCE ON' : 'FENCE OFF' }}
      </div>
      <div v-if="telemetry.fenceBreach" class="px-3 py-1 rounded-full text-xs font-bold bg-red-500 text-white animate-pulse">
        BREACH!
      </div>
    </div>

    <!-- Drawing indicator -->
    <div
      v-if="isDrawing"
      class="absolute top-3 left-1/2 -translate-x-1/2 z-[1000] bg-drone-accent/90 text-white rounded-lg px-4 py-2 text-sm font-bold"
    >
      Tap to add vertices ({{ polygonVertices.length }})
    </div>

    <!-- Config panel -->
    <div
      v-if="showConfig"
      class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[50vh] overflow-y-auto"
    >
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
        <span class="text-sm font-bold">Fence Config</span>
        <button class="text-drone-muted text-xs" @click="showConfig = false">Close</button>
      </div>
      <div class="p-3 space-y-3 text-sm">
        <div class="flex gap-3">
          <div class="flex-1">
            <label class="text-xs text-drone-muted block mb-1">Max Alt (m)</label>
            <input v-model.number="altMax" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1 text-drone-text" />
          </div>
          <div class="flex-1">
            <label class="text-xs text-drone-muted block mb-1">Min Alt (m)</label>
            <input v-model.number="altMin" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1 text-drone-text" />
          </div>
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Circle Radius (m)</label>
          <input v-model.number="circleRadius" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1 text-drone-text" />
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Breach Action</label>
          <select v-model="fenceAction" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1 text-drone-text">
            <option v-for="act in actionOptions" :key="act" :value="act">{{ act }}</option>
          </select>
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Fence Types</label>
          <div class="flex gap-3 text-xs">
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 1) !== 0" @change="fenceType ^= 1" /> Alt Max</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 2) !== 0" @change="fenceType ^= 2" /> Circle</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 4) !== 0" @change="fenceType ^= 4" /> Polygon</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 8) !== 0" @change="fenceType ^= 8" /> Alt Min</label>
          </div>
        </div>
        <button class="w-full py-2 rounded-lg text-xs font-bold bg-drone-accent text-white" @click="saveFenceConfig">
          Save Config to Vehicle
        </button>
      </div>
    </div>

    <!-- Action bar -->
    <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
      <button
        class="py-2 px-3 rounded-lg text-xs font-bold"
        :class="isDrawing ? 'bg-drone-accent text-white' : 'bg-drone-accent/20 text-drone-accent border border-drone-accent/50'"
        @click="toggleDrawing"
      >{{ isDrawing ? 'Stop' : 'Draw' }}</button>
      <button class="py-2 px-3 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text" @click="uploadFence">Upload</button>
      <button class="py-2 px-3 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text" @click="downloadFence">Download</button>
      <button
        class="py-2 px-3 rounded-lg text-xs font-bold"
        :class="fenceEnabled ? 'bg-red-500/20 text-red-400 border border-red-500/50' : 'bg-green-500/20 text-green-400 border border-green-500/50'"
        @click="toggleFence"
      >{{ fenceEnabled ? 'Disable' : 'Enable' }}</button>
      <button class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border" @click="showConfig = !showConfig">Config</button>
      <button v-if="polygonVertices.length > 0" class="py-2 px-3 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30" @click="clearPolygon">Clear</button>
    </div>
  </div>
</template>
