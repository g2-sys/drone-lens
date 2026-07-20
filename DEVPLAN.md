# DroneLens - Development Plan

## Project Overview

**DroneLens** is a lean, mobile-first web Ground Control Station (GCS) for ArduPilot drones. The backend runs on an NVIDIA Jetson Orin NX companion computer onboard the drone, and the frontend runs in a mobile/tablet browser connected via a ground-based WiFi router.

### Design Principles
- **Lean** — only the features an operator actually needs in the field
- **Mobile-first** — designed for phones and small tablets, touch-optimized
- **Low-latency** — WebSocket telemetry, WebRTC video, minimal overhead
- **Field-ready** — offline maps, no internet dependency during flight
- **Safe** — confirmation dialogs on critical actions, physical RC is primary control

---

## Architecture

```
                         ON THE DRONE
┌──────────────────────────────────────────────────────────┐
│                    JETSON ORIN NX                         │
│                                                          │
│  ┌──────────────┐    ┌──────────────────────────────┐    │
│  │  Flight       │    │  Python Backend (FastAPI)     │    │
│  │  Controller   │◄──►│                              │    │
│  │  (Pixhawk/    │    │  ├── MAVLink Manager         │    │
│  │   Cube)       │    │  │   (pymavlink, serial/UDP) │    │
│  └──────┬───────┘    │  ├── WebSocket Server         │    │
│         │            │  │   (telemetry @ 10Hz)       │    │
│      UART/Serial     │  ├── REST API                 │    │
│                      │  │   (cmds, params, missions) │    │
│  ┌──────────────┐    │  ├── Video Pipeline            │    │
│  │  Camera       │    │  │   (GStreamer + NVENC:      │    │
│  │  (RTSP/CSI/   │──►│  │    RTSP/CSI/USB → WebRTC) │    │
│  │   USB)        │    │  └── Static File Server      │    │
│  └──────────────┘    │      (serves frontend + tiles)│    │
│                      └──────────────┬───────────────┘    │
│                                     │                     │
└─────────────────────────────────────┼─────────────────────┘
                                      │
                              WiFi (ground router)
                                      │
                         ON THE GROUND
┌─────────────────────────────────────┼─────────────────────┐
│              Mobile Browser / Tablet                       │
│                                                            │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  Vue 3 Frontend (TypeScript, Tailwind CSS)           │  │
│  │  ├── Telemetry HUD (SVG attitude + data strips)     │  │
│  │  ├── Leaflet Map (offline satellite MBTiles)        │  │
│  │  ├── Mission Planner (draw waypoints on map)        │  │
│  │  ├── Parameter Editor (search, edit, save)          │  │
│  │  ├── Virtual Joystick (nipple.js, toggle on/off)    │  │
│  │  ├── Video Player (WebRTC via GStreamer)             │  │
│  │  ├── Calibration Wizard (step-by-step)              │  │
│  │  ├── Geofence Editor (draw on map)                  │  │
│  │  └── Log Viewer (download + altitude/speed/PID)     │  │
│  └──────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────┘
```

---

## Technology Stack

| Layer              | Technology                  | Justification                                       |
|--------------------|-----------------------------|-----------------------------------------------------|
| **Backend**        | Python 3.11+ / FastAPI      | Async, pymavlink ecosystem, lightweight on ARM      |
| **MAVLink**        | pymavlink                   | Reference implementation, ArduPilot standard        |
| **WebSocket**      | FastAPI WebSocket            | Built-in, async, bidirectional                      |
| **Video pipeline** | GStreamer + PyGObject        | HW-accelerated NVENC on Jetson, tunable latency, handles RTSP/CSI/USB natively |
| **Frontend**       | Vue 3 + TypeScript           | Reactive, lightweight, great mobile PWA support     |
| **CSS**            | Tailwind CSS                 | Utility-first, fast iteration, small bundle         |
| **Map**            | Leaflet + leaflet-offline    | Lightweight, touch-friendly, offline MBTiles support|
| **Charts**         | Chart.js (lightweight)       | Covers altitude/speed/PID graphs                    |
| **Virtual joystick** | nipple.js                  | Proven touch joystick library, mobile-optimized     |
| **Video player**   | Native WebRTC API            | No extra library needed, GStreamer webrtcbin handles signaling |
| **Build**          | Vite                         | Fast builds, small bundles                          |
| **Package manager**| npm                          | Standard, works on all platforms                    |

