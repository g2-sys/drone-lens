<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useTelemetry } from '@/composables/useTelemetry'
import { usePlan, type Vertex } from '@/composables/usePlan'
import L from 'leaflet'

const props = defineProps<{ map: L.Map; active: boolean }>()

const api = useApi()
const toast = useToast()
const telemetry = useTelemetry()
const { fenceZones, clearAll, showEraseConfirm } = usePlan()

// Drawing state (local to the editor)
const tool = ref<'polygon' | 'circle' | null>('polygon')
const drawInclusion = ref(true)
const circleRadius = ref(100)
const working = ref<Vertex[]>([])

// Fence config (FENCE_* params — separate from geometry sync)
const fenceEnabled = ref(false)
const altMax = ref(100)
const altMin = ref(0)
const cfgRadius = ref(300)
const fenceAction = ref('RTL')
const fenceType = ref(7)
const actionOptions = ['REPORT', 'GUIDED', 'RTL', 'LAND']

const showZones = ref(false)
const showConfig = ref(false)

const INCL_COLOR = '#22c55e'
const EXCL_COLOR = '#ef4444'
const WORK_COLOR = '#f59e0b'
const ACTION_NUM_TO_NAME: Record<number, string> = { 0: 'REPORT', 1: 'GUIDED', 3: 'RTL', 4: 'LAND' }

let zoneLayers: L.Layer[] = []
let workingLayer: L.Polyline | L.Polygon | null = null
let workingMarkers: L.CircleMarker[] = []
const onMapClick = (e: L.LeafletMouseEvent) => {
  if (!props.active) return
  handleClick(e.latlng.lat, e.latlng.lng)
}

function zoneColor(inclusion: boolean): string {
  return inclusion ? INCL_COLOR : EXCL_COLOR
}

function zoneLabel(z: (typeof fenceZones.value)[number]): string {
  const kind = z.inclusion ? 'Inclusion' : 'Exclusion'
  return z.kind === 'polygon'
    ? `${kind} polygon (${z.vertices.length} pts)`
    : `${kind} circle (${Math.round(z.radius)} m)`
}

function setTool(t: 'polygon' | 'circle') {
  if (tool.value === t) {
    tool.value = null
    working.value = []
  } else {
    tool.value = t
    if (t !== 'polygon') working.value = []
  }
  renderFence()
}

function handleClick(lat: number, lng: number) {
  if (tool.value === 'polygon') {
    working.value.push({ lat, lng })
    renderFence()
  } else if (tool.value === 'circle') {
    fenceZones.value.push({
      kind: 'circle', inclusion: drawInclusion.value,
      center: { lat, lng }, radius: circleRadius.value,
    })
  }
}

function finishPolygon() {
  if (working.value.length < 3) {
    toast.warning('A polygon needs at least 3 points')
    return
  }
  fenceZones.value.push({ kind: 'polygon', inclusion: drawInclusion.value, vertices: [...working.value] })
  working.value = []
  renderFence()
}

function cancelPolygon() {
  working.value = []
  renderFence()
}

function removeZone(i: number) {
  fenceZones.value.splice(i, 1)
}

function clearZones() {
  fenceZones.value = []
  working.value = []
}

function renderFence() {
  zoneLayers.forEach(l => l.remove())
  zoneLayers = []
  workingMarkers.forEach(m => m.remove())
  workingMarkers = []
  workingLayer?.remove()
  workingLayer = null

  for (const z of fenceZones.value) {
    const color = zoneColor(z.inclusion)
    const opts = { color, weight: 2, fillColor: color, fillOpacity: 0.1, dashArray: z.inclusion ? undefined : '6 4' }
    if (z.kind === 'polygon') {
      zoneLayers.push(L.polygon(z.vertices.map(v => [v.lat, v.lng]), opts).addTo(props.map))
    } else {
      zoneLayers.push(L.circle([z.center.lat, z.center.lng], { ...opts, radius: z.radius }).addTo(props.map))
    }
  }

  // In-progress polygon (only meaningful while actively drawing)
  if (props.active && working.value.length > 0) {
    const pts = working.value.map(v => [v.lat, v.lng]) as L.LatLngExpression[]
    if (working.value.length >= 3) {
      workingLayer = L.polygon(pts, { color: WORK_COLOR, weight: 2, dashArray: '8 4', fillOpacity: 0.05 }).addTo(props.map)
    } else if (working.value.length === 2) {
      workingLayer = L.polyline(pts, { color: WORK_COLOR, weight: 2, dashArray: '8 4' }).addTo(props.map)
    }
    working.value.forEach((v, i) => {
      const m = L.circleMarker([v.lat, v.lng], {
        radius: 6, color: WORK_COLOR, fillColor: WORK_COLOR, fillOpacity: 0.9, weight: 2,
      }).addTo(props.map)
      m.bindTooltip(`V${i + 1}`, { direction: 'top', className: 'wp-tooltip' })
      m.on('contextmenu', () => { working.value.splice(i, 1); renderFence() })
      workingMarkers.push(m)
    })
  }
}

