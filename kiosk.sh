#!/bin/bash
# ==============================================================================
# TRUMPA - Kiosk Mode Auto-Launcher for Raspberry Pi 5
# ==============================================================================

# Disable screen blanking / power saving (X11 / Wayland compatibility)
xset s off 2>/dev/null || true
xset -dpms 2>/dev/null || true
xset s noblank 2>/dev/null || true

# Wait until the backend server (http://127.0.0.1:5000) is ready
echo "Waiting for TRUMPA web service on http://127.0.0.1:5000..."
until curl -s http://127.0.0.1:5000 > /dev/null; do
    sleep 2
done

# Hide mouse cursor if unclutter is installed
unclutter -idle 0.5 -root &>/dev/null &

# Determine chromium binary name (chromium-browser or chromium)
CHROMIUM_CMD="chromium-browser"
if ! command -v chromium-browser &> /dev/null; then
    CHROMIUM_CMD="chromium"
fi

# Launch Chromium in Kiosk Mode
# Use a dedicated profile so the kiosk always opens its own fullscreen window
# instead of becoming a tab in an already-running normal Chromium session.
KIOSK_PROFILE="$HOME/.config/trumpa-kiosk"
mkdir -p "$KIOSK_PROFILE"

$CHROMIUM_CMD \
    --kiosk \
    --user-data-dir="$KIOSK_PROFILE" \
    --noerrdialogs \
    --disable-infobars \
    --no-first-run \
    --disk-cache-dir=/dev/null \
    --check-for-update-interval=31536000 \
    --touch-events=enabled \
    --autoplay-policy=no-user-gesture-required \
    http://127.0.0.1:5000
