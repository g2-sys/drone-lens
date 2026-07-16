<script setup lang="ts">
/**
 * The single, persistent video surface for the whole app.
 *
 * Mounted once at the app root and NEVER unmounted. The <video> element is
 * teleported into whichever view registered a <VideoSlot>; when none is active
 * it lives (hidden) in its home container. Because the element node persists
 * across navigation, the MediaSource stream is never interrupted — so the
 * camera is never reconnected when you switch pages.
 */
import { ref, onMounted } from 'vue'
import { useVideoSlot } from '@/composables/useVideoSlot'
import { useVideoStream } from '@/composables/useVideoStream'

const { slotEl } = useVideoSlot()
const { status, errorText, latencyMs, start, reconnectNow } = useVideoStream()
const videoEl = ref<HTMLVideoElement | null>(null)

onMounted(() => {
  if (videoEl.value) start(videoEl.value)
})
</script>

<template>
  <!-- Hidden home: the surface renders here when no view has an active slot.
       Kept off-screen (not display:none) so decoding/buffering continues. -->
  <div class="video-home" aria-hidden="true">
    <Teleport :to="slotEl" :disabled="!slotEl">
      <div class="video-surface">
        <video
          ref="videoEl"
          class="w-full h-full object-contain bg-black"
          autoplay
          muted
          playsinline
        />

        <!-- Live latency badge -->
        <div
          v-if="status === 'live'"
          class="absolute top-2 left-2 flex items-center gap-1.5 pointer-events-none"
        >
          <span class="w-2 h-2 rounded-full bg-drone-success" />
          <span class="text-[10px] font-bold uppercase text-white/70">
            LIVE · {{ latencyMs }}ms
          </span>
        </div>

        <!-- Status overlay for non-live states -->
        <div
          v-if="status !== 'live'"
          class="absolute inset-0 flex items-center justify-center bg-black/70 text-center px-4"
        >
          <div>
            <div
              v-if="status === 'connecting' || status === 'reconnecting'"
              class="mx-auto mb-3 w-6 h-6 border-2 border-drone-muted/40 border-t-drone-accent rounded-full animate-spin"
            />
            <p class="text-xs font-bold uppercase tracking-wide text-drone-muted">
              {{
                status === 'connecting'
                  ? 'Connecting…'
                  : status === 'reconnecting'
                    ? 'Reconnecting…'
                    : status === 'stalled'
                      ? 'Buffering…'
                      : status === 'unsupported'
                        ? 'Video Unsupported'
                        : status === 'error'
                          ? 'Video Error'
                          : 'Video'
              }}
            </p>
            <p v-if="errorText" class="mt-1 text-[11px] text-drone-danger max-w-xs mx-auto">
              {{ errorText }}
            </p>
            <button
              v-if="status === 'error'"
              class="mt-3 px-3 py-1.5 rounded border border-drone-border bg-drone-surface text-xs font-bold text-drone-text"
              @click="reconnectNow"
            >
              Retry
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* When no slot is active the surface stays in this off-screen home so the
   media element keeps decoding without being visible. */
.video-home {
  position: fixed;
  left: -99999px;
  top: 0;
  width: 1px;
  height: 1px;
  overflow: hidden;
}
/* The surface fills whatever container it is teleported into. */
.video-surface {
  position: relative;
  width: 100%;
  height: 100%;
}
</style>
