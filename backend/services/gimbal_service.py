"""UDP control for a SIYI ZR30-protocol gimbal."""

from __future__ import annotations

import asyncio
import logging
import socket
import struct

from core.config import GimbalConfig

logger = logging.getLogger("dronelens.gimbal")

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
        # Bounded so the executor-thread recvfrom returns periodically and the
        # receive loop stays cancellable. Also bounds send.
        self._sock.settimeout(1.0)
        self._endpoint = (config.ip, config.port)

        # Latest gimbal attitude in degrees relative to center = (0, 0), parsed
        # from SIYI 0x0D frames. None until the first valid frame arrives.
        self._latest_attitude: dict[str, float] | None = None
        self._running = False
        self._recv_task: asyncio.Task | None = None
        self._poll_task: asyncio.Task | None = None
        # Diagnostics: count parsed attitude frames; log the first RX/parse once.
        self._frames_seen = 0
        self._logged_rx = False

    def _send(self, command: list[int]) -> bool:
        try:
            self._sock.sendto(bytes(command), self._endpoint)
            return True
        except OSError as exc:
            logger.error("Failed to send gimbal command: %s", exc)
            return False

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

    # ------------------------------------------------------------------ #
    # Absolute-angle control + attitude readback (SIYI 0x0E / 0x0D / 0x25)
    # ------------------------------------------------------------------ #

    # SIYI attitude-stream frequency codes (Hz -> code) for cmd 0x25.
    _STREAM_FREQ = ((2, 1), (4, 2), (5, 3), (10, 4), (20, 5), (50, 6), (100, 7))

    def _send_frame(self, cmd: int, data: list[int]) -> bool:
        """Build and send a SIYI frame: 55 66 01 LEN(2) SEQ(2) CMD DATA CRC(2)."""
        n = len(data)
        frame = [0x55, 0x66, 0x01, n & 0xFF, (n >> 8) & 0xFF, 0x00, 0x00, cmd]
        frame += data
        crc = _calculate_crc16(frame)
        frame.append(crc & 0xFF)
        frame.append((crc >> 8) & 0xFF)
        return self._send(frame)

    def set_angle(self, yaw_deg: float, pitch_deg: float) -> bool:
        """Set an absolute gimbal angle (SIYI cmd 0x0E). Units: degrees.

        yaw is clamped to +/-135, pitch to -90..+25 (SIYI ZR30 limits); values
        are transmitted as int16 in 0.1-degree units.
        """
        yaw = max(-135.0, min(135.0, yaw_deg))
        pitch = max(-90.0, min(25.0, pitch_deg))
        payload = struct.pack("<hh", int(round(yaw * 10)), int(round(pitch * 10)))
        return self._send_frame(0x0E, list(payload))

    def look_down(self) -> bool:
        """Snap the gimbal straight down (nadir), keeping the current yaw."""
        # _latest_attitude yaw is app-convention (positive-right); convert back
        # to the gimbal's native sign for the set-angle command.
        yaw = -self._latest_attitude["yaw"] if self._latest_attitude else 0.0
        return self.set_angle(yaw, -90.0)

    def get_attitude(self) -> dict | None:
        """Latest {yaw, pitch, roll} in degrees, or None if not yet received."""
        return dict(self._latest_attitude) if self._latest_attitude else None

    @property
    def frames_seen(self) -> int:
        """Number of attitude frames parsed since start (diagnostics)."""
        return self._frames_seen

    def _request_attitude_stream(self) -> None:
        """Ask the gimbal to auto-send attitude (cmd 0x25) near config.rate_hz."""
        rate = self.config.rate_hz or 10
        code = 4  # default 10 Hz
        for hz, c in self._STREAM_FREQ:
            if hz <= rate:
                code = c
        self._send_frame(0x25, [0x01, code])

    async def start(self) -> None:
        """Begin receiving SIYI frames and polling the gimbal for attitude."""
        if self._running:
            return
        self._running = True
        # Also request the auto-stream (harmless if unsupported); the poll loop
        # below is the reliable path.
        try:
            self._request_attitude_stream()
        except Exception:
            logger.exception("Failed to request gimbal attitude stream")
        self._recv_task = asyncio.create_task(self._receive_loop())
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info(
            "Gimbal service started: polling %s:%d for attitude at %d Hz",
            self.config.ip, self.config.port, self.config.rate_hz or 10,
        )

    async def stop(self) -> None:
        self._running = False
        for task in (self._recv_task, self._poll_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._recv_task = None
        self._poll_task = None

    async def _poll_loop(self) -> None:
        """Actively request gimbal attitude (cmd 0x0D) at ~config.rate_hz.

        SIYI replies to each request with a 0x0D attitude frame, parsed by the
        receive loop. This is more reliable than depending on the auto-stream.
        """
        interval = 1.0 / max(1, self.config.rate_hz or 10)
        while self._running:
            try:
                self._send_frame(0x0D, [])
            except Exception:
                logger.exception("Gimbal attitude poll failed")
            await asyncio.sleep(interval)

    async def _receive_loop(self) -> None:
        """Drain inbound SIYI datagrams and parse attitude frames."""
        loop = asyncio.get_event_loop()
        while self._running:
            try:
                data = await loop.run_in_executor(None, self._recv_once)
                if data:
                    if not self._logged_rx:
                        self._logged_rx = True
                        logger.info(
                            "Gimbal: first UDP RX (%d bytes): %s", len(data), data.hex()
                        )
                    self._parse_frame(data)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in gimbal receive loop")
                await asyncio.sleep(0.2)

    def _recv_once(self) -> bytes | None:
        try:
            data, _ = self._sock.recvfrom(1024)
            return data
        except (socket.timeout, OSError):
            return None

    def _parse_frame(self, data: bytes) -> None:
        """Validate a SIYI frame and, if it is attitude (0x0D), store it.

        Tolerant of malformed/partial datagrams — silently ignores anything that
        does not checksum as a complete frame.
        """
        if len(data) < 10 or data[0] != 0x55 or data[1] != 0x66:
            logger.debug("Gimbal: dropped non-SIYI datagram: %s", data.hex())
            return
        length = data[3] | (data[4] << 8)
        end = 8 + length
        if len(data) < end + 2:
            logger.debug("Gimbal: dropped truncated frame: %s", data.hex())
            return
        crc = _calculate_crc16(list(data[:end]))
        if crc != (data[end] | (data[end + 1] << 8)):
            logger.debug("Gimbal: dropped bad-CRC frame: %s", data.hex())
            return
        cmd = data[7]
        payload = data[8:end]
        if cmd == 0x0D and len(payload) >= 6:
            yaw, pitch, roll = struct.unpack("<hhh", payload[:6])
            # SIYI reports yaw negative-to-the-right; flip so the app convention
            # is positive-to-the-right.
            self._latest_attitude = {
                "yaw": -yaw / 10.0,
                "pitch": pitch / 10.0,
                "roll": roll / 10.0,
            }
            self._frames_seen += 1
            if self._frames_seen == 1:
                logger.info(
                    "Gimbal attitude active: yaw=%.1f pitch=%.1f roll=%.1f",
                    -yaw / 10.0, pitch / 10.0, roll / 10.0,
                )
        else:
            logger.debug("Gimbal: frame cmd=0x%02x len=%d (not attitude)", cmd, len(payload))
