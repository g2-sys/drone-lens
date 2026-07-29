<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const telemetry = useTelemetry()
const props = withDefaults(defineProps<{
  // Whether to show the +/- zoom control and recenter button. Hidden while the
  // map is a small corner preview so they don't cover the squircle.
  showZoom?: boolean
}>(), {
  showZoom: true,
})

const mapContainer = ref<HTMLElement | null>(null)

let map: L.Map | null = null
let droneMarker: L.Marker | null = null
let homeMarker: L.Marker | null = null
let trailLine: L.Polyline | null = null
let trailPoints: L.LatLng[] = []
let userHasPanned = false
let panTimeout: ReturnType<typeof setTimeout> | null = null
let zoomControl: L.Control.Zoom | null = null
let resizeObserver: ResizeObserver | null = null
// Preserve the visible area across a primary<->preview swap. Going to the preview
// we fit the captured extent (zoom out); going back to primary we restore the exact
// full-screen zoom so it zooms in by the same amount (fitBounds alone drifts out a
// little each round-trip from integer-zoom rounding + aspect-ratio differences).
let primaryZoom = 17
let pendingFit: { bounds: L.LatLngBounds } | { zoom: number } | null = null
let refitTimer: ReturnType<typeof setTimeout> | null = null

const MAX_TRAIL_POINTS = 500

// Drone SVG icon that rotates with heading
function createDroneIcon(heading: number): L.DivIcon {
  return L.divIcon({
    className: 'drone-marker',
    html: `
      <div style="transform: rotate(${heading}deg); width: 40px; height: 40px;">
        <svg viewBox="0 0 40 40" width="40" height="40" xmlns="http://www.w3.org/2000/svg">
          <!-- Direction arrow -->
          <polygon points="20,4 14,18 20,14 26,18" fill="#3b82f6" stroke="#1d4ed8" stroke-width="1"/>
          <!-- Center body -->
          <circle cx="20" cy="20" r="5" fill="#3b82f6" stroke="#1d4ed8" stroke-width="1.5"/>
          <!-- Arms -->
          <line x1="20" y1="15" x2="20" y2="8" stroke="#60a5fa" stroke-width="1.5"/>
          <line x1="20" y1="25" x2="20" y2="32" stroke="#60a5fa" stroke-width="1.5"/>
          <line x1="15" y1="20" x2="8" y2="20" stroke="#60a5fa" stroke-width="1.5"/>
          <line x1="25" y1="20" x2="32" y2="20" stroke="#60a5fa" stroke-width="1.5"/>
          <!-- Motors -->
          <circle cx="20" cy="8" r="4" fill="none" stroke="#60a5fa" stroke-width="1" opacity="0.7"/>
          <circle cx="20" cy="32" r="4" fill="none" stroke="#60a5fa" stroke-width="1" opacity="0.7"/>
          <circle cx="8" cy="20" r="4" fill="none" stroke="#60a5fa" stroke-width="1" opacity="0.7"/>
          <circle cx="32" cy="20" r="4" fill="none" stroke="#60a5fa" stroke-width="1" opacity="0.7"/>
        </svg>
      </div>
    `,
    iconSize: [40, 40],
    iconAnchor: [20, 20],
  })
}

const homeIcon = L.divIcon({
  className: 'home-marker',
  html: `
    <div style="width: 24px; height: 24px;">
      <svg viewBox="0 0 24 24" width="24" height="24" xmlns="http://www.w3.org/2000/svg">
        <path d="M12 3L2 12h3v8h6v-6h2v6h6v-8h3L12 3z" fill="#22c55e" stroke="#15803d" stroke-width="1"/>
      </svg>
    </div>
  `,
  iconSize: [24, 24],
  iconAnchor: [12, 24],
})

function initMap() {
  if (!mapContainer.value) return

  map = L.map(mapContainer.value, {
    center: [32.0, 34.8],
    zoom: 15,
    zoomControl: false,
    attributionControl: false,
  })

  // Tile layer — use OSM as default, will be replaced with offline MBTiles later
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
  }).addTo(map)

  // Zoom control — top-right, leaving the bottom-right free for the Fly-page
  // gimbal overlay. Only shown when the map is the full-screen primary view.
  zoomControl = L.control.zoom({ position: 'topright' })
  if (props.showZoom) zoomControl.addTo(map)

  // Track when user manually pans the map
  map.on('dragstart', () => {
    userHasPanned = true
    if (panTimeout) clearTimeout(panTimeout)
    // Auto-recenter after 10 seconds of no interaction
    panTimeout = setTimeout(() => {
      userHasPanned = false
    }, 10000)
  })

  // Trail line
  trailLine = L.polyline([], {
    color: '#3b82f6',
    weight: 2,
    opacity: 0.6,
    dashArray: '4 4',
  }).addTo(map)
}

