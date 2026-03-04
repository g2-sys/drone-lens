"""Calibration service — accel and compass calibration workflows via MAVLink."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from enum import Enum

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.calibration")


class CalState(str, Enum):
    IDLE = "idle"
    IN_PROGRESS = "in_progress"
    WAITING_POSITION = "waiting_position"
    COMPLETE = "complete"
    FAILED = "failed"


ACCEL_POSITIONS = ["level", "left", "right", "nosedown", "noseup", "back"]


@dataclass
class CalibrationStatus:
    cal_type: str = ""  # "accel", "compass", "level"
    state: CalState = CalState.IDLE
    step: int = 0
    total_steps: int = 0
    position: str = ""  # Current required position for accel cal
    progress: float = 0.0  # 0-100 for compass cal
    message: str = ""
    compass_fitness: list[float] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "cal_type": self.cal_type,
            "state": self.state.value,
            "step": self.step,
            "total_steps": self.total_steps,
            "position": self.position,
            "progress": self.progress,
            "message": self.message,
            "compass_fitness": self.compass_fitness,
        }


class CalibrationService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self.status = CalibrationStatus()
        self._status_messages: list[str] = []

    def register_handlers(self) -> None:
        """Register MAVLink message handlers for calibration feedback."""
        self.mav.register_handler("STATUSTEXT", self._handle_statustext)
        self.mav.register_handler("MAG_CAL_PROGRESS", self._handle_mag_progress)
        self.mav.register_handler("MAG_CAL_REPORT", self._handle_mag_report)
        self.mav.register_handler("COMMAND_LONG", self._handle_command_long)

    def start_accel_cal(self) -> None:
        """Start full 6-position accelerometer calibration."""
        self.status = CalibrationStatus(
            cal_type="accel", state=CalState.IN_PROGRESS,
            step=0, total_steps=6, position=ACCEL_POSITIONS[0],
            message="Place vehicle level and press confirm",
        )
        self._status_messages = []
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_PREFLIGHT_CALIBRATION,
            param5=1,  # accel cal
        )

    def start_simple_accel_cal(self) -> None:
        """Start simple accelerometer calibration (level only)."""
        self.status = CalibrationStatus(
            cal_type="accel_simple", state=CalState.IN_PROGRESS,
            step=0, total_steps=1, message="Keep vehicle level...",
        )
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_PREFLIGHT_CALIBRATION,
            param5=4,
        )

    def start_level_cal(self) -> None:
        """Start level horizon calibration."""
        self.status = CalibrationStatus(
            cal_type="level", state=CalState.IN_PROGRESS,
            step=0, total_steps=1, message="Keep vehicle level...",
        )
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_PREFLIGHT_CALIBRATION,
            param5=2,
        )

    def confirm_accel_step(self) -> None:
        """Confirm current accelerometer calibration position."""
        if self.status.cal_type != "accel" or self.status.state != CalState.WAITING_POSITION:
            return
        # Send confirmation by echoing back the position
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_ACCELCAL_VEHICLE_POS,
            param1=float(self.status.step),
        )
        self.status.state = CalState.IN_PROGRESS
        self.status.message = f"Calibrating {self.status.position}..."

    def start_compass_cal(self, compass_mask: int = 0) -> None:
        """Start magnetometer calibration."""
        self.status = CalibrationStatus(
            cal_type="compass", state=CalState.IN_PROGRESS,
            message="Rotate vehicle in all orientations...",
        )
        self._status_messages = []
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_DO_START_MAG_CAL,
            param1=float(compass_mask),  # 0 = all compasses
            param2=0,  # retry
            param3=1,  # autosave
            param5=0,  # no autoreboot
        )

    def accept_compass_cal(self) -> None:
        """Accept compass calibration results."""
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_DO_ACCEPT_MAG_CAL, param1=0,
        )
        self.status.state = CalState.COMPLETE
        self.status.message = "Compass calibration accepted"

    def cancel_compass_cal(self) -> None:
        """Cancel compass calibration."""
        self.mav.send_command_long(
            mavutil.mavlink.MAV_CMD_DO_CANCEL_MAG_CAL, param1=0,
        )
        self.status = CalibrationStatus()

    def cancel(self) -> None:
        """Cancel any active calibration."""
        if self.status.cal_type == "compass":
            self.cancel_compass_cal()
        self.status = CalibrationStatus()

    def _handle_statustext(self, msg) -> None:
        text = msg.text.strip()
        self._status_messages.append(text)
        self.status.message = text

        text_lower = text.lower()
        if "calibration successful" in text_lower or "calibration done" in text_lower:
            self.status.state = CalState.COMPLETE
        elif "calibration failed" in text_lower or "calibration cancelled" in text_lower:
            self.status.state = CalState.FAILED
        elif "place vehicle" in text_lower:
            self.status.state = CalState.WAITING_POSITION
            # Try to determine which step
            for i, pos in enumerate(ACCEL_POSITIONS):
                if pos in text_lower:
                    self.status.step = i
                    self.status.position = pos
                    break

    def _handle_command_long(self, msg) -> None:
        if msg.command == mavutil.mavlink.MAV_CMD_ACCELCAL_VEHICLE_POS:
            pos_idx = int(msg.param1)
            if 0 <= pos_idx < len(ACCEL_POSITIONS):
                self.status.state = CalState.WAITING_POSITION
                self.status.step = pos_idx
                self.status.position = ACCEL_POSITIONS[pos_idx]
                self.status.message = f"Place vehicle {ACCEL_POSITIONS[pos_idx]} and confirm"

    def _handle_mag_progress(self, msg) -> None:
        self.status.progress = msg.completion_pct
        self.status.message = f"Compass cal: {msg.completion_pct}%"

    def _handle_mag_report(self, msg) -> None:
        if msg.cal_status == mavutil.mavlink.MAG_CAL_SUCCESS:
            self.status.state = CalState.COMPLETE
            fitness = msg.fitness
            self.status.compass_fitness.append(fitness)
            self.status.message = f"Compass cal complete (fitness: {fitness:.4f})"
        else:
            self.status.state = CalState.FAILED
            self.status.message = "Compass calibration failed"
