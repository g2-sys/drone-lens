"""Companion-side fused flight-data recorder.

Writes one CSV per flight combining FC nav data (GPS time, GPS, IMU, magnetometer,
barometer) with SIYI camera angles + FOV, and optionally records the SIYI RTSP video
with a per-frame GPS-time sidecar. The high-rate CSV is IMU-paced: one row per
``RAW_IMU`` message (requested at ``imu_rate_hz``), each carrying the latest cached
lower-rate values so everything lands on one join-able timeline.

Recording starts automatically on ARM and closes on DISARM (Binning-KIT model), and
can also be toggled manually from the UI for bench work.

Timebase: ``SYSTEM_TIME.time_unix_usec`` is GPS/UTC-derived. From it we keep a
host->GPS offset (so any host-stamped event — a CSV row, a video frame — gets a GPS
timestamp) and an FC-boot->GPS offset (so each IMU sample's FC timestamp maps to GPS
time precisely).
"""

from __future__ import annotations

import asyncio
import csv
import datetime
import logging
import os
import time
from pathlib import Path

from pymavlink import mavutil

from core.config import RecorderConfig
from core.mavlink_manager import MAVLinkManager
from services.gimbal_service import GimbalService
from services.video_recorder import VideoRecorder

logger = logging.getLogger("dronelens.recorder")

# MAVLink message IDs we request via SET_MESSAGE_INTERVAL.
MSG_ID_SYSTEM_TIME = 2
MSG_ID_GPS_RAW_INT = 24
MSG_ID_RAW_IMU = 27
MSG_ID_SCALED_PRESSURE = 29

CSV_HEADER = [
    "host_time", "gps_unix_time", "imu_time_boot_s", "imu_gps_time",
    "lat", "lon", "alt_msl", "gps_fix", "gps_sats", "gps_time_unix",
    "ax", "ay", "az", "gx", "gy", "gz", "mx", "my", "mz",
    "press_abs_hpa", "baro_temp_c",
    "gimbal_yaw", "gimbal_pitch", "gimbal_roll", "zoom", "fov_h", "fov_v",
]


def next_flight_number(output_dir: Path) -> int:
    """Persistent flight counter (Binning-KIT style), advanced per recording."""
    cfile = output_dir / "flight_counter.txt"
    n = 0
    if cfile.exists() and cfile.stat().st_size:
        try:
            n = int(cfile.read_text().strip())
        except ValueError:
            n = 0
    n += 1
    tmp = cfile.with_suffix(".txt.tmp")
    with open(tmp, "w") as f:
        f.write(str(n))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, cfile)
    return n