---

## Backend Design

### Core Components

#### 1. MAVLink Manager (`core/mavlink_manager.py`)
The central singleton that owns the pymavlink connection.

**Responsibilities:**
- Connect to flight controller via serial (UART) or UDP
- Send/receive MAVLink messages
- Maintain heartbeat (1 Hz)
- Route incoming messages to registered handlers
- Connection health monitoring and auto-reconnect
- Configurable connection string (serial port, baud rate, UDP endpoint)

**Connection config example:**
```python
# Serial (direct UART to flight controller)
connection_string = "/dev/ttyTHS1"  # Jetson UART
baud_rate = 921600

# UDP (if using mavlink-router)
connection_string = "udpin:0.0.0.0:14550"
```

#### 2. Vehicle State (`core/vehicle_state.py`)
In-memory reactive state object holding all current telemetry.

**Key fields:**
```python
@dataclass
class VehicleState:
    # Connection
    connected: bool = False
    last_heartbeat: float = 0

    # Identity
    armed: bool = False
    mode: str = "UNKNOWN"
    vehicle_type: str = "UNKNOWN"
    firmware_version: str = ""

    # Position
    lat: float = 0.0
    lng: float = 0.0
    alt_rel: float = 0.0    # Relative to home
    alt_msl: float = 0.0    # Above mean sea level
    heading: float = 0.0

    # Attitude
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0

    # Motion
    groundspeed: float = 0.0
    airspeed: float = 0.0
    climb_rate: float = 0.0

    # Battery
    voltage: float = 0.0
    current: float = 0.0
    remaining: int = 0       # Percentage

    # GPS
    fix_type: int = 0
    satellites: int = 0
    hdop: float = 0.0

    # Radio
    rssi: int = 0
    remote_rssi: int = 0

    # Status
    gps_status: str = "No Fix"
    ekf_ok: bool = False
    fence_status: str = "Disabled"

    # Timestamps
    boot_time: float = 0.0
    flight_time: float = 0.0
```

#### 3. Config (`core/config.py`)
YAML-based configuration file.

```yaml
# /etc/dronelens/config.yaml
mavlink:
  connection: "/dev/ttyTHS1"    # or "udpin:0.0.0.0:14550"
  baud: 921600
  source_system: 255
  source_component: 190

video:
  enabled: true
  source_type: "rtsp"            # "rtsp", "csi", "usb", "webrtc"

  # For RTSP cameras:
  rtsp_uri: "rtsp://192.168.2.194:8555/cam"

  # For CSI cameras (Jetson):
  csi_sensor_id: 0
  csi_width: 1280
  csi_height: 720
  csi_framerate: 30

  # For USB cameras:
  usb_device: "/dev/video0"

  # For existing external WebRTC stream (passthrough):
  webrtc_url: "http://127.0.0.1:8889"

  # GStreamer encoding (Jetson HW-accelerated):
  encoder: "nvv4l2h264enc"       # "nvv4l2h264enc" (Jetson HW), "x264enc" (software fallback)
  bitrate: 2000000               # 2 Mbps

  # WebRTC signaling server port (built into backend):
  signaling_port: 8443

server:
  host: "0.0.0.0"
  port: 8080

map:
  offline_tiles: "/opt/dronelens/tiles/"     # MBTiles satellite imagery
  default_lat: 32.0
  default_lng: 34.8
  default_zoom: 15

telemetry:
  push_rate_hz: 10

joystick:
  enabled: false                 # Must be toggled on explicitly
  rate_hz: 20
```

### Service Layer

#### `services/telemetry_service.py`
- Listens for: HEARTBEAT, SYS_STATUS, ATTITUDE, GLOBAL_POSITION_INT, GPS_RAW_INT, BATTERY_STATUS, RC_CHANNELS, VFR_HUD, FENCE_STATUS
- Updates VehicleState on each message
- Triggers WebSocket broadcast at configured rate (10 Hz)
- Computes derived values: flight time, GPS status string, EKF status

