#!/bin/bash
# ==============================================================================
# TRUMPA - Desktop App & Application Menu Setup for Raspberry Pi
# Creates clickable desktop shortcuts, application menu entries, and opens the
# TRUMPA app window automatically when the desktop starts.
# ==============================================================================

set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_HOME=$(eval echo "~$USER")
DESKTOP_DIR="$USER_HOME/Desktop"
MENU_DIR="$USER_HOME/.local/share/applications"
AUTOSTART_DIR="$USER_HOME/.config/autostart"

echo "=========================================================="
echo " Setting up TRUMPA Native Desktop Application Shortcut    "
echo "=========================================================="

# launch_app.sh is part of the repository (it opens the window maximized and
# without the desktop keyring); never regenerate it here, just make it runnable.
if [ ! -f "$APP_DIR/launch_app.sh" ]; then
    echo "[x] $APP_DIR/launch_app.sh is missing - restore it from git first."
    exit 1
fi
chmod +x "$APP_DIR/launch_app.sh"

# Desktop Entry Content
DESKTOP_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
GenericName=Public Announcement System
Comment=Manage and play automated public announcements and sequences
Exec=$APP_DIR/launch_app.sh
Icon=$APP_DIR/app/static/img/trumpa-logo.png
Terminal=false
Categories=AudioVideo;Audio;Utility;
StartupNotify=true
"

# 1. Install to Desktop
if [ -d "$DESKTOP_DIR" ]; then
    echo "$DESKTOP_CONTENT" > "$DESKTOP_DIR/Trumpa.desktop"
    chmod +x "$DESKTOP_DIR/Trumpa.desktop"
    echo "[✔] Created Desktop Shortcut: $DESKTOP_DIR/Trumpa.desktop"
fi

# 2. Install to Application Menu
mkdir -p "$MENU_DIR"
echo "$DESKTOP_CONTENT" > "$MENU_DIR/Trumpa.desktop"
chmod +x "$MENU_DIR/Trumpa.desktop"
echo "[✔] Added to Raspberry Pi Application Menu (Sound & Video / Utilities)"

# 3. Open automatically when the desktop starts (after boot / autologin)
mkdir -p "$AUTOSTART_DIR"
AUTOSTART_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
Comment=Open the TRUMPA app window (maximized) when the desktop starts
Exec=$APP_DIR/launch_app.sh
Icon=$APP_DIR/app/static/img/trumpa-logo.png
Terminal=false
X-GNOME-Autostart-enabled=true"
echo "$AUTOSTART_CONTENT" > "$AUTOSTART_DIR/trumpa-app.desktop"
echo "[✔] Opens automatically at startup: $AUTOSTART_DIR/trumpa-app.desktop"

echo "=========================================================="
echo "[✔] TRUMPA is now installed as an app on your Raspberry Pi!"
echo "    - You can launch it directly from your Desktop"
echo "    - Or find it in the Raspberry Pi Application Menu"
echo "    - It opens by itself when the desktop starts"
echo "      (to stop that: rm $AUTOSTART_DIR/trumpa-app.desktop)"
echo "=========================================================="
