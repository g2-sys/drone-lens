"""Application configuration loaded from YAML file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


def _find_config_path() -> Path:
    """Search for config.yaml in standard locations."""
    candidates = [
        Path(os.environ.get("DRONELENS_CONFIG", "")),
        Path.cwd() / "config.yaml",
        Path.cwd().parent / "config.yaml",
        Path("/etc/dronelens/config.yaml"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError(
        "config.yaml not found. Copy config.example.yaml to config.yaml and edit it."
    )


@dataclass
class MAVLinkConfig:
    connection: str = "/dev/ttyTHS1"
    baud: int = 921600
    source_system: int = 255
    source_component: int = 190


@dataclass
class VideoConfig:
    enabled: bool = True
    source_type: str = "rtsp"  # "rtsp", "csi", "usb", "webrtc"
    rtsp_uri: str = "rtsp://127.0.0.1:8554/cam"
    csi_sensor_id: int = 0
    csi_width: int = 1280
    csi_height: int = 720
    csi_framerate: int = 30
    usb_device: str = "/dev/video0"
    webrtc_url: str = "http://127.0.0.1:8889"
    encoder: str = "nvv4l2h264enc"
    bitrate: int = 2_000_000


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8080


@dataclass
class MapConfig:
    offline_tiles: str = "/opt/dronelens/tiles/satellite.mbtiles"
    default_lat: float = 32.0
    default_lng: float = 34.8
    default_zoom: int = 15


@dataclass
class TelemetryConfig:
    push_rate_hz: int = 10


@dataclass
class ChannelMap:
    left_x: int = 4   # Yaw
    left_y: int = 3   # Throttle
    right_x: int = 1  # Roll
    right_y: int = 2  # Pitch


@dataclass
class JoystickConfig:
    enabled: bool = True
    rate_hz: int = 20
    channel_map: ChannelMap = field(default_factory=ChannelMap)


@dataclass
class LogsConfig:
    storage_path: str = "/opt/dronelens/logs"


@dataclass
class GimbalConfig:
    enabled: bool = True
    ip: str = "192.168.2.40"
    port: int = 37260
    rate_hz: int = 10


@dataclass
class AppConfig:
    mavlink: MAVLinkConfig = field(default_factory=MAVLinkConfig)
    video: VideoConfig = field(default_factory=VideoConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    map: MapConfig = field(default_factory=MapConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    joystick: JoystickConfig = field(default_factory=JoystickConfig)
    logs: LogsConfig = field(default_factory=LogsConfig)
    gimbal: GimbalConfig = field(default_factory=GimbalConfig)


def _dict_to_dataclass(cls, data: dict):
    """Recursively convert a dict to a dataclass, ignoring unknown keys."""
    if not data:
        return cls()
    fieldnames = {f.name for f in cls.__dataclass_fields__.values()}
    filtered = {}
    for k, v in data.items():
        if k not in fieldnames:
            continue
        f = cls.__dataclass_fields__[k]
        # If the field type is itself a dataclass, recurse
        if hasattr(f.type, "__dataclass_fields__") if isinstance(f.type, type) else False:
            filtered[k] = _dict_to_dataclass(f.type, v or {})
        elif isinstance(v, dict) and f.default_factory is not None:
            # Handle nested dataclass inside field(default_factory=...)
            inner_cls = type(f.default_factory())
            if hasattr(inner_cls, "__dataclass_fields__"):
                filtered[k] = _dict_to_dataclass(inner_cls, v)
            else:
                filtered[k] = v
        else:
            filtered[k] = v
    return cls(**filtered)


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from YAML file."""
    global _config_path
    if path is None:
        path = _find_config_path()
    _config_path = path

    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    return _dict_to_dataclass(AppConfig, raw)


# Module-level singleton, initialized on first import or explicitly
_config: AppConfig | None = None
_config_path: Path | None = None


def get_config_path() -> Path | None:
    """Return the filesystem path config was loaded from (None if not yet loaded)."""
    return _config_path


def get_config() -> AppConfig:
    """Get the global config singleton."""
    global _config
    if _config is None:
        _config = load_config()
    return _config


def init_config(path: Path | None = None) -> AppConfig:
    """Initialize (or re-initialize) the global config."""
    global _config
    _config = load_config(path)
    return _config
