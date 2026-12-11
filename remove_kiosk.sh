#!/bin/bash
# ==============================================================================
# TRUMPA - Remove / Disable Kiosk Mode Script for Raspberry Pi 5
# ==============================================================================

set -e

echo "=========================================================="
echo " TRUMPA - Remove / Disable Kiosk Mode                     "
echo "=========================================================="

REAL_USER=${SUDO_USER:-$USER}
USER_HOME=$(eval echo "~$REAL_USER")
AUTOSTART_DIR="$USER_HOME/.config/autostart"
DESKTOP_DIR="$USER_HOME/Desktop"
MENU_DIR="$USER_HOME/.local/share/applications"

REMOVED_COUNT=0

# 1. Remove from Autostart
if [ -f "$AUTOSTART_DIR/trumpa-kiosk.desktop" ]; then
    rm -f "$AUTOSTART_DIR/trumpa-kiosk.desktop"
    echo "[✔] Removed autostart entry: $AUTOSTART_DIR/trumpa-kiosk.desktop"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
else
    echo "[i] No autostart kiosk entry found in $AUTOSTART_DIR"
fi

# 2. Remove from Desktop
if [ -f "$DESKTOP_DIR/TRUMPA-Kiosk.desktop" ]; then
    rm -f "$DESKTOP_DIR/TRUMPA-Kiosk.desktop"
    echo "[✔] Removed Desktop shortcut: $DESKTOP_DIR/TRUMPA-Kiosk.desktop"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
fi

if [ -f "$DESKTOP_DIR/trumpa-kiosk.desktop" ]; then
    rm -f "$DESKTOP_DIR/trumpa-kiosk.desktop"
    echo "[✔] Removed Desktop shortcut: $DESKTOP_DIR/trumpa-kiosk.desktop"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
fi

# 3. Remove from Application Menu
if [ -f "$MENU_DIR/trumpa-kiosk.desktop" ]; then
    rm -f "$MENU_DIR/trumpa-kiosk.desktop"
    echo "[✔] Removed Application Menu entry: $MENU_DIR/trumpa-kiosk.desktop"
    REMOVED_COUNT=$((REMOVED_COUNT + 1))
else
    echo "[i] No Application Menu kiosk entry found in $MENU_DIR"
fi

# 4. Stop any currently running Chromium kiosk instances if active
if pgrep -f "chromium.*--kiosk" > /dev/null 2>&1; then
    echo "[+] Stopping running Chromium kiosk processes..."
    pkill -f "chromium.*--kiosk" || true
    echo "[✔] Active Chromium kiosk instances closed."
fi

# 5. Stop unclutter if running
if pgrep unclutter > /dev/null 2>&1; then
    pkill unclutter || true
fi

echo "=========================================================="
if [ $REMOVED_COUNT -gt 0 ]; then
    echo "[✔] Kiosk mode successfully removed ($REMOVED_COUNT items deleted)."
else
    echo "[✔] No kiosk entries needed removal (system is already clean)."
fi
echo "    - Auto-start in kiosk mode is disabled."
echo "    - Desktop and application menu kiosk shortcuts removed."
echo "    - TRUMPA background service (trumpa.service) remains active."
echo "    - You can still access TRUMPA via browser or Desktop App."
echo "=========================================================="
