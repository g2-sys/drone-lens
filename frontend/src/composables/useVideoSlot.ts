/**
 * Tracks which view currently wants the (single, persistent) video surface.
 *
 * A view drops a <VideoSlot> where it wants video; that registers its DOM
 * element here. VideoPlayer teleports the one <video> into whatever element is
 * active. Because only one route is mounted at a time there is at most one
 * slot; during a route transition the incoming view wins (the outgoing view
 * only clears the slot if it still owns it).
 */
import { ref } from 'vue'

const slotEl = ref<HTMLElement | null>(null)

export function useVideoSlot() {
  return {
    slotEl,
    setSlot(el: HTMLElement) {
      slotEl.value = el
    },
    clearSlot(el: HTMLElement) {
      if (slotEl.value === el) slotEl.value = null
    },
  }
}