#### `services/command_service.py`
- **arm()** → COMMAND_LONG(MAV_CMD_COMPONENT_ARM_DISARM, param1=1)
- **disarm()** → COMMAND_LONG(MAV_CMD_COMPONENT_ARM_DISARM, param1=0)
- **set_mode(mode_name)** → SET_MODE message (maps mode string → mode number)
- **takeoff(altitude)** → COMMAND_LONG(MAV_CMD_NAV_TAKEOFF)
- **rtl()** → set_mode("RTL")
- **land()** → set_mode("LAND")
- All commands return COMMAND_ACK result (accepted/denied/failed)

#### `services/mission_service.py`
- **get_mission()** → Full MISSION_REQUEST_LIST → MISSION_REQUEST_INT → MISSION_ITEM_INT download loop
- **upload_mission(items)** → MISSION_COUNT → wait for MISSION_REQUEST_INT → send MISSION_ITEM_INT → MISSION_ACK
- **clear_mission()** → MISSION_CLEAR_ALL
- **set_current(seq)** → MISSION_SET_CURRENT
- Mission items are simple: lat, lng, alt, command (NAV_WAYPOINT, NAV_TAKEOFF, NAV_LAND, NAV_RETURN_TO_LAUNCH)
- JSON serialization for save/load to disk

#### `services/param_service.py`
- **get_all_params()** → PARAM_REQUEST_LIST, collects all PARAM_VALUE responses
- **get_param(name)** → PARAM_REQUEST_READ
- **set_param(name, value)** → PARAM_SET, waits for PARAM_VALUE confirmation
- **search_params(query)** → Filter cached params by name substring
- Parameter metadata loading from ArduPilot's ParameterMetaData XML (descriptions, ranges, units, increment, options)
- Disk cache: saves last-known params as JSON, loads on reconnect for instant display

#### `services/fence_service.py`
- **get_fence()** → Download fence items using MISSION protocol with mission_type=FENCE
- **upload_fence(items)** → Upload fence polygons/circles using MISSION protocol
- **enable_fence(types)** → Set FENCE_ENABLE=1, FENCE_TYPE=bitmask via param_service
- **disable_fence()** → Set FENCE_ENABLE=0
- **get_fence_config()** → Read FENCE_ALT_MAX, FENCE_ALT_MIN, FENCE_RADIUS, FENCE_ACTION params
- **set_fence_config(config)** → Set fence parameters
- Fence types: altitude max/min, circle radius, inclusion/exclusion polygons

#### `services/calibration_service.py`
- **start_accel_cal()** → COMMAND_LONG(MAV_CMD_PREFLIGHT_CALIBRATION, param5=1)
- **start_simple_accel_cal()** → COMMAND_LONG(MAV_CMD_PREFLIGHT_CALIBRATION, param5=4)
- **start_level_cal()** → COMMAND_LONG(MAV_CMD_PREFLIGHT_CALIBRATION, param5=2)
- **start_compass_cal(mask)** → COMMAND_LONG(MAV_CMD_DO_START_MAG_CAL)
- **accept_compass_cal()** → COMMAND_LONG(MAV_CMD_DO_ACCEPT_MAG_CAL)
- **cancel_compass_cal()** → COMMAND_LONG(MAV_CMD_DO_CANCEL_MAG_CAL)
- WebSocket-driven: pushes STATUSTEXT messages and MAG_CAL_PROGRESS/MAG_CAL_REPORT to frontend in real-time
- State machine tracks calibration phase (idle → in_progress → waiting_orientation → complete/failed)

#### `services/log_service.py`
- **list_logs()** → LOG_REQUEST_LIST, collects LOG_ENTRY responses
- **download_log(log_id)** → LOG_REQUEST_DATA loop, streams to file on Jetson
- **get_log_file(log_id)** → Serves downloaded .bin file via HTTP
- **parse_log_for_graphs(log_id)** → Extract ATT, GPS, BATT, PID* messages from DataFlash binary, return JSON timeseries
- Progress tracking via WebSocket during download
- Logs stored at: `/opt/dronelens/logs/{vehicle_id}/{log_id}.bin`

