<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { usePlan } from '@/composables/usePlan'
import L from 'leaflet'

const props = defineProps<{ map: L.Map; active: boolean }>()

const { rallyPoints, clearAll, showEraseConfirm } = usePlan()

const ALT_MIN = 5
const ALT_MAX = 500
const ALT_STEP = 5

// Persist the default rally altitude so it isn't silently reset to 30m on every remount.
const RALLY_ALT_KEY = 'dronelens.rally.defaultAlt'
function loadDefaultAlt(): number {
  const v = Number(localStorage.getItem(RALLY_ALT_KEY))
  return Number.isFinite(v) && v >= ALT_MIN && v <= ALT_MAX ? v : 30
}

const showList = ref(false)
const defaultAlt = ref(loadDefaultAlt())
const editingIndex = ref<number | null>(null)
const editAlt = ref(defaultAlt.value)
watch(defaultAlt, (v) => localStorage.setItem(RALLY_ALT_KEY, String(v)))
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

const RALLY_COLOR = '#f97316' // orange — emergency landing

let markers: L.Marker[] = []
const onMapClick = (e: L.LeafletMouseEvent) => {
  if (!props.active) return
  addPoint(e.latlng.lat, e.latlng.lng)
}

function rallyIcon(seq: number, editing = false): L.DivIcon {
  const border = editing ? '#fbbf24' : 'white'
  const bw = editing ? 3 : 2
  return L.divIcon({
    className: 'wp-marker',
    html: `<div style="
      width: 28px; height: 28px; border-radius: 6px;
      background: ${RALLY_COLOR}; border: ${bw}px solid ${border};
      display: flex; align-items: center; justify-content: center;
      font-size: 12px; font-weight: bold; color: white;
      box-shadow: 0 2px 6px rgba(0,0,0,0.4); transform: rotate(45deg);
    "><span style="transform: rotate(-45deg)">${seq}</span></div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  })
}

function addPoint(lat: number, lng: number) {
  rallyPoints.value.push({ lat, lng, alt: defaultAlt.value })
  showList.value = true
}

function removePoint(i: number) {
  rallyPoints.value.splice(i, 1)
  editingIndex.value = null
}

function startEditAlt(i: number) {
  editingIndex.value = i
  editAlt.value = rallyPoints.value[i].alt
}

function saveEditAlt() {
  if (editingIndex.value !== null) {
    rallyPoints.value[editingIndex.value].alt = editAlt.value
    editingIndex.value = null
  }
}

function clearPoints() {
  rallyPoints.value = []
  editingIndex.value = null
}

function renderRally() {
  markers.forEach(m => m.remove())
  markers = []
  rallyPoints.value.forEach((rp, i) => {
    const marker = L.marker([rp.lat, rp.lng], {
      icon: rallyIcon(i + 1, props.active && i === editingIndex.value),
      draggable: props.active,
    }).addTo(props.map)

    if (props.active) {
      marker.on('dragend', () => {
        const p = marker.getLatLng()
        rallyPoints.value[i].lat = p.lat
        rallyPoints.value[i].lng = p.lng
      })
      marker.on('click', (e: L.LeafletMouseEvent) => {
        L.DomEvent.stopPropagation(e)
        startEditAlt(i)
        showList.value = true
      })
    }

    marker.bindTooltip(`Rally #${i + 1} · ${rp.alt}m`, { direction: 'top', className: 'wp-tooltip' })
    markers.push(marker)
  })
}

watch(rallyPoints, renderRally, { deep: true })
watch(editingIndex, renderRally)
watch(() => props.active, renderRally)

onMounted(() => {
  props.map.on('click', onMapClick)
  renderRally()
})

onUnmounted(() => {
  stopHold()
  props.map.off('click', onMapClick)
  markers.forEach(m => m.remove())
  markers = []
})
</script>

<template>
  <template v-if="active">
    <!-- Instruction overlay -->
    <div
      v-if="rallyPoints.length === 0"
      class="absolute top-16 left-1/2 -translate-x-1/2 z-[1000] bg-drone-surface/90 border border-drone-border rounded-lg px-4 py-2 text-sm text-drone-muted"
    >
      Tap map to add rally (emergency landing) points
    </div>

    <!-- Count badge -->
    <div
      v-if="rallyPoints.length > 0"
      class="absolute top-3 left-3 z-[1000] text-white rounded-full px-3 py-1 text-xs font-bold"
      :style="{ backgroundColor: RALLY_COLOR }"
    >
      {{ rallyPoints.length }} Rally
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

    <!-- Rally list panel -->
    <div
      v-if="showList && rallyPoints.length > 0"
      class="absolute bottom-[56px] left-0 right-0 z-[1000] bg-drone-surface border-t border-drone-border max-h-[40vh] overflow-y-auto"
    >
      <div class="flex items-center justify-between px-3 py-2 border-b border-drone-border">
        <span class="text-sm font-bold">Rally Points</span>
        <button class="text-drone-muted text-xs" @click="showList = false">Close</button>
      </div>
      <div
        v-for="(rp, i) in rallyPoints"
        :key="i"
        class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/50 text-sm"
        :class="i === editingIndex ? 'bg-drone-accent/10' : ''"
      >
        <span
          class="w-7 h-7 flex items-center justify-center text-white text-xs font-bold shrink-0"
          :style="{ backgroundColor: RALLY_COLOR, borderRadius: '6px' }"
        >{{ i + 1 }}</span>
        <div class="flex-1 min-w-0 text-xs text-drone-muted">
          {{ rp.lat.toFixed(5) }}, {{ rp.lng.toFixed(5) }}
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
          <button v-else class="text-xs text-drone-accent px-1" @click="startEditAlt(i)">{{ rp.alt }}m</button>
        </div>
        <button class="text-drone-danger text-xs p-1" @click="removePoint(i)">&#10005;</button>
      </div>
    </div>

    <!-- Rally mode toolbar (unified Upload/Download live in the shell bar) -->
    <div class="shrink-0 flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border">
      <span class="text-xs text-drone-muted mr-auto">Rally</span>
      <button
        v-if="rallyPoints.length > 0"
        class="py-2 px-3 rounded-lg text-xs font-bold text-drone-muted border border-drone-border"
        @click="showList = !showList"
      >List</button>
      <button
        v-if="rallyPoints.length > 0"
        class="py-2 px-3 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30"
        @click="clearPoints"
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
