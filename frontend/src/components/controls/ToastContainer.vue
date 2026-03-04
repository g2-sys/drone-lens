<script setup lang="ts">
import { useToast } from '@/composables/useToast'

const { toasts, remove } = useToast()

function typeClass(type: string) {
  switch (type) {
    case 'success': return 'bg-drone-success/20 border-drone-success/50 text-drone-success'
    case 'error': return 'bg-drone-danger/20 border-drone-danger/50 text-drone-danger'
    case 'warning': return 'bg-drone-warning/20 border-drone-warning/50 text-drone-warning'
    default: return 'bg-drone-accent/20 border-drone-accent/50 text-drone-accent'
  }
}
</script>

<template>
  <div class="fixed top-12 left-1/2 -translate-x-1/2 z-[9999] flex flex-col items-center gap-2 pointer-events-none">
    <TransitionGroup name="toast">
      <div
        v-for="toast in toasts"
        :key="toast.id"
        class="pointer-events-auto px-4 py-2 rounded-lg border text-sm font-medium shadow-lg max-w-[90vw] text-center"
        :class="typeClass(toast.type)"
        @click="remove(toast.id)"
      >
        {{ toast.message }}
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.toast-enter-active {
  transition: all 0.3s ease;
}
.toast-leave-active {
  transition: all 0.2s ease;
}
.toast-enter-from {
  opacity: 0;
  transform: translateY(-20px);
}
.toast-leave-to {
  opacity: 0;
  transform: translateY(-10px);
}
</style>
