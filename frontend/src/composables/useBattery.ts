import { ref, computed, watch } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'

// Battery voltage bar state (top-right status bar). The right end ("max") is
// auto-tracked from the highest live voltage seen this session, unless the user
// sets a manual override in Settings → Calibration. The left end + colour
// thresholds come from the ArduPilot failsafe params BATT_CRT_VOLT / BATT_LOW_VOLT.

const MIN_MAX = 3 // sane clamp for a manual override (V)
const MAX_MAX = 60
const OVERRIDE_KEY = 'battery_max_override'

const telemetry = useTelemetry()

// Exponential low-pass of live voltage so the bar doesn't jitter with throttle
// sag. Time-based alpha → robust to dropped/irregular frames; a long gap snaps.
const DISPLAY_TAU_MS = 10000
const displayVoltage = ref(0)

// Session running peak of the *smoothed* voltage (transient spikes can't inflate
// the auto-max). NOT persisted, so a stale/noisy peak never sticks across reloads.
const peakVoltage = ref(0)

let lastTs = 0
watch(
  () => telemetry.voltage,
  (v) => {
    if (typeof v !== 'number' || v <= 0) return // ignore no-data / disconnect
    const now = performance.now()
    if (displayVoltage.value <= 0) {
      displayVoltage.value = v // seed on first valid sample
    } else {
      const alpha = 1 - Math.exp(-(now - lastTs) / DISPLAY_TAU_MS)
      displayVoltage.value += alpha * (v - displayVoltage.value)
    }
    lastTs = now
    if (displayVoltage.value > peakVoltage.value) peakVoltage.value = displayVoltage.value
  },
  { immediate: true },
)

function loadOverride(): number | null {
  const raw = localStorage.getItem(OVERRIDE_KEY)
  if (raw === null) return null
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

const overrideMax = ref<number | null>(loadOverride())

// Effective right-end voltage: a positive override wins, else the auto-tracked peak.
const maxVoltage = computed(() =>
  overrideMax.value && overrideMax.value > 0 ? overrideMax.value : peakVoltage.value,
)

// Failsafe thresholds, fetched from the vehicle/param cache. Null until known.
// These can change on the FC while running, so we re-read on reconnect and poll
// until both are known — a page reload always picks up current cache values.
const critVoltage = ref<number | null>(null)
const lowVoltage = ref<number | null>(null)
let refreshing = false

async function refreshThresholds(): Promise<void> {
  if (refreshing) return
  refreshing = true
  const api = useApi()
  try {
    const [crt, low] = await Promise.all([
      api.get('/api/params/BATT_CRT_VOLT'),
      api.get('/api/params/BATT_LOW_VOLT'),
    ])
    if (typeof crt?.value === 'number') critVoltage.value = crt.value
    if (typeof low?.value === 'number') lowVoltage.value = low.value
  } catch {
    // No vehicle / params unavailable — leave thresholds as-is; the bar hides itself.
  } finally {
    refreshing = false
  }
}

// Ensure a first fetch has been kicked off (called by the bar on mount).
let started = false
function ensureThresholds(): void {
  if (started) return
  started = true
  refreshThresholds()
}

// Re-pull thresholds on every (re)connect, so correcting the FC failsafe voltages
// reflects without a hard restart.
watch(
  () => telemetry.connected,
  (c) => {
    if (c) refreshThresholds()
  },
)

// Light poll only while either threshold is still unknown; stops once both resolve.
const pollId = setInterval(() => {
  if (critVoltage.value == null || lowVoltage.value == null) refreshThresholds()
  else clearInterval(pollId)
}, 30000)

function setOverrideMax(v: number | null): void {
  if (v === null || !Number.isFinite(v) || v <= 0) {
    overrideMax.value = null
    localStorage.removeItem(OVERRIDE_KEY)
    return
  }
  const clamped = Math.min(MAX_MAX, Math.max(MIN_MAX, v))
  overrideMax.value = clamped
  localStorage.setItem(OVERRIDE_KEY, String(clamped))
}

export function useBattery() {
  return {
    displayVoltage,
    peakVoltage,
    overrideMax,
    maxVoltage,
    critVoltage,
    lowVoltage,
    setOverrideMax,
    ensureThresholds,
    refreshThresholds,
  }
}
