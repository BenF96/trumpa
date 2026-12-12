"""
Idle standby timeout.

After the number of minutes set on the Settings page (Session Timeout) with no
touch, mouse or keyboard input, the page goes black and the device's screen is
powered off (app/display_power.py). A tap turns it back on. Standby does NOT
sign the user out; the login stays valid until the user signs out. The idle
timer runs in the browser (app/static/js/main.js).
"""
from flask_login import current_user

from app.models import Setting

SETTING_KEY = 'session_timeout_minutes'
DEFAULT_MINUTES = 5
# 0 = never go into standby
TIMEOUT_CHOICES = (0, 5, 10, 15, 30, 60, 120, 240, 480)


def timeout_minutes():
    """The configured idle-to-standby timeout in minutes (0 = never)."""
    try:
        minutes = int(Setting.get_val(SETTING_KEY, str(DEFAULT_MINUTES)))
    except (TypeError, ValueError):
        return DEFAULT_MINUTES
    return minutes if minutes in TIMEOUT_CHOICES else DEFAULT_MINUTES


def describe(minutes):
    if not minutes:
        return 'Never'
    if minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{minutes} minutes"


def init_app(app):
    from flask import jsonify, request
    from app import display_power as screen

    def display_power(state):
        # Only the kiosk browser on the device itself switches its screen;
        # an idle phone or laptop must not turn it off.
        if not screen.is_local_request(request.remote_addr):
            return jsonify({'success': True, 'applied': False})
        return jsonify({'success': True, 'applied': screen.set_display_power(state == 'on')})
    app.add_url_rule('/api/display/<any(on, off):state>', 'display_power', display_power, methods=['POST'])

    @app.context_processor
    def inject_session_timeout():
        try:
            return {'session_timeout_minutes': timeout_minutes() if current_user.is_authenticated else 0}
        except Exception:
            return {'session_timeout_minutes': 0}