#### `services/joystick_service.py`
- **enable()** / **disable()** → Toggle RC override on/off
- Receives joystick axis values from WebSocket (x, y, z, r mapped to roll, pitch, throttle, yaw)
- Sends RC_CHANNELS_OVERRIDE at 20 Hz when enabled
- **release()** → Sends 0 values to release RC override
- Safety: auto-disables if no input received for 500ms (failsafe)
- Channel mapping configurable in config.yaml

#### `services/video_service.py`
- **start_pipeline(source_type)** → Builds and starts GStreamer pipeline based on config
- **stop_pipeline()** → Stops active GStreamer pipeline
- **get_stream_info()** → Returns active pipeline status, source type, resolution, bitrate
- **health_check()** → Checks if pipeline is in PLAYING state
- **handle_webrtc_signaling(sdp, ice)** → WebRTC offer/answer/ICE exchange for browser connection
- Uses PyGObject (`gi.repository.Gst`) to manage pipelines programmatically
- Jetson HW acceleration via `nvv4l2h264enc` (NVENC) and `nvv4l2decoder`
- Source pipelines built dynamically:
  - **RTSP:** `rtspsrc location=<uri> → rtph264depay → h264parse → nvv4l2decoder → nvv4l2h264enc → webrtcbin`
  - **CSI:** `nvarguscamerasrc sensor-id=<id> → nvv4l2h264enc → webrtcbin`
  - **USB:** `v4l2src device=<dev> → videoconvert → nvv4l2h264enc → webrtcbin`
  - **WebRTC passthrough:** Proxies an existing external WebRTC endpoint to the browser (no GStreamer pipeline)
- Signaling handled via a lightweight WebSocket endpoint (`/ws/video`) built into the backend

### API Layer

#### WebSocket: `/ws/telemetry`
Bidirectional:
- **Server → Client (10 Hz):** Full VehicleState JSON snapshot
- **Client → Server:** Joystick axis values `{ "type": "joystick", "axes": { "x": 0.5, "y": -0.3, "z": 0.7, "r": 0.0 } }`

#### WebSocket: `/ws/calibration`
Bidirectional:
- **Server → Client:** Calibration status updates, STATUSTEXT messages, progress percentage
- **Client → Server:** Step confirmations `{ "type": "step_complete" }`

#### WebSocket: `/ws/logs`
Server → Client only:
- Log download progress `{ "log_id": 5, "progress": 0.45, "bytes": 2340000 }`

#### REST Endpoints

```
# Commands
POST /api/command/arm
POST /api/command/disarm
POST /api/command/mode          { "mode": "GUIDED" }
POST /api/command/takeoff       { "altitude": 10 }
POST /api/command/rtl
POST /api/command/land

# Mission
GET    /api/mission              → Download current mission from vehicle
POST   /api/mission              → Upload mission to vehicle [{ lat, lng, alt, command }]
DELETE /api/mission              → Clear mission on vehicle
POST   /api/mission/goto         { "seq": 3 }   → Jump to waypoint
POST   /api/mission/save         { "name": "survey1" }  → Save to disk
GET    /api/mission/saved        → List saved missions
GET    /api/mission/saved/:name  → Load saved mission

# Parameters
GET    /api/params               → All params (from cache or vehicle)
GET    /api/params/refresh       → Force re-fetch from vehicle
GET    /api/params/:name         → Single param
PUT    /api/params/:name         { "value": 1.5 }
GET    /api/params/search?q=pid  → Search params by name

# Fence
GET    /api/fence                → Current fence definition
POST   /api/fence                → Upload fence definition
DELETE /api/fence                → Clear fence
GET    /api/fence/config         → Fence parameters
PUT    /api/fence/config         { "alt_max": 100, "action": "RTL" }
POST   /api/fence/enable         { "types": ["ALT_MAX", "CIRCLE"] }
POST   /api/fence/disable

# Calibration
POST   /api/calibration/accel/start
POST   /api/calibration/accel/simple
POST   /api/calibration/level
POST   /api/calibration/compass/start
POST   /api/calibration/compass/accept
POST   /api/calibration/compass/cancel

# Logs
GET    /api/logs                 → List available logs on vehicle
POST   /api/logs/:id/download    → Start download to Jetson
GET    /api/logs/:id/status      → Download progress
GET    /api/logs/:id/file        → Download .bin file to browser
GET    /api/logs/:id/graphs      → Parsed timeseries JSON (alt, speed, PID)

# Video
GET    /api/video/info           → Stream info and WebRTC endpoint
GET    /api/video/health         → Stream health status

# System
GET    /api/status               → Connection status, uptime, version
GET    /api/config               → Current app config (non-sensitive)
PUT    /api/config               → Update config fields
```

