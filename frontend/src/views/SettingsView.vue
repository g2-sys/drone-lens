<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()

const connectionInfo = ref({
  mavlink_connection: '',
  server_host: '',
  server_port: 0,
  telemetry_rate: 0,
})

const mapTileUrl = ref(localStorage.getItem('map_tile_url') || '')
const mapOfflinePath = ref(localStorage.getItem('map_offline_path') || '')
const mapDefaultZoom = ref(parseInt(localStorage.getItem('map_default_zoom') || '16'))

const showHud = ref(localStorage.getItem('show_hud') !== 'false')
const showTrail = ref(localStorage.getItem('show_trail') !== 'false')
const trailLength = ref(parseInt(localStorage.getItem('trail_length') || '500'))

const altitudeUnit = ref(localStorage.getItem('altitude_unit') || 'meters')
const speedUnit = ref(localStorage.getItem('speed_unit') || 'ms')

const sections = [
  { id: 'connection', label: 'Connection' },
  { id: 'map', label: 'Map' },
  { id: 'display', label: 'Display' },
  { id: 'units', label: 'Units' },
  { id: 'about', label: 'About' },
]
const activeSection = ref('connection')

async function loadConfig() {
  try {
    const res = await api.get('/api/config')
    connectionInfo.value = {
      mavlink_connection: res.mavlink?.connection || 'N/A',
      server_host: res.server?.host || '0.0.0.0',
      server_port: res.server?.port || 8080,
      telemetry_rate: res.telemetry?.push_rate_hz || 10,
    }
  } catch { /* config endpoint might not exist yet */ }
}

function saveMapSettings() {
  localStorage.setItem('map_tile_url', mapTileUrl.value)
  localStorage.setItem('map_offline_path', mapOfflinePath.value)
  localStorage.setItem('map_default_zoom', mapDefaultZoom.value.toString())
  toast.success('Map settings saved')
}

function saveDisplaySettings() {
  localStorage.setItem('show_hud', showHud.value.toString())
  localStorage.setItem('show_trail', showTrail.value.toString())
  localStorage.setItem('trail_length', trailLength.value.toString())
  toast.success('Display settings saved')
}

function saveUnitSettings() {
  localStorage.setItem('altitude_unit', altitudeUnit.value)
  localStorage.setItem('speed_unit', speedUnit.value)
  toast.success('Unit settings saved')
}

onMounted(() => loadConfig())
</script>

