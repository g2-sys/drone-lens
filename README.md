# DroneLens

A lean, mobile-first web Ground Control Station for ArduPilot drones.

DroneLens runs on an NVIDIA Jetson Orin NX companion computer onboard your drone and serves a lightweight web interface to your phone or tablet over WiFi.

## Why DroneLens?

Full-featured GCS apps like MissionPlanner and QGroundControl are powerful but heavyweight — they're desktop applications packed with hundreds of features most operators never use. DroneLens takes a different approach:

- **Only what you need** — telemetry, map, missions, params, video, and a few more
- **Runs in your browser** — no app install, works on any device
- **Built for mobile** — designed for phones and small tablets, touch-first
- **Lives on the drone** — backend runs on the companion computer, zero ground infrastructure needed (besides a WiFi router)
- **Field-ready** — offline satellite maps, dark theme, works without internet

## Features

| Feature | Description |
|---|---|
| **Live Telemetry** | Attitude, GPS, altitude, speed, battery, RSSI — updated at 10 Hz |
| **Map View** | Drone position and heading on satellite map with offline tile support |
| **Arm & Mode Control** | Arm/disarm, flight mode switching, RTL, Land, Takeoff |
| **Mission Planning** | Create, upload, download simple waypoint missions on a touch map |
| **Parameter Tuning** | Search, view, and edit all 800+ ArduPilot parameters with metadata |
| **Video Streaming** | Live WebRTC video from RTSP, CSI, or USB cameras via GStreamer (Jetson HW-accelerated) |
| **Geofencing** | Draw inclusion/exclusion zones, set altitude limits and breach actions |
| **Sensor Calibration** | Step-by-step accelerometer and compass calibration wizards |
| **Log Download** | Download DataFlash logs and view altitude, speed, and PID graphs |
| **Virtual Joystick** | On-screen touch joystick for guided positioning (secondary to physical RC) |

## Architecture

```
    Drone (Jetson Orin NX)                 Ground
┌──────────────────────────┐      ┌─────────────────────┐
│  Pixhawk ←UART→ Backend  │      │  Phone / Tablet     │
│  Camera  ←GStreamer→     │─WiFi─│  Browser            │
│              FastAPI      │      │  Vue.js Frontend    │
└──────────────────────────┘      └─────────────────────┘
```

- **Backend**: Python + FastAPI + pymavlink on Jetson Orin NX
- **Frontend**: Vue 3 + TypeScript + Tailwind CSS + Leaflet
- **Video**: GStreamer pipeline (RTSP/CSI/USB → NVENC → WebRTC via webrtcbin)
- **Protocol**: MAVLink 2.0 over serial UART
- **Transport**: WebSocket (telemetry), REST (commands/config), WebRTC (video)

## Requirements

### Hardware
- NVIDIA Jetson Orin NX (or any ARM64 Linux SBC: Jetson Nano, RPi 4/5)
- ArduPilot flight controller (Pixhawk, Cube, etc.) connected via UART
- WiFi router on the ground (Jetson connects via WiFi module)
- Camera (optional): RTSP IP camera, CSI, or USB

### Software (Jetson)
- JetPack / Ubuntu 20.04+ (ARM64)
- Python 3.11+
- GStreamer 1.16+ with NVIDIA plugins (pre-installed on JetPack)

### Client
- Any modern mobile browser (Chrome, Safari, Firefox)
- Phone or tablet on the same WiFi network

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/your-org/DroneLens.git
cd DroneLens
```

### 2. Install backend dependencies

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure

```bash
cp config.example.yaml config.yaml
# Edit config.yaml: set your serial port, baud rate, video source, etc.
```

### 4. Install frontend dependencies

```bash
cd ../frontend
npm install
npm run build
```

### 5. Run

```bash
cd ../backend
python main.py
```

Open your browser and navigate to `http://<jetson-ip>:8080`

### Development mode (with SITL)

For development without hardware, use ArduPilot SITL:

```bash
# Terminal 1: Start ArduPilot SITL
sim_vehicle.py -v ArduCopter --console --map

# Terminal 2: Start backend (connects to SITL via UDP)
cd backend
# In config.yaml, set: connection: "udpin:127.0.0.1:14550"
python main.py

# Terminal 3: Start frontend dev server
cd frontend
npm run dev
```

## Configuration

Configuration is stored in `config.yaml`:

