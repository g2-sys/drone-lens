import { reactive } from 'vue'

export type FlyEl = 'hud' | 'preview' | 'gimbal'

export interface Box {
  x: number // left px within the view area (NaN = not yet positioned → seed default)
  y: number // top px
  scale: number
}

const STORAGE_KEY = 'fly_layout'
const DEFAULT_SCALE: Record<FlyEl, number> = { hud: 1, preview: 1, gimbal: 1.5 }
const SCALE_MIN: Record<FlyEl, number> = { hud: 0.5, preview: 0.5, gimbal: 0.75 }
const SCALE_MAX: Record<FlyEl, number> = { hud: 2, preview: 2, gimbal: 2.5 }

function blank(): Record<FlyEl, Box> {
  return {
    hud: { x: NaN, y: NaN, scale: DEFAULT_SCALE.hud },
    preview: { x: NaN, y: NaN, scale: DEFAULT_SCALE.preview },
    gimbal: { x: NaN, y: NaN, scale: DEFAULT_SCALE.gimbal },
  }
}

// Only `scale` (set via the Settings sliders) persists across restarts. Drag
// positions (x/y) are intentionally NOT restored so overlays return to their
// default layout on every restart — `seed()` re-applies the defaults.
function load(): Record<FlyEl, Box> {
  const base = blank()
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw) {
      const saved = JSON.parse(raw)
      for (const k of ['hud', 'preview', 'gimbal'] as FlyEl[]) {
        if (saved[k] && Number.isFinite(saved[k].scale)) base[k].scale = saved[k].scale
      }
    }
  } catch {
    // ignore malformed storage
  }
  return base
}

const layout = reactive<Record<FlyEl, Box>>(load())

function persist(): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(layout))
  } catch {
    // ignore
  }
}

function positioned(key: FlyEl): boolean {
  return Number.isFinite(layout[key].x) && Number.isFinite(layout[key].y)
}

/** Seed a default position (px, top-left in the view area) if none is stored yet. */
function seed(key: FlyEl, x: number, y: number): void {
  if (!positioned(key)) {
    layout[key].x = Math.round(x)
    layout[key].y = Math.round(y)
    persist()
  }
}

function setScale(key: FlyEl, v: number): void {
  layout[key].scale = Math.min(SCALE_MAX[key], Math.max(SCALE_MIN[key], v))
  persist()
}

/**
 * Re-clamp a positioned element fully inside the view area given its current
 * rendered size (elW/elH, post-scale) and the parent size (pw/ph). Used on
 * resize / scale change so an overlay is pushed back on-screen instead of
 * hanging off an edge. No-op if the element hasn't been positioned yet.
 */
function clampPos(key: FlyEl, elW: number, elH: number, pw: number, ph: number): void {
  if (!positioned(key)) return
  const x = Math.min(Math.max(0, layout[key].x), Math.max(0, pw - elW))
  const y = Math.min(Math.max(0, layout[key].y), Math.max(0, ph - elH))
  if (x !== layout[key].x || y !== layout[key].y) {
    layout[key].x = Math.round(x)
    layout[key].y = Math.round(y)
    persist()
  }
}

function styleFor(key: FlyEl): Record<string, string> {
  const b = layout[key]
  const left = Number.isFinite(b.x) ? `${b.x}px` : '8px'
  const top = Number.isFinite(b.y) ? `${b.y}px` : '8px'
  return {
    left,
    top,
    transform: `scale(${b.scale})`,
    transformOrigin: 'top left',
  }
}

const DRAG_THRESHOLD = 6 // px of travel before a press becomes a drag (vs a tap)

/**
 * Press-anywhere drag with tap detection. Attach to the element itself
 * (`ev.currentTarget` = the `[data-fly-el]`). A press that moves past the
 * threshold drags + persists; a press that doesn't move is a tap → `onTap()`.
 * Never preventDefault on pointerdown, so genuine taps still behave like clicks.
 */
function pointerDown(key: FlyEl, ev: PointerEvent, onTap?: () => void): void {
  const el = ev.currentTarget as HTMLElement
  const parent = el.offsetParent as HTMLElement | null
  if (!parent) return

  const startX = ev.clientX
  const startY = ev.clientY
  const x0 = Number.isFinite(layout[key].x) ? layout[key].x : el.offsetLeft
  const y0 = Number.isFinite(layout[key].y) ? layout[key].y : el.offsetTop
  const elRect = el.getBoundingClientRect()
  const pw = parent.clientWidth
  const ph = parent.clientHeight
  let dragging = false

  const move = (e: PointerEvent) => {
    const dx = e.clientX - startX
    const dy = e.clientY - startY
    if (!dragging && Math.hypot(dx, dy) > DRAG_THRESHOLD) {
      dragging = true
      el.setPointerCapture?.(ev.pointerId)
    }
    if (dragging) {
      layout[key].x = Math.min(Math.max(0, x0 + dx), Math.max(0, pw - elRect.width))
      layout[key].y = Math.min(Math.max(0, y0 + dy), Math.max(0, ph - elRect.height))
    }
  }
  const up = () => {
    el.releasePointerCapture?.(ev.pointerId)
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    if (dragging) persist()
    else onTap?.()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
}

export function useFlyLayout() {
  return { layout, styleFor, pointerDown, setScale, clampPos, seed, positioned, SCALE_MIN, SCALE_MAX }
}
