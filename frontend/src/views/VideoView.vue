<script setup lang="ts">
import VideoPanel from '@/components/video/VideoPanel.vue'
import GimbalJoystick from '@/components/video/GimbalJoystick.vue'
import RecordControl from '@/components/video/RecordControl.vue'
</script>

<template>
  <div class="h-full flex flex-col bg-drone-bg">
    <div class="shrink-0 px-4 py-3 border-b border-drone-border">
      <h1 class="text-lg font-bold text-drone-text">Video</h1>
    </div>
    <div class="flex-1 min-h-0">
      <VideoPanel />
    </div>
    <div class="shrink-0 border-t border-drone-border bg-drone-surface">
      <RecordControl />
    </div>
    <div class="shrink-0 border-t border-drone-border bg-drone-surface">
      <GimbalJoystick />
    </div>
  </div>
</template>
