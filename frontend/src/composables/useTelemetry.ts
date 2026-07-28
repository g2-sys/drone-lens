import { reactive, readonly } from 'vue'

export interface TelemetryState {
  connected: boolean
  armed: boolean
  mode: string
  vehicleType: string

  lat: number
  lng: number
  altRel: number
  altMsl: number
  heading: number
  homeLat: number
  homeLng: number
  distanceToHome: number

  roll: number
  pitch: number
  yaw: number

  groundspeed: number
  airspeed: number
  climbRate: number
  throttle: number
  jetsonPower: number

  voltage: number
  current: number
  remaining: number

  fixType: number
  satellites: number
  hdop: number
  gpsStatus: string

  rssi: number

  linkLatency: number
  linkMsgRate: number

  fenceStatus: string
  fenceBreach: boolean

  missionCurrentSeq: number
  missionCount: number

  flightTime: number
  lastStatusText: string
  lastStatusSeverity: number
  lastStatusSeq: number

  timestamp: number
}

const state = reactive<TelemetryState>({
  connected: false,
  armed: false,
  mode: 'UNKNOWN',
  vehicleType: 'UNKNOWN',

  lat: 0,
  lng: 0,
  altRel: 0,
  altMsl: 0,
  heading: 0,
  homeLat: 0,
  homeLng: 0,
  distanceToHome: 0,

  roll: 0,
  pitch: 0,
  yaw: 0,

  groundspeed: 0,
  airspeed: 0,
  climbRate: 0,
  throttle: 0,
  jetsonPower: 0,

  voltage: 0,
  current: 0,
  remaining: -1,

  fixType: 0,
  satellites: 0,
  hdop: 99.99,
  gpsStatus: 'No Fix',

  rssi: 0,

  linkLatency: -1,
  linkMsgRate: 0,

  fenceStatus: 'Disabled',
  fenceBreach: false,

  missionCurrentSeq: 0,
  missionCount: 0,

  flightTime: 0,
  lastStatusText: '',
  lastStatusSeverity: 0,
  lastStatusSeq: 0,

  timestamp: 0,
})

export function updateTelemetry(data: Record<string, any>) {
  state.connected = data.connected ?? false
  state.armed = data.armed ?? false
  state.mode = data.mode ?? 'UNKNOWN'
  state.vehicleType = data.vehicle_type ?? 'UNKNOWN'

  state.lat = data.lat ?? 0
  state.lng = data.lng ?? 0
  state.altRel = data.alt_rel ?? 0
  state.altMsl = data.alt_msl ?? 0
  state.heading = data.heading ?? 0
  state.homeLat = data.home_lat ?? 0
  state.homeLng = data.home_lng ?? 0
  state.distanceToHome = data.distance_to_home ?? 0

  state.roll = data.roll ?? 0
  state.pitch = data.pitch ?? 0
  state.yaw = data.yaw ?? 0

  state.groundspeed = data.groundspeed ?? 0
  state.airspeed = data.airspeed ?? 0
  state.climbRate = data.climb_rate ?? 0
  state.throttle = data.throttle ?? 0
  state.jetsonPower = data.jetson_power ?? 0

  state.voltage = data.voltage ?? 0
  state.current = data.current ?? 0
  state.remaining = data.remaining ?? -1

  state.fixType = data.fix_type ?? 0
  state.satellites = data.satellites ?? 0
  state.hdop = data.hdop ?? 99.99
  state.gpsStatus = data.gps_status ?? 'No Fix'

  state.rssi = data.rssi ?? 0
  state.linkMsgRate = data.link_msg_rate ?? 0

  state.fenceStatus = data.fence_status ?? 'Disabled'
  state.fenceBreach = data.fence_breach ?? false

  state.missionCurrentSeq = data.mission_current_seq ?? 0
  state.missionCount = data.mission_count ?? 0

  state.flightTime = data.flight_time ?? 0
  state.lastStatusText = data.last_status_text ?? ''
  state.lastStatusSeverity = data.last_status_severity ?? 0
  state.lastStatusSeq = data.last_status_seq ?? 0

  state.timestamp = data.timestamp ?? 0
}

// Round-trip latency (ms) isn't part of the broadcast — it's measured by the
// App's ping/pong loop and pushed in here.
export function setLinkLatency(ms: number) {
  state.linkLatency = ms
}

export function useTelemetry() {
  return readonly(state)
}
