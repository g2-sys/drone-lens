"""Telemetry service — parses MAVLink messages and updates VehicleState."""

from __future__ import annotations

import logging
import math
import time
from collections import deque

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager
from core.vehicle_state import VehicleState, get_vehicle_state
from utils.mavlink_enums import COPTER_MODES, GPS_FIX_TYPES, SEVERITY_NAMES, VEHICLE_TYPES

logger = logging.getLogger("dronelens.telemetry")


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two lat/lng points, in meters."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class TelemetryService:
    """Registers MAVLink handlers to keep VehicleState up to date."""

    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self.state = get_vehicle_state()
        self._arm_time: float | None = None
        # Rolling STATUSTEXT history for the Messages panel. Kept here (not on
        # VehicleState) because VehicleState.to_dict() broadcasts every field at
        # 10 Hz — only the scalar last_status_seq goes into the broadcast.
        self.status_log: deque[dict] = deque(maxlen=200)
        self._status_seq = 0

    def start(self) -> None:
        """Register all telemetry message handlers."""
        handlers = {
            "HEARTBEAT": self._handle_heartbeat,
            "SYS_STATUS": self._handle_sys_status,
            "ATTITUDE": self._handle_attitude,
            "GLOBAL_POSITION_INT": self._handle_global_position,
            "GPS_RAW_INT": self._handle_gps_raw,
            "BATTERY_STATUS": self._handle_battery,
            "VFR_HUD": self._handle_vfr_hud,
            "RC_CHANNELS": self._handle_rc_channels,
            "FENCE_STATUS": self._handle_fence_status,
            "STATUSTEXT": self._handle_statustext,
            "HOME_POSITION": self._handle_home_position,
            "MISSION_CURRENT": self._handle_mission_current,
        }
        for msg_type, handler in handlers.items():
            self.mav.register_handler(msg_type, handler)

        # Request data streams
        self.mav.request_all_streams(rate_hz=10)
        logger.info("Telemetry service started")

    def _handle_heartbeat(self, msg) -> None:
        s = self.state
        s.last_heartbeat = time.time()
        s.connected = True

        # Only process heartbeats from the autopilot (not other GCS)
        if msg.type == mavutil.mavlink.MAV_TYPE_GCS:
            return

        s.system_id = msg.get_srcSystem()
        s.armed = (msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED) != 0
        s.vehicle_type = VEHICLE_TYPES.get(msg.type, f"Type_{msg.type}")

        # Mode
        custom_mode = msg.custom_mode
        s.mode = COPTER_MODES.get(custom_mode, f"MODE_{custom_mode}")

        # Track flight time
        if s.armed:
            if self._arm_time is None:
                self._arm_time = time.time()
            s.flight_time = time.time() - self._arm_time
        else:
            self._arm_time = None
            s.flight_time = 0.0

    def _handle_sys_status(self, msg) -> None:
        s = self.state
        s.voltage = msg.voltage_battery / 1000.0 if msg.voltage_battery != -1 else 0.0
        s.current = msg.current_battery / 100.0 if msg.current_battery != -1 else 0.0
        s.remaining = msg.battery_remaining if msg.battery_remaining != -1 else -1

    def _handle_attitude(self, msg) -> None:
        s = self.state
        s.roll = math.degrees(msg.roll)
        s.pitch = math.degrees(msg.pitch)
        s.yaw = math.degrees(msg.yaw)

    def _handle_global_position(self, msg) -> None:
        s = self.state
        s.lat = msg.lat / 1e7
        s.lng = msg.lon / 1e7
        s.alt_msl = msg.alt / 1000.0
        s.alt_rel = msg.relative_alt / 1000.0
        s.heading = msg.hdg / 100.0 if msg.hdg != 65535 else s.yaw % 360
        # Horizontal distance to home (0 until home is known / position valid)
        if (s.home_lat or s.home_lng) and (s.lat or s.lng):
            s.distance_to_home = _haversine_m(s.lat, s.lng, s.home_lat, s.home_lng)
        else:
            s.distance_to_home = 0.0

    def _handle_gps_raw(self, msg) -> None:
        s = self.state
        s.fix_type = msg.fix_type
        s.satellites = msg.satellites_visible
        s.hdop = msg.eph / 100.0 if msg.eph != 65535 else 99.99
        s.gps_status = GPS_FIX_TYPES.get(msg.fix_type, f"Fix_{msg.fix_type}")

    def _handle_battery(self, msg) -> None:
        s = self.state
        if msg.voltages[0] != 65535:
            s.voltage = msg.voltages[0] / 1000.0
        if msg.current_battery != -1:
            s.current = msg.current_battery / 100.0
        if msg.battery_remaining != -1:
            s.remaining = msg.battery_remaining

    def _handle_vfr_hud(self, msg) -> None:
        s = self.state
        s.groundspeed = msg.groundspeed
        s.airspeed = msg.airspeed
        s.climb_rate = msg.climb
        s.throttle = msg.throttle
        if msg.heading >= 0:
            s.heading = msg.heading

    def _handle_rc_channels(self, msg) -> None:
        s = self.state
        if hasattr(msg, "rssi") and msg.rssi != 255:
            s.rssi = msg.rssi

    def _handle_fence_status(self, msg) -> None:
        s = self.state
        s.fence_breach = msg.breach_status != 0
        if msg.breach_status == 0:
            s.fence_status = "OK"
        else:
            s.fence_status = f"BREACH (count: {msg.breach_count})"

    def _handle_statustext(self, msg) -> None:
        s = self.state
        self._status_seq += 1
        self.status_log.append(
            {
                "seq": self._status_seq,
                "time": time.time(),
                "severity": msg.severity,
                "severity_name": SEVERITY_NAMES.get(msg.severity, "UNKNOWN"),
                "text": msg.text,
            }
        )
        s.last_status_text = msg.text
        s.last_status_severity = msg.severity
        s.last_status_seq = self._status_seq

    def get_status_log(self, since: int = 0) -> list[dict]:
        """Return buffered STATUSTEXT entries with seq > `since` (newest last)."""
        return [m for m in list(self.status_log) if m["seq"] > since]

    def _handle_home_position(self, msg) -> None:
        s = self.state
        s.home_lat = msg.latitude / 1e7
        s.home_lng = msg.longitude / 1e7
        s.home_alt = msg.altitude / 1000.0

    def _handle_mission_current(self, msg) -> None:
        s = self.state
        s.mission_current_seq = msg.seq
