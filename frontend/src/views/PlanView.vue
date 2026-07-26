<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import MissionEditor from '@/components/plan/MissionEditor.vue'

const telemetry = useTelemetry()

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

    <!-- Active mode editor -->
    <MissionEditor v-if="mode === 'mission' && mapReady" :map="map!" />

    <!-- Fence / Rally placeholders (built in later phases) -->
    <div
      v-else-if="mode === 'fence' || mode === 'rally'"
      class="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg px-4 py-3 text-sm text-drone-muted text-center"
    >
      {{ mode === 'fence' ? 'Fence' : 'Rally' }} editor — coming in the next phase
    </div>
  </div>
</template>
