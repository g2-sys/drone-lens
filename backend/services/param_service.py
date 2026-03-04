"""Parameter service — read/write/search ArduPilot parameters."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.params")

PROTOCOL_TIMEOUT = 30.0  # Param list can take a while
SINGLE_PARAM_TIMEOUT = 5.0


@dataclass
class ParamInfo:
    name: str
    value: float
    param_type: int = 0
    index: int = -1


class ParamService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self._params: dict[str, float] = {}
        self._param_types: dict[str, int] = {}
        self._total_count: int = 0
        self._cache_path = Path("/opt/dronelens/cache/params.json")
        self._metadata: dict[str, dict] = {}
        self._loading = False

    @property
    def params(self) -> dict[str, float]:
        return self._params

    @property
    def total_count(self) -> int:
        return self._total_count

    @property
    def is_loading(self) -> bool:
        return self._loading

    def load_cache(self) -> bool:
        """Load cached params from disk."""
        if self._cache_path.exists():
            try:
                data = json.loads(self._cache_path.read_text())
                self._params = data.get("params", {})
                self._total_count = data.get("count", len(self._params))
                logger.info("Loaded %d cached params", len(self._params))
                return True
            except Exception:
                logger.exception("Failed to load param cache")
        return False

    def save_cache(self) -> None:
        """Save current params to disk cache."""
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {"params": self._params, "count": self._total_count}
            self._cache_path.write_text(json.dumps(data))
            logger.info("Saved %d params to cache", len(self._params))
        except Exception:
            logger.exception("Failed to save param cache")

    def load_metadata(self, metadata_path: str | None = None) -> None:
        """Load parameter metadata (descriptions, ranges, units) from XML."""
        # Metadata loading from ArduPilot ParameterMetaData.xml
        # For now, we'll load a simplified JSON version if available
        meta_path = Path(metadata_path) if metadata_path else Path("/opt/dronelens/param_metadata.json")
        if meta_path.exists():
            try:
                self._metadata = json.loads(meta_path.read_text())
                logger.info("Loaded metadata for %d params", len(self._metadata))
            except Exception:
                logger.exception("Failed to load param metadata")

    def get_metadata(self, name: str) -> dict:
        """Get metadata for a specific parameter."""
        return self._metadata.get(name, {})

    async def fetch_all(self) -> dict[str, float]:
        """Fetch all parameters from vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        self._loading = True
        logger.info("Fetching all parameters...")

        # Request all params
        conn.mav.param_request_list_send(
            conn.target_system, conn.target_component,
        )

        params: dict[str, float] = {}
        param_types: dict[str, int] = {}
        total_count = 0
        last_recv = time.time()
        loop = asyncio.get_event_loop()

        while True:
            msg = await loop.run_in_executor(
                None,
                lambda: conn.recv_match(type="PARAM_VALUE", blocking=True, timeout=1.0),
            )

            if msg is not None:
                name = msg.param_id.rstrip("\x00")
                params[name] = msg.param_value
                param_types[name] = msg.param_type
                total_count = msg.param_count
                last_recv = time.time()

                # Log progress every 100 params
                if len(params) % 100 == 0:
                    logger.info("Received %d/%d params", len(params), total_count)
            else:
                # Check for timeout
                if time.time() - last_recv > 5.0:
                    break

            # Check if we got all params
            if total_count > 0 and len(params) >= total_count:
                break

        self._params = params
        self._param_types = param_types
        self._total_count = total_count
        self._loading = False

        logger.info("Received %d/%d params", len(params), total_count)
        self.save_cache()
        return params

    async def get_param(self, name: str) -> float:
        """Get a single parameter value from vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        conn.mav.param_request_read_send(
            conn.target_system, conn.target_component,
            name.encode("utf-8"),
            -1,  # Use param_id, not index
        )

        loop = asyncio.get_event_loop()
        deadline = time.time() + SINGLE_PARAM_TIMEOUT

        while time.time() < deadline:
            msg = await loop.run_in_executor(
                None,
                lambda: conn.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5),
            )
            if msg is not None and msg.param_id.rstrip("\x00") == name:
                value = msg.param_value
                self._params[name] = value
                return value

        raise TimeoutError(f"Timeout reading param {name}")

    async def set_param(self, name: str, value: float) -> float:
        """Set a parameter value on vehicle. Returns confirmed value."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        # Determine param type
        param_type = self._param_types.get(
            name, mavutil.mavlink.MAV_PARAM_TYPE_REAL32
        )

        conn.mav.param_set_send(
            conn.target_system, conn.target_component,
            name.encode("utf-8"),
            value,
            param_type,
        )

        # Wait for confirmation PARAM_VALUE
        loop = asyncio.get_event_loop()
        deadline = time.time() + SINGLE_PARAM_TIMEOUT

        while time.time() < deadline:
            msg = await loop.run_in_executor(
                None,
                lambda: conn.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5),
            )
            if msg is not None and msg.param_id.rstrip("\x00") == name:
                confirmed = msg.param_value
                self._params[name] = confirmed
                self.save_cache()
                logger.info("Set %s = %s (confirmed: %s)", name, value, confirmed)
                return confirmed

        raise TimeoutError(f"Timeout confirming param {name}")

    def search(self, query: str) -> dict[str, float]:
        """Search params by name substring (case-insensitive)."""
        query_upper = query.upper()
        return {k: v for k, v in self._params.items() if query_upper in k.upper()}

    def get_by_group(self) -> dict[str, dict[str, float]]:
        """Group params by prefix (e.g., ATC_, BATT_, etc.)."""
        groups: dict[str, dict[str, float]] = {}
        for name, value in sorted(self._params.items()):
            prefix = name.split("_")[0] if "_" in name else "OTHER"
            if prefix not in groups:
                groups[prefix] = {}
            groups[prefix][name] = value
        return groups
