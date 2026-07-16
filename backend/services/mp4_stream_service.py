"""Shared fragmented-MP4 video stream service (MSE over WebSocket).

A single always-on GStreamer pipeline pulls the camera once, transcodes to
H.264, and muxes fragmented MP4. Fragments are fanned out to every connected
browser over a plain WebSocket; the browser plays them via Media Source
Extensions. There is no WebRTC / libnice / ICE here — that stack was the source
of the crashes and the camera-reconnect churn.

Design goals:
  * One camera connection for the whole server (never reconnects on frontend
    navigation), fanned out to N viewers.
  * Every emitted fragment is keyframe-aligned (GOP == fragment), so a new
    client can start decoding on the very next fragment.
  * Robust: the pipeline auto-restarts on error/EOS; slow clients get dropped
    fragments rather than stalling everyone.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Optional

from core.config import VideoConfig

logger = logging.getLogger("dronelens.video")

# Keyframe interval / fragment duration. GOP == fragment so every fragment is
# independently decodable (a joining client starts on the next fragment).
_FPS = 30
_FRAGMENT_MS = 500          # ~0.5s fragments -> ~0.5-1s glass-to-glass latency
_IDR_INTERVAL = 15          # frames; 15 @ 30fps == 500ms == one fragment
_SUBSCRIBER_QUEUE_MAX = 40  # ~20s of fragments; slow clients drop oldest


class Mp4StreamService:
    """Owns the shared pipeline and broadcasts fMP4 fragments to subscribers."""

    def __init__(self, config: VideoConfig):
        self.config = config
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        # Each subscriber holds a queue of complete fragments plus a `started`
        # flag: we only begin feeding a client once a keyframe fragment arrives,
        # so the first fragment it decodes is independently decodable.
        self._subscribers: set["_Subscriber"] = set()

        # Cached init segment (ftyp+moov) + derived MSE mime, sent to new clients.
        self._init_segment: Optional[bytes] = None
        self._mime: Optional[str] = None
        self._init_ready = threading.Event()

        # GStreamer / GLib live on their own thread.
        self._Gst: Any = None
        self._GLib: Any = None
        self._pipeline = None
        self._glib_loop = None
        self._thread: Optional[threading.Thread] = None
        self._stopping = False

        # Box-parser state (feeds appsink bytes -> boxes -> fragments).
        self._parse_buf = bytearray()
        self._init_parts: dict[bytes, bytes] = {}
        self._cur_fragment = bytearray()

        self._last_fragment_monotonic = 0.0

    # ---- lifecycle ---------------------------------------------------------

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def start(self) -> None:
        """Start the GStreamer pipeline on a dedicated GLib-loop thread."""
        if not self.config.enabled:
            logger.info("Video disabled in config; stream service not started")
            return
        if self._thread is not None:
            return
        self._stopping = False
        self._thread = threading.Thread(
            target=self._run_glib, name="mp4-stream", daemon=True
        )
        self._thread.start()
        logger.info("Video stream service started (source=%s)", self.config.rtsp_uri)

    def stop(self) -> None:
        self._stopping = True
        if self._pipeline is not None:
            try:
                self._pipeline.set_state(self._Gst.State.NULL)
            except Exception:
                pass
        if self._glib_loop is not None:
            try:
                self._glib_loop.quit()
            except Exception:
                pass

    # ---- subscriber API (called from asyncio/websocket handlers) -----------

    def subscribe(self) -> "_Subscriber":
        sub = _Subscriber()
        self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: "_Subscriber") -> None:
        self._subscribers.discard(sub)

    @property
    def mime(self) -> Optional[str]:
        return self._mime

    @property
    def init_segment(self) -> Optional[bytes]:
        return self._init_segment

    async def wait_for_init(self, timeout: float = 15.0) -> bool:
        """Wait until the init segment (and mime) are available."""
        if self._init_ready.is_set():
            return True
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, self._init_ready.wait, timeout)
        except Exception:
            return False
        return self._init_ready.is_set()

    def status(self) -> dict:
        import time

        alive = self._thread is not None and self._thread.is_alive()
        age = (
            time.monotonic() - self._last_fragment_monotonic
            if self._last_fragment_monotonic
            else None
        )
        streaming = age is not None and age < 3.0
        return {
            "enabled": self.config.enabled,
            "transport": "mse",
            "running": alive,
            "streaming": streaming,
            "mime": self._mime,
            "subscribers": len(self._subscribers),
        }

    # ---- GStreamer thread --------------------------------------------------

    def _build_pipeline_description(self) -> str:
        # decodebin auto-selects the HW decoder for whatever the camera sends
        # (this camera is H.265 despite the "main.264" path name; decodebin
        # handles H.264 too). Two nvvidconv stages bridge to NVMM NV12 which is
        # the only input nvv4l2h264enc accepts.
        uri = _shell_quote(self.config.rtsp_uri)
        bitrate = int(self.config.bitrate)
        return (
            f"rtspsrc location={uri} latency=100 protocols=tcp "
            "! decodebin ! nvvidconv ! video/x-raw,format=I420 "
            "! queue leaky=downstream max-size-buffers=4 "
            "! nvvidconv ! video/x-raw(memory:NVMM),format=NV12 "
            f"! nvv4l2h264enc bitrate={bitrate} preset-level=1 maxperf-enable=1 "
            f"profile=0 insert-sps-pps=1 insert-vui=1 idrinterval={_IDR_INTERVAL} "
            "! h264parse config-interval=-1 "
            "! video/x-h264,stream-format=avc,alignment=au "
            f"! mp4mux fragment-duration={_FRAGMENT_MS} streamable=true "
            "! appsink name=sink emit-signals=true sync=false max-buffers=8 drop=false"
        )

    def _run_glib(self) -> None:
        import gi

        gi.require_version("Gst", "1.0")
        gi.require_version("GLib", "2.0")
        from gi.repository import GLib, Gst  # type: ignore

        self._Gst = Gst
        self._GLib = GLib
        Gst.init(None)

        while not self._stopping:
            self._reset_parser()
            desc = self._build_pipeline_description()
            logger.info("Starting video pipeline")
            try:
                self._pipeline = Gst.parse_launch(desc)
            except Exception:
                logger.exception("Failed to parse video pipeline; retrying in 3s")
                self._sleep_glib(3.0)
                continue

            sink = self._pipeline.get_by_name("sink")
            sink.connect("new-sample", self._on_new_sample)

            bus = self._pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message", self._on_bus_message)

            self._glib_loop = GLib.MainLoop()
            self._pipeline.set_state(Gst.State.PLAYING)
            try:
                self._glib_loop.run()  # blocks until quit() (error/EOS/stop)
            except Exception:
                logger.exception("GLib loop crashed")

            try:
                self._pipeline.set_state(Gst.State.NULL)
            except Exception:
                pass
            self._pipeline = None

            if self._stopping:
                break
            logger.warning("Video pipeline stopped; restarting in 2s")
            self._sleep_glib(2.0)

        logger.info("Video stream thread exiting")

    def _sleep_glib(self, seconds: float) -> None:
        # Simple blocking sleep on the GStreamer thread between restarts.
        import time

        end = time.monotonic() + seconds
        while time.monotonic() < end and not self._stopping:
            time.sleep(0.1)

    def _on_bus_message(self, _bus, message) -> None:
        Gst = self._Gst
        t = message.type
        if t == Gst.MessageType.ERROR:
            err, dbg = message.parse_error()
            logger.error("Pipeline error: %s (%s)", err, dbg)
            if self._glib_loop:
                self._glib_loop.quit()
        elif t == Gst.MessageType.EOS:
            logger.warning("Pipeline reached EOS")
            if self._glib_loop:
                self._glib_loop.quit()

    # ---- appsink -> fMP4 box parser ---------------------------------------

    def _reset_parser(self) -> None:
        self._parse_buf.clear()
        self._init_parts.clear()
        self._cur_fragment.clear()
        # Keep any previously derived init segment/mime; a restart of the same
        # camera/encoder yields an equivalent init segment.

    def _on_new_sample(self, sink):
        Gst = self._Gst
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK
        try:
            self._feed(bytes(mapinfo.data))
        finally:
            buf.unmap(mapinfo)
        return Gst.FlowReturn.OK

    def _feed(self, data: bytes) -> None:
        self._parse_buf.extend(data)
        while True:
            if len(self._parse_buf) < 8:
                return
            size = int.from_bytes(self._parse_buf[0:4], "big")
            box_type = bytes(self._parse_buf[4:8])
            header = 8
            if size == 1:  # 64-bit largesize
                if len(self._parse_buf) < 16:
                    return
                size = int.from_bytes(self._parse_buf[8:16], "big")
                header = 16
            if size < header or len(self._parse_buf) < size:
                return
            box = bytes(self._parse_buf[0:size])
            del self._parse_buf[0:size]
            self._handle_box(box_type, box)

    def _handle_box(self, box_type: bytes, box: bytes) -> None:
        if box_type in (b"ftyp", b"moov"):
            self._init_parts[box_type] = box
            if box_type == b"moov":
                init = self._init_parts.get(b"ftyp", b"") + box
                self._init_segment = init
                self._mime = self._derive_mime(box)
                self._init_ready.set()
                logger.info("Video init segment ready (%s)", self._mime)
        elif box_type in (b"styp", b"moof", b"sidx"):
            self._cur_fragment.extend(box)
        elif box_type == b"mdat":
            self._cur_fragment.extend(box)
            frag = bytes(self._cur_fragment)
            self._cur_fragment.clear()
            self._broadcast(frag, self._fragment_is_keyframe(frag))
        else:
            # Unknown/other top-level box mid-stream: keep it with the fragment.
            if self._init_segment is not None:
                self._cur_fragment.extend(box)

    @staticmethod
    def _derive_mime(moov: bytes) -> str:
        """Compute the MSE codec string from the avcC box inside moov."""
        idx = moov.find(b"avcC")
        if idx != -1 and len(moov) >= idx + 8:
            profile = moov[idx + 5]
            compat = moov[idx + 6]
            level = moov[idx + 7]
            return f'video/mp4; codecs="avc1.{profile:02x}{compat:02x}{level:02x}"'
        # Fallback: H.264 baseline 3.1
        return 'video/mp4; codecs="avc1.42E01F"'

    def _broadcast(self, fragment: bytes, is_keyframe: bool) -> None:
        import time

        self._last_fragment_monotonic = time.monotonic()
        loop = self._loop
        if loop is None or not self._subscribers:
            return
        for sub in list(self._subscribers):
            loop.call_soon_threadsafe(self._enqueue, sub, fragment, is_keyframe)

    @staticmethod
    def _enqueue(sub: "_Subscriber", item: bytes, is_keyframe: bool) -> None:
        # Runs on the asyncio loop thread. Gate on the first keyframe so the
        # client's first decoded fragment is a sync point. Drop oldest for slow
        # clients so one stalled viewer can't back up the broadcaster.
        if not sub.started:
            if not is_keyframe:
                return
            sub.started = True
        q = sub.queue
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
            except Exception:
                pass
            try:
                q.put_nowait(item)
            except Exception:
                pass

    # ---- keyframe detection (fMP4 sync-sample flags) ----------------------

    @staticmethod
    def _find_box(data: bytes, box_type: bytes, start: int = 0, end: Optional[int] = None):
        end = len(data) if end is None else end
        i = start
        while i + 8 <= end:
            size = int.from_bytes(data[i : i + 4], "big")
            if size < 8:
                break
            if data[i + 4 : i + 8] == box_type:
                return i, size
            i += size
        return None, None

    @classmethod
    def _fragment_is_keyframe(cls, frag: bytes) -> bool:
        """True if the fragment's first sample is a sync sample (keyframe)."""
        mi, ms = cls._find_box(frag, b"moof")
        if mi is None:
            return False
        ti, ts = cls._find_box(frag, b"traf", mi + 8, mi + ms)
        if ti is None:
            return False

        default_flags = None
        fi, _ = cls._find_box(frag, b"tfhd", ti + 8, ti + ts)
        if fi is not None:
            p = fi + 8
            flags = int.from_bytes(frag[p + 1 : p + 4], "big")
            p += 4 + 4  # version/flags + track_id
            if flags & 0x1:
                p += 8
            if flags & 0x2:
                p += 4
            if flags & 0x8:
                p += 4
            if flags & 0x10:
                p += 4
            if flags & 0x20:
                default_flags = int.from_bytes(frag[p : p + 4], "big")

        first_flags = None
        ri, _ = cls._find_box(frag, b"trun", ti + 8, ti + ts)
        if ri is not None:
            p = ri + 8
            flags = int.from_bytes(frag[p + 1 : p + 4], "big")
            p += 4 + 4  # version/flags + sample_count
            if flags & 0x1:
                p += 4  # data-offset
            if flags & 0x4:  # first-sample-flags present
                first_flags = int.from_bytes(frag[p : p + 4], "big")
            elif flags & 0x400:  # per-sample flags: read first entry's flags
                q = p
                if flags & 0x100:
                    q += 4
                if flags & 0x200:
                    q += 4
                first_flags = int.from_bytes(frag[q : q + 4], "big")

        flags_used = first_flags if first_flags is not None else default_flags
        if flags_used is None:
            return False
        sample_is_non_sync = (flags_used >> 16) & 0x1
        return sample_is_non_sync == 0


class _Subscriber:
    """One connected viewer: a bounded fragment queue + keyframe-gate flag."""

    __slots__ = ("queue", "started")

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAX)
        self.started = False


def _shell_quote(value: str) -> str:
    import shlex

    return shlex.quote(value)