---

## Frontend Design

### Navigation (Bottom Tab Bar — Mobile Pattern)

```
┌──────────────────────────────────┐
│                                  │
│         [Active View]            │
│                                  │
├──────────────────────────────────┤
│  Fly  │ Plan │ Params │ More ▼  │
│  ✈️   │  🗺️  │  ⚙️    │  ☰     │
└──────────────────────────────────┘

"More" menu expands to:
  - Calibration
  - Fence
  - Logs
  - Joystick
  - Video
  - Settings
```

### View Breakdown

#### 1. Fly View (Primary — default view)
The main operational view during flight.

**Layout (portrait phone):**
```
┌──────────────────────────────────┐
│ ● CONNECTED   GUIDED   14:32 ▶  │  ← Status bar: connection, mode, flight timer
├──────────────────────────────────┤
│ ┌──────────────────────────────┐ │
│ │        VIDEO FEED            │ │  ← WebRTC video (collapsible)
│ │   (tap to fullscreen)        │ │
│ └──────────────────────────────┘ │
│ ┌──────────────────────────────┐ │
│ │                              │ │
│ │     LEAFLET MAP              │ │  ← Drone position, heading, trail
│ │       🔺 (drone)             │ │     Home marker
│ │     ⌂ (home)                 │ │     Mission waypoints (if loaded)
│ │                              │ │
│ └──────────────────────────────┘ │
│ ┌──────────────────────────────┐ │
│ │ ALT    SPD    BATT   GPS     │ │  ← Telemetry strip
│ │ 45.2m  12.3   78%   3D/14   │ │
│ │ ▲1.2   m/s    12.4V  1.1    │ │  ← climb, unit, voltage, hdop
│ └──────────────────────────────┘ │
│                                  │
│ [🔓ARM] [MODE ▼] [🏠RTL] [⬇LAND]│  ← Action bar
│                                  │
│  Fly  │ Plan │ Params │ More ▼  │
└──────────────────────────────────┘
```

**Landscape tablet layout:**
```
┌───────────────────────────────────────────────────────┐
│ ● CONNECTED    GUIDED    ⚡78%  14sat  14:32 ▶       │
├────────────────────────────────┬──────────────────────┤
│                                │                      │
│         LEAFLET MAP            │    VIDEO FEED        │
│           🔺                   │                      │
│                                │                      │
│                                ├──────────────────────┤
│                                │  ALT: 45.2m  ▲1.2   │
│                                │  SPD: 12.3 m/s      │
│                                │  BAT: 78% 12.4V     │
│                                │  GPS: 3D 14sat 1.1  │
│                                │  MODE: GUIDED        │
├────────────────────────────────┴──────────────────────┤
│   [🔓 ARM]    [MODE ▼]    [🏠 RTL]    [⬇ LAND]      │
├───────────────────────────────────────────────────────┤
│    Fly    │    Plan    │   Params   │    More ▼       │
└───────────────────────────────────────────────────────┘
```

#### 2. Plan View (Mission Planning)
- Full-screen map with draw tools
- Tap on map to add waypoints
- Drag waypoints to reposition
- Waypoint list sidebar (swipe-in on mobile)
- Each waypoint: lat, lng, altitude, type (waypoint/takeoff/land/RTL)
- Upload / Download / Clear buttons
- Save/Load mission to/from disk

#### 3. Params View
- **Search bar at top** (most important — 800+ params)
- Group by category (from ArduPilot metadata): PID, Battery, Failsafe, etc.
- Each param shows: name, current value, description, min/max/units
- Inline edit: tap value → edit → confirm
- "Write to vehicle" button per param or batch
- "Refresh from vehicle" button
- Modified params highlighted until written

#### 4. Calibration View
- Card-based wizard UI
- **Accelerometer calibration:**
  - Shows 6-position diagram (level, left, right, nose down, nose up, back)
  - Highlights current required position
  - "Confirm position" button at each step
  - Progress bar and status text
