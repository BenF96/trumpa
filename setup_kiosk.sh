#!/bin/bash
# ==============================================================================
# TRUMPA - Kiosk Setup Script for Raspberry Pi 5 (Raspberry Pi OS Bookworm)
# ==============================================================================

set -e

echo "=========================================================="
echo " TRUMPA - Auto-Start Kiosk Dashboard Setup for RPi 5    "
echo "=========================================================="

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_HOME=$(eval echo "~$USER")
AUTOSTART_DIR="$USER_HOME/.config/autostart"
DESKTOP_DIR="$USER_HOME/Desktop"
MENU_DIR="$USER_HOME/.local/share/applications"

# 1. Install helper utilities if missing
echo "[+] Checking helper utilities (curl, unclutter, chromium)..."
MISSING_PKGS=()
command -v curl >/dev/null 2>&1 || MISSING_PKGS+=("curl")
command -v unclutter >/dev/null 2>&1 || MISSING_PKGS+=("unclutter")
if ! command -v chromium-browser >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
    MISSING_PKGS+=("chromium-browser")
fi

if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
    echo "[+] Installing missing utilities: ${MISSING_PKGS[*]}..."
    sudo apt-get update -y
    sudo apt-get install -y "${MISSING_PKGS[@]}" || true
else
    echo "[✔] All required utilities (curl, unclutter, chromium) are already installed."
fi

# 2. Make kiosk.sh executable
chmod +x "$APP_DIR/kiosk.sh"

# 3. Prepare directories
mkdir -p "$AUTOSTART_DIR"
mkdir -p "$MENU_DIR"
if [ -d "$DESKTOP_DIR" ]; then
    mkdir -p "$DESKTOP_DIR"
fi

# 4. Prepare Desktop Entry content
DESKTOP_ENTRY="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA Kiosk Dashboard
GenericName=PA System Kiosk Mode
Comment=Launch TRUMPA Main Dashboard in Fullscreen Kiosk Mode
Exec=$APP_DIR/kiosk.sh
Icon=video-display
Terminal=false
Categories=AudioVideo;Audio;Utility;
StartupNotify=true
X-GNOME-Autostart-enabled=true"

# 5. Install to Autostart (starts upon system boot/login)
echo "$DESKTOP_ENTRY" > "$AUTOSTART_DIR/trumpa-kiosk.desktop"
chmod +x "$AUTOSTART_DIR/trumpa-kiosk.desktop"
echo "[✔] Kiosk Auto-Start configured: $AUTOSTART_DIR/trumpa-kiosk.desktop"

# 6. Install to Desktop (clickable icon)
if [ -d "$DESKTOP_DIR" ]; then
    echo "$DESKTOP_ENTRY" > "$DESKTOP_DIR/TRUMPA-Kiosk.desktop"
    chmod +x "$DESKTOP_DIR/TRUMPA-Kiosk.desktop"
    echo "[✔] Clickable Desktop Icon created: $DESKTOP_DIR/TRUMPA-Kiosk.desktop"
fi

# 7. Install to Application Menu (Sound & Video / Utilities)
echo "$DESKTOP_ENTRY" > "$MENU_DIR/trumpa-kiosk.desktop"
chmod +x "$MENU_DIR/trumpa-kiosk.desktop"
echo "[✔] Added to Application Menu: $MENU_DIR/trumpa-kiosk.desktop"

echo "=========================================================="
echo "[✔] Kiosk configuration completed successfully!"
echo "    - Auto-starts in Fullscreen Kiosk mode on boot"
echo "    - Clickable 'TRUMPA Kiosk Dashboard' icon on Desktop"
echo "    - Available in Raspberry Pi Application Menu"
echo "    - To disable/remove kiosk mode later, run: ./remove_kiosk.sh"
echo "[i] Next step: Ensure Desktop Auto-Login is enabled in raspi-config:"
echo "    sudo raspi-config -> System Options -> Boot / Auto Login -> Desktop Autologin"
echo "=========================================================="