async function loadConfig() {
  try {
    const c = await api.get('/api/fence/config')
    fenceEnabled.value = !!c.enabled
    altMax.value = c.alt_max ?? 100
    altMin.value = c.alt_min ?? 0
    cfgRadius.value = c.radius ?? 300
    fenceType.value = c.fence_type ?? 7
    fenceAction.value = ACTION_NUM_TO_NAME[c.action] || 'RTL'
  } catch { /* config may be unavailable */ }
}

async function saveConfig() {
  try {
    await api.put('/api/fence/config', {
      alt_max: altMax.value, alt_min: altMin.value, radius: cfgRadius.value,
      action: fenceAction.value, fence_type: fenceType.value,
    })
    toast.success('Fence config saved')
  } catch (e: any) {
    toast.error(`Save failed: ${e.message}`)
  }
}

async function toggleFence() {
  try {
    if (fenceEnabled.value) {
      await api.post('/api/fence/disable', {})
      fenceEnabled.value = false
      toast.success('Fence disabled')
    } else {
      await api.post('/api/fence/enable', { types: fenceType.value })
      fenceEnabled.value = true
      toast.success('Fence enabled')
    }
  } catch (e: any) {
    toast.error(`Failed: ${e.message}`)
  }
}

function toggleBit(bit: number) {
  fenceType.value ^= bit
}

watch(fenceZones, renderFence, { deep: true })
watch(() => props.active, renderFence)

onMounted(() => {
  props.map.on('click', onMapClick)
  loadConfig()
  renderFence()
})

onUnmounted(() => {
  props.map.off('click', onMapClick)
  zoneLayers.forEach(l => l.remove())
  zoneLayers = []
  workingMarkers.forEach(m => m.remove())
  workingMarkers = []
  workingLayer?.remove()
  workingLayer = null
})
</script>

