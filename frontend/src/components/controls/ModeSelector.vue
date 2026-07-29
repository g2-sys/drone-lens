<script setup lang="ts">
import { ref } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()
const showDropdown = ref(false)

const modes = [
  'STABILIZE',
  'ALT_HOLD',
  'LOITER',
  'GUIDED',
  'AUTO',
  'RTL',
  'LAND',
  'POSHOLD',
  'ACRO',
  'SMART_RTL',
  'BRAKE',
]

async function selectMode(mode: string) {
  showDropdown.value = false
  try {
    await api.setMode(mode)
    toast.success(`Mode: ${mode}`)
  } catch (e: any) {
    toast.error(`Failed to set mode: ${e.message}`)
  }
}

function toggleDropdown() {
  showDropdown.value = !showDropdown.value
}

function closeDropdown() {
  showDropdown.value = false
}
</script>

<template>
  <div class="relative" @click.stop>
    <!-- Current mode button -->
    <button
      class="py-2 px-3 rounded-lg text-sm font-bold bg-drone-surface border border-drone-border flex items-center gap-1.5 min-w-[100px] justify-center"
      @click="toggleDropdown"
    >
      <span>{{ telemetry.mode }}</span>
      <svg class="w-3 h-3 transition-transform" :class="showDropdown ? 'rotate-180' : ''" viewBox="0 0 12 12" fill="currentColor">
        <path d="M2 4l4 4 4-4" />
      </svg>
    </button>

    <!-- Dropdown -->
    <div
      v-if="showDropdown"
      class="absolute bottom-full left-0 mb-1 bg-drone-surface border border-drone-border rounded-lg shadow-xl overflow-hidden min-w-[140px] z-[1300] max-h-[300px] overflow-y-auto"
    >
      <button
        v-for="mode in modes"
        :key="mode"
        class="w-full text-left px-4 py-2.5 text-sm hover:bg-drone-border/50 transition-colors flex items-center justify-between"
        :class="mode === telemetry.mode ? 'text-drone-accent font-bold' : 'text-drone-text'"
        @click="selectMode(mode)"
      >
        <span>{{ mode }}</span>
        <span v-if="mode === telemetry.mode" class="text-drone-accent">&#10003;</span>
      </button>
    </div>

    <!-- Click-away overlay -->
    <div
      v-if="showDropdown"
      class="fixed inset-0 z-[1290]"
      @click="closeDropdown"
    />
  </div>
</template>
