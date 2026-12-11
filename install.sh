#!/bin/bash
# ==============================================================================
# TRUMPA - Offline Public Announcement System Installer for Raspberry Pi 5
# ==============================================================================

set -e

echo "=========================================================="
echo " TRUMPA - Offline Public Announcement Management System   "
echo " Installation & Boot Automation Setup for Raspberry Pi 5 "
echo "=========================================================="

# Check root/sudo
if [ "$EUID" -ne 0 ]; then
  echo "[!] Please run installer as root or with sudo: sudo ./install.sh"
  exit 1
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REAL_USER=${SUDO_USER:-$USER}

echo "[+] Updating Linux package repositories..."
apt-get update -y

echo "[+] Installing hardware audio dependencies and Python runtime..."
apt-get install -y python3 python3-pip python3-venv portaudio19-dev alsa-utils ffmpeg libsdl2-mixer-2.0-0

echo "[+] Installing offline Text-to-Speech engines..."
# eSpeak NG is the always-available offline fallback (tiny, no voice models needed).
apt-get install -y espeak-ng
# Pico TTS is optional and not packaged on every Raspberry Pi OS release.
apt-get install -y libttspico-utils || echo "[i] Pico TTS unavailable in apt - skipping (optional)."

echo "[+] Creating required storage directories..."
mkdir -p "$APP_DIR/audio/uploads"
mkdir -p "$APP_DIR/audio/recordings"
mkdir -p "$APP_DIR/audio/generated"
mkdir -p "$APP_DIR/audio/notifications"
mkdir -p "$APP_DIR/voices"
mkdir -p "$APP_DIR/logs"
mkdir -p "$APP_DIR/backups"
mkdir -p "$APP_DIR/database"

chown -R $REAL_USER:$REAL_USER "$APP_DIR"

echo "[+] Setting up Python virtual environment..."
if [ ! -d "$APP_DIR/venv" ]; then
  sudo -u $REAL_USER python3 -m venv "$APP_DIR/venv"
fi

echo "[+] Installing Python dependencies..."
sudo -u $REAL_USER "$APP_DIR/venv/bin/pip" install --upgrade pip
sudo -u $REAL_USER "$APP_DIR/venv/bin/pip" install -r "$APP_DIR/requirements.txt"

echo "[+] Installing Piper TTS standalone binary (Linux aarch64 / Raspberry Pi 5)..."
# Downloads the pre-compiled piper binary from GitHub releases (no pip package required).
# TRUMPA falls back to eSpeak NG automatically if the download fails.
if sudo -u $REAL_USER "$APP_DIR/venv/bin/python" "$APP_DIR/install_piper_binary.py"; then
  echo "[✔] Piper TTS binary installed."
  if ! ls "$APP_DIR"/voices/*.onnx >/dev/null 2>&1; then
    echo "[i] No Piper voice model found in $APP_DIR/voices/."
    echo "[i] Run the following to download a default voice model:"
    echo "[i]   python $APP_DIR/download_voices.py"
    echo "[i] Or copy a voice model (both files) manually into $APP_DIR/voices/:"
    echo "[i]   en_US-amy-medium.onnx  and  en_US-amy-medium.onnx.json"
    echo "[i] Models are available at: https://huggingface.co/rhasspy/piper-voices"
  fi
else
  echo "[i] Piper binary download failed - TRUMPA will use eSpeak NG offline instead."
fi

echo "[+] Installing Systemd Auto-Start Boot Service..."
REAL_UID=$(id -u "$REAL_USER")
cat <<EOF > /etc/systemd/system/trumpa.service
[Unit]
Description=TRUMPA Offline Public Announcement Management System
After=network.target sound.target pipewire.service pipewire-pulse.service

[Service]
Type=simple
User=$REAL_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/run.py
Restart=always
RestartSec=5
Environment=PORT=5000
Environment=HOST=0.0.0.0
Environment=XDG_RUNTIME_DIR=/run/user/$REAL_UID
Environment=PULSE_SERVER=unix:/run/user/$REAL_UID/pulse/native

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable trumpa.service
systemctl restart trumpa.service

# Setup Desktop shortcut and Application Menu entry
if [ -f "$APP_DIR/setup_desktop_app.sh" ]; then
  chmod +x "$APP_DIR/setup_desktop_app.sh"
  sudo -u $REAL_USER "$APP_DIR/setup_desktop_app.sh" || true
fi

echo "=========================================================="
echo "[✔] Installation Complete!"
echo "[✔] TRUMPA service is running & configured to auto-start on Raspberry Pi boot."
echo "[✔] Desktop & App Menu icon created: Click 'TRUMPA PA System' to open."
echo "[✔] Web Dashboard accessible at: http://$(hostname -I | awk '{print $1}'):5000"
echo "=========================================================="