<template>
  <template v-if="active">
    <!-- Status badges -->
    <div class="absolute top-3 left-3 z-[1000] flex flex-col items-start gap-1">
      <span
        class="px-2 py-0.5 rounded text-xs font-bold"
        :class="fenceEnabled ? 'bg-drone-success/20 text-drone-success' : 'bg-drone-muted/20 text-drone-muted'"
      >FENCE {{ fenceEnabled ? 'ON' : 'OFF' }}</span>
      <span
        v-if="telemetry.fenceBreach"
        class="px-2 py-0.5 rounded text-xs font-bold bg-drone-danger/90 text-white animate-pulse"
      >BREACH!</span>
    </div>

    <!-- Draw toolbar -->
    <div class="absolute top-14 left-1/2 -translate-x-1/2 z-[1000] flex flex-col items-center gap-1">
      <div class="flex items-center gap-1 bg-drone-surface/90 border border-drone-border rounded-lg p-1 text-xs">
        <button class="px-2 py-1 rounded-md font-bold" :class="drawInclusion ? 'bg-drone-success/20 text-drone-success' : 'text-drone-muted'" @click="drawInclusion = true">Incl</button>
        <button class="px-2 py-1 rounded-md font-bold" :class="!drawInclusion ? 'bg-drone-danger/20 text-drone-danger' : 'text-drone-muted'" @click="drawInclusion = false">Excl</button>
        <span class="w-px h-4 bg-drone-border mx-0.5" />
        <button class="px-2 py-1 rounded-md font-bold" :class="tool === 'polygon' ? 'bg-drone-accent text-white' : 'text-drone-muted'" @click="setTool('polygon')">Polygon</button>
        <button class="px-2 py-1 rounded-md font-bold" :class="tool === 'circle' ? 'bg-drone-accent text-white' : 'text-drone-muted'" @click="setTool('circle')">Circle</button>
      </div>

      <div v-if="tool === 'circle'" class="flex items-center gap-1 bg-drone-surface/90 border border-drone-border rounded-lg px-2 py-1 text-xs">
        <span class="text-drone-muted">Radius</span>
        <input v-model.number="circleRadius" type="number" min="5" class="w-16 bg-drone-bg border border-drone-border rounded px-1 py-0.5 text-center text-drone-text" />
        <span class="text-drone-muted">m · tap map to place</span>
      </div>

      <div v-if="tool === 'polygon' && working.length > 0" class="flex items-center gap-1">
        <button class="px-3 py-1 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="finishPolygon">Finish ({{ working.length }})</button>
        <button class="px-3 py-1 rounded-lg text-xs font-bold text-drone-muted border border-drone-border" @click="cancelPolygon">Cancel</button>
      </div>
      <div v-else-if="tool === 'polygon'" class="bg-drone-surface/90 border border-drone-border rounded px-2 py-1 text-[10px] text-drone-muted">
        Tap map to add vertices · right-click a vertex to remove
      </div>
    </div>

    <!-- Zones panel -->
    <div
      v-if="showZones"
      class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[40vh] overflow-y-auto"
    >
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
        <span class="text-sm font-bold">Fence Zones ({{ fenceZones.length }})</span>
        <button class="text-drone-muted text-xs" @click="showZones = false">Close</button>
      </div>
      <div v-if="fenceZones.length === 0" class="px-3 py-3 text-xs text-drone-muted">No zones yet.</div>
      <div v-for="(z, i) in fenceZones" :key="i" class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/50 text-sm">
        <span class="w-3 h-3 rounded-full shrink-0" :style="{ backgroundColor: zoneColor(z.inclusion) }" />
        <span class="flex-1 min-w-0 text-xs text-drone-text">{{ zoneLabel(z) }}</span>
        <button class="text-drone-danger text-xs p-1" @click="removeZone(i)">&#10005;</button>
      </div>
    </div>

    <!-- Config panel -->
    <div
      v-if="showConfig"
      class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[55vh] overflow-y-auto"
    >
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
        <span class="text-sm font-bold">Fence Config</span>
        <button class="text-drone-muted text-xs" @click="showConfig = false">Close</button>
      </div>
      <div class="p-3 space-y-3 text-sm">
        <div class="grid grid-cols-2 gap-2">
          <div>
            <label class="text-xs text-drone-muted block mb-1">Alt Max (m)</label>
            <input v-model.number="altMax" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
          </div>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Alt Min (m)</label>
            <input v-model.number="altMin" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
          </div>
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Home Radius (m)</label>
          <input v-model.number="cfgRadius" type="number" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Breach Action</label>
          <select v-model="fenceAction" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text">
            <option v-for="a in actionOptions" :key="a" :value="a">{{ a }}</option>
          </select>
        </div>
        <div>
          <label class="text-xs text-drone-muted block mb-1">Fence Types</label>
          <div class="flex flex-wrap gap-3 text-xs">
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 1) !== 0" class="accent-drone-accent" @change="toggleBit(1)" /> Alt Max</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 2) !== 0" class="accent-drone-accent" @change="toggleBit(2)" /> Circle</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 4) !== 0" class="accent-drone-accent" @change="toggleBit(4)" /> Polygon</label>
            <label class="flex items-center gap-1"><input type="checkbox" :checked="(fenceType & 8) !== 0" class="accent-drone-accent" @change="toggleBit(8)" /> Alt Min</label>
          </div>
        </div>
        <div class="flex gap-2">
          <button class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="saveConfig">Save Config</button>
          <button
            class="flex-1 py-2 rounded-lg text-xs font-bold border"
            :class="fenceEnabled ? 'text-drone-danger border-drone-danger/40' : 'bg-drone-success/20 text-drone-success border-drone-success/50'"
            @click="toggleFence"
          >{{ fenceEnabled ? 'Disable Fence' : 'Enable Fence' }}</button>
        </div>
      </div>
    </div>

    <!-- Fence mode toolbar (secondary; unified Upload/Download live in the shell bar) -->
    <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
      <span class="text-xs text-drone-muted mr-auto">Fence</span>
      <button class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border" @click="showZones = !showZones; showConfig = false">Zones</button>
      <button class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border" @click="showConfig = !showConfig; showZones = false">Config</button>
      <button
        v-if="fenceZones.length > 0"
        class="py-2 px-3 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30"
        @click="clearZones"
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