class RecorderService:
    def __init__(
        self,
        mav_manager: MAVLinkManager,
        gimbal_service: GimbalService,
        video_recorder: VideoRecorder,
        config: RecorderConfig,
    ):
        self.mav = mav_manager
        self.gimbal = gimbal_service
        self.video = video_recorder
        self.config = config

        # Timebase offsets (seconds). None until first SYSTEM_TIME.
        self._host_to_gps: float | None = None
        self._boot_to_gps: float | None = None

        # Latest cached lower-rate samples.
        self._gps: dict = {}
        self._baro: dict = {}

        # Recording state.
        self._armed = False
        self._recording = False
        self._trigger: str | None = None   # "arm" | "manual"
        self._csv_file = None
        self._csv_writer = None
        self._stem: Path | None = None
        self._rows = 0
        self._start_host = 0.0

        # Observed IMU rate (rows/s over a sliding window).
        self._imu_count = 0
        self._imu_window_start = time.time()
        self._imu_rate = 0.0

        self._loop: asyncio.AbstractEventLoop | None = None

    # ---- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        """Register handlers and request the nav messages we need."""
        if not self.config.enabled:
            logger.info("Recorder disabled in config")
            return
        try:
            self._loop = asyncio.get_event_loop()
        except RuntimeError:
            self._loop = None

        self.mav.register_handler("HEARTBEAT", self._on_heartbeat)
        self.mav.register_handler("SYSTEM_TIME", self._on_system_time)
        self.mav.register_handler("GPS_RAW_INT", self._on_gps)
        self.mav.register_handler("SCALED_PRESSURE", self._on_baro)
        self.mav.register_handler("RAW_IMU", self._on_imu)

        self._request_streams()
        logger.info("Recorder service started (IMU @ %d Hz)", self.config.imu_rate_hz)

    def _request_streams(self) -> None:
        """Ask the FC for the messages we record at appropriate rates."""
        def interval(rate_hz: float) -> float:
            return 1_000_000.0 / max(1.0, rate_hz)

        requests = [
            (MSG_ID_RAW_IMU, self.config.imu_rate_hz),
            (MSG_ID_SCALED_PRESSURE, 10),
            (MSG_ID_GPS_RAW_INT, 5),
            (MSG_ID_SYSTEM_TIME, 2),
        ]
        for msg_id, rate in requests:
            try:
                self.mav.send_command_long(
                    mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                    param1=float(msg_id),
                    param2=interval(rate),
                )
            except Exception:
                logger.warning("Failed to request message %d", msg_id)

    async def close(self) -> None:
        """Stop any active recording and finalize files (for shutdown)."""
        if self._recording:
            self._stop_recording()
            # Finalize the video synchronously so the file is playable.
            if self.config.record_video:
                await asyncio.get_event_loop().run_in_executor(None, self.video.stop)

    # ---- timebase ----------------------------------------------------------

    def gps_time_from_host(self, host: float) -> float | None:
        if self._host_to_gps is None:
            return None
        return host + self._host_to_gps

    def gps_time_now(self) -> float | None:
        return self.gps_time_from_host(time.time())

    def _on_system_time(self, msg) -> None:
        if getattr(msg, "time_unix_usec", 0):
            gps_unix = msg.time_unix_usec / 1e6
            self._host_to_gps = gps_unix - time.time()
            if getattr(msg, "time_boot_ms", 0):
                self._boot_to_gps = gps_unix - msg.time_boot_ms / 1000.0

    # ---- nav message caches ------------------------------------------------

    def _on_gps(self, msg) -> None:
        self._gps = {
            "lat": msg.lat / 1e7,
            "lon": msg.lon / 1e7,
            "alt_msl": msg.alt / 1000.0,
            "fix": msg.fix_type,
            "sats": msg.satellites_visible,
            "time_unix": (msg.time_usec / 1e6) if getattr(msg, "time_usec", 0) else None,
        }

    def _on_baro(self, msg) -> None:
        self._baro = {
            "press_abs": msg.press_abs,
            "temp_c": msg.temperature / 100.0,
        }

    # ---- arm/disarm --------------------------------------------------------

    def _on_heartbeat(self, msg) -> None:
        if msg.type == mavutil.mavlink.MAV_TYPE_GCS:
            return
        armed = (msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED) != 0
        if armed and not self._armed:
            self._armed = True
            if not self._recording:
                self._start_recording(trigger="arm")
        elif not armed and self._armed:
            self._armed = False
            if self._recording and self._trigger == "arm":
                self._stop_recording_async()

    # ---- IMU-paced row writer ---------------------------------------------

    def _on_imu(self, msg) -> None:
        # Track observed rate regardless of recording state.
        self._imu_count += 1
        now = time.time()
        if now - self._imu_window_start >= 1.0:
            self._imu_rate = self._imu_count / (now - self._imu_window_start)
            self._imu_count = 0
            self._imu_window_start = now

        if not self._recording or self._csv_writer is None:
            return

        gps = self._gps
        baro = self._baro
        cam = self.gimbal.get_camera_state()
        imu_boot_s = getattr(msg, "time_usec", 0) / 1e6
        imu_gps = (self._boot_to_gps + imu_boot_s) if self._boot_to_gps is not None else None

        row = [
            f"{now:.6f}",
            _fmt(self.gps_time_from_host(now)),
            f"{imu_boot_s:.6f}",
            _fmt(imu_gps),
            _fmt(gps.get("lat")), _fmt(gps.get("lon")), _fmt(gps.get("alt_msl")),
            gps.get("fix", ""), gps.get("sats", ""), _fmt(gps.get("time_unix")),
            msg.xacc, msg.yacc, msg.zacc,
            msg.xgyro, msg.ygyro, msg.zgyro,
            msg.xmag, msg.ymag, msg.zmag,
            _fmt(baro.get("press_abs")), _fmt(baro.get("temp_c")),
            cam["yaw"], cam["pitch"], cam["roll"], cam["zoom"], cam["fov_h"], cam["fov_v"],
        ]
        try:
            self._csv_writer.writerow(row)
            self._rows += 1
            if self._rows % 100 == 0:
                self._csv_file.flush()
        except Exception:
            logger.exception("Error writing recorder row")

    # ---- start / stop ------------------------------------------------------

    def _start_recording(self, trigger: str) -> None:
        if self._recording:
            return
        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        n = next_flight_number(output_dir)
        dt = datetime.datetime.now()
        # <n>-<HHMM>-<M-D-YYYY>  (no colon -> Windows/NTFS-safe)
        stem_name = "%d-%02d%02d-%d-%d-%d" % (n, dt.hour, dt.minute, dt.month, dt.day, dt.year)
        stem = output_dir / stem_name

        try:
            self._csv_file = open(stem.with_suffix(".csv"), "w", newline="")
            self._csv_writer = csv.writer(self._csv_file)
            self._csv_writer.writerow(CSV_HEADER)
        except Exception:
            logger.exception("Failed to open recording CSV")
            self._csv_file = None
            self._csv_writer = None
            return

        self._stem = stem
        self._rows = 0
        self._start_host = time.time()
        self._trigger = trigger
        self._recording = True

        if self.config.record_video:
            try:
                self.video.start(stem, self.gps_time_from_host)
            except Exception:
                logger.exception("Failed to start video recording")

        logger.info("Recording started (%s) -> %s.csv", trigger, stem)

    def _stop_recording(self) -> None:
        """Close the CSV and schedule video finalize. Safe from handler threads."""
        if not self._recording:
            return
        self._recording = False
        if self._csv_file is not None:
            try:
                self._csv_file.flush()
                self._csv_file.close()
            except Exception:
                logger.exception("Error closing recording CSV")
        logger.info("Recording stopped -> %s.csv (%d rows)", self._stem, self._rows)
        self._csv_file = None
        self._csv_writer = None
        self._trigger = None

    def _stop_recording_async(self) -> None:
        """Stop recording and finalize the video off the event loop."""
        record_video = self.config.record_video
        self._stop_recording()
        if record_video and self._loop is not None:
            self._loop.run_in_executor(None, self.video.stop)

    # ---- manual control + status ------------------------------------------

    def start_manual(self) -> None:
        if self._recording:
            return
        self._start_recording(trigger="manual")

    def stop_manual(self) -> None:
        self._stop_recording_async()

    def status(self) -> dict:
        cam = self.gimbal.get_camera_state()
        return {
            "enabled": self.config.enabled,
            "recording": self._recording,
            "trigger": self._trigger,
            "armed": self._armed,
            "current_file": self._stem.name + ".csv" if (self._recording and self._stem) else None,
            "rows": self._rows,
            "duration_s": round(time.time() - self._start_host, 1) if self._recording else 0,
            "imu_rate_hz": round(self._imu_rate, 1),
            "imu_rate_target": self.config.imu_rate_hz,
            "gps_time_locked": self._host_to_gps is not None,
            "video": self._recording and self.config.record_video and self.video.is_recording,
            "camera": cam,
        }


def _fmt(v) -> str:
    """Format an optional float compactly; empty string for None."""
    if v is None:
        return ""
    return f"{v:.6f}" if isinstance(v, float) else str(v)
