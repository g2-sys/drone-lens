<script setup lang="ts">
/**
 * Marks where the persistent video surface should appear in the current view.
 * Renders an empty container and registers it as the active slot while mounted.
 */
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useVideoSlot } from '@/composables/useVideoSlot'

const el = ref<HTMLElement | null>(null)
const { setSlot, clearSlot } = useVideoSlot()

onMounted(() => {
  if (el.value) setSlot(el.value)
})
onBeforeUnmount(() => {
  if (el.value) clearSlot(el.value)
})
</script>

<template>
  <div ref="el" class="w-full h-full bg-black"></div>
</template>
