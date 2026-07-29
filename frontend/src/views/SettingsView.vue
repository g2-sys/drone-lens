<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useFlyLayout, type FlyEl } from '@/composables/useFlyLayout'
import { useGimbalKeyboard } from '@/composables/useGimbalKeyboard'
import ParamsView from '@/views/ParamsView.vue'
import CalibrationView from '@/views/CalibrationView.vue'

const { enabled: gimbalKeyboard, setEnabled: setGimbalKeyboard } = useGimbalKeyboard()

const { layout: flyLayout, setScale: setFlyScale, SCALE_MIN: flyScaleMin, SCALE_MAX: flyScaleMax } = useFlyLayout()
const flyEls: { key: FlyEl; label: string }[] = [
  { key: 'hud', label: 'HUD (attitude + compass)' },
  { key: 'preview', label: 'Preview window' },
  { key: 'gimbal', label: 'Gimbal control' },
]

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

const videoRtsp = ref('')
const videoCsi = ref('')
const videoUsb = ref('')

const sections = [
  { id: 'params', label: 'Parameters' },
  { id: 'connection', label: 'Connection' },
  { id: 'calibration', label: 'Calibration' },
  { id: 'logging', label: 'Logging' },
  { id: 'map', label: 'Map' },
  { id: 'display', label: 'Display' },
  { id: 'units', label: 'Units' },
  { id: 'video', label: 'Video' },
  { id: 'about', label: 'About' },
]
const activeSection = ref('params')

// ---- Logging (FC log params + companion streaming status) ----------------
const logLoading = ref(false)
const logSaving = ref(false)
const logLoaded = ref(false)
const logBackendType = ref<number | null>(null)
const logDisarmed = ref<number | null>(null)
const logBufsize = ref<number | null>(null)
const logBitmask = ref<number | null>(null)
const logStream = ref<{ recording: boolean; armed: boolean; blocks: number; linked: boolean }>(
  { recording: false, armed: false, blocks: 0, linked: false },
)

const jetsonOn = computed(() => ((logBackendType.value ?? 0) & 2) !== 0)
const fcSdOn = computed(() => ((logBackendType.value ?? 0) & 1) !== 0)

async function loadLogStream() {
  try {
    logStream.value = await api.get('/api/logs/stream/status')
  } catch { /* backend may be starting */ }
}

async function loadLogParams() {
  logLoading.value = true
  const names = ['LOG_BACKEND_TYPE', 'LOG_DISARMED', 'LOG_MAV_BUFSIZE', 'LOG_BITMASK']
  const refs = [logBackendType, logDisarmed, logBufsize, logBitmask]
  try {
    const res = await Promise.all(names.map((n) => api.get(`/api/params/${n}`).catch(() => null)))
    res.forEach((r, i) => { if (r && r.value != null) refs[i].value = Math.round(r.value) })
    logLoaded.value = true
  } finally {
    logLoading.value = false
  }
  loadLogStream()
}

async function applyLogParam(name: string, value: number, label: string): Promise<number | null> {
  logSaving.value = true
  try {
    const res = await api.put(`/api/params/${name}`, { value })
    toast.success(`${label} set to ${Math.round(res.confirmed)}`)
    return Math.round(res.confirmed)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : `Failed to set ${label}`)
    return null
  } finally {
    logSaving.value = false
  }
}

async function setBackend(jetson: boolean, fcSd: boolean) {
  const v = (jetson ? 2 : 0) + (fcSd ? 1 : 0)
  const c = await applyLogParam('LOG_BACKEND_TYPE', v, 'Log backend')
  if (c != null) logBackendType.value = c
}
function toggleJetson(e: Event) { setBackend((e.target as HTMLInputElement).checked, fcSdOn.value) }
function toggleFcSd(e: Event) { setBackend(jetsonOn.value, (e.target as HTMLInputElement).checked) }

async function toggleDisarmed(e: Event) {
  const v = (e.target as HTMLInputElement).checked ? 1 : 0
  const c = await applyLogParam('LOG_DISARMED', v, 'Log while disarmed')
  if (c != null) logDisarmed.value = c
}

async function applyBufsize() {
  if (logBufsize.value == null) return
  const c = await applyLogParam('LOG_MAV_BUFSIZE', logBufsize.value, 'Send buffer')
  if (c != null) logBufsize.value = c
}
async function applyBitmask() {
  if (logBitmask.value == null) return
  const c = await applyLogParam('LOG_BITMASK', logBitmask.value, 'Log bitmask')
  if (c != null) logBitmask.value = c
}

