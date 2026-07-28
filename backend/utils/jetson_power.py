"""Read total Jetson board power from the onboard INA3221 (sysfs).

The Orin exposes an INA3221 power monitor under /sys/class/hwmon. Channel
"VDD_IN" is the total board input. There is no power_input attribute on this
platform, so power is computed as V x I from the voltage (mV) + current (mA)
inputs. The hwmon index is not stable across boots, so the sensor is located by
name at construction time.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger("dronelens.jetson")

_HWMON_ROOT = "/sys/class/hwmon"


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


class JetsonPower:
    """Resolves the INA3221 VDD_IN channel and reads total board power (W)."""

    def __init__(self) -> None:
        self._v_path: str | None = None
        self._i_path: str | None = None
        self._discover()
        if self.available:
            logger.info("Jetson power monitor: %s", self._v_path)
        else:
            logger.info("Jetson power monitor not found (non-Jetson host?)")

    @property
    def available(self) -> bool:
        return self._v_path is not None and self._i_path is not None

    def _discover(self) -> None:
        try:
            entries = os.listdir(_HWMON_ROOT)
        except OSError:
            return
        for d in entries:
            base = os.path.join(_HWMON_ROOT, d)
            if _read(os.path.join(base, "name")) != "ina3221":
                continue
            for ch in range(1, 8):
                if _read(os.path.join(base, f"in{ch}_label")) == "VDD_IN":
                    self._v_path = os.path.join(base, f"in{ch}_input")
                    self._i_path = os.path.join(base, f"curr{ch}_input")
                    return

    def read_watts(self) -> float | None:
        """Total board power in watts, or None if unavailable."""
        if not self.available:
            return None
        v = _read(self._v_path)  # millivolts
        i = _read(self._i_path)  # milliamps
        if v is None or i is None:
            return None
        try:
            return (int(v) / 1000.0) * (int(i) / 1000.0)
        except ValueError:
            return None
