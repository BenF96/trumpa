#!/bin/bash
# ==============================================================================
# TRUMPA - Desktop App & Application Menu Setup for Raspberry Pi
# Creates clickable desktop shortcuts and application menu entries.
# ==============================================================================

set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_HOME=$(eval echo "~$USER")
DESKTOP_DIR="$USER_HOME/Desktop"
MENU_DIR="$USER_HOME/.local/share/applications"

echo "=========================================================="
echo " Setting up TRUMPA Native Desktop Application Shortcut    "
echo "=========================================================="

# Determine browser command
CHROMIUM_CMD="chromium-browser"
if ! command -v chromium-browser &> /dev/null; then
    CHROMIUM_CMD="chromium"
fi

# Create launcher script if not present
cat <<EOF > "$APP_DIR/launch_app.sh"
#!/bin/bash
# Ensure server is reachable before opening window
until curl -s http://127.0.0.1:5000 > /dev/null; do
    sleep 1
done

# Launch in dedicated native application window (no URL bar, no tabs)
$CHROMIUM_CMD --app=http://127.0.0.1:5000 --window-size=1280,800 --start-maximized
EOF

chmod +x "$APP_DIR/launch_app.sh"

# Desktop Entry Content
DESKTOP_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=TRUMPA PA System
GenericName=Public Announcement System
Comment=Manage and play automated public announcements and sequences
Exec=$APP_DIR/launch_app.sh
Icon=audio-speakers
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

echo "=========================================================="
echo "[✔] TRUMPA is now installed as an app on your Raspberry Pi!"
echo "    - You can launch it directly from your Desktop"
echo "    - Or find it in the Raspberry Pi Application Menu"
echo "=========================================================="
