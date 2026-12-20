import time

import pytest

from app import session_timeout
from app.models import db, Log, Setting


@pytest.fixture
def clock(monkeypatch):
    """Controllable clock for the idle timer."""
    now = {'t': time.time()}
    monkeypatch.setattr(session_timeout.time, 'time', lambda: now['t'])

    def advance(minutes):
        now['t'] += minutes * 60
    return advance


def _set_timeout(app, minutes):
    with app.app_context():
        Setting.set_val(session_timeout.SETTING_KEY, str(minutes))
        db.session.commit()


def test_default_timeout_is_30_minutes(app):
    with app.app_context():
        assert session_timeout.timeout_minutes() == 30


def test_settings_page_saves_timeout(auth_client, app):
    page = auth_client.get('/settings')
    assert b'Session Timeout' in page.data
    auth_client.post('/settings', data={'session_timeout_minutes': '15'}, follow_redirects=True)
    with app.app_context():
        assert session_timeout.timeout_minutes() == 15
    # Values outside the list are not saved
    auth_client.post('/settings', data={'session_timeout_minutes': '7'}, follow_redirects=True)
    with app.app_context():
        assert session_timeout.timeout_minutes() == 15


def test_idle_user_is_logged_out(auth_client, app, clock):
    _set_timeout(app, 10)
    assert auth_client.get('/announcements').status_code == 200
    clock(11)
    res = auth_client.get('/schedules', follow_redirects=True)
    assert b'logged out after 10 minutes of inactivity' in res.data
    assert auth_client.get('/schedules').status_code == 302   # must log in again
    with app.app_context():
        assert Log.query.filter(Log.description.like('%logged out automatically%')).count() == 1


def test_activity_keeps_session_alive(auth_client, app, clock):
    _set_timeout(app, 10)
    for _ in range(4):
        clock(8)
        assert auth_client.get('/announcements').status_code == 200


def test_background_polling_does_not_count_as_activity(auth_client, app, clock):
    _set_timeout(app, 10)
    auth_client.get('/announcements')
    clock(4)
    assert auth_client.get('/api/player/status').status_code == 200
    clock(4)
    assert auth_client.get('/api/player/status').status_code == 200
    clock(4)   # 12 minutes since the user last did anything
    res = auth_client.get('/api/player/status')
    assert res.status_code == 401
    assert res.get_json()['session_expired'] is True


def test_keepalive_ping_counts_as_activity(auth_client, app, clock):
    _set_timeout(app, 10)
    auth_client.get('/announcements')
    for _ in range(3):
        clock(8)
        assert auth_client.post('/api/session/ping').status_code == 200
    assert auth_client.get('/announcements').status_code == 200


@pytest.mark.parametrize('minutes, idle', [(0, 60 * 24), (480, 470)])
def test_long_timeouts_are_not_cut_short(auth_client, app, clock, monkeypatch, minutes, idle):
    # The session cookie's own age check uses the real clock too
    import itsdangerous.timed
    monkeypatch.setattr(itsdangerous.timed.time, 'time', session_timeout.time.time)
    _set_timeout(app, minutes)
    auth_client.get('/announcements')
    clock(idle)
    assert auth_client.get('/announcements').status_code == 200


def test_new_login_starts_a_fresh_idle_clock(client, app, clock):
    _set_timeout(app, 10)
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    client.get('/announcements')
    clock(11)
    client.get('/announcements')                       # times out
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    assert client.get('/announcements').status_code == 200


def test_login_without_remember_ends_on_server_restart(auth_client, monkeypatch):
    assert auth_client.get('/settings').status_code == 200
    monkeypatch.setattr(session_timeout, 'BOOT_ID', 'restarted')
    resp = auth_client.get('/settings')
    assert resp.status_code == 302
    assert '/login' in resp.headers['Location']
    assert auth_client.get('/settings').status_code == 302


def test_remembered_login_survives_server_restart(client, monkeypatch):
    client.post('/login', data={'username': 'admin', 'password': 'admin123', 'remember': 'on'})
    assert client.get('/settings').status_code == 200
    monkeypatch.setattr(session_timeout, 'BOOT_ID', 'restarted')
    assert client.get('/settings').status_code == 200
