#!/bin/bash
# Ensure server is reachable before opening window
until curl -s http://127.0.0.1:5000 > /dev/null; do
    sleep 1
done

# Launch in dedicated native application window (no URL bar, no tabs).
# No fixed --window-size: Chromium would remember it and reopen the window
# larger than small screens (e.g. 1024x600); maximized always fits the display.
chromium --app=http://127.0.0.1:5000 --start-maximized
