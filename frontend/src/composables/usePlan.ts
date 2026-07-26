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
    const m = await api.get('/api/mission')
    waypoints.value = parseMissionItems(m.items || [])

    const f = await api.get('/api/fence')
    fenceZones.value = parseFenceItems(f.items || [])

    // Rally endpoint may not exist yet (built in Phase 3) — ignore if missing.
    try {
      const r = await api.get('/api/rally')
      rallyPoints.value = (r.items || []).map((it: any) => ({ lat: it.lat, lng: it.lng, alt: it.alt }))
    } catch { /* no rally endpoint yet */ }

    toast.success('Downloaded plan from vehicle')
  } catch (e: any) {
    toast.error(`Download failed: ${e.message}`)
  } finally {
    isDownloading.value = false
  }
}

export function usePlan() {
  return {
    waypoints, fenceZones, rallyPoints,
    isUploading, isDownloading,
    uploadAll, downloadAll,
  }
}
