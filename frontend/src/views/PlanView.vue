<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { usePlan } from '@/composables/usePlan'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import MissionEditor from '@/components/plan/MissionEditor.vue'
import FenceEditor from '@/components/plan/FenceEditor.vue'
import RallyEditor from '@/components/plan/RallyEditor.vue'

const telemetry = useTelemetry()
const plan = usePlan()

const mapContainer = ref<HTMLElement | null>(null)
const mapReady = ref(false)

type PlanMode = 'mission' | 'fence' | 'rally'
const mode = ref<PlanMode>('mission')
const modes: { id: PlanMode; label: string }[] = [
  { id: 'mission', label: 'Mission' },
  { id: 'fence', label: 'Fence' },
  { id: 'rally', label: 'Rally' },
]

let map: L.Map | null = null
let droneMarker: L.CircleMarker | null = null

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

  updateDroneOnMap()
  mapReady.value = true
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

function fitToPlan() {
  if (!map) return
  const pts: [number, number][] = []
  for (const wp of plan.waypoints.value) {
    if (wp.lat || wp.lng) pts.push([wp.lat, wp.lng])
  }
  for (const z of plan.fenceZones.value) {
    if (z.kind === 'polygon') z.vertices.forEach(v => pts.push([v.lat, v.lng]))
    else pts.push([z.center.lat, z.center.lng])
  }
  for (const r of plan.rallyPoints.value) pts.push([r.lat, r.lng])
  if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [40, 40] })
}

async function downloadPlan() {
  await plan.downloadAll()
  fitToPlan()
}

watch(() => [telemetry.lat, telemetry.lng], () => updateDroneOnMap())

onMounted(() => { nextTick(() => initMap()) })
onUnmounted(() => {
  mapReady.value = false
  map?.remove()
  map = null
  droneMarker = null
})
</script>

<template>
  <div class="h-full flex flex-col relative">
    <!-- Map -->
    <div ref="mapContainer" class="flex-1" />

    <!-- Mode switcher (Mission / Fence / Rally) -->
    <div class="absolute top-3 left-1/2 -translate-x-1/2 z-[1001] flex gap-1 bg-drone-surface/90 border border-drone-border rounded-lg p-1">
      <button
        v-for="m in modes"
        :key="m.id"
        class="px-3 py-1 rounded-md text-xs font-bold transition-colors"
        :class="mode === m.id ? 'bg-drone-accent text-white' : 'text-drone-muted'"
        @click="mode = m.id"
      >{{ m.label }}</button>
    </div>

    <!-- All mode editors stay mounted so their layers are co-visible; only the active one edits. -->
    <template v-if="mapReady">
      <MissionEditor :map="map!" :active="mode === 'mission'" />
      <FenceEditor :map="map!" :active="mode === 'fence'" />
      <RallyEditor :map="map!" :active="mode === 'rally'" />
    </template>

    <!-- Unified action bar: uploads/downloads mission + fence + rally together -->
    <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
      <button
        class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
        :disabled="plan.isUploading.value"
        @click="plan.uploadAll()"
      >{{ plan.isUploading.value ? 'Uploading...' : 'Upload Plan' }}</button>
      <button
        class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text"
        :disabled="plan.isDownloading.value"
        @click="downloadPlan()"
      >{{ plan.isDownloading.value ? 'Loading...' : 'Download Plan' }}</button>
    </div>

    <!-- ERASE PLAN confirmation (shared across all modes) -->
    <div
      v-if="plan.showEraseConfirm.value"
      class="fixed inset-0 z-[9998] bg-black/60 flex items-center justify-center p-6"
    >
      <div class="bg-drone-surface border border-drone-border rounded-lg p-5 max-w-sm w-full text-center">
        <div class="text-2xl mb-2">⚠️</div>
        <p class="text-sm font-bold text-drone-danger mb-1">PLAN WILL BE ERASED FROM DEVICE PERMANENTLY</p>
        <p class="text-xs text-drone-muted mb-4">Mission, fence, and rally points will be deleted from the vehicle.</p>
        <div class="flex gap-2">
          <button
            class="flex-1 py-2 rounded-lg text-sm font-bold bg-red-600 text-white disabled:opacity-60"
            :disabled="plan.isErasing.value"
            @click="plan.eraseFromVehicle()"
          >{{ plan.isErasing.value ? 'Erasing...' : 'ERASE' }}</button>
          <button
            class="flex-1 py-2 rounded-lg text-sm font-bold bg-blue-600 text-white"
            :disabled="plan.isErasing.value"
            @click="plan.showEraseConfirm.value = false"
          >CANCEL</button>
        </div>
      </div>
    </div>
  </div>
</template>
