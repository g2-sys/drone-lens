"""Video streaming service using GStreamer WebRTC when available."""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from core.config import VideoConfig, get_config_path

logger = logging.getLogger("dronelens.video")

_VALID_SOURCE_TYPES = ("rtsp", "csi", "usb")


class VideoUnavailableError(RuntimeError):
    """Raised when video streaming cannot be started."""


@dataclass
class VideoHealth:
    enabled: bool
    source_type: str
    gst_available: bool
    active_sessions: int
    status: str
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "source_type": self.source_type,
            "gst_available": self.gst_available,
            "active_sessions": self.active_sessions,
            "status": self.status,
            "detail": self.detail,
        }


class VideoService:
    """Build and manage per-client WebRTC video pipelines."""

    def __init__(self, config: VideoConfig):
        self.config = config
        self._gst_loaded = False
        self._gst_error = ""
        self._active_sessions = 0
        # Cached result of the out-of-process GPU/NVENC health probe. None = not
        # probed yet; True = healthy (skip further probes); False = re-probe next time.
        self._encoder_ok: bool | None = None
        self.Gst: Any = None
        self.GstWebRTC: Any = None
        self.GstSdp: Any = None

        cfg_path = get_config_path()
        self._state_path = (cfg_path.parent if cfg_path else Path.cwd()) / "video_source.json"
        self._load_persisted_source()

    def current_source(self) -> dict:
        """Return the editable source fields (raw, un-redacted) for the Settings UI."""
        return {
            "source_type": self.config.source_type,
            "rtsp_uri": self.config.rtsp_uri,
            "csi_sensor_id": self.config.csi_sensor_id,
            "usb_device": self.config.usb_device,
        }

    def set_source(self, source_type: str, uri: str) -> dict:
        """Switch the active video source and persist it for next boot.

        Mutates self.config; the next WebRTC connection builds its pipeline from it.
        Raises ValueError on invalid input.
        """
        source_type = (source_type or "").strip().lower()
        if source_type not in _VALID_SOURCE_TYPES:
            raise ValueError(
                f"Unsupported source_type '{source_type}'. Must be one of {_VALID_SOURCE_TYPES}."
            )
        uri = (uri or "").strip()
        if source_type == "rtsp":
            if not uri:
                raise ValueError("RTSP source requires a non-empty URI.")
            self.config.rtsp_uri = uri
        elif source_type == "usb":
            if not uri:
                raise ValueError("USB source requires a non-empty device path.")
            self.config.usb_device = uri
        elif source_type == "csi":
            try:
                self.config.csi_sensor_id = int(uri)
            except (TypeError, ValueError):
                raise ValueError("CSI source requires an integer sensor id (e.g. 0).")

        self.config.source_type = source_type
        self._persist_source()
        logger.info("Video source switched to %s (%s)", source_type, uri)
        return self.current_source()

    def _load_persisted_source(self) -> None:
        """Overlay the last-selected source (if any) onto config at startup."""
        if not self._state_path.exists():
            return
        try:
            data = json.loads(self._state_path.read_text())
        except Exception as exc:
            logger.warning("Could not read %s: %s", self._state_path, exc)
            return
        st = str(data.get("source_type", "")).lower()
        if st in _VALID_SOURCE_TYPES:
            self.config.source_type = st
        if isinstance(data.get("rtsp_uri"), str) and data["rtsp_uri"]:
            self.config.rtsp_uri = data["rtsp_uri"]
        if isinstance(data.get("usb_device"), str) and data["usb_device"]:
            self.config.usb_device = data["usb_device"]
        try:
            self.config.csi_sensor_id = int(data["csi_sensor_id"])
        except (KeyError, TypeError, ValueError):
            pass
        logger.info("Restored persisted video source: %s", self.config.source_type)

    def _persist_source(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(json.dumps(self.current_source(), indent=2))
        except Exception as exc:
            logger.error("Failed to persist video source to %s: %s", self._state_path, exc)

    @property
    def gst_available(self) -> bool:
        try:
            self._load_gst()
        except VideoUnavailableError:
            return False
        return True

    @property
    def active_sessions(self) -> int:
        return self._active_sessions

    def get_stream_info(self) -> dict:
        """Return non-sensitive stream details for the UI."""
        info = {
            "enabled": self.config.enabled,
            "source_type": self.config.source_type,
            "webrtc_endpoint": "/ws/video",
            "gst_available": self.gst_available,
            "active_sessions": self.active_sessions,
        }
        if self.config.source_type == "webrtc":
            info["external_url"] = self.config.webrtc_url
        else:
            info["pipeline"] = self.build_pipeline_description(redact=True)
            info["bitrate"] = self.config.bitrate
            info["encoder"] = self.config.encoder
        if self._gst_error:
            info["gst_error"] = self._gst_error
        return info

    def health_check(self) -> VideoHealth:
        if not self.config.enabled:
            return VideoHealth(False, self.config.source_type, False, 0, "disabled")
        if self.config.source_type == "webrtc":
            return VideoHealth(
                True,
                "webrtc",
                self.gst_available,
                self.active_sessions,
                "external",
                self.config.webrtc_url,
            )
        if not self.gst_available:
            return VideoHealth(
                True,
                self.config.source_type,
                False,
                self.active_sessions,
                "unavailable",
                self._gst_error,
            )
        status = "streaming" if self.active_sessions else "ready"
        return VideoHealth(True, self.config.source_type, True, self.active_sessions, status)

    def build_pipeline_description(self, redact: bool = False) -> str:
        """Build a launch string that ends in a named webrtcbin element."""
        source = self._source_pipeline(redact=redact)
        encoder = self._encoder_pipeline()
        return (
            f"webrtcbin name=webrtc bundle-policy=max-bundle "
            "stun-server=stun://stun.l.google.com:19302 "
            f"{source} ! queue leaky=downstream max-size-buffers=2 "
            f"! {encoder} "
            "! video/x-h264,profile=baseline,stream-format=byte-stream "
            "! h264parse config-interval=1 "
            "! video/x-h264,stream-format=avc,alignment=au,profile=baseline "
            "! rtph264pay config-interval=-1 aggregate-mode=zero-latency mtu=1200 pt=96 "
            "! application/x-rtp,media=video,encoding-name=H264,payload=96 "
            "! queue ! webrtc."
        )

    async def handle_signaling(self, websocket: WebSocket) -> None:
        """Handle one browser WebRTC signaling session."""
        if not self.config.enabled:
            await websocket.send_json({"type": "error", "detail": "Video is disabled"})
            return
        if self.config.source_type == "webrtc":
            await websocket.send_json(
                {
                    "type": "external",
                    "url": self.config.webrtc_url,
                    "detail": "External WebRTC source is configured",
                }
            )
            return

        self._load_gst()

        # Pre-flight the GPU elements in a throwaway subprocess. If the Jetson's
        # NVENC/GPU stack is down, those elements segfault or hang at init — a
        # native crash we cannot catch in-process. Probing out-of-process lets
        # that crash die with the subprocess instead of taking the backend
        # (telemetry + gimbal) down with it.
        loop = asyncio.get_running_loop()
        if not await loop.run_in_executor(None, self._probe_gpu):
            logger.warning("Video refused: GPU/NVENC pre-flight probe failed")
            await websocket.send_json(
                {
                    "type": "error",
                    "detail": "Video unavailable: GPU/NVENC not initialized (a reboot may be required)",
                }
            )
            return

        session = _GstWebRTCSession(self, websocket, loop)
        self._active_sessions += 1
        try:
            await session.run()
        finally:
            self._active_sessions = max(0, self._active_sessions - 1)

    def _source_pipeline(self, redact: bool = False) -> str:
        source_type = self.config.source_type.lower()
        if source_type == "rtsp":
            uri = "<rtsp_uri>" if redact else self.config.rtsp_uri
            return (
                f"rtspsrc location={_gst_value(uri)} latency=120 protocols=tcp "
                "! decodebin ! nvvidconv "
                "! video/x-raw,format=I420"
            )
        if source_type == "csi":
            return (
                f"nvarguscamerasrc sensor-id={self.config.csi_sensor_id} "
                f"! video/x-raw(memory:NVMM),width={self.config.csi_width},"
                f"height={self.config.csi_height},framerate={self.config.csi_framerate}/1 "
                "! nvvidconv ! video/x-raw,format=I420"
            )
        if source_type == "usb":
            device = self.config.usb_device
            return (
                f"v4l2src device={_gst_value(device)} "
                "! videoconvert ! video/x-raw,format=I420"
            )
        raise VideoUnavailableError(f"Unsupported video source type: {self.config.source_type}")

    def _encoder_pipeline(self) -> str:
        bitrate_kbps = max(1, self.config.bitrate // 1000)
        if self.config.encoder == "nvv4l2h264enc":
            return (
                "nvvidconv ! video/x-raw(memory:NVMM),format=NV12 "
                f"! nvv4l2h264enc bitrate={self.config.bitrate} "
                "maxperf-enable=1 profile=0 insert-sps-pps=1 insert-vui=1 idrinterval=30"
            )
        return (
            f"x264enc tune=zerolatency speed-preset=ultrafast bitrate={bitrate_kbps} "
            "key-int-max=30 byte-stream=true"
        )

    def _uses_gpu(self) -> bool:
        """Whether the active pipeline uses Jetson nv* (GPU) elements."""
        st = self.config.source_type.lower()
        return self.config.encoder == "nvv4l2h264enc" or st in ("rtsp", "csi")

    def _probe_gpu(self) -> bool:
        """Health-check the GPU elements in a short-lived subprocess.

        `nvvidconv`/`nvv4l2h264enc` segfault or hang at init when the Jetson
        GPU/NVENC stack is unavailable — a native crash Python can't catch.
        Running them in a throwaway process contains that crash: the subprocess
        dies, the backend survives. Cached once healthy.
        """
        if self._encoder_ok:
            return True
        if not self._uses_gpu():
            self._encoder_ok = True
            return True
        gstlaunch = shutil.which("gst-launch-1.0")
        if not gstlaunch:
            return True  # can't probe — don't block the in-process attempt
        cmd = [gstlaunch, "-q", "videotestsrc", "num-buffers=2", "!", "nvvidconv"]
        if self.config.encoder == "nvv4l2h264enc":
            cmd += ["!", "video/x-raw(memory:NVMM),format=NV12", "!", "nvv4l2h264enc"]
        else:
            cmd += ["!", "video/x-raw,format=I420"]
        cmd += ["!", "fakesink"]
        try:
            result = subprocess.run(
                cmd, timeout=8, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            ok = result.returncode == 0
        except subprocess.TimeoutExpired:
            logger.warning("GPU probe timed out — treating NVENC as unavailable")
            ok = False
        except Exception:
            logger.exception("GPU probe failed to run")
            ok = False
        if ok:
            self._encoder_ok = True
        return ok

    def _load_gst(self) -> None:
        if self._gst_loaded:
            return
        try:
            import gi  # type: ignore

            gi.require_version("Gst", "1.0")
            gi.require_version("GstWebRTC", "1.0")
            gi.require_version("GstSdp", "1.0")
            from gi.repository import Gst, GstSdp, GstWebRTC  # type: ignore

            Gst.init(None)
            self.Gst = Gst
            self.GstWebRTC = GstWebRTC
            self.GstSdp = GstSdp
            self._gst_loaded = True
            self._gst_error = ""
        except Exception as exc:
            self._gst_error = str(exc)
            raise VideoUnavailableError(f"GStreamer WebRTC is unavailable: {exc}") from exc


class _GstWebRTCSession:
    """Server-initiates-offer WebRTC session (webrtcbin creates the offer,
    the browser answers). Mirrors the proven working pattern from the
    ZR30 gimbal controller's video server."""

    def __init__(self, service: VideoService, websocket: WebSocket, loop: asyncio.AbstractEventLoop):
        self.service = service
        self.websocket = websocket
        self.loop = loop
        self.pipeline = None
        self.webrtc = None
        self._offer_in_flight = False

    async def run(self) -> None:
        try:
            await self._start()
            while True:
                message = await self.websocket.receive_json()
                msg_type = message.get("type")
                if msg_type == "answer":
                    self._handle_answer(message.get("sdp", ""))
                elif msg_type == "ice":
                    self._handle_ice(message.get("candidate") or {})
        finally:
            self.close()

    async def _start(self) -> None:
        Gst = self.service.Gst
        try:
            self.pipeline = Gst.parse_launch(self.service.build_pipeline_description())
            self.webrtc = self.pipeline.get_by_name("webrtc")
            if self.webrtc is None:
                raise VideoUnavailableError("webrtcbin element was not created")

            self.webrtc.connect("on-negotiation-needed", self._on_negotiation_needed)
            self.webrtc.connect("on-ice-candidate", self._on_ice_candidate)

            ret = self.pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                raise VideoUnavailableError("Failed to start video pipeline")

            # Fallback: on-negotiation-needed may not fire for a webrtcbin pad
            # that was statically linked at parse time, so trigger it manually
            # if it hasn't already happened.
            await asyncio.sleep(0.5)
            if not self._offer_in_flight:
                self._create_offer()
        except Exception as exc:
            logger.exception("Failed to start video pipeline")
            await self.websocket.send_json({"type": "error", "detail": str(exc)})
            self.close()

    def _on_negotiation_needed(self, _webrtc) -> None:
        self._create_offer()

    def _create_offer(self) -> None:
        if self.webrtc is None or self._offer_in_flight:
            return
        self._offer_in_flight = True
        promise = self.service.Gst.Promise.new_with_change_func(
            self._on_offer_created,
            None,
            None,
        )
        self.webrtc.emit("create-offer", None, promise)

    def _on_offer_created(self, promise, _user_data, _unused) -> None:
        if self.webrtc is None:
            return
        promise.wait()
        reply = promise.get_reply()
        offer = reply.get_value("offer") if reply is not None else None
        if offer is None:
            logger.error("webrtcbin failed to create an offer")
            return

        local_promise = self.service.Gst.Promise.new()
        self.webrtc.emit("set-local-description", offer, local_promise)
        local_promise.interrupt()

        asyncio.run_coroutine_threadsafe(
            self.websocket.send_json({"type": "offer", "sdp": offer.sdp.as_text()}),
            self.loop,
        )

    def _handle_answer(self, sdp: str) -> None:
        if self.webrtc is None or not sdp:
            return
        GstWebRTC = self.service.GstWebRTC
        GstSdp = self.service.GstSdp

        result, sdp_message = GstSdp.SDPMessage.new_from_text(sdp)
        if result != GstSdp.SDPResult.OK:
            logger.error("Invalid SDP answer from client")
            return

        answer = GstWebRTC.WebRTCSessionDescription.new(
            GstWebRTC.WebRTCSDPType.ANSWER,
            sdp_message,
        )
        promise = self.service.Gst.Promise.new()
        self.webrtc.emit("set-remote-description", answer, promise)
        promise.interrupt()
        self._offer_in_flight = False

    def _handle_ice(self, candidate: dict) -> None:
        if self.webrtc is None:
            return
        text = candidate.get("candidate")
        mline = candidate.get("sdpMLineIndex", 0)
        if text:
            self.webrtc.emit("add-ice-candidate", int(mline), text)

    def _on_ice_candidate(self, _webrtc, mline_index: int, candidate: str) -> None:
        asyncio.run_coroutine_threadsafe(
            self.websocket.send_json(
                {
                    "type": "ice",
                    "candidate": {
                        "candidate": candidate,
                        "sdpMLineIndex": mline_index,
                    },
                }
            ),
            self.loop,
        )

    def close(self) -> None:
        if self.pipeline is not None:
            self.pipeline.set_state(self.service.Gst.State.NULL)
            self.pipeline = None
            self.webrtc = None


def _gst_value(value: str) -> str:
    return shlex.quote(value)