// Lazy-load params the first time the Logging tab is opened (params need the link).
watch(activeSection, (s) => {
  if (s === 'logging' && !logLoaded.value && !logLoading.value) loadLogParams()
  if (s === 'logging') loadLogStream()
})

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

function syncVideoSource(res: { rtsp_uri?: string; csi_sensor_id?: number; usb_device?: string }) {
  videoRtsp.value = res.rtsp_uri ?? ''
  videoCsi.value = res.csi_sensor_id != null ? String(res.csi_sensor_id) : ''
  videoUsb.value = res.usb_device ?? ''
}

async function loadVideoConfig() {
  try {
    syncVideoSource(await api.get('/api/video/source'))
  } catch { /* video source endpoint might not exist yet */ }
}

async function loadVideoSource(kind: 'rtsp' | 'csi' | 'usb') {
  const map = {
    rtsp: { ref: videoRtsp, label: 'RTSP' },
    csi: { ref: videoCsi, label: 'MIPI/CSI' },
    usb: { ref: videoUsb, label: 'USB frame grabber' },
  }[kind]
  try {
    const res = await api.post('/api/video/source', { source_type: kind, uri: map.ref.value })
    syncVideoSource(res)
    toast.success(`Now streaming ${map.label} source`)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : `Failed to load ${map.label} source`)
  }
}

