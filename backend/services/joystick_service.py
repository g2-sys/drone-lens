"""Joystick service — RC override via MAVLink from virtual joystick."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.joystick")

# RC channel mapping (ArduCopter defaults)
CH_ROLL = 1
CH_PITCH = 2
CH_THROTTLE = 3
CH_YAW = 4

# RC PWM range
RC_MIN = 1000
RC_MID = 1500
RC_MAX = 2000

# Safety: if no joystick input for this many seconds, release overrides
TIMEOUT_S = 0.5


@dataclass
class JoystickState:
    """Normalized joystick axes: -1.0 to +1.0 (0.0 = center)."""
    roll: float = 0.0      # Left stick X or Right stick X
    pitch: float = 0.0     # Right stick Y (forward/back)
    throttle: float = 0.0  # Left stick Y (up/down)
    yaw: float = 0.0       # Left stick X (rotate)
    enabled: bool = False
    last_input: float = 0.0

    def to_dict(self) -> dict:
        return {
            "roll": round(self.roll, 3),
            "pitch": round(self.pitch, 3),
            "throttle": round(self.throttle, 3),
            "yaw": round(self.yaw, 3),
            "enabled": self.enabled,
        }


class JoystickService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self.state = JoystickState()
        self._override_task: asyncio.Task | None = None
        self._running = False

    def enable(self) -> None:
        """Enable RC override from virtual joystick."""
        self.state.enabled = True
        self.state.last_input = time.time()
        logger.info("Joystick RC override enabled")

    def disable(self) -> None:
        """Disable RC override and release channels."""
        self.state.enabled = False
        self.state.roll = 0.0
        self.state.pitch = 0.0
        self.state.throttle = 0.0
        self.state.yaw = 0.0
        self._release_overrides()
        logger.info("Joystick RC override disabled")

    def update_axes(self, roll: float, pitch: float, throttle: float, yaw: float) -> None:
        """Update joystick axes from WebSocket input."""
        if not self.state.enabled:
            return
        self.state.roll = max(-1.0, min(1.0, roll))
        self.state.pitch = max(-1.0, min(1.0, pitch))
        self.state.throttle = max(-1.0, min(1.0, throttle))
        self.state.yaw = max(-1.0, min(1.0, yaw))
        self.state.last_input = time.time()

    def get_rc_overrides(self) -> dict[int, int]:
        """Convert normalized axes to RC PWM values."""
        return {
            CH_ROLL: self._axis_to_pwm(self.state.roll),
            CH_PITCH: self._axis_to_pwm(-self.state.pitch),  # Invert pitch (stick up = pitch forward)
            CH_THROTTLE: self._axis_to_pwm(self.state.throttle),
            CH_YAW: self._axis_to_pwm(self.state.yaw),
        }

    def send_overrides(self) -> None:
        """Send RC_CHANNELS_OVERRIDE to vehicle."""
        if not self.state.enabled:
            return

        conn = self.mav.connection
        if conn is None:
            return

        # Timeout safety check
        if time.time() - self.state.last_input > TIMEOUT_S:
            self._release_overrides()
            return

        overrides = self.get_rc_overrides()

        # Build 18-channel array, 0 = no override for unused channels
        channels = [0] * 18
        channels[CH_ROLL - 1] = overrides[CH_ROLL]
        channels[CH_PITCH - 1] = overrides[CH_PITCH]
        channels[CH_THROTTLE - 1] = overrides[CH_THROTTLE]
        channels[CH_YAW - 1] = overrides[CH_YAW]

        conn.mav.rc_channels_override_send(
            conn.target_system,
            conn.target_component,
            *channels[:8],  # MAVLink v1 only supports 8 channels
        )

    def _release_overrides(self) -> None:
        """Release all RC overrides (set to 0 = no override)."""
        conn = self.mav.connection
        if conn is None:
            return
        conn.mav.rc_channels_override_send(
            conn.target_system,
            conn.target_component,
            0, 0, 0, 0, 0, 0, 0, 0,
        )

    async def start_override_loop(self) -> None:
        """Background task sending RC overrides at 20Hz when enabled."""
        self._running = True
        while self._running:
            if self.state.enabled:
                try:
                    self.send_overrides()
                except Exception:
                    logger.exception("Error sending RC override")
            await asyncio.sleep(0.05)  # 20 Hz

    async def stop(self) -> None:
        """Stop override loop."""
        self._running = False
        self.disable()

    @staticmethod
    def _axis_to_pwm(axis: float) -> int:
        """Convert -1.0..+1.0 axis to 1000..2000 PWM."""
        return int(RC_MID + axis * (RC_MAX - RC_MID))
