"""
Idle session timeout.

After the number of minutes set on the Settings page with no user activity,
the signed-in user is logged out. Background polling (player status, system
stats, recorder level, sequence status) does not count as activity, so a page
left open is still logged out. The browser sends a keep-alive ping while the
user is typing or clicking on a page that makes no other requests.

A sign-in without "Keep me signed in" also ends when the server restarts
(e.g. the Pi reboots), even if the browser kept its session cookie.
"""
import secrets
import time

from flask import current_app, flash, jsonify, redirect, request, session, url_for
from flask_login import current_user, logout_user

from app.models import Log, Setting, db

SETTING_KEY = 'session_timeout_minutes'
DEFAULT_MINUTES = 30
# 0 = never log out
TIMEOUT_CHOICES = (0, 5, 10, 15, 30, 60, 120, 240, 480)

# Requests made by pages on their own, not by the user
BACKGROUND_PATHS = (
    '/api/player/status',
    '/api/recorder/status',
    '/api/sequences/status',
    '/stats/system',
)
PING_PATH = '/api/session/ping'

_ACTIVITY_KEY = '_last_activity'
_BOOT_KEY = '_boot_id'
# New on every server start, so sessions from before a restart can be told apart
BOOT_ID = secrets.token_hex(8)


def timeout_minutes():
    """The configured idle timeout in minutes (0 = never)."""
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


def check_idle_timeout():
    """before_request hook: log out an idle user, otherwise record user activity."""
    if not current_user.is_authenticated:
        return None

    if session.get(_BOOT_KEY) != BOOT_ID:
        if request.cookies.get(current_app.config.get('REMEMBER_COOKIE_NAME', 'remember_token')):
            # "Keep me signed in" was ticked: carry the login into this server run
            session[_BOOT_KEY] = BOOT_ID
        else:
            logout_user()
            session.pop(_ACTIVITY_KEY, None)
            session.pop(_BOOT_KEY, None)
            if request.path.startswith('/api/') or request.path in BACKGROUND_PATHS:
                return jsonify({'error': 'Session expired', 'session_expired': True}), 401
            return redirect(url_for('auth.login', next=request.path if request.method == 'GET' else None))

    minutes = timeout_minutes()
    now = time.time()
    last = session.get(_ACTIVITY_KEY)

    if minutes and last is not None and now - last > minutes * 60:
        username = current_user.username
        logout_user()
        session.pop(_ACTIVITY_KEY, None)
        db.session.add(Log(event_type='System', description=(
            f"User '{username}' was logged out automatically after {describe(minutes)} of inactivity.")))
        db.session.commit()
        if request.path.startswith('/api/') or request.path in BACKGROUND_PATHS:
            return jsonify({'error': 'Session expired', 'session_expired': True}), 401
        flash(f"You were logged out after {describe(minutes)} of inactivity. Please log in again.", 'warning')
        return redirect(url_for('auth.login', next=request.path if request.method == 'GET' else None))

    if last is None or request.path not in BACKGROUND_PATHS:
        session[_ACTIVITY_KEY] = now
    return None


def mark_activity():
    """Starts the idle clock afresh (on login, so an old timestamp can't expire a new session)."""
    session[_ACTIVITY_KEY] = time.time()
    session[_BOOT_KEY] = BOOT_ID


def init_app(app):
    app.before_request(check_idle_timeout)

    def session_ping():
        # Reaching here means check_idle_timeout already recorded the activity.
        return jsonify({'success': True})
    app.add_url_rule(PING_PATH, 'session_ping', session_ping, methods=['POST'])

    @app.context_processor
    def inject_session_timeout():
        try:
            return {'session_timeout_minutes': timeout_minutes() if current_user.is_authenticated else 0}
        except Exception:
            return {'session_timeout_minutes': 0}
