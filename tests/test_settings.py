import os
import pytest
from app.models import Setting, Log


def test_settings_index_route(auth_client):
    response = auth_client.get('/settings')
    assert response.status_code == 200
    assert b'Settings' in response.data
    assert b'System Configuration' in response.data
    assert b'System Maintenance & Database Backup' not in response.data


def test_settings_update_post(auth_client, app):
    response = auth_client.post('/settings', data={
        'default_volume': '90',
        'audio_output': 'PA Speaker Hardware',
        'audio_input': '0',
        'timezone': 'Asia/Manila'
    })
    assert response.status_code == 302

    with app.app_context():
        assert Setting.get_val('default_volume') == '90'
        assert Setting.get_val('audio_output') == 'PA Speaker Hardware'


def test_settings_backup_removed(auth_client):
    response = auth_client.get('/settings/backup')
    assert response.status_code == 404


def test_settings_update_hardware_input(auth_client, app):
    hw_dev = 'alsa_input.usb-audio-device-00.mono-fallback'
    response = auth_client.post('/settings', data={
        'default_volume': '85',
        'audio_output': 'Built-in Audio Digital Stereo (HDMI)',
        'audio_input': hw_dev,
        'timezone': 'Asia/Manila',
        'chime_enabled': 'on',
        'chime_file': 'ring_notification.mp3'
    })
    assert response.status_code == 302

    with app.app_context():
        assert Setting.get_val('audio_input') == hw_dev
        assert Setting.get_val('audio_output') == 'Built-in Audio Digital Stereo (HDMI)'



def test_system_logs_cannot_be_cleared(auth_client, app):
    from app.models import db, Log
    with app.app_context():
        db.session.add(Log(event_type='System', description='Keep this log entry'))
        db.session.commit()
    page = auth_client.get('/logs')
    assert page.status_code == 200
    assert b'Clear Logs' not in page.data
    assert auth_client.post('/logs/clear').status_code in (404, 405)
    with app.app_context():
        assert Log.query.filter_by(description='Keep this log entry').count() == 1


def test_settings_shows_pc_access_address(auth_client, monkeypatch):
    import socket
    from collections import namedtuple
    Addr = namedtuple('Addr', 'family address netmask broadcast ptp')
    Stat = namedtuple('Stat', 'isup duplex speed mtu flags')
    fake_addrs = {
        'lo': [Addr(socket.AF_INET, '127.0.0.1', None, None, None)],
        'wlan0': [Addr(socket.AF_INET, '10.195.68.185', None, None, None)],
        'docker0': [Addr(socket.AF_INET, '172.17.0.1', None, None, None)],
        'eth0': [Addr(socket.AF_INET, '169.254.3.3', None, None, None)],
    }
    fake_stats = {n: Stat(True, 0, 0, 1500, '') for n in fake_addrs}
    monkeypatch.setattr('app.network_info.psutil.net_if_addrs', lambda: fake_addrs)
    monkeypatch.setattr('app.network_info.psutil.net_if_stats', lambda: fake_stats)
    monkeypatch.setenv('PORT', '5000')
    page = auth_client.get('/settings').get_data(as_text=True)
    assert 'Open TRUMPA on a PC or Phone' in page
    assert 'http://10.195.68.185:5000' in page
    # QR code for phones: generated offline from the bundled library
    assert 'data-qr-url="http://10.195.68.185:5000"' in page
    assert 'vendor/qrcode-generator/qrcode.js' in page
    assert 'Wi-Fi' in page
    for hidden in ('127.0.0.1', '172.17.0.1', '169.254.3.3'):
        assert f'http://{hidden}' not in page


def test_settings_explains_when_not_on_a_network(auth_client, monkeypatch):
    monkeypatch.setattr('app.network_info.psutil.net_if_addrs', lambda: {})
    monkeypatch.setattr('app.network_info.psutil.net_if_stats', lambda: {})
    page = auth_client.get('/settings').get_data(as_text=True)
    assert 'not connected to a network' in page
