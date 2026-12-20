#!/bin/bash
# Ensure server is reachable before opening window
until curl -s http://127.0.0.1:5000 > /dev/null; do
    sleep 1
done

# TRUMPA runs in its own Chromium profile, kept between launches. The login
# session cookie lasts only while the window is open, so closing TRUMPA logs
# you out - unless "Keep me signed in" was ticked, whose cookie is saved.
PROFILE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/trumpa-app"
mkdir -p "$PROFILE_DIR"

# If no TRUMPA window is open, drop session cookies a crashed or killed window
# may have left on disk, so they can't sign anyone back in. (Chromium keeps a
# SingletonLock link "host-pid" while it runs.)
lock=$(readlink "$PROFILE_DIR/SingletonLock" 2>/dev/null)
if [ -z "$lock" ] || ! kill -0 "${lock##*-}" 2>/dev/null; then
    for db in "$PROFILE_DIR"/Default/Cookies "$PROFILE_DIR"/Default/Network/Cookies; do
        [ -f "$db" ] || continue
        python3 -c 'import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("DELETE FROM cookies WHERE is_persistent = 0"); c.commit()' "$db" 2>/dev/null
    done
fi

# Launch in dedicated native application window (no URL bar, no tabs).
# A separate profile runs its own Chromium, which exits when the window closes
# (--disable-background-mode: nothing keeps running in the background).
# No fixed --window-size: maximized always fits the display (e.g. 1024x600).
# --password-store=basic: don't use the desktop keyring, which stays locked
# after autologin and would pop up an "Unlock Keyring" prompt over TRUMPA.
chromium --app=http://127.0.0.1:5000 \
    --user-data-dir="$PROFILE_DIR" \
    --start-maximized \
    --password-store=basic \
    --disable-background-mode \
    --no-first-run \
    --no-default-browser-check