onMounted(() => {
  loadConfig()
  loadVideoConfig()
})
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

    <!-- Parameters + Calibration embed their full-height views (own scroll / WS) -->
    <div v-if="activeSection === 'params'" class="flex-1 min-h-0">
      <ParamsView />
    </div>
    <div v-else-if="activeSection === 'calibration'" class="flex-1 min-h-0">
      <CalibrationView />
    </div>

    <div v-else class="flex-1 overflow-y-auto p-4 space-y-4">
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

      <!-- Logging -->
      <template v-if="activeSection === 'logging'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="text-sm font-bold text-drone-text">Flight Log Recording</h2>
            <button
              class="px-2.5 py-1 rounded text-[10px] font-bold bg-drone-surface border border-drone-border text-drone-muted"
              :disabled="logLoading"
              @click="loadLogParams"
            >{{ logLoading ? 'Loading…' : 'Reload' }}</button>
          </div>
          <p class="text-[10px] text-drone-muted">
            By default the flight controller streams its DataFlash log to the Jetson (companion)
            so it can be graphed instantly and downloaded for lab analysis — nothing is written
            to the FC SD card.
          </p>

          <div v-if="logLoading && logBackendType === null" class="text-xs text-drone-muted animate-pulse py-2">
            Reading logging parameters…
          </div>
          <div v-else-if="logBackendType === null" class="text-xs text-drone-warning py-2">
            Couldn't read logging parameters — connect to the vehicle and press Reload.
          </div>

          <template v-else>
            <label class="flex items-center justify-between">
              <span class="text-sm text-drone-text">Stream logs to Jetson (companion)</span>
              <input type="checkbox" :checked="jetsonOn" :disabled="logSaving" class="accent-drone-accent" @change="toggleJetson" />
            </label>
            <label class="flex items-center justify-between">
              <span class="text-sm text-drone-text">
                Also record on FC SD card
                <span class="block text-[10px] text-drone-muted">SD is small &amp; slow — off by default</span>
              </span>
              <input type="checkbox" :checked="fcSdOn" :disabled="logSaving" class="accent-drone-accent" @change="toggleFcSd" />
            </label>
            <label class="flex items-center justify-between">
              <span class="text-sm text-drone-text">
                Log while disarmed
                <span class="block text-[10px] text-drone-muted">Off = one log per arm (recommended)</span>
              </span>
              <input type="checkbox" :checked="logDisarmed === 1" :disabled="logSaving" class="accent-drone-accent" @change="toggleDisarmed" />
            </label>

            <div>
              <label class="text-xs text-drone-muted block mb-1">Send buffer LOG_MAV_BUFSIZE (KB) — fidelity vs FC RAM</label>
              <div class="flex gap-2">
                <input v-model.number="logBufsize" type="number" min="1" max="128"
                  class="flex-1 min-w-0 bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
                <button class="shrink-0 px-3 py-1.5 rounded text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" :disabled="logSaving" @click="applyBufsize">Apply</button>
              </div>
            </div>

            <div>
              <label class="text-xs text-drone-muted block mb-1">LOG_BITMASK — 65535 = full (lab-grade); trim to save link bandwidth</label>
              <div class="flex gap-2">
                <input v-model.number="logBitmask" type="number" min="0"
                  class="flex-1 min-w-0 bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
                <button class="shrink-0 px-3 py-1.5 rounded text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" :disabled="logSaving" @click="applyBitmask">Apply</button>
              </div>
            </div>

            <p class="text-[10px] text-drone-warning">
              Note: LOG_BACKEND_TYPE and LOG_MAV_BUFSIZE take effect only after an FC reboot.
            </p>
          </template>

          <div class="pt-2 border-t border-drone-border/50 flex items-center justify-between text-xs">
            <span class="text-drone-muted">Companion capture</span>
            <span class="flex items-center gap-1.5">
              <span
                class="w-1.5 h-1.5 rounded-full"
                :class="logStream.recording ? 'bg-drone-danger animate-pulse' : (logStream.linked ? 'bg-drone-success' : 'bg-drone-muted')"
              />
              <span class="text-drone-text font-bold">
                {{ logStream.recording ? `Recording (${logStream.blocks} blocks)` : (logStream.linked ? 'Idle' : 'No link') }}
              </span>
            </span>
          </div>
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

        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">Gimbal</h2>
          <label class="flex items-center justify-between">
            <span class="text-sm text-drone-text">
              Keyboard gimbal control
              <span class="block text-[10px] text-drone-muted">Arrow keys pan/tilt · = zoom in · − zoom out (Fly page)</span>
            </span>
            <input
              type="checkbox"
              :checked="gimbalKeyboard"
              class="accent-drone-accent"
              @change="setGimbalKeyboard(($event.target as HTMLInputElement).checked)"
            />
          </label>
        </div>

        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">Fly Overlay Sizes</h2>
          <p class="text-[10px] text-drone-muted">Scale the HUD, preview and gimbal on the Fly page. Drag each by its corner grip to reposition.</p>
          <div v-for="el in flyEls" :key="el.key">
            <label class="text-xs text-drone-muted flex items-center justify-between mb-1">
              <span>{{ el.label }}</span>
              <span class="font-mono text-drone-text">{{ Math.round(flyLayout[el.key].scale * 100) }}%</span>
            </label>
            <input
              type="range" :min="flyScaleMin[el.key]" :max="flyScaleMax[el.key]" step="0.05"
              :value="flyLayout[el.key].scale"
              class="w-full accent-drone-accent"
              @input="setFlyScale(el.key, +($event.target as HTMLInputElement).value)"
            />
          </div>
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

      <!-- Video -->
      <template v-if="activeSection === 'video'">
        <div class="bg-drone-surface border border-drone-border rounded-lg p-4 space-y-3">
          <h2 class="text-sm font-bold text-drone-text">Video Source</h2>
          <p class="text-[10px] text-drone-muted">Enter the routing for each source and press Load to switch the live stream to it.</p>

          <div>
            <label class="text-xs text-drone-muted block mb-1">RTSP Stream</label>
            <div class="flex gap-2">
              <input v-model="videoRtsp" type="text" placeholder="rtsp://127.0.0.1:8555/cam"
                class="flex-1 min-w-0 bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
              <button class="shrink-0 px-3 py-1.5 rounded text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="loadVideoSource('rtsp')">Load</button>
            </div>
          </div>

          <div>
            <label class="text-xs text-drone-muted block mb-1">MIPI / CSI Camera</label>
            <div class="flex gap-2">
              <input v-model="videoCsi" type="text" placeholder="0"
                class="flex-1 min-w-0 bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
              <button class="shrink-0 px-3 py-1.5 rounded text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="loadVideoSource('csi')">Load</button>
            </div>
          </div>

          <div>
            <label class="text-xs text-drone-muted block mb-1">USB Frame Grabber</label>
            <div class="flex gap-2">
              <input v-model="videoUsb" type="text" placeholder="/dev/video0"
                class="flex-1 min-w-0 bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text" />
              <button class="shrink-0 px-3 py-1.5 rounded text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="loadVideoSource('usb')">Load</button>
            </div>
          </div>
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
