# DroneLens — Architecture

A reference to the **current build** as it exists on git branch `main` (HEAD `3bd183a`). It
describes the backend, frontend, data pipelines, configuration, and deployment, and closes with a
list of known gaps that are natural candidates for upcoming work. Read this before planning
upgrades — it doubles as a navigation map, citing concrete file paths throughout.

> Scope note: this documents `main` only. The `video-and-gimbal` branch carries additional work
> (active-track/tracking API, flight-data recorder, MediaMTX relay config, AutoTrackControl UI)
> that is **not** wired on `main`. See [Known gaps & drift](#10-known-gaps--drift).

> ⚠️ **SAFETY-CRITICAL:** Some code in this system directly commands vehicle actuators or gates
> arming/flight. Those paths are flagged inline with **⚠️ SAFETY-CRITICAL** and consolidated in
> [§9 Safety-critical code](#9-safety-critical-code). Treat any change to a flagged path as
> requiring extra review and SITL testing before it touches hardware.

---

## 1. Overview / mental model

DroneLens is a **single-process asyncio FastAPI backend** (Python 3.12) running on an NVIDIA Jetson
Orin NX companion computer. It serves a **Vue 3 single-page app** to a phone/tablet browser over
WiFi and bridges that browser to the drone. The one FastAPI process on `:8080` carries everything
the browser needs — telemetry, commands, video, and gimbal control.

It relies on **two external helpers it does not manage itself**:

- **mavlink-router** — owns the Pixhawk UART (`/dev/ttyTHS1`) and exposes a TCP server on `:5760`
  that DroneLens joins as a client.
- **mediamtx** — relays the SIYI camera's single-client RTSP stream and fans it out on
  `127.0.0.1:8555/cam` so DroneLens can consume it without monopolizing the camera.

```
 Pixhawk ──UART──▶ mavlink-router (TCP :5760) ──▶ MAVLinkManager ──▶ VehicleState
                                                                        │
                                              TelemetryService (handlers, 10Hz streams)
                                                                        │
 Browser ◀── /ws/telemetry (10Hz JSON) ◀── telemetry_broadcast_loop ◀──┘
 Browser ── /ws/telemetry {joystick} ──▶ JoystickService ── RC_CHANNELS_OVERRIDE @20Hz ──▶ FC

 SIYI cam (H.265, 1 client) ──▶ mediamtx relay (:8555/cam) ──▶ GStreamer (decode + NVENC H.264)
                                                             ──▶ webrtcbin ──/ws/video──▶ Browser
 Browser ── /ws/gimbal {move|zoom|center|photo} ──▶ GimbalService ── SIYI UDP :37260 ──▶ gimbal
```

**Transports:** WebSocket (telemetry + joystick + gimbal + calibration), REST (commands/config),
WebRTC (video). The backend also serves the built frontend (`frontend/dist`) as static files at `/`.

---

## 2. Backend (`backend/`)

Single asyncio process. ~3,650 LOC across `core/`, `services/`, `api/`, `utils/`. Python 3.12
(venv); ruff targets py311.

### Boot & lifecycle — [`backend/main.py`](backend/main.py)

- `create_app()` calls `init_config()` (loads YAML into a global singleton), constructs the
  `FastAPI(lifespan=...)` app, adds **wide-open CORS** (`allow_origins=["*"]`), includes 11 routers,
  and — if `frontend/dist` exists — mounts it at `/` as an HTML SPA. `app = create_app()` runs at
  import so uvicorn can find it.
- The `lifespan` async context manager owns startup/shutdown, in this order:
  1. `init_mavlink_manager()` + `connect()` — **failure is non-fatal**; it logs and continues.
     ⚠️ **SAFETY-CRITICAL:** because a failed connect is tolerated and there is no auto-reconnect
     (see [§9](#9-safety-critical-code)), the backend can run fully "up" while silently having no
     link to the vehicle.
  2. `TelemetryService.start()` — **only if connected** (registers handlers, requests streams).
  3. Mission → Param (`load_cache()`) → Fence (depends on Param) → Calibration
     (`register_handlers()` only if connected) → Log → Joystick → Video → Gimbal services.
  4. Starts **3 background tasks**: `mav_manager.start()` (if connected),
     `telemetry_broadcast_loop()`, `joystick_svc.start_override_loop()`.
- **Dependency injection** is done with module-level setters, not FastAPI `Depends`. Each service
  is created in `lifespan` and pushed into its route module via `set_*_service()`; each route module
  holds a private `_service` global and a `_get_service()` accessor that raises `HTTPException(503)`
  if unset.

### Core layer — [`backend/core/`](backend/core/)

- [`config.py`](backend/core/config.py) — YAML → dataclass loader. Searches `$DRONELENS_CONFIG`,
  `./config.yaml`, `../config.yaml`, `/etc/dronelens/config.yaml`. **Silently drops unknown keys**
  (this is why `recorder:`/`tracking:` in `config.yaml` are ignored on `main`). Dataclasses:
  `MAVLinkConfig`, `VideoConfig`, `ServerConfig`, `MapConfig`, `TelemetryConfig`,
  `ChannelMap`/`JoystickConfig`, `LogsConfig`, `GimbalConfig`, aggregated in `AppConfig`.
- [`mavlink_manager.py`](backend/core/mavlink_manager.py) — wraps a pymavlink connection. Picks
  serial vs UDP/TCP by string prefix, then blocking `wait_heartbeat(timeout=10)`. Two loops in
  `async start()`: `_heartbeat_loop()` (GCS heartbeat @1Hz) and `_receive_loop()`, which runs the
  blocking `recv_match` in an executor thread and dispatches messages to registered handlers
  (supports sync and async handlers). Handler registry via `register_handler`/`unregister_handler`.
- [`vehicle_state.py`](backend/core/vehicle_state.py) — the single in-memory telemetry model
  (connection, identity, position, attitude, motion, battery, GPS, radio, status, mission,
  timestamps). `to_dict()` is what gets broadcast; `update_connection_status()` marks disconnected
  if the last heartbeat is >3s old.

### Services — [`backend/services/`](backend/services/)

| Service | Responsibility | MAVLink / state |
|---|---|---|
| [`telemetry_service.py`](backend/services/telemetry_service.py) | Registers handlers for 12 message types; computes flight time | Mutates `VehicleState`; requests all streams @10Hz |
| [`command_service`](backend/api/routes_command.py) (in route) ⚠️ | arm/disarm/mode/takeoff/rtl/land | Direct `send_command_long` / set_mode — **SAFETY-CRITICAL**, no auth |
| [`mission_service.py`](backend/services/mission_service.py) | Mission up/download/clear; JSON persistence | `MISSION_ITEM_INT` protocol; own `recv_match` |
| [`param_service.py`](backend/services/param_service.py) | Read/write/search params; disk cache | `param_request_list/read/set`; optional metadata JSON |
| [`fence_service.py`](backend/services/fence_service.py) ⚠️ | Geofence config + geometry | **SAFETY-CRITICAL**: sets FENCE_* params + breach action; geometry via mission protocol |
| [`calibration_service.py`](backend/services/calibration_service.py) ⚠️ | Accel/level/compass wizards | **SAFETY-CRITICAL**: writes sensor calibration that affects flight stability |
| [`log_service.py`](backend/services/log_service.py) | DataFlash list/download/erase + parse | `log_request_*`; parses with `DFReader` |
| [`joystick_service.py`](backend/services/joystick_service.py) ⚠️ | Virtual joystick → RC override | **SAFETY-CRITICAL**: `RC_CHANNELS_OVERRIDE` @20Hz directly commands the aircraft; **0.5s deadman timeout** |
| [`video_service.py`](backend/services/video_service.py) | Per-client WebRTC via GStreamer | No MAVLink; builds pipeline, handles SDP/ICE |
| [`gimbal_service.py`](backend/services/gimbal_service.py) | SIYI gimbal control | Raw UDP to `:37260`, hand-rolled CRC16, fire-and-forget |

> **Shared-connection note:** Mission/Param/Fence/Log each call `recv_match` on the *same*
> connection as `_receive_loop` during protocol operations — they can consume each other's messages.

### API surface — [`backend/api/`](backend/api/)

**REST** (all under `/api`):

- `routes_status.py` — `GET /api/status`, `GET /api/config`
- `routes_command.py` — `POST /api/command/{arm,disarm,mode,takeoff,rtl,land}`
- `routes_mission.py` — `GET/POST/DELETE /api/mission`, `/goto`, `/save`, `/saved`, `/saved/{name}`, `/commands`
- `routes_params.py` — `GET /api/params`, `/refresh`, `/search`, `/groups`, `/{name}`; `PUT /api/params/{name}`
- `routes_fence.py` — `GET/POST/DELETE /api/fence`, `/config` (GET/PUT), `/enable`, `/disable`
- `routes_calibration.py` — `GET /api/calibration/status`, `POST .../accel/{start,simple,confirm}`, `/level/start`, `/compass/{start,accept}`, `/cancel`
- `routes_logs.py` — `GET /api/logs`, `/local`, `POST /{id}/download`, `GET /{id}/progress`, `/{id}/file`, `POST /{id}/parse`, `DELETE /erase`
- `routes_video.py` — `GET /api/video/info`, `GET /api/video/health`

**WebSocket:**

- `/ws/telemetry` — bidirectional: pushes `VehicleState` JSON; receives `joystick`,
  `joystick_enable`, `joystick_disable`, `ping`.
- `/api/calibration/ws` — pushes calibration status @5Hz (frontend falls back to polling).
- `/ws/video` — WebRTC signaling (server offers, browser answers).
- `/ws/gimbal` — receives `move`/`zoom`/`center`/`photo`; sends `move(0,0)` on disconnect.

The **telemetry broadcast loop** ([`ws_telemetry.py`](backend/api/ws_telemetry.py)) fans
`state.to_dict()` JSON to all clients at `config.telemetry.push_rate_hz` (10Hz).

### Utils & tests

- [`utils/mavlink_enums.py`](backend/utils/mavlink_enums.py) — human-readable maps (COPTER_MODES,
  GPS_FIX_TYPES, VEHICLE_TYPES, FENCE_*, SEVERITY_NAMES).
- **No tests** exist despite `pytest`/`pytest-asyncio`/`httpx` in `requirements-dev.txt`.

---

## 3. Frontend (`frontend/`)

Vue 3 + TypeScript + Vite + Tailwind (dark theme forced), Vue Router (9 lazy routes), Leaflet
(maps), Chart.js (log graphs), nipplejs (touch joysticks). **No Pinia/Vuex** — state is hand-rolled
reactive singletons in composables. Built output is `frontend/dist` (gitignored; served by the
backend).

### App shell

- [`index.html`](frontend/index.html) — `<html class="dark">`, mobile viewport locked, PWA-ish meta.
- [`src/main.ts`](frontend/src/main.ts) — creates the app + Vue Router (`createWebHistory`), 9
  routes: `/`→fly, `/plan`, `/params`, `/calibration`, `/fence`, `/logs`, `/joystick`, `/video`,
  `/settings`. No nav guards.
- [`src/App.vue`](frontend/src/App.vue) — global layout (top status bar, `<router-view>`, bottom tab
  bar, reconnect overlay). **Opens the single shared telemetry WebSocket** (`/ws/telemetry`) for the
  whole app via `useWebSocket`, feeding `updateTelemetry`.

### Views — [`src/views/`](frontend/src/views/)

- **FlyView** (`/`) — primary flight screen: full-bleed [`DroneMap`](frontend/src/components/map/DroneMap.vue)
  + floating HUD (attitude + compass) + optional compact [`VideoPanel`](frontend/src/components/video/VideoPanel.vue)
  + telemetry strip + action bar (ARM/DISARM w/ confirm, mode, RTL, LAND). ⚠️ The ARM confirm
  dialog is a **UI-only** safety gate — the backend command endpoints have no such guard.
- **PlanView** — waypoint mission editor (own Leaflet map; `POST/GET /api/mission`).
- **ParamsView** — parameter search/edit (`/api/params*`).
- **CalibrationView** — accel/compass wizards; dedicated WS with 200ms polling fallback.
- **FenceView** — geofence polygon/circle editor (`/api/fence*`).
- **LogsView** — log browser + Chart.js grapher (client-side downsampling to ~2000 pts).
- **SettingsView** — read-only connection info from `/api/config`; most prefs saved to
  **localStorage** (not the backend).
- **VideoView** — VideoPanel + GimbalJoystick.
- **JoystickView** — dual nipplejs sticks; opens its **own** `/ws/telemetry` WS, streams
  `{type:'joystick', ...}` @20Hz.

### Components — [`src/components/`](frontend/src/components/)

`map/DroneMap.vue` (rotating drone icon, home marker, dashed trail capped at 500 pts, auto-follow),
`hud/AttitudeIndicator.vue` + `hud/CompassRing.vue` (pure SVG), `hud/TelemetryStrip.vue`,
`controls/ModeSelector.vue`, `controls/ToastContainer.vue`, `video/VideoPanel.vue`,
`video/GimbalJoystick.vue` (nipplejs stick + zoom/center/photo over `/ws/gimbal`).

### Composables — [`src/composables/`](frontend/src/composables/)

- [`useTelemetry.ts`](frontend/src/composables/useTelemetry.ts) — **the de-facto global store**: a
  module-level `reactive` singleton exported readonly. `updateTelemetry()` maps snake_case backend
  JSON → camelCase state consumed everywhere.
- [`useWebSocket.ts`](frontend/src/composables/useWebSocket.ts) — reconnecting WS wrapper; resolves
  relative paths against the current origin (works behind the Vite proxy and same-origin in prod).
- [`useApi.ts`](frontend/src/composables/useApi.ts) — `fetch` helper, `BASE_URL=''` (same-origin),
  named command helpers + generic get/post/put/del.
- `useToast.ts` — toast singleton.

> **Duplication note:** CalibrationView, JoystickView, and both video components each build their
> own `WebSocket` inline instead of reusing `useWebSocket`. Three Leaflet maps (DroneMap, PlanView,
> FenceView) init independently with copy-pasted code.

### WebRTC video flow

[`VideoPanel.vue`](frontend/src/components/video/VideoPanel.vue): `GET /api/video/info` →
create `RTCPeerConnection` (Google STUN) → open `/ws/video`. Signaling is
**server-offers / browser-answers**: on `offer` do `setRemoteDescription → createAnswer →
setLocalDescription → send {type:'answer'}`; ICE trickled both ways as `{type:'ice', candidate}`.
Incoming track → `<video>` element. If `source_type==='webrtc'` with an `external_url`, it renders
that in an `<iframe>` instead.

---

## 4. Shared infrastructure

The whole system hangs off a small number of **process-global singletons** (backend) and
**module-level reactive singletons** (frontend). Understanding these is the fastest way to reason
about coupling and blast radius.

### Backend singletons

All are created once at boot and reached through a getter — there is no `Depends()` graph.

| Shared resource | Accessor | Written / owned by | Notes |
|---|---|---|---|
| `AppConfig` | [`get_config()`](backend/core/config.py) | `init_config()` at startup | Immutable config; read by main, routes_status, routes_fence, ws_telemetry, fence_service. |
| **MAVLink connection** | [`get_mavlink_manager()`](backend/core/mavlink_manager.py) | `init_mavlink_manager()` at startup | The **single** link + handler registry. ⚠️ Most contended resource — see [§9](#9-safety-critical-code). |
| `VehicleState` | [`get_vehicle_state()`](backend/core/vehicle_state.py) | `telemetry_service` handlers (sole writer) | The one in-memory telemetry model; read by routes_status + the broadcast loop. |
| **Service registry** | `set_*_service()` / `_get_service()` | `main.py` lifespan (8 setters) | Poor-man's DI: each route module holds a private `_service` global, 503s if unset. |
| Telemetry WS clients | `_clients` set in [`ws_telemetry.py`](backend/api/ws_telemetry.py) | connect/disconnect handlers | Fan-out target for `telemetry_broadcast_loop`. |

### Frontend singletons

Composables are plain module-level singletons imported directly (no Pinia).

| Shared resource | File | Kind | Written by |
|---|---|---|---|
| Telemetry store | [`useTelemetry.ts`](frontend/src/composables/useTelemetry.ts) | `reactive` singleton, exported **readonly** | `updateTelemetry()`, called only from App.vue's WS handler |
| Toast queue | [`useToast.ts`](frontend/src/composables/useToast.ts) | `ref<Toast[]>` singleton | any component via `success/error/...` |
| API helper | [`useApi.ts`](frontend/src/composables/useApi.ts) | stateless `fetch` wrapper (same-origin) | — |
| WS wrapper | [`useWebSocket.ts`](frontend/src/composables/useWebSocket.ts) | reconnecting factory | — |
| **Live telemetry socket** | opened in [`App.vue`](frontend/src/App.vue) via `useWebSocket` | one `/ws/telemetry` connection | shared app-wide through `useTelemetry` |

---

## 5. Dependency map

### Backend — internal wiring

`main.py`'s lifespan is the composition root: it builds the singletons, then constructs every
service (injecting the connection/config by constructor) and registers it into its route module.

```
             get_config() ─────────────┐ (config)
                                        ▼
 main.py lifespan ── constructs ──▶ services ──registered──▶ api/routes_* (via set_*_service)
        │                              │
        │ builds                       │ take in constructor:
        ▼                              ▼
 get_mavlink_manager()  ◀── mav_manager ──┬─ telemetry_service ──writes──▶ get_vehicle_state()
 (single connection)                      ├─ mission_service   ─┐
        ▲                                 ├─ param_service      │ own recv_match()
        │ direct getter                   ├─ fence_service ─────┤ (⚠️ contends with
        │                                 ├─ calibration_service│  the receive loop)
 routes_command                           └─ log_service ───────┘
                                          video_service, gimbal_service ── config only (no MAVLink)
                                          fence_service ── also depends on ▶ param_service
```

Key edges (verified by import/usage grep):
- **7 services** receive `mav_manager` by constructor: telemetry, mission, param, fence, calibration, log, joystick.
- **`fence_service` → `param_service`** (fence config is stored in `FENCE_*` params).
- **`video_service` / `gimbal_service`** depend on `config` only — no MAVLink coupling.
- **`routes_command`** reaches MAVLink directly via `get_mavlink_manager()` (no service layer).
- **Contended edge:** mission/param/fence/log each call `recv_match()` on the shared connection
  concurrently with `mavlink_manager._receive_loop` (⚠️ see [§9](#9-safety-critical-code)).

### Frontend — composable & socket wiring

```
 App.vue ──useWebSocket──▶ /ws/telemetry ──updateTelemetry()──▶ useTelemetry (readonly store)
    │                                                                 ▲
    └── mounts router views/components ───────────read──────────────┘

 Raw sockets that BYPASS useWebSocket (each re-implements protocol/host/reconnect):
   VideoPanel.vue     ── new WebSocket ▶ /ws/video           (WebRTC signaling)
   GimbalJoystick.vue ── new WebSocket ▶ /ws/gimbal
   JoystickView.vue   ── new WebSocket ▶ /ws/telemetry       (⚠️ 2nd, duplicate telemetry socket)
   CalibrationView.vue── new WebSocket ▶ /api/calibration/ws
```

Composable consumers (verified by grep):

| Composable | # call sites | Consumers |
|---|---|---|
| `useTelemetry()` | 9 | App, FlyView, PlanView, FenceView, SettingsView, JoystickView, DroneMap, TelemetryStrip, ModeSelector |
| `useToast()` | 10 | ParamsView, PlanView, FenceView, LogsView, ModeSelector, CalibrationView, FlyView, SettingsView, JoystickView, ToastContainer |
| `useApi()` | 9 | ParamsView, PlanView, FenceView, LogsView, VideoPanel, ModeSelector, CalibrationView, FlyView, SettingsView |
| `useWebSocket()` | 1 | App.vue only (4 other sockets bypass it — above) |

### Consumer map (shared resource → tab/component)

Tab legend (route → components mounted under it):

| Tab (route) | Components |
|---|---|
| **App shell** (always) | App.vue, ToastContainer |
| **Fly** (`/`) | FlyView, DroneMap, AttitudeIndicator, CompassRing, TelemetryStrip, ModeSelector, VideoPanel (compact) |
| **Plan** (`/plan`) | PlanView |
| **Params** (`/params`) | ParamsView |
| **Calib** (`/calibration`) | CalibrationView |
| **Fence** (`/fence`) | FenceView |
| **Logs** (`/logs`) | LogsView |
| **Joy** (`/joystick`) | JoystickView |
| **Video** (`/video`) | VideoView → VideoPanel, GimbalJoystick |
| **Settings** (`/settings`) | SettingsView |

**Store / composable × tab** (✓ = at least one component in that tab consumes it):

| Resource | App | Fly | Plan | Params | Calib | Fence | Logs | Joy | Video | Settings |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| `useTelemetry` | ✓ | ✓ | ✓ | | | ✓ | | ✓ | | ✓ |
| `useToast` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | | ✓ |
| `useApi` | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | | ✓ | ✓ |
| `useWebSocket` | ✓ | | | | | | | | | |

**WebSocket topic → consumer(s):**

| Topic | Direction | Consumer (tab · component) | How opened |
|---|---|---|---|
| `/ws/telemetry` | telemetry out + joystick in | Fly · App shell (shared) **and** Joy · JoystickView | App via `useWebSocket`; JoystickView **raw (2nd, duplicate connection)** |
| `/ws/video` | WebRTC signaling (bidir) | Fly · VideoPanel (compact) + Video · VideoPanel | raw `new WebSocket` |
| `/ws/gimbal` | gimbal cmds out | Video · GimbalJoystick | raw `new WebSocket` |
| `/api/calibration/ws` | cal-status out (poll fallback) | Calib · CalibrationView | raw `new WebSocket` |

> Takeaways for the WS-consolidation refactor: `/ws/telemetry` is opened **twice** (App + JoystickView)
> for the same data; three of four topics bypass `useWebSocket`; and `useToast`/`useApi`/`useTelemetry`
> are near-universal, so any change to their shape ripples across nearly every tab.

### External / process dependencies (runtime)

DroneLens is one process among several on the Jetson; these are provisioned out-of-band.

```
 Pixhawk FC ──UART──▶ mavlink-router (:5760) ──TCP──▶ DroneLens ◀──WiFi──▶ Browser
 SIYI camera (RTSP, 1 client) ──▶ mediamtx (:8555) ──▶ DroneLens (GStreamer)
 SIYI gimbal ◀──UDP :37260── DroneLens
 GStreamer + PyGObject + NVENC (nvv4l2h264enc) ── in-process, JetPack-provided
 STUN (stun.l.google.com:19302) ── WebRTC ICE (needs internet or a LAN STUN)
```

### Package dependencies

- **Backend** (`requirements.txt`): `fastapi`, `uvicorn[standard]`, `pymavlink`, `pyyaml`,
  `websockets`, `aiofiles`, `pydantic` + `pydantic-settings`, `PyGObject` (GStreamer/WebRTC).
  Dev: `ruff`, `pytest`, `pytest-asyncio`, `httpx`.
- **Frontend** (`package.json`): runtime — `vue`, `vue-router`, `leaflet` (+types), `chart.js`,
  `nipplejs`. Build/dev — `vite`, `@vitejs/plugin-vue`, `vue-tsc`, `typescript`, `tailwindcss` +
  `postcss` + `autoprefixer`, `eslint` (+ `typescript-eslint`, `eslint-plugin-vue`).

---

## 6. Pipelines

### Telemetry (10 Hz)

FC → mavlink-router (TCP :5760) → `MAVLinkManager._receive_loop` → handlers mutate `VehicleState`
→ `telemetry_broadcast_loop` pushes the full state JSON to all `/ws/telemetry` clients at
`push_rate_hz`. The message is a complete `VehicleState` snapshot each tick (arm/mode, position,
attitude, motion, battery, GPS, RSSI, fence, mission, flight time, statustext, `timestamp`).

### Video (WebRTC)

The SIYI camera (192.168.2.40, H.265, single RTSP client) is fronted by **mediamtx** on
`:8555/cam`. [`video_service.py`](backend/services/video_service.py) builds a GStreamer pipeline via
`gst_parse_launch` that: reads the relay (`rtspsrc ... ! decodebin`), **decodes H.265 and re-encodes
to H.264 baseline** using Jetson NVENC (`nvv4l2h264enc`, x264 software fallback), RTP-payloads into
a named `webrtcbin`. Signaling flows over `/ws/video` (server initiates the offer). GStreamer is
loaded lazily via PyGObject; if unavailable, `gst_available` is false and the UI shows the error.
**A new pipeline is built per WS client** (no shared encode).

### Gimbal

`/ws/gimbal` → [`gimbal_service.py`](backend/services/gimbal_service.py) sends raw SIYI-protocol UDP
datagrams (`0x55 0x66 ...` with table-driven CRC16) to `:37260`. `move`/`zoom`/`center`/`photo`.
**Fire-and-forget** — no response parsing, so there is no live zoom/angle feedback.

### Joystick (RC override) — ⚠️ SAFETY-CRITICAL

Browser sends normalized axes over `/ws/telemetry` (`type:'joystick'`).
[`joystick_service.py`](backend/services/joystick_service.py) clamps them and
`start_override_loop()` emits `RC_CHANNELS_OVERRIDE` at **20 Hz**, mapping -1..1 → 1000..2000 PWM
(mid 1500; pitch inverted). ⚠️ **SAFETY-CRITICAL** — this path directly overrides RC input to the
flight controller. Its **0.5s deadman timeout** (releases overrides if input stops) is the primary
failsafe and must be preserved by any change here. Channels are **hardcoded** (roll=1, pitch=2,
throttle=3, yaw=4) — it does **not** read `config.joystick.channel_map`, so a config that assumes a
different mapping would command the **wrong axes**.

---

## 7. Configuration

Loaded from `backend/config.yaml` (live) or `config.example.yaml` (template). Unknown keys are
silently dropped.

| Section | Purpose |
|---|---|
| `mavlink` | `connection: tcp:127.0.0.1:5760` (through mavlink-router), source system/component. `baud` unused for TCP. |
| `video` | `source_type: rtsp`, `rtsp_uri: rtsp://127.0.0.1:8555/cam` (the mediamtx relay), `encoder: nvv4l2h264enc`, `bitrate: 2000000`. Also holds csi_*/usb_device/webrtc_url for other modes. |
| `server` | `host 0.0.0.0`, `port 8080`. |
| `map` | Offline MBTiles path, default lat/lng/zoom (frontend concern). |
| `telemetry` | `push_rate_hz: 10` (WS broadcast rate). |
| `joystick` | `enabled: true`, `rate_hz: 20`, `channel_map` (**currently ignored by the service**). |
| `logs` | DataFlash download dir. |
| `gimbal` | `enabled: true`, `ip: 192.168.2.40`, `port: 37260`, `rate_hz: 10`. Same physical device as the camera. |

> **Drift:** `backend/config.yaml` also declares `recorder:` and `tracking:` sections. On `main`
> these have **no dataclass and no service** — they're silently dropped. `services/tracking/`
> contains only stale `.pyc` bytecode (no source). These features live on the `video-and-gimbal`
> branch.

---

## 8. Deployment

- [`deploy/install.sh`](deploy/install.sh) (run as root): apt-installs Python + `python3-gi` +
  the full GStreamer plugin set + node/npm; creates a `dronelens` user; makes `/opt/dronelens` and
  `/etc/dronelens`; copies backend/frontend; builds the venv + `pip install`; `npm run build`s the
  frontend; installs the systemd unit and starts it. It does **not** provision mediamtx or
  mavlink-router — those are external prerequisites.
- [`deploy/dronelens.service`](deploy/dronelens.service) — `Type=simple`, runs
  `venv/bin/python main.py`, `Restart=always` (5s), `NoNewPrivileges=true`,
  `SupplementaryGroups=dialout video`.

> **Mismatch:** the shipped unit runs as `User=g2` with `WorkingDirectory=/home/g2/project/...`,
> whereas the installer sets up user `dronelens` and `/opt/dronelens`. Config discovery is
> CWD-based, so the working directory decides which `config.yaml` loads. Also, `config.yaml`
> references `deploy/mediamtx.yml`, which does not exist in the repo.

---

## 9. Safety-critical code

These are the paths that can move the aircraft, change its flight behavior, or gate arming. Any
change to them warrants extra review, and **SITL testing before hardware**. Each is flagged inline
above with ⚠️; this is the consolidated index.

| Area | File(s) | Why it's safety-critical | Existing safeguard | Risk / gap |
|---|---|---|---|---|
| **Flight commands** | [`api/routes_command.py`](backend/api/routes_command.py) | arm/disarm/mode/takeoff/RTL/land sent straight to the FC | UI confirm dialog on ARM | ⚠️ **No auth, open CORS** — anyone on the WiFi can arm/takeoff. Backend has no confirm gate. |
| **RC override (joystick)** | [`services/joystick_service.py`](backend/services/joystick_service.py), `/ws/telemetry` | `RC_CHANNELS_OVERRIDE` @20Hz directly commands roll/pitch/throttle/yaw | **0.5s deadman timeout**; enable/disable required | Channels **hardcoded**, `channel_map` ignored → wrong-axis risk; default `enabled: true`; no auth on the WS. |
| **Geofence** | [`services/fence_service.py`](backend/services/fence_service.py) | Sets FENCE_* params incl. **breach action** (RTL/land/etc.) | Params confirmed on write | Shares the MAVLink connection (see contention below) — a stolen ack could leave fence state ambiguous. |
| **Sensor calibration** | [`services/calibration_service.py`](backend/services/calibration_service.py) | Writes accel/level/compass calibration that affects flight stability | State-machine progress feedback | Runs against a live vehicle; mis-sequenced steps write bad calibration. |
| **MAVLink link** | [`core/mavlink_manager.py`](backend/core/mavlink_manager.py), [`main.py`](backend/main.py) | The single channel for all commands + telemetry | Heartbeat @1Hz; `>3s` staleness marks disconnected | ⚠️ **No auto-reconnect** and connect failure is non-fatal → backend can appear up with no link. |
| **Shared-connection contention** | mission/param/fence/log services | Concurrent `recv_match` on the same connection during **command/param/fence writes** | — | A protocol op can consume another's ack, corrupting a param/mission/fence write silently. |
| **Gimbal** | [`services/gimbal_service.py`](backend/services/gimbal_service.py), `/ws/gimbal` | Moves physical gimbal hardware | Sends `move(0,0)` on WS disconnect | Fire-and-forget (no feedback); no auth on the WS. Lower risk than flight control but still actuator motion. |

## 10. Known gaps & drift

Candidate areas for upcoming work (details in the sections above):

1. ⚠️ **No MAVLink auto-reconnect** — if the FC isn't connected at boot, telemetry/mavlink tasks are
   never started later, and a dropped link is not re-established.
2. ⚠️ **Shared-connection contention** — Mission/Param/Fence/Log call `recv_match` on the same
   connection as `_receive_loop`; protocol messages can be consumed by the wrong reader (can corrupt
   param/mission/fence writes).
3. **Config/code drift** — `recorder:`/`tracking:` config sections are dead on `main` (no
   dataclass/service); `services/tracking/` is stale `.pyc` only. Decide: re-integrate or remove.
4. ⚠️ **Joystick `channel_map` ignored** — service hardcodes channels (wrong-axis risk); config
   defaults `enabled: true`.
5. **Settings half-wired** — tile URL, trail length, HUD toggles, units saved to localStorage but
   `DroneMap`/`TelemetryStrip` still use hardcoded defaults.
6. **Duplication** — WS creation copy-pasted in 4 places instead of reusing `useWebSocket`; 3
   Leaflet maps init independently.
7. **Video scaling** — one NVENC pipeline per viewer (no shared encode + tee for multiple clients).
8. **Deployment mismatches** — `dronelens.service` user/paths vs installer; missing
   `deploy/mediamtx.yml`.
9. ⚠️ **No auth / fully open CORS** on command endpoints (arm/takeoff/mode) and the RC-override WS —
   anyone on the network can command the aircraft.
10. **No tests** despite pytest in dev deps.

---

*Generated from a full read-only exploration of the `main` branch. Paths are repo-relative.*
