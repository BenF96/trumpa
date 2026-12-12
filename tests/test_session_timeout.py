import time

import pytest

from app import session_timeout
from app.models import db, Setting


def _set_timeout(app, minutes):
    with app.app_context():
        Setting.set_val(session_timeout.SETTING_KEY, str(minutes))
        db.session.commit()


def test_default_standby_timeout_is_5_minutes(app):
    with app.app_context():
        assert session_timeout.timeout_minutes() == 5


def test_settings_page_saves_timeout(auth_client, app):
    page = auth_client.get('/settings')
    assert b'Session Timeout' in page.data
    assert b'Screen off after 5 minutes of inactivity' in page.data
    auth_client.post('/settings', data={'session_timeout_minutes': '15'}, follow_redirects=True)
    with app.app_context():
        assert session_timeout.timeout_minutes() == 15
    # Values outside the list are not saved
    auth_client.post('/settings', data={'session_timeout_minutes': '7'}, follow_redirects=True)
    with app.app_context():
        assert session_timeout.timeout_minutes() == 15


def test_pages_include_standby_screen_and_timeout(auth_client, app):
    _set_timeout(app, 10)
    page = auth_client.get('/announcements')
    assert b'id="standby-overlay"' in page.data
    assert b'TRUMPA_SESSION_TIMEOUT_MINUTES = 10;' in page.data


def test_login_page_has_no_standby_screen(client):
    page = client.get('/login')
    assert b'id="standby-overlay"' not in page.data


@pytest.mark.parametrize('minutes', [5, 10, 480])
def test_idle_time_does_not_log_the_user_out(auth_client, app, monkeypatch, minutes):
    """The timeout only puts the screen into standby; the login stays valid."""
    _set_timeout(app, minutes)
    assert auth_client.get('/announcements').status_code == 200
    real_time = time.time
    monkeypatch.setattr(time, 'time', lambda: real_time() + (minutes + 60) * 60)
    assert auth_client.get('/announcements').status_code == 200
    assert auth_client.get('/api/player/status').status_code == 200


def test_display_power_from_the_pi_itself(auth_client, monkeypatch):
    calls = []
    monkeypatch.setattr('app.display_power.set_display_power', lambda on: calls.append(on) or True)
    local = {'REMOTE_ADDR': '127.0.0.1'}
    assert auth_client.post('/api/display/off', environ_base=local).get_json()['applied'] is True
    assert auth_client.post('/api/display/on', environ_base=local).get_json()['applied'] is True
    assert calls == [False, True]


def test_display_power_ignored_from_other_devices(client, monkeypatch):
    calls = []
    monkeypatch.setattr('app.display_power.set_display_power', lambda on: calls.append(on) or True)
    client.environ_base['REMOTE_ADDR'] = '10.195.68.50'   # e.g. a phone on the hotspot
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    res = client.post('/api/display/off')
    assert res.status_code == 200 and res.get_json()['applied'] is False
    assert calls == []


def test_display_power_requires_login(client):
    assert client.post('/api/display/off', environ_base={'REMOTE_ADDR': '127.0.0.1'}).status_code == 401


def test_display_power_rejects_unknown_state(auth_client):
    assert auth_client.post('/api/display/dim', environ_base={'REMOTE_ADDR': '127.0.0.1'}).status_code == 404