```yaml
mavlink:
  connection: "/dev/ttyTHS1"    # Serial port or "udpin:0.0.0.0:14550" for UDP
  baud: 921600

video:
  enabled: true
  source_type: "webrtc"          # "rtsp", "csi", "usb", "webrtc"
  source_uri: "rtsp://192.168.2.194:8555/cam"

server:
  host: "0.0.0.0"
  port: 8080

map:
  offline_tiles: "/opt/dronelens/tiles/"
  default_lat: 32.0
  default_lng: 34.8
```

See [DEVPLAN.md](./DEVPLAN.md) for full configuration reference.

## Project Structure

```
DroneLens/
├── backend/
│   ├── main.py                 # FastAPI entry point
│   ├── core/
│   │   ├── mavlink_manager.py  # pymavlink connection
│   │   ├── vehicle_state.py    # Telemetry state
│   │   └── config.py           # YAML config loader
│   ├── services/               # Business logic per feature
│   │   ├── telemetry_service.py
│   │   ├── command_service.py
│   │   ├── mission_service.py
│   │   ├── param_service.py
│   │   ├── fence_service.py
│   │   ├── calibration_service.py
│   │   ├── log_service.py
│   │   ├── joystick_service.py
│   │   └── video_service.py
│   ├── api/                    # WebSocket + REST endpoints
│   │   ├── ws_telemetry.py
│   │   ├── ws_calibration.py
│   │   ├── routes_command.py
│   │   ├── routes_mission.py
│   │   ├── routes_params.py
│   │   ├── routes_fence.py
│   │   ├── routes_calibration.py
│   │   ├── routes_logs.py
│   │   └── routes_video.py
│   └── utils/
│       ├── param_metadata.py
│       └── mavlink_enums.py
├── frontend/
│   ├── src/
│   │   ├── App.vue
│   │   ├── composables/        # Shared reactive state
│   │   ├── views/              # Page-level components
│   │   └── components/         # Reusable UI components
│   ├── public/
│   ├── index.html
│   └── vite.config.ts
├── config.example.yaml
├── deploy/
│   ├── dronelens.service       # systemd unit file
│   └── install.sh              # Jetson setup script
├── DEVPLAN.md
└── README.md
```

## Deployment on Jetson

### Using the install script

```bash
sudo ./deploy/install.sh
```

This will:
1. Install Python 3.11, pip, and dependencies
2. Install GStreamer plugins (if not already present via JetPack)
3. Create a systemd service for DroneLens
4. Build the frontend
5. Set up the config directory at `/etc/dronelens/`

### Manual systemd setup

```bash
sudo cp deploy/dronelens.service /etc/systemd/system/
sudo systemctl enable dronelens
sudo systemctl start dronelens
```

### Check status

```bash
sudo systemctl status dronelens
journalctl -u dronelens -f   # Live logs
```

## Development

### Prerequisites
- Python 3.11+
- Node.js 18+
- ArduPilot SITL (for testing without hardware)

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt   # ruff, pytest
ruff check .                          # Lint
pytest                                # Test
python main.py                        # Run
```

### Frontend

```bash
cd frontend
npm install
npm run dev       # Dev server with hot reload
npm run build     # Production build
npm run lint      # ESLint
```

## Offline Maps

DroneLens supports MBTiles for offline satellite imagery:

1. Use a tool like [MapTiler](https://www.maptiler.com/) or [QGIS](https://qgis.org/) to download satellite tiles for your flight area
2. Export as `.mbtiles` format
3. Copy to the Jetson: `/opt/dronelens/tiles/satellite.mbtiles`
4. Update `config.yaml` with the tile path

## Safety Notes

- **Physical RC transmitter is the primary control method.** The virtual joystick is a convenience tool for guided repositioning only.
- **Arming requires confirmation.** The UI enforces a safety dialog before arming.
- **Joystick is OFF by default** and must be explicitly enabled each session.
- **Joystick auto-disables** if WiFi connection drops or no input is received for 500ms.
- **This is not a certified GCS.** Use at your own risk and always comply with local drone regulations.

## License

TBD

## Acknowledgments

- [ArduPilot](https://ardupilot.org/) — Open-source autopilot
- [pymavlink](https://github.com/ArduPilot/pymavlink) — Python MAVLink library
- [MissionPlanner](https://github.com/ArduPilot/MissionPlanner) — The full-featured GCS that inspired this project
- [GStreamer](https://gstreamer.freedesktop.org/) — Multimedia pipeline framework
- [Leaflet](https://leafletjs.com/) — Lightweight map library
- [FastAPI](https://fastapi.tiangolo.com/) — Modern Python web framework
