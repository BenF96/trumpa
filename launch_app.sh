#!/bin/bash
# Ensure server is reachable before opening window
until curl -s http://127.0.0.1:5000 > /dev/null; do
    sleep 1
done

# Launch in dedicated native application window (no URL bar, no tabs)
chromium --app=http://127.0.0.1:5000 --window-size=1280,800 --start-maximized
