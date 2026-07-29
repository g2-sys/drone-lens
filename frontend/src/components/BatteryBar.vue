<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useBattery } from '@/composables/useBattery'

// Top-right battery voltage bar: spans BATT_CRT_VOLT (left) → max voltage (right,
// auto-tracked peak or manual override). Fill tracks live voltage with a piecewise
// map (voltage sags fast near empty), a grey marker at BATT_LOW_VOLT, amber within
// 5% above low, red at/below it.
const telemetry = useTelemetry()
const { displayVoltage, maxVoltage, critVoltage, lowVoltage, ensureThresholds } = useBattery()

onMounted(ensureThresholds)

// Fraction of the bar width given to the critical→low (danger) segment; low→max
// gets the rest. Small so crit→low reads as a compact left slice that drains fast.
const LOW_FRAC = 0.2

// All-or-nothing: only render when the params describe a genuinely valid range
// (proper failsafe ordering and a max that clears the low threshold). This keeps
// a misconfigured FC (e.g. critical 39V on a 24V pack) cleanly blank rather than
// showing an inverted/broken bar.
const show = computed(
  () =>
    telemetry.voltage > 0 &&
    critVoltage.value != null &&
    lowVoltage.value != null &&
    lowVoltage.value > critVoltage.value &&
    maxVoltage.value > lowVoltage.value,
)

// Piecewise: crit→low maps into [0, LOW_FRAC], low→max into [LOW_FRAC, 1].
const fillPct = computed(() => {
  const crit = critVoltage.value as number
  const low = lowVoltage.value as number
  const max = maxVoltage.value
  const v = displayVoltage.value
  let f: number
  if (v <= crit) f = 0
  else if (v <= low) f = LOW_FRAC * ((v - crit) / (low - crit))
  else f = LOW_FRAC + (1 - LOW_FRAC) * ((v - low) / (max - low))
  return Math.min(1, Math.max(0, f)) * 100
})

const fillColor = computed(() => {
  const low = lowVoltage.value
  const v = displayVoltage.value
  if (low != null) {
    if (v <= low) return 'bg-drone-danger'
    if (v <= low * 1.05) return 'bg-drone-warning'
  }
  return 'bg-drone-success'
})
</script>

<template>
  <span v-if="show" class="flex items-center gap-1.5 font-mono">
    <span class="text-drone-muted">{{ (critVoltage as number).toFixed(1) }}V</span>
    <span class="relative w-20 h-3 overflow-hidden bg-drone-border/40">
      <span
        class="absolute inset-y-0 left-0 transition-all duration-300"
        :class="fillColor"
        :style="{ width: fillPct + '%' }"
      />
      <!-- Low-voltage marker -->
      <span class="absolute inset-y-0 w-px bg-drone-muted/70" :style="{ left: LOW_FRAC * 100 + '%' }" />
      <span class="absolute inset-0 flex items-center justify-center text-[9px] font-bold text-drone-text leading-none">
        {{ displayVoltage.toFixed(1) }}V
      </span>
    </span>
    <span class="text-drone-muted">{{ maxVoltage.toFixed(1) }}V</span>
  </span>
</template>