- **Level calibration:** One-click, shows progress
- **Compass calibration:**
  - Start button
  - Live progress percentage per compass
  - "Rotate the vehicle in all orientations" instruction with visual guide
  - Accept/Cancel buttons when complete
  - Shows fitness score

#### 5. Fence View
- Map with drawing tools (polygon, circle)
- Altitude limits input (max/min)
- Breach action selector (RTL, Land, Report Only)
- Enable/Disable toggle
- Upload/Clear buttons
- Visual feedback: green=inside, red=breach

#### 6. Logs View
- List of available logs (date, size, duration)
- Download button per log → progress bar
- After download: basic graph view
  - Altitude vs time
  - Speed vs time
  - PID outputs (Rate Roll P/I/D, Rate Pitch P/I/D)
- Graph is zoomable/pannable (Chart.js with zoom plugin)

#### 7. Joystick View
- **Toggle switch: OFF by default** (safety)
- When ON: dual virtual joysticks (left = throttle/yaw, right = roll/pitch)
- Channel mapping display
- Visual indicator that RC override is active (pulsing border)
- Auto-disable if connection drops
- Warning banner: "Physical RC transmitter is primary control"

#### 8. Settings View
- MAVLink connection config (serial/UDP, baud rate)
- Video source selection (WebRTC/RTSP/CSI/USB + URI)
- Map settings (default location, offline tile path)
- Telemetry rate
- Theme (dark/light — dark preferred for outdoor use)
- App version info

---

## Phase Plan

### Phase 0: Project Setup (1-2 days)
- [ ] Initialize Python backend (FastAPI + uvicorn)
- [ ] Initialize Vue 3 frontend (Vite + TypeScript + Tailwind)
- [ ] Set up project structure (folders as described above)
- [ ] Create config.yaml schema and loader
- [ ] Set up CORS, static file serving
- [ ] Docker/docker-compose for Jetson deployment (optional, can be bare metal)
- [ ] Basic CI: linting (ruff for Python, eslint for TS)

### Phase 1: Core Telemetry + Fly View (3-5 days)
- [ ] MAVLink Manager: connect via serial or UDP, heartbeat, message routing
- [ ] Vehicle State: parse HEARTBEAT, ATTITUDE, GLOBAL_POSITION_INT, GPS_RAW_INT, BATTERY_STATUS, SYS_STATUS, VFR_HUD
- [ ] WebSocket server: push VehicleState at 10 Hz
- [ ] Frontend WebSocket client with auto-reconnect
- [ ] Status bar component (connection, mode, timer)
- [ ] Telemetry strip component (alt, speed, battery, GPS)
- [ ] Leaflet map with drone marker (position + heading rotation)
- [ ] Drone trail on map (last N positions)
- [ ] Home position marker
- [ ] Bottom tab navigation shell

### Phase 2: Commands + Arming (1-2 days)
- [ ] Command service: arm, disarm, set_mode, takeoff, RTL, land
- [ ] REST endpoints for all commands
- [ ] ARM button with safety confirmation (long-press or confirm dialog)
- [ ] Mode selector dropdown (STABILIZE, ALT_HOLD, LOITER, GUIDED, AUTO, RTL, LAND)
- [ ] RTL and Land quick-action buttons
- [ ] COMMAND_ACK handling and user feedback (toast notifications)

### Phase 3: Mission Planning (3-4 days)
- [ ] Mission service: download, upload, clear, set_current
- [ ] REST endpoints for mission CRUD
- [ ] Map tap-to-add-waypoint interaction
- [ ] Waypoint markers with sequence numbers on map
- [ ] Waypoint lines connecting the path
- [ ] Draggable waypoints (touch-friendly)
- [ ] Waypoint list panel (swipe-in sidebar on mobile)
- [ ] Altitude editor per waypoint
- [ ] Upload/Download/Clear buttons with confirmation
- [ ] Save/Load missions to Jetson disk
- [ ] Current waypoint highlighting during AUTO mode

