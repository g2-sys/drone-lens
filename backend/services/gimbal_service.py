"""UDP control (and attitude/zoom read-back) for a SIYI ZR30-protocol gimbal."""

from __future__ import annotations

import asyncio
import logging
import math
import socket
import time

from core.config import GimbalConfig

logger = logging.getLogger("dronelens.gimbal")

# SIYI command IDs (verify against the SIYI ZR30 SDK doc if values ever change).
CMD_ROTATE = 0x07          # gimbal rotation (used by move())
CMD_MANUAL_ZOOM = 0x05     # manual zoom / auto focus (used by zoom())
CMD_ACQUIRE_ATTITUDE = 0x0D  # request/reply: yaw,pitch,roll (+ velocities), 0.1 deg
CMD_ACQUIRE_ZOOM = 0x18    # request/reply: present zoom multiple (int + decimal)

_CRC16_TABLE = [
    0x0000, 0x1021, 0x2042, 0x3063, 0x4084, 0x50a5, 0x60c6, 0x70e7,
    0x8108, 0x9129, 0xa14a, 0xb16b, 0xc18c, 0xd1ad, 0xe1ce, 0xf1ef,
    0x1231, 0x0210, 0x3273, 0x2252, 0x52b5, 0x4294, 0x72f7, 0x62d6,
    0x9339, 0x8318, 0xb37b, 0xa35a, 0xd3bd, 0xc39c, 0xf3ff, 0xe3de,
    0x2462, 0x3443, 0x0420, 0x1401, 0x64e6, 0x74c7, 0x44a4, 0x5485,
    0xa56a, 0xb54b, 0x8528, 0x9509, 0xe5ee, 0xf5cf, 0xc5ac, 0xd58d,
    0x3653, 0x2672, 0x1611, 0x0630, 0x76d7, 0x66f6, 0x5695, 0x46b4,
    0xb75b, 0xa77a, 0x9719, 0x8738, 0xf7df, 0xe7fe, 0xd79d, 0xc7bc,
    0x48c4, 0x58e5, 0x6886, 0x78a7, 0x0840, 0x1861, 0x2802, 0x3823,
    0xc9cc, 0xd9ed, 0xe98e, 0xf9af, 0x8948, 0x9969, 0xa90a, 0xb92b,
    0x5af5, 0x4ad4, 0x7ab7, 0x6a96, 0x1a71, 0x0a50, 0x3a33, 0x2a12,
    0xdbfd, 0xcbdc, 0xfbbf, 0xeb9e, 0x9b79, 0x8b58, 0xbb3b, 0xab1a,
    0x6ca6, 0x7c87, 0x4ce4, 0x5cc5, 0x2c22, 0x3c03, 0x0c60, 0x1c41,
    0xedae, 0xfd8f, 0xcdec, 0xddcd, 0xad2a, 0xbd0b, 0x8d68, 0x9d49,
    0x7e97, 0x6eb6, 0x5ed5, 0x4ef4, 0x3e13, 0x2e32, 0x1e51, 0x0e70,
    0xff9f, 0xefbe, 0xdfdd, 0xcffc, 0xbf1b, 0xaf3a, 0x9f59, 0x8f78,
    0x9188, 0x81a9, 0xb1ca, 0xa1eb, 0xd10c, 0xc12d, 0xf14e, 0xe16f,
    0x1080, 0x00a1, 0x30c2, 0x20e3, 0x5004, 0x4025, 0x7046, 0x6067,
    0x83b9, 0x9398, 0xa3fb, 0xb3da, 0xc33d, 0xd31c, 0xe37f, 0xf35e,
    0x02b1, 0x1290, 0x22f3, 0x32d2, 0x4235, 0x5214, 0x6277, 0x7256,
    0xb5ea, 0xa5cb, 0x95a8, 0x8589, 0xf56e, 0xe54f, 0xd52c, 0xc50d,
    0x34e2, 0x24c3, 0x14a0, 0x0481, 0x7466, 0x6447, 0x5424, 0x4405,
    0xa7db, 0xb7fa, 0x8799, 0x97b8, 0xe75f, 0xf77e, 0xc71d, 0xd73c,
    0x26d3, 0x36f2, 0x0691, 0x16b0, 0x6657, 0x7676, 0x4615, 0x5634,
    0xd94c, 0xc96d, 0xf90e, 0xe92f, 0x99c8, 0x89e9, 0xb98a, 0xa9ab,
    0x5844, 0x4865, 0x7806, 0x6827, 0x18c0, 0x08e1, 0x3882, 0x28a3,
    0xcb7d, 0xdb5c, 0xeb3f, 0xfb1e, 0x8bf9, 0x9bd8, 0xabbb, 0xbb9a,
    0x4a75, 0x5a54, 0x6a37, 0x7a16, 0x0af1, 0x1ad0, 0x2ab3, 0x3a92,
    0xfd2e, 0xed0f, 0xdd6c, 0xcd4d, 0xbdaa, 0xad8b, 0x9de8, 0x8dc9,
    0x7c26, 0x6c07, 0x5c64, 0x4c45, 0x3ca2, 0x2c83, 0x1ce0, 0x0cc1,
    0xef1f, 0xff3e, 0xcf5d, 0xdf7c, 0xaf9b, 0xbfba, 0x8fd9, 0x9ff8,
    0x6e17, 0x7e36, 0x4e55, 0x5e74, 0x2e93, 0x3eb2, 0x0ed1, 0x1ef0,
]


