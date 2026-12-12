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
# Installed as a named theme icon ("trumpa") rather than a file path: the
# desktop caches icons by path, so a changed logo at the same path kept
# showing the old picture.
ICON="trumpa"
ICON_DIR="$USER_HOME/.local/share/icons/hicolor"
# Wayland app ID Chromium gives the window opened by launch_app.sh
# (--app=http://127.0.0.1:5000, profile "Default"); the taskbar uses it to
# find the window's icon.
WINDOW_APP_ID="chrome-127.0.0.1__-Default"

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

mkdir -p "$ICON_DIR/512x512/apps"
cp "$APP_DIR/app/static/img/trumpa-logo.png" "$ICON_DIR/512x512/apps/trumpa.png"
if [ ! -f "$ICON_DIR/index.theme" ] && [ -f /usr/share/icons/hicolor/index.theme ]; then
    cp /usr/share/icons/hicolor/index.theme "$ICON_DIR/"
fi
gtk-update-icon-cache -f -t "$ICON_DIR" >/dev/null 2>&1 || true

# Desktop Entry Content
DESKTOP_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
GenericName=Public Announcement System
Comment=Manage and play automated public announcements and sequences
Exec=$APP_DIR/launch_app.sh
Icon=$ICON
Terminal=false
Categories=AudioVideo;Audio;Utility;
StartupNotify=true
StartupWMClass=$WINDOW_APP_ID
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

# Taskbar icon: the panel looks up "<window app ID>.desktop" for an open
# window's icon. Hidden from the menu so TRUMPA isn't listed twice.
echo "[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
Exec=$APP_DIR/launch_app.sh
Icon=$ICON
Terminal=false
NoDisplay=true
StartupWMClass=$WINDOW_APP_ID" > "$MENU_DIR/$WINDOW_APP_ID.desktop"
echo "[✔] Taskbar shows the TRUMPA icon for the app window"

# 3. Open automatically when the desktop starts (after boot / autologin)
mkdir -p "$AUTOSTART_DIR"
AUTOSTART_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
Comment=Open the TRUMPA app window (maximized) when the desktop starts
Exec=$APP_DIR/launch_app.sh
Icon=$ICON
Terminal=false
X-GNOME-Autostart-enabled=true"
echo "$AUTOSTART_CONTENT" > "$AUTOSTART_DIR/trumpa-app.desktop"
echo "[✔] Opens automatically at startup: $AUTOSTART_DIR/trumpa-app.desktop"

# Make the desktop pick up the (possibly changed) icon now
pcmanfm --reconfigure >/dev/null 2>&1 || true

echo "=========================================================="
echo "[✔] TRUMPA is now installed as an app on your Raspberry Pi!"
echo "    - You can launch it directly from your Desktop"
echo "    - Or find it in the Raspberry Pi Application Menu"
echo "    - It opens by itself when the desktop starts"
echo "      (to stop that: rm $AUTOSTART_DIR/trumpa-app.desktop)"
echo "=========================================================="
