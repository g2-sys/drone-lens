import { ref } from 'vue'
import { useApi } from './useApi'
import { useToast } from './useToast'

// Shared, module-singleton store for the Plan view. Mission / fence / rally geometry
// live here (not inside individual mode editors) so every mode renders the same layers
// on the one map and a single Upload/Download syncs them together.

export interface Waypoint {
  lat: number
  lng: number
  alt: number
  command: string
}

export interface Vertex { lat: number; lng: number }
export type FenceZone =
  | { kind: 'polygon'; inclusion: boolean; vertices: Vertex[] }
  | { kind: 'circle'; inclusion: boolean; center: Vertex; radius: number }

export interface RallyPoint { lat: number; lng: number; alt: number }

const waypoints = ref<Waypoint[]>([])
const fenceZones = ref<FenceZone[]>([])
const rallyPoints = ref<RallyPoint[]>([])

const api = useApi()
const toast = useToast()

// ---- Mission translation (RTL "point" ⇄ WAYPOINT + RTL) --------------------

function buildMissionItems() {
  const out: { command: string; lat: number; lng: number; alt: number }[] = []
  for (const wp of waypoints.value) {
    if (wp.command === 'RTL') {
      out.push({ command: 'WAYPOINT', lat: wp.lat, lng: wp.lng, alt: wp.alt })
      out.push({ command: 'RTL', lat: 0, lng: 0, alt: 0 })
    } else {
      out.push({ command: wp.command, lat: wp.lat, lng: wp.lng, alt: wp.alt })
    }
  }
  return out
}

function parseMissionItems(raw: any[]): Waypoint[] {
  const rows: Waypoint[] = []
  for (let i = 0; i < raw.length; i++) {
    const it = raw[i]
    const next = raw[i + 1]
    if (it.command_name === 'WAYPOINT' && next && next.command_name === 'RTL') {
      rows.push({ command: 'RTL', lat: it.lat, lng: it.lng, alt: it.alt })
      i++ // consume the RTL
    } else {
      rows.push({ command: it.command_name || 'WAYPOINT', lat: it.lat, lng: it.lng, alt: it.alt })
    }
  }
  return rows
}

// ---- Fence translation (zones ⇄ flat items) --------------------------------

function buildFenceItems() {
  const items: { type: string; lat: number; lng: number; radius: number; vertex_count: number }[] = []
  for (const z of fenceZones.value) {
    if (z.kind === 'polygon') {
      const type = z.inclusion ? 'polygon_inclusion' : 'polygon_exclusion'
      for (const v of z.vertices) {
        items.push({ type, lat: v.lat, lng: v.lng, radius: 0, vertex_count: z.vertices.length })
      }
    } else {
      const type = z.inclusion ? 'circle_inclusion' : 'circle_exclusion'
      items.push({ type, lat: z.center.lat, lng: z.center.lng, radius: z.radius, vertex_count: 0 })
    }
  }
  return items
}

function parseFenceItems(items: any[]): FenceZone[] {
  const out: FenceZone[] = []
  let i = 0
  while (i < items.length) {
    const it = items[i]
    const type: string = it.type || ''
    if (type.startsWith('polygon')) {
      const n = it.vertex_count || 1
      const verts = items.slice(i, i + n).map((x: any) => ({ lat: x.lat, lng: x.lng }))
      out.push({ kind: 'polygon', inclusion: type.includes('inclusion'), vertices: verts })
      i += n
    } else if (type.startsWith('circle')) {
      out.push({ kind: 'circle', inclusion: type.includes('inclusion'), center: { lat: it.lat, lng: it.lng }, radius: it.radius })
      i += 1
    } else {
      i += 1 // ignore return_point / unknown
    }
  }
  return out
}

// ---- Rally translation -----------------------------------------------------

function buildRallyItems() {
  return rallyPoints.value.map(r => ({ lat: r.lat, lng: r.lng, alt: r.alt }))
}

// ---- Unified sync ----------------------------------------------------------

const isUploading = ref(false)
const isDownloading = ref(false)

async function uploadAll() {
  isUploading.value = true
  const parts: string[] = []
  try {
    if (waypoints.value.length) {
      await api.post('/api/mission', { items: buildMissionItems() })
      parts.push(`${waypoints.value.length} cmd`)
    }
    if (fenceZones.value.length) {
      await api.post('/api/fence', { items: buildFenceItems() })
      parts.push(`${fenceZones.value.length} fence`)
    }
    if (rallyPoints.value.length) {
      await api.post('/api/rally', { items: buildRallyItems() })
      parts.push(`${rallyPoints.value.length} rally`)
    }
    if (parts.length) toast.success(`Uploaded ${parts.join(' · ')}`)
    else toast.warning('Nothing to upload')
  } catch (e: any) {
    toast.error(`Upload failed: ${e.message}`)
  } finally {
    isUploading.value = false
  }
}

async function downloadAll() {
  isDownloading.value = true
  try {
    // Fetch the three mission types concurrently — the backend filters replies by
    // mission_type so they don't cross-wire on the shared MAVLink link.
    const [m, f, r] = await Promise.allSettled([
      api.get('/api/mission'),
      api.get('/api/fence'),
      api.get('/api/rally'),
    ])
    if (m.status === 'fulfilled') waypoints.value = parseMissionItems(m.value.items || [])
    if (f.status === 'fulfilled') fenceZones.value = parseFenceItems(f.value.items || [])
    if (r.status === 'fulfilled') {
      rallyPoints.value = (r.value.items || []).map((it: any) => ({ lat: it.lat, lng: it.lng, alt: it.alt }))
    }

    const failed = [m, f, r].filter(x => x.status === 'rejected').length
    if (failed) toast.warning(`Downloaded plan (${failed} type(s) failed)`)
    else toast.success('Downloaded plan from vehicle')
  } finally {
    isDownloading.value = false
  }
}

function clearAll() {
  waypoints.value = []
  fenceZones.value = []
  rallyPoints.value = []
}

// ---- Erase from vehicle (permanent) ---------------------------------------

const showEraseConfirm = ref(false)
const isErasing = ref(false)

async function eraseFromVehicle() {
  isErasing.value = true
  const failed: string[] = []
  // Sequential: the clear paths don't filter by mission_type, so avoid concurrent ACKs.
  for (const [name, path] of [
    ['mission', '/api/mission'],
    ['fence', '/api/fence'],
    ['rally', '/api/rally'],
  ] as const) {
    try {
      await api.del(path)
    } catch {
      failed.push(name)
    }
  }
  clearAll() // wipe the local view so it matches the now-empty vehicle
  showEraseConfirm.value = false
  isErasing.value = false
  if (failed.length) toast.error(`Erase failed for: ${failed.join(', ')}`)
  else toast.success('Plan erased from vehicle')
}

export function usePlan() {
  return {
    waypoints, fenceZones, rallyPoints,
    isUploading, isDownloading, isErasing, showEraseConfirm,
    uploadAll, downloadAll, clearAll, eraseFromVehicle,
  }
}