def _calculate_crc16(data: list[int]) -> int:
    crc = 0
    for byte in data:
        temp = (crc >> 8) & 0xFF
        index = (byte ^ temp) & 0xFF
        crc = ((crc << 8) ^ _CRC16_TABLE[index]) & 0xFFFF
    return crc


class GimbalService:
    """Send SIYI ZR30-protocol UDP commands to move/zoom/center the gimbal."""

    def __init__(self, config: GimbalConfig):
        self.config = config
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.settimeout(0.05)
        self._endpoint = (config.ip, config.port)

        # Cached camera state (updated by the poll loop from SIYI replies).
        self._yaw = 0.0
        self._pitch = 0.0
        self._roll = 0.0
        self._zoom = 1.0
        self._att_ts = 0.0   # host time of last attitude reply
        self._zoom_ts = 0.0  # host time of last zoom reply
        self._running = False

    def _send(self, command: list[int]) -> bool:
        try:
            self._sock.sendto(bytes(command), self._endpoint)
            return True
        except OSError as exc:
            logger.error("Failed to send gimbal command: %s", exc)
            return False

    @staticmethod
    def _frame(cmd: int, data: list[int] | None = None) -> list[int]:
        """Build a SIYI frame: 55 66 | ctrl | len(LE) | seq(LE) | cmd | data | crc(LE)."""
        data = data or []
        frame = [0x55, 0x66, 0x01, len(data) & 0xFF, (len(data) >> 8) & 0xFF, 0x00, 0x00, cmd]
        frame.extend(data)
        crc = _calculate_crc16(frame)
        frame.append(crc & 0xFF)
        frame.append((crc >> 8) & 0xFF)
        return frame

    def move(self, yaw: int, pitch: int) -> bool:
        """Move the gimbal. yaw/pitch range roughly -100 to 100."""
        data = [0x55, 0x66, 0x01, 0x02, 0x00, 0x00, 0x00, 0x07]
        data.append(yaw & 0xFF)
        data.append(pitch & 0xFF)
        crc = _calculate_crc16(data)
        data.append(crc & 0xFF)
        data.append((crc >> 8) & 0xFF)
        return self._send(data)

    def zoom(self, direction: int) -> bool:
        """Control zoom: 1 = in, -1 = out, 0 = stop."""
        data = [0x55, 0x66, 0x01, 0x01, 0x00, 0x00, 0x00, 0x05]
        data.append(direction & 0xFF)
        crc = _calculate_crc16(data)
        data.append(crc & 0xFF)
        data.append((crc >> 8) & 0xFF)
        return self._send(data)

    def center(self) -> bool:
        data = [0x55, 0x66, 0x01, 0x01, 0x00, 0x00, 0x00, 0x08, 0x01, 0xd1, 0x12]
        return self._send(data)

    def take_photo(self) -> bool:
        data = [0x55, 0x66, 0x01, 0x01, 0x00, 0x00, 0x00, 0x0c, 0x00, 0x34, 0xce]
        return self._send(data)

    # ---- attitude / zoom read-back -----------------------------------------

    def _request_attitude(self) -> None:
        self._send(self._frame(CMD_ACQUIRE_ATTITUDE))

    def _request_zoom(self) -> None:
        self._send(self._frame(CMD_ACQUIRE_ZOOM))

    def _recv_once(self) -> bytes | None:
        try:
            return self._sock.recv(1024)
        except (socket.timeout, OSError):
            return None

    def _parse_reply(self, buf: bytes) -> None:
        """Parse a SIYI reply frame and update cached state."""
        if len(buf) < 10 or buf[0] != 0x55 or buf[1] != 0x66:
            return
        dlen = buf[3] | (buf[4] << 8)
        cmd = buf[7]
        data = buf[8:8 + dlen]
        if cmd == CMD_ACQUIRE_ATTITUDE and len(data) >= 6:
            # yaw, pitch, roll in 0.1-degree units (int16, little-endian).
            self._yaw = int.from_bytes(data[0:2], "little", signed=True) / 10.0
            self._pitch = int.from_bytes(data[2:4], "little", signed=True) / 10.0
            self._roll = int.from_bytes(data[4:6], "little", signed=True) / 10.0
            self._att_ts = time.time()
        elif cmd == CMD_ACQUIRE_ZOOM and len(data) >= 2:
            # zoom multiple = integer part + decimal part / 10.
            self._zoom = data[0] + data[1] / 10.0
            self._zoom_ts = time.time()

    def _fov_for_zoom(self, zoom: float) -> tuple[float, float]:
        """Derive horizontal/vertical FOV (deg) from the zoom multiple."""
        z = max(self.config.zoom_min, min(self.config.zoom_max, zoom or 1.0))
        fov_h = math.degrees(2 * math.atan(math.tan(math.radians(self.config.fov_h_wide) / 2) / z))
        fov_v = math.degrees(2 * math.atan(math.tan(math.radians(self.config.fov_v_wide) / 2) / z))
        return fov_h, fov_v

    def get_camera_state(self) -> dict:
        """Latest gimbal angles, zoom and derived FOV. Ages are seconds (None if never seen)."""
        fov_h, fov_v = self._fov_for_zoom(self._zoom)
        now = time.time()
        return {
            "yaw": round(self._yaw, 2),
            "pitch": round(self._pitch, 2),
            "roll": round(self._roll, 2),
            "zoom": round(self._zoom, 2),
            "fov_h": round(fov_h, 2),
            "fov_v": round(fov_v, 2),
            "att_age": round(now - self._att_ts, 2) if self._att_ts else None,
            "zoom_age": round(now - self._zoom_ts, 2) if self._zoom_ts else None,
        }

    async def start_poll_loop(self) -> None:
        """Poll gimbal attitude + zoom at config.rate_hz and cache the replies."""
        if not self.config.enabled:
            logger.info("Gimbal disabled — attitude/zoom polling not started")
            return
        self._running = True
        loop = asyncio.get_event_loop()
        interval = 1.0 / max(1, self.config.rate_hz)
        logger.info("Gimbal attitude/zoom polling started (%d Hz)", self.config.rate_hz)
        while self._running:
            try:
                self._request_attitude()
                self._request_zoom()
                # Drain replies for up to one interval without blocking the loop.
                deadline = time.time() + interval
                while time.time() < deadline:
                    data = await loop.run_in_executor(None, self._recv_once)
                    if data is None:
                        break
                    self._parse_reply(data)
            except Exception:
                logger.exception("Error polling gimbal")
            await asyncio.sleep(interval)

    async def stop(self) -> None:
        self._running = False
