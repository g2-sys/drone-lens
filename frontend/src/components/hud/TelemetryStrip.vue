<script setup lang="ts">
import { useTelemetry } from '@/composables/useTelemetry'

const telemetry = useTelemetry()

function batteryColor(pct: number): string {
  if (pct < 0) return 'text-drone-muted'
  if (pct < 20) return 'text-drone-danger'
  if (pct < 40) return 'text-drone-warning'
  return 'text-drone-text'
}
</script>

<template>
  <div class="grid grid-cols-4 gap-px bg-drone-border">
    <!-- Altitude -->
    <div class="bg-drone-surface px-2 py-1.5 text-center">
      <div class="text-[10px] text-drone-muted uppercase tracking-wider">Alt</div>
      <div class="text-sm font-bold font-mono">{{ telemetry.altRel.toFixed(1) }}<span class="text-[10px] text-drone-muted">m</span></div>
      <div
        class="text-[10px] font-mono"
        :class="telemetry.climbRate >= 0 ? 'text-drone-success' : 'text-drone-warning'"
      >
        {{ telemetry.climbRate >= 0 ? '&#9650;' : '&#9660;' }}{{ Math.abs(telemetry.climbRate).toFixed(1) }} m/s
      </div>
    </div>

    <!-- Speed -->
    <div class="bg-drone-surface px-2 py-1.5 text-center">
      <div class="text-[10px] text-drone-muted uppercase tracking-wider">Spd</div>
      <div class="text-sm font-bold font-mono">{{ telemetry.groundspeed.toFixed(1) }}<span class="text-[10px] text-drone-muted">m/s</span></div>
      <div class="text-[10px] text-drone-muted font-mono">
        HDG {{ Math.round(telemetry.heading) }}°
      </div>
    </div>

    <!-- Battery -->
    <div class="bg-drone-surface px-2 py-1.5 text-center">
      <div class="text-[10px] text-drone-muted uppercase tracking-wider">Batt</div>
      <div class="text-sm font-bold font-mono" :class="batteryColor(telemetry.remaining)">
        {{ telemetry.remaining >= 0 ? telemetry.remaining + '%' : '--' }}
      </div>
      <div class="text-[10px] text-drone-muted font-mono">
        {{ telemetry.voltage.toFixed(1) }}V {{ telemetry.current.toFixed(1) }}A
      </div>
    </div>

    <!-- GPS -->
    <div class="bg-drone-surface px-2 py-1.5 text-center">
      <div class="text-[10px] text-drone-muted uppercase tracking-wider">GPS</div>
      <div
        class="text-sm font-bold"
        :class="telemetry.fixType >= 3 ? 'text-drone-success' : telemetry.fixType >= 2 ? 'text-drone-warning' : 'text-drone-danger'"
      >
        {{ telemetry.gpsStatus }}
      </div>
      <div class="text-[10px] text-drone-muted font-mono">
        {{ telemetry.satellites }}sat HDOP{{ telemetry.hdop.toFixed(1) }}
      </div>
    </div>
  </div>
</template>