function updateDronePosition() {
  if (!map) return

  const lat = telemetry.lat
  const lng = telemetry.lng
  const heading = telemetry.heading

  // Skip if no valid position
  if (lat === 0 && lng === 0) return

  const pos = L.latLng(lat, lng)

  // Update or create drone marker
  if (!droneMarker) {
    droneMarker = L.marker(pos, { icon: createDroneIcon(heading) }).addTo(map)
    // Center map on first valid position
    map.setView(pos, 17)
    userHasPanned = false
  } else {
    droneMarker.setLatLng(pos)
    droneMarker.setIcon(createDroneIcon(heading))
  }

  // Update trail
  trailPoints.push(pos)
  if (trailPoints.length > MAX_TRAIL_POINTS) {
    trailPoints = trailPoints.slice(-MAX_TRAIL_POINTS)
  }
  trailLine?.setLatLngs(trailPoints)

  // Follow drone (unless user has panned)
  if (!userHasPanned) {
    map.panTo(pos, { animate: true, duration: 0.3 })
  }
}

function updateHomePosition() {
  if (!map) return

  const lat = telemetry.homeLat
  const lng = telemetry.homeLng

  if (lat === 0 && lng === 0) return

  const pos = L.latLng(lat, lng)

  if (!homeMarker) {
    homeMarker = L.marker(pos, { icon: homeIcon }).addTo(map)
  } else {
    homeMarker.setLatLng(pos)
  }
}

function recenterMap() {
  if (!map || !droneMarker) return
  userHasPanned = false
  map.setView(droneMarker.getLatLng(), map.getZoom(), { animate: true })
}

// Watch telemetry changes
watch(
  () => [telemetry.lat, telemetry.lng, telemetry.heading],
  () => updateDronePosition(),
)

watch(
  () => [telemetry.homeLat, telemetry.homeLng],
  () => updateHomePosition(),
)

// Show/hide the zoom control as the map moves between primary and preview.
watch(
  () => props.showZoom,
  (show) => {
    if (!map) return
    if (show) {
      // → primary: restore the exact zoom from when it was last full-screen, so
      // it zooms in by the same amount it zoomed out (no fitBounds drift).
      pendingFit = { zoom: primaryZoom }
    } else {
      // → preview: remember the full-screen zoom, then fit the current extent.
      primaryZoom = map.getZoom()
      pendingFit = { bounds: map.getBounds() }
    }
    if (!zoomControl) return
    if (show) zoomControl.addTo(map)
    else zoomControl.remove()
  },
)

onMounted(() => {
  initMap()

  // Leaflet needs invalidateSize() whenever its container is resized, e.g. when
  // the map is swapped between the full-screen view and the corner preview.
  if (mapContainer.value) {
    resizeObserver = new ResizeObserver(() => {
      if (!map) return
      map.invalidateSize()
      // After a swap, re-fit the captured extent so the same total area stays
      // visible in the new box. Debounced so the fit runs once the container has
      // settled at its FINAL size — otherwise a later resize tick would expand the
      // view again and the primary direction wouldn't zoom back in. Plain resizes
      // (no pendingBounds) just re-measure.
      if (!pendingFit) return
      if (refitTimer) clearTimeout(refitTimer)
      refitTimer = setTimeout(() => {
        refitTimer = null
        if (!map || !pendingFit) return
        map.invalidateSize()
        if ('zoom' in pendingFit) {
          map.setView(map.getCenter(), pendingFit.zoom, { animate: false })
        } else {
          map.fitBounds(pendingFit.bounds, { animate: false })
        }
        pendingFit = null
      }, 150)
    })
    resizeObserver.observe(mapContainer.value)
  }
})

onUnmounted(() => {
  if (panTimeout) clearTimeout(panTimeout)
  if (refitTimer) clearTimeout(refitTimer)
  resizeObserver?.disconnect()
  resizeObserver = null
  map?.remove()
  map = null
})

defineExpose({ recenterMap })
</script>

<template>
  <div class="drone-map relative w-full h-full">
    <div ref="mapContainer" class="w-full h-full" />

    <!-- Recenter button (left of the zoom control; hidden while a preview) -->
    <button
      v-if="userHasPanned && props.showZoom"
      class="absolute top-3 right-14 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg p-2 text-drone-accent shadow-lg"
      @click="recenterMap"
    >
      <svg class="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
        <circle cx="12" cy="12" r="3" />
        <path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
      </svg>
    </button>
  </div>
</template>

<style>
/* Override Leaflet styles for dark theme */
.drone-marker,
.home-marker {
  background: none !important;
  border: none !important;
}

/* Zoom control lives top-right on the Fly page; nudge it below the HUD toggle
   button that floats in the same corner. Scoped to this component so other
   Leaflet maps are unaffected. */
.drone-map .leaflet-top.leaflet-right {
  margin-top: 2.75rem;
}
</style>
