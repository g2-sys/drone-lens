"""Record the SIYI RTSP stream to disk with a per-frame GPS-time sidecar.

The H.264 stream is saved without re-encoding (`rtspsrc ! rtph264depay ! h264parse
! matroskamux ! filesink`). A buffer pad probe writes one row per frame to
``<stem>.frames.csv`` — ``frame_idx, pts_ns, host_time, gps_unix_time`` — so any
frame can be resolved to a GPS/UTC timestamp and joined to the nav CSV.

Frame→GPS time is host-receipt time plus the recorder's host→GPS offset, so it is
accurate to roughly sub-second (RTSP buffering latency), not sub-frame. Relative
frame timing (via PTS) is exact.
"""

from __future__ import annotations

import csv
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.config import VideoConfig

logger = logging.getLogger("dronelens.video_recorder")


class VideoRecorder:
    """Owns a single GStreamer recording pipeline at a time."""

    def __init__(self, config: VideoConfig):
        self.config = config
        self._gst_loaded = False
        self._gst_error = ""
        self.Gst: Any = None

        self._pipeline = None
        self._mux = None
        self._active = False
        self._lock = threading.Lock()
        self._frame_idx = 0
        self._frames_file = None
        self._frames_writer = None
        self._mkv_path: Path | None = None
        # Returns current GPS/UTC unix time for a given host time, or None.
        self._gps_time_fn: Callable[[float], float | None] | None = None

    @property
    def available(self) -> bool:
        try:
            self._load_gst()
        except RuntimeError:
            return False
        return True

    @property
    def is_recording(self) -> bool:
        return self._active

    def _load_gst(self) -> None:
        if self._gst_loaded:
            return
        try:
            import gi  # type: ignore

            gi.require_version("Gst", "1.0")
            from gi.repository import Gst  # type: ignore

            Gst.init(None)
            self.Gst = Gst
            self._gst_loaded = True
            self._gst_error = ""
        except Exception as exc:
            self._gst_error = str(exc)
            raise RuntimeError(f"GStreamer is unavailable: {exc}") from exc

    def start(self, stem: Path, gps_time_fn: Callable[[float], float | None]) -> Path | None:
        """Start recording to ``<stem>.mkv`` (+ ``<stem>.frames.csv``).

        Returns the .mkv path, or None if video recording could not start.
        """
        if self._active:
            logger.warning("Video recorder already running; ignoring start")
            return self._mkv_path
        try:
            self._load_gst()
        except RuntimeError as exc:
            logger.error("Cannot record video: %s", exc)
            return None

        Gst = self.Gst
        self._gps_time_fn = gps_time_fn
        self._frame_idx = 0
        mkv_path = stem.with_suffix(".mkv")
        frames_path = stem.with_suffix(".frames.csv")
        stem.parent.mkdir(parents=True, exist_ok=True)

        # Build the pipeline programmatically so the depay/parse can be chosen from
        # the stream's actual codec (H264 or H265) — the SIYI camera serves H265.
        #   rtspsrc --(pad-added)--> rtph26Xdepay ! h26Xparse ! matroskamux ! filesink
        try:
            self._pipeline = Gst.Pipeline.new("recorder")
            src = Gst.ElementFactory.make("rtspsrc", "src")
            src.set_property("location", self.config.rtsp_uri)
            src.set_property("latency", 120)
            src.set_property("protocols", 0x4)  # GST_RTSP_LOWER_TRANS_TCP
            self._mux = Gst.ElementFactory.make("matroskamux", "mux")
            sink = Gst.ElementFactory.make("filesink", "sink")
            sink.set_property("location", str(mkv_path))
            for el in (src, self._mux, sink):
                self._pipeline.add(el)
            self._mux.link(sink)
            # The video depay/parse are added when rtspsrc exposes its pad.
            src.connect("pad-added", self._on_rtsp_pad)

            self._frames_file = open(frames_path, "w", newline="")
            self._frames_writer = csv.writer(self._frames_file)
            self._frames_writer.writerow(["frame_idx", "pts_ns", "host_time", "gps_unix_time"])

            ret = self._pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Failed to start recording pipeline")
        except Exception:
            logger.exception("Failed to start video recording")
            self._cleanup()
            return None

        self._active = True
        self._mkv_path = mkv_path
        logger.info("Video recording started -> %s", mkv_path)
        return mkv_path

    def _on_rtsp_pad(self, _src, pad):
        """Plug the codec-appropriate depay+parse when rtspsrc exposes its pad."""
        Gst = self.Gst
        caps = pad.get_current_caps() or pad.query_caps(None)
        st = caps.get_structure(0) if caps and caps.get_size() else None
        if st is None or st.get_string("media") != "video":
            return
        enc = (st.get_string("encoding-name") or "").upper()
        codecs = {"H265": ("rtph265depay", "h265parse"), "H264": ("rtph264depay", "h264parse")}
        if enc not in codecs:
            logger.error("Recorder: unsupported RTSP video codec %r", enc)
            return
        depay_name, parse_name = codecs[enc]
        try:
            depay = Gst.ElementFactory.make(depay_name, None)
            parse = Gst.ElementFactory.make(parse_name, None)
            self._pipeline.add(depay)
            self._pipeline.add(parse)
            depay.sync_state_with_parent()
            parse.sync_state_with_parent()
            pad.link(depay.get_static_pad("sink"))
            depay.link(parse)
            parse.link(self._mux)
            # Per-frame timestamps: probe the parsed elementary stream.
            parse.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self._on_buffer, None)
            logger.info("Recorder: recording %s stream", enc)
        except Exception:
            logger.exception("Recorder: failed to link %s pipeline", enc)

    def _on_buffer(self, _pad, info, _user):
        """Pad probe: log each frame's timestamp. Runs in a GStreamer thread."""
        Gst = self.Gst
        with self._lock:
            if not self._active or self._frames_writer is None:
                return Gst.PadProbeReturn.OK
            buf = info.get_buffer()
            pts = buf.pts if buf is not None else Gst.CLOCK_TIME_NONE
            host = time.time()
            gps = None
            if self._gps_time_fn is not None:
                try:
                    gps = self._gps_time_fn(host)
                except Exception:
                    gps = None
            try:
                self._frames_writer.writerow([
                    self._frame_idx,
                    "" if pts == Gst.CLOCK_TIME_NONE else pts,
                    f"{host:.6f}",
                    "" if gps is None else f"{gps:.6f}",
                ])
                self._frame_idx += 1
                if self._frame_idx % 60 == 0:
                    self._frames_file.flush()
            except Exception:
                logger.exception("Error writing frame timestamp")
        return Gst.PadProbeReturn.OK

    def stop(self) -> None:
        """Finalize the recording (send EOS so the MKV is playable). Blocking."""
        if not self._active:
            return
        with self._lock:
            self._active = False
        Gst = self.Gst
        pipeline = self._pipeline
        try:
            if pipeline is not None:
                pipeline.send_event(Gst.Event.new_eos())
                bus = pipeline.get_bus()
                msg = bus.timed_pop_filtered(
                    5 * Gst.SECOND,
                    Gst.MessageType.EOS | Gst.MessageType.ERROR,
                )
                if msg is not None and msg.type == Gst.MessageType.ERROR:
                    err, _dbg = msg.parse_error()
                    logger.error("Recorder video pipeline error: %s", err)
        except Exception:
            logger.exception("Error finalizing video recording")
        finally:
            self._cleanup()
            logger.info("Video recording stopped -> %s (%d frames)", self._mkv_path, self._frame_idx)

    def _cleanup(self) -> None:
        if self._pipeline is not None:
            try:
                self._pipeline.set_state(self.Gst.State.NULL)
            except Exception:
                pass
            self._pipeline = None
            self._mux = None
        if self._frames_file is not None:
            try:
                self._frames_file.flush()
                self._frames_file.close()
            except Exception:
                pass
            self._frames_file = None
            self._frames_writer = None
