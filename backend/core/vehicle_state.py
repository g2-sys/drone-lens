"""In-memory vehicle telemetry state."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


@dataclass
class VehicleState:
    # Connection
    connected: bool = False
    last_heartbeat: float = 0.0

    # Identity
    armed: bool = False
    mode: str = "UNKNOWN"
    vehicle_type: str = "UNKNOWN"
    firmware_version: str = ""
    system_id: int = 0

    # Position
    lat: float = 0.0
    lng: float = 0.0
    alt_rel: float = 0.0
    alt_msl: float = 0.0
    heading: float = 0.0
    home_lat: float = 0.0
    home_lng: float = 0.0
    home_alt: float = 0.0
    distance_to_home: float = 0.0  # meters, horizontal (0 until home known)

    # Attitude (degrees)
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0

    # Motion
    groundspeed: float = 0.0
    airspeed: float = 0.0
    climb_rate: float = 0.0
    throttle: float = 0.0  # percent (0-100), from VFR_HUD

    # Companion computer (Jetson) total board power, watts (0 if unavailable)
    jetson_power: float = 0.0
    # MAVLink messages received per second (link data rate / health)
    link_msg_rate: float = 0.0

    # Battery
    voltage: float = 0.0
    current: float = 0.0
    remaining: int = -1  # Percentage, -1 = unknown

    # GPS
    fix_type: int = 0
    satellites: int = 0
    hdop: float = 99.99

    # Radio
    rssi: int = 0
    remote_rssi: int = 0

    # Status
    gps_status: str = "No Fix"
    ekf_ok: bool = False
    fence_status: str = "Disabled"
    fence_breach: bool = False

    # Mission
    mission_current_seq: int = 0
    mission_count: int = 0

    # Timestamps
    boot_time: float = 0.0
    flight_time: float = 0.0

    # Status text (latest)
    last_status_text: str = ""
    last_status_severity: int = 0
    # Monotonic counter of STATUSTEXT messages seen — lets the client detect new
    # messages (unread badge / live refresh). Full history lives in
    # TelemetryService.status_log, served via GET /api/messages.
    last_status_seq: int = 0

    def to_dict(self) -> dict:
        """Serialize to dict for WebSocket push."""
        d = asdict(self)
        d["timestamp"] = time.time()
        return d

    def update_connection_status(self) -> None:
        """Mark connected/disconnected based on heartbeat age."""
        if self.last_heartbeat == 0:
            self.connected = False
        else:
            self.connected = (time.time() - self.last_heartbeat) < 3.0


# Module-level singleton
_state: VehicleState | None = None


def get_vehicle_state() -> VehicleState:
    """Get the global vehicle state singleton."""
    global _state
    if _state is None:
        _state = VehicleState()
    return _state