### Phase 4: Parameter Tuning (2-3 days)
- [ ] Param service: get_all, get, set, search with caching
- [ ] Load ArduPilot parameter metadata (descriptions, ranges, units)
- [ ] REST endpoints for params
- [ ] Search-first UI with instant filter
- [ ] Category grouping (from metadata)
- [ ] Inline value editing with validation (min/max/type)
- [ ] Write-to-vehicle with confirmation
- [ ] Modified-but-not-written indicator
- [ ] Refresh from vehicle button

### Phase 5: Video Streaming (3-4 days)
- [ ] GStreamer pipeline builder: dynamic source selection (RTSP, CSI, USB)
- [ ] Jetson HW-accelerated encoding via nvv4l2h264enc (NVENC)
- [ ] WebRTC signaling via WebSocket (`/ws/video`): SDP offer/answer + ICE candidates
- [ ] GStreamer `webrtcbin` integration for browser-to-pipeline connection
- [ ] WebRTC passthrough mode for existing external WebRTC streams
- [ ] Video service: start/stop pipeline, health check, stream info endpoint
- [ ] WebRTC player component using native browser RTCPeerConnection API
- [ ] Collapsible video panel in Fly View
- [ ] Tap-to-fullscreen
- [ ] Connection error handling and retry (pipeline restart on failure)
- [ ] Video source selection in Settings view
- [ ] Fallback to software encoding (`x264enc`) if NVENC unavailable

### Phase 6: Geofencing (2-3 days)
- [ ] Fence service: download, upload, clear, enable/disable
- [ ] REST endpoints for fence CRUD
- [ ] Fence parameter management (alt max/min, radius, action)
- [ ] Leaflet draw plugin for polygons and circles (touch-optimized)
- [ ] Fence overlay rendering on map (green=safe, red=breach)
- [ ] Enable/disable toggle
- [ ] Breach action selector
- [ ] Altitude limits inputs
- [ ] Live fence status in telemetry bar

### Phase 7: Sensor Calibration (2-3 days)
- [ ] Calibration service: accel, level, compass start/accept/cancel
- [ ] WebSocket-driven calibration status streaming
- [ ] Accelerometer calibration wizard:
  - 6-position visual guide (SVG diagrams showing drone orientation)
  - Step tracking with highlighted current step
  - Confirm button per step
  - Success/failure feedback
- [ ] Level calibration: one-click with progress
- [ ] Compass calibration:
  - Start/cancel/accept buttons
  - Live progress percentage
  - Fitness score display
  - Multi-compass support

### Phase 8: Log Download & Graphs (2-3 days)
- [ ] Log service: list, download, serve file, parse for graphs
- [ ] REST endpoints for logs
- [ ] Log list UI with date, size, duration
- [ ] Download with progress bar (WebSocket updates)
- [ ] DataFlash binary parser for: ATT (attitude), GPS, BATT, PIDR, PIDP, PIDY (PID outputs)
- [ ] Chart.js timeseries graphs:
  - Altitude over time
  - Speed over time
  - PID Rate Roll/Pitch/Yaw (P, I, D, target, actual)
- [ ] Zoomable/pannable charts
- [ ] Download .bin file to browser

### Phase 9: Virtual Joystick (1-2 days)
- [ ] Joystick service: enable/disable, RC_CHANNELS_OVERRIDE at 20 Hz
- [ ] WebSocket input path for joystick axes
- [ ] nipple.js dual joystick component (left stick: throttle/yaw, right stick: roll/pitch)
- [ ] Toggle on/off switch (OFF by default)
- [ ] Active override visual indicator
- [ ] Failsafe: auto-disable on connection loss or 500ms input timeout
- [ ] Warning banner about physical RC being primary
- [ ] Channel mapping in settings

### Phase 10: Offline Maps & Polish (2-3 days)
- [ ] MBTiles satellite tile support (leaflet-offline or custom tile layer)
- [ ] Tile download utility script (for pre-loading map tiles on Jetson)
- [ ] PWA manifest and service worker (app-like mobile experience)
- [ ] Dark theme (default — better for outdoor/sunlight)
- [ ] Touch optimizations: larger hit targets, swipe gestures
- [ ] Error handling: connection lost overlay, reconnect indicator
- [ ] Settings view: all config options
- [ ] Responsive: test on phone (375px) and tablet (768px)
- [ ] Performance: ensure <50ms render time for telemetry updates

