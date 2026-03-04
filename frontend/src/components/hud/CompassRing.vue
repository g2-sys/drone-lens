<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  heading: number  // degrees
  size?: number    // px, default 120
}>()

const sz = computed(() => props.size ?? 120)
const half = computed(() => sz.value / 2)
const r = computed(() => half.value - 8)

const cardinals = [
  { deg: 0, label: 'N' },
  { deg: 45, label: '45' },
  { deg: 90, label: 'E' },
  { deg: 135, label: '135' },
  { deg: 180, label: 'S' },
  { deg: 225, label: '225' },
  { deg: 270, label: 'W' },
  { deg: 315, label: '315' },
]

const headingDisplay = computed(() => Math.round(((props.heading % 360) + 360) % 360))
</script>

<template>
  <svg
    :width="sz"
    :height="sz"
    :viewBox="`0 0 ${sz} ${sz}`"
    class="compass-ring"
  >
    <!-- Background -->
    <circle :cx="half" :cy="half" :r="r + 6" fill="#1a1d27" stroke="#2a2d3a" stroke-width="1" />

    <!-- Rotating compass rose -->
    <g :transform="`rotate(${-heading}, ${half}, ${half})`">
      <!-- Tick marks every 10 degrees -->
      <g v-for="deg in 36" :key="'tick' + deg">
        <line
          :x1="half + r * Math.sin((deg * 10) * Math.PI / 180)"
          :y1="half - r * Math.cos((deg * 10) * Math.PI / 180)"
          :x2="half + (r - (deg % 3 === 0 ? 10 : 5)) * Math.sin((deg * 10) * Math.PI / 180)"
          :y2="half - (r - (deg % 3 === 0 ? 10 : 5)) * Math.cos((deg * 10) * Math.PI / 180)"
          :stroke="deg === 0 ? '#ef4444' : '#94a3b8'"
          :stroke-width="deg % 3 === 0 ? 1.5 : 0.8"
        />
      </g>

      <!-- Cardinal labels -->
      <text
        v-for="c in cardinals"
        :key="c.label"
        :x="half + (r - 20) * Math.sin(c.deg * Math.PI / 180)"
        :y="half - (r - 20) * Math.cos(c.deg * Math.PI / 180) + 4"
        text-anchor="middle"
        :fill="c.label === 'N' ? '#ef4444' : '#e2e8f0'"
        :font-size="c.label.length <= 1 ? 11 : 8"
        :font-weight="c.label.length <= 1 ? 'bold' : 'normal'"
      >
        {{ c.label }}
      </text>
    </g>

    <!-- Fixed heading pointer at top -->
    <polygon
      :points="`${half},${8 - 3} ${half - 4},${8 + 5} ${half + 4},${8 + 5}`"
      fill="#f59e0b"
      stroke="none"
    />

    <!-- Center heading readout -->
    <text
      :x="half"
      :y="half + 5"
      text-anchor="middle"
      fill="#e2e8f0"
      font-size="16"
      font-weight="bold"
      font-family="monospace"
    >
      {{ headingDisplay }}°
    </text>
  </svg>
</template>

<style scoped>
.compass-ring {
  filter: drop-shadow(0 2px 4px rgba(0, 0, 0, 0.3));
}
</style>
