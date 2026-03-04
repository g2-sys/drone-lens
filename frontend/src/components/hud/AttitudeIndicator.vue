<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  roll: number   // degrees
  pitch: number  // degrees
  size?: number  // px, default 120
}>()

const sz = computed(() => props.size ?? 120)
const half = computed(() => sz.value / 2)
const r = computed(() => half.value - 2)

// Pitch: 1 degree = ~1.5px movement (tuned for readability)
const pitchScale = computed(() => sz.value / 80)
const pitchOffset = computed(() => props.pitch * pitchScale.value)

// Sky/ground split line y position (centered + pitch offset)
const horizonY = computed(() => half.value + pitchOffset.value)
</script>

<template>
  <svg
    :width="sz"
    :height="sz"
    :viewBox="`0 0 ${sz} ${sz}`"
    class="attitude-indicator"
  >
    <defs>
      <clipPath :id="`ai-clip-${sz}`">
        <circle :cx="half" :cy="half" :r="r" />
      </clipPath>
    </defs>

    <!-- Rotated group (roll) -->
    <g :transform="`rotate(${-roll}, ${half}, ${half})`" :clip-path="`url(#ai-clip-${sz})`">
      <!-- Sky -->
      <rect x="0" y="0" :width="sz" :height="sz" fill="#1e5fa8" />

      <!-- Ground -->
      <rect
        x="-50%"
        :y="horizonY"
        :width="sz * 2"
        :height="sz * 2"
        fill="#8b5e3c"
        :transform="`translate(${-half}, 0)`"
      />

      <!-- Horizon line -->
      <line
        :x1="-sz"
        :y1="horizonY"
        :x2="sz * 2"
        :y2="horizonY"
        stroke="white"
        stroke-width="1.5"
      />

      <!-- Pitch lines -->
      <g v-for="deg in [-20, -10, 10, 20]" :key="deg">
        <line
          :x1="half - (deg % 20 === 0 ? 18 : 12)"
          :y1="horizonY - deg * pitchScale"
          :x2="half + (deg % 20 === 0 ? 18 : 12)"
          :y2="horizonY - deg * pitchScale"
          stroke="white"
          stroke-width="1"
          opacity="0.7"
        />
        <text
          v-if="deg % 20 === 0"
          :x="half + 22"
          :y="horizonY - deg * pitchScale + 3"
          fill="white"
          font-size="8"
          opacity="0.7"
        >
          {{ Math.abs(deg) }}
        </text>
      </g>
    </g>

    <!-- Circle border -->
    <circle :cx="half" :cy="half" :r="r" fill="none" stroke="#334155" stroke-width="3" />

    <!-- Fixed aircraft reference (center crosshair) -->
    <g stroke="#f59e0b" stroke-width="2.5" fill="none">
      <!-- Left wing -->
      <line :x1="half - 30" :y1="half" :x2="half - 10" :y2="half" />
      <line :x1="half - 10" :y1="half" :x2="half - 10" :y2="half + 6" />
      <!-- Right wing -->
      <line :x1="half + 10" :y1="half" :x2="half + 30" :y2="half" />
      <line :x1="half + 10" :y1="half" :x2="half + 10" :y2="half + 6" />
      <!-- Center dot -->
      <circle :cx="half" :cy="half" r="2.5" fill="#f59e0b" />
    </g>

    <!-- Roll indicator triangle at top -->
    <polygon
      :points="`${half},${4} ${half - 5},${12} ${half + 5},${12}`"
      fill="#f59e0b"
      stroke="none"
    />

    <!-- Roll arc marks -->
    <g v-for="angle in [-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60]" :key="'roll' + angle">
      <line
        :x1="half + (r - 2) * Math.sin(angle * Math.PI / 180)"
        :y1="half - (r - 2) * Math.cos(angle * Math.PI / 180)"
        :x2="half + (r - (angle % 30 === 0 ? 10 : 6)) * Math.sin(angle * Math.PI / 180)"
        :y2="half - (r - (angle % 30 === 0 ? 10 : 6)) * Math.cos(angle * Math.PI / 180)"
        stroke="white"
        :stroke-width="angle === 0 ? 2 : 1"
        opacity="0.8"
      />
    </g>
  </svg>
</template>

<style scoped>
.attitude-indicator {
  filter: drop-shadow(0 2px 4px rgba(0, 0, 0, 0.3));
}
</style>
