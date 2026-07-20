#!/bin/bash
# DroneLens installer for Jetson Orin NX (JetPack / Ubuntu)
set -e

INSTALL_DIR="/opt/dronelens"
CONFIG_DIR="/etc/dronelens"
LOG_DIR="/opt/dronelens/logs"
RECORDINGS_DIR="/opt/dronelens/recordings"
SERVICE_USER="dronelens"

echo "=== DroneLens Installer ==="
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then
  echo "Please run as root: sudo ./install.sh"
  exit 1
fi

# 1. Install system dependencies
echo "[1/7] Installing system dependencies..."
apt-get update -qq
apt-get install -y -qq \
  python3 python3-pip python3-venv python3-gi \
  gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly \
  gstreamer1.0-nice \
  gir1.2-gst-plugins-bad-1.0 \
  nodejs npm

# Jetson-specific GStreamer plugins (if on JetPack, these should already exist)
apt-get install -y -qq \
  gstreamer1.0-plugins-nvarguscamerasrc 2>/dev/null || true

# 2. Create service user
echo "[2/7] Creating service user..."
if ! id "$SERVICE_USER" &>/dev/null; then
  useradd --system --create-home --shell /bin/false "$SERVICE_USER"
  usermod -aG dialout,video "$SERVICE_USER"
fi

# 3. Create directories
echo "[3/7] Creating directories..."
mkdir -p "$INSTALL_DIR" "$INSTALL_DIR/bin" "$CONFIG_DIR" "$LOG_DIR" "$RECORDINGS_DIR"

# 4. Copy application
echo "[4/7] Copying application files..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && cd .. && pwd)"
cp -r "$SCRIPT_DIR/backend" "$INSTALL_DIR/"
cp -r "$SCRIPT_DIR/frontend" "$INSTALL_DIR/"

# 5. Set up Python virtual environment
echo "[5/7] Setting up Python environment..."
cd "$INSTALL_DIR/backend"
python3 -m venv venv
"$INSTALL_DIR/backend/venv/bin/pip" install --quiet -r requirements.tx
# 6. Build frontend
echo "[6/7] Building frontend..."
cd "$INSTALL_DIR/frontend"
npm install --silent
npm run build

# 7. Install config and service
echo "[7/7] Installing config and systemd service..."
if [ ! -f "$CONFIG_DIR/config.yaml" ]; then
  cp "$SCRIPT_DIR/config.example.yaml" "$CONFIG_DIR/config.yaml"
  echo "  Created $CONFIG_DIR/config.yaml — edit this with your settings"
else
  echo "  Config already exists at $CONFIG_DIR/config.yaml — skipping"
fi

cp "$SCRIPT_DIR/deploy/dronelens.service" /etc/systemd/system/

# 7b. MediaMTX RTSP relay (fan-out the single-client SIYI camera to every consumer)
echo "[7b] Installing MediaMTX RTSP relay..."
MEDIAMTX_BIN="$INSTALL_DIR/bin/mediamtx"
if [ ! -x "$MEDIAMTX_BIN" ]; then
  case "$(uname -m)" in
    aarch64|arm64) MMTX_ARCH="arm64" ;;
    x86_64|amd64)  MMTX_ARCH="amd64" ;;
    *) echo "  WARN: unknown arch $(uname -m); skipping MediaMTX download"; MMTX_ARCH="" ;;
  esac
  if [ -n "$MMTX_ARCH" ]; then
    MMTX_TAG="$(curl -fsSL https://api.github.com/repos/bluenviron/mediamtx/releases/latest \
      | grep -oE '"tag_name": *"[^"]+"' | head -1 | cut -d'"' -f4)"
    curl -fsSL -o /tmp/mediamtx.tar.gz \
      "https://github.com/bluenviron/mediamtx/releases/download/${MMTX_TAG}/mediamtx_${MMTX_TAG}_linux_${MMTX_ARCH}.tar.gz"
    tar xzf /tmp/mediamtx.tar.gz -C "$INSTALL_DIR/bin" mediamtx && rm -f /tmp/mediamtx.tar.gz
    echo "  Installed mediamtx ${MMTX_TAG} -> $MEDIAMTX_BIN"
  fi
fi
cp "$SCRIPT_DIR/deploy/mediamtx.yml" "$CONFIG_DIR/mediamtx.yml"
cp "$SCRIPT_DIR/deploy/mediamtx.service" /etc/systemd/system/

# Fix permissions
chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR" "$LOG_DIR" "$RECORDINGS_DIR"
chown -R "$SERVICE_USER:$SERVICE_USER" "$CONFIG_DIR"

# Enable and start services (relay first — dronelens reads from it)
systemctl daemon-reload
systemctl enable mediamtx
systemctl start mediamtx
systemctl enable dronelens
systemctl start dronelens

echo ""
echo "=== DroneLens installed! ==="
echo ""
echo "  Config:  $CONFIG_DIR/config.yaml"
echo "  Logs:    journalctl -u dronelens -f"
echo "  Status:  systemctl status dronelens"
echo ""
echo "  Edit config.yaml to set your serial port and video source,"
echo "  then: sudo systemctl restart dronelens"
echo ""
IP=$(hostname -I | awk '{print $1}')
echo "  Open in browser: http://$IP:8080"
echo ""