<template>
  <div class="h-full flex flex-col bg-drone-bg">
    <div class="shrink-0 px-4 py-3 border-b border-drone-border">
      <h1 class="text-lg font-bold text-drone-text">Settings</h1>
    </div>

    <!-- Section tabs -->
    <div class="shrink-0 px-4 py-2 border-b border-drone-border overflow-x-auto">
      <div class="flex gap-1.5 min-w-max">
        <button
          v-for="s in sections" :key="s.id"
          class="px-3 py-1 rounded-full text-xs font-bold"
          :class="activeSection === s.id ? 'bg-drone-accent text-white' : 'bg-drone-surface border border-drone-border text-drone-muted'"
          @click="activeSection = s.id"
        >{{ s.label }}</button>
      </div>
    </div>

    <div class="flex-1 overflow-y-auto p-4 space-y-4">
      <!-- Connection -->
      <template v-if="activeSection === 'connection'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">MAVLink Connection</h2>
          <div class="space-y-2 text-sm">
            <div class="flex justify-between">
              <span class="text-drone-muted">Connection</span>
              <span class="text-drone-text font-mono text-xs">{{ connectionInfo.mavlink_connection }}</span>
            </div>
            <div class="flex justify-between">
              <span class="text-drone-muted">Status</span>
              <span :class="telemetry.connected ? 'text-green-400' : 'text-red-400'" class="font-bold text-xs">
                {{ telemetry.connected ? 'Connected' : 'Disconnected' }}
              </span>
            </div>
            <div class="flex justify-between">
              <span class="text-drone-muted">Vehicle</span>
              <span class="text-drone-text text-xs">{{ telemetry.vehicleType }}</span>
            </div>
            <div class="flex justify-between">
              <span class="text-drone-muted">Server</span>
              <span class="text-drone-text font-mono text-xs">{{ connectionInfo.server_host }}:{{ connectionInfo.server_port }}</span>
            </div>
            <div class="flex justify-between">
              <span class="text-drone-muted">Telemetry Rate</span>
              <span class="text-drone-text text-xs">{{ connectionInfo.telemetry_rate }} Hz</span>
            </div>
          </div>
          <p class="text-[10px] text-drone-muted mt-2">Connection settings are configured in config.yaml on the server.</p>
        </div>
      </template>

      <!-- Map -->
      <template v-if="activeSection === 'map'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">Map Tiles</h2>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Custom Tile URL (OSM format)</label>
            <input v-model="mapTileUrl" type="text" placeholder="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
          </div>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Offline MBTiles Path</label>
            <input v-model="mapOfflinePath" type="text" placeholder="/opt/dronelens/tiles/satellite.mbtiles"
              class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
          </div>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Default Zoom Level</label>
            <input v-model.number="mapDefaultZoom" type="range" min="10" max="20" class="w-full" />
            <div class="text-xs text-drone-muted text-center">{{ mapDefaultZoom }}</div>
          </div>
          <button class="w-full py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="saveMapSettings">Save Map Settings</button>
        </div>
      </template>

      <!-- Display -->
      <template v-if="activeSection === 'display'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">HUD &amp; Display</h2>
          <label class="flex items-center justify-between">
            <span class="text-sm text-drone-text">Show HUD Overlay</span>
            <input type="checkbox" v-model="showHud" class="accent-drone-accent" />
          </label>
          <label class="flex items-center justify-between">
            <span class="text-sm text-drone-text">Show Flight Trail</span>
            <input type="checkbox" v-model="showTrail" class="accent-drone-accent" />
          </label>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Trail Length (points)</label>
            <input v-model.number="trailLength" type="number" min="100" max="5000" step="100"
              class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
          </div>
          <button class="w-full py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="saveDisplaySettings">Save Display Settings</button>
        </div>
      </template>

      <!-- Units -->
      <template v-if="activeSection === 'units'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">Units</h2>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Altitude</label>
            <select v-model="altitudeUnit" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text">
              <option value="meters">Meters (m)</option>
              <option value="feet">Feet (ft)</option>
            </select>
          </div>
          <div>
            <label class="text-xs text-drone-muted block mb-1">Speed</label>
            <select v-model="speedUnit" class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text">
              <option value="ms">m/s</option>
              <option value="kmh">km/h</option>
              <option value="mph">mph</option>
              <option value="knots">knots</option>
            </select>
          </div>
          <button class="w-full py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="saveUnitSettings">Save Unit Settings</button>
        </div>
      </template>

      <!-- About -->
      <template v-if="activeSection === 'about'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">DroneLens</h2>
          <p class="text-xs text-drone-muted">Lean, mobile-first web GCS for ArduPilot drones</p>
          <div class="space-y-1.5 text-xs">
            <div class="flex justify-between"><span class="text-drone-muted">Version</span><span class="text-drone-text">0.1.0</span></div>
            <div class="flex justify-between"><span class="text-drone-muted">Backend</span><span class="text-drone-text">Python / FastAPI</span></div>
            <div class="flex justify-between"><span class="text-drone-muted">Frontend</span><span class="text-drone-text">Vue 3 / TypeScript / Tailwind</span></div>
            <div class="flex justify-between"><span class="text-drone-muted">Protocol</span><span class="text-drone-text">MAVLink 2.0</span></div>
            <div class="flex justify-between"><span class="text-drone-muted">Target HW</span><span class="text-drone-text">NVIDIA Jetson Orin NX</span></div>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>