### Phase 11: Deployment & Testing (2-3 days)
- [ ] Systemd service file for backend on Jetson
- [ ] Install script for Jetson (dependencies, GStreamer plugins, config, services)
- [ ] SITL testing setup (ArduPilot SITL for development without hardware)
- [ ] Integration test: full flight workflow (connect → arm → takeoff → mission → land)
- [ ] Network resilience testing (WiFi drops, reconnects)
- [ ] Browser testing: Chrome mobile, Safari mobile
- [ ] Documentation: deployment guide, configuration reference

---

## Estimated Timeline

| Phase | Duration | Cumulative |
|-------|----------|------------|
| Phase 0: Setup | 1-2 days | 1-2 days |
| Phase 1: Core Telemetry + Fly View | 3-5 days | 4-7 days |
| Phase 2: Commands + Arming | 1-2 days | 5-9 days |
| Phase 3: Mission Planning | 3-4 days | 8-13 days |
| Phase 4: Parameter Tuning | 2-3 days | 10-16 days |
| Phase 5: Video Streaming | 2-3 days | 12-19 days |
| Phase 6: Geofencing | 2-3 days | 14-22 days |
| Phase 7: Sensor Calibration | 2-3 days | 16-25 days |
| Phase 8: Log Download & Graphs | 2-3 days | 18-28 days |
| Phase 9: Virtual Joystick | 1-2 days | 19-30 days |
| Phase 10: Offline Maps & Polish | 2-3 days | 21-33 days |
| Phase 11: Deployment & Testing | 2-3 days | 23-36 days |

**Total estimate: 4-7 weeks** depending on pace and testing depth.

> **Note:** Phases 1-2 give you a usable flight monitoring app. Each subsequent phase adds a standalone feature. You can start flying with the app after Phase 2 and iteratively add features.

---

## Testing Strategy

### Development Testing (No Hardware)
- **ArduPilot SITL** (Software In The Loop) — simulates a full ArduPilot vehicle on your dev machine
- Connect backend via UDP to SITL: `connection_string = "udpin:127.0.0.1:14550"`
- SITL supports: telemetry, arming, mode changes, missions, params, calibration commands, fence
- Video can be tested with any RTSP test stream or GStreamer test source (`videotestsrc`)

### Hardware Testing
- Connect Jetson UART to Pixhawk TELEM2 port
- Bench test: arm checks disabled, propellers removed
- Field test: full flight with WiFi range check

---

## Key Design Decisions & Rationale

1. **Python over C#/.NET**: pymavlink is the ArduPilot reference. The community knowledge base is 90% Python. No .NET SDK needed on Jetson (smaller footprint).

2. **FastAPI over Flask/Django**: Native async support for WebSocket + REST in one framework. Auto-generated OpenAPI docs. Fastest Python web framework.

3. **Vue 3 over React**: Lighter bundle, simpler mental model, excellent TypeScript support. Vue's reactivity system maps well to real-time telemetry state.

4. **Leaflet over MapLibre/Google Maps**: Smallest bundle, best offline support, most touch-friendly, no API key needed.

5. **GStreamer over mediamtx**: Direct access to Jetson NVENC hardware acceleration via `nvv4l2h264enc`. Frame-level latency tuning. No extra binary to deploy — GStreamer is pre-installed on JetPack. Handles all source types natively (`rtspsrc`, `nvarguscamerasrc`, `v4l2src`). `webrtcbin` element provides WebRTC output directly to the browser.

6. **WebSocket for telemetry, REST for commands**: Telemetry is continuous (10 Hz push). Commands are request/response (need ACK feedback). Different patterns for different needs.

7. **Virtual joystick as secondary**: WiFi latency (5-50ms variable) makes it unsuitable as primary RC. Physical transmitter on dedicated radio link remains primary. Virtual joystick is for convenience (guided repositioning, camera pointing).

8. **Dark theme default**: Outdoor use in sunlight. High contrast is critical. Bright backgrounds wash out.

9. **Single-user design**: No auth layer needed. One Jetson, one operator. Simplifies everything.

10. **Config file over database**: YAML config is human-editable, version-controllable, and appropriate for a single-instance appliance.
