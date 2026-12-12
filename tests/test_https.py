import json
import os
import shutil
import socket
import ssl
import urllib.request

import pytest

from app import https_server

needs_openssl = pytest.mark.skipif(shutil.which('openssl') is None, reason='openssl not installed')


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def test_https_port_from_env(monkeypatch):
    monkeypatch.delenv('HTTPS_PORT', raising=False)
    assert https_server.https_port_from_env() == 5443
    monkeypatch.setenv('HTTPS_PORT', '0')
    assert https_server.https_port_from_env() == 0
    monkeypatch.setenv('HTTPS_PORT', '8443')
    assert https_server.https_port_from_env() == 8443


def test_subject_alt_names_include_device_ips():
    san = https_server._subject_alt_names(['10.195.68.185', 'not-an-ip'])
    assert 'IP:10.195.68.185' in san and 'IP:127.0.0.1' in san and 'not-an-ip' not in san


@needs_openssl
def test_ensure_certificate_creates_once(tmp_path):
    cert, key = str(tmp_path / 'c.pem'), str(tmp_path / 'k.pem')
    assert https_server.ensure_certificate(['10.195.68.185'], cert, key)
    first = open(cert, 'rb').read()
    assert b'BEGIN CERTIFICATE' in first
    assert https_server.ensure_certificate(['10.0.0.9'], cert, key)   # kept, not regenerated
    assert open(cert, 'rb').read() == first


@needs_openssl
def test_https_server_serves_the_app(app, tmp_path, monkeypatch):
    pytest.importorskip('cheroot')
    monkeypatch.setattr(https_server, 'CERT_FILE', str(tmp_path / 'c.pem'))
    monkeypatch.setattr(https_server, 'KEY_FILE', str(tmp_path / 'k.pem'))
    port = _free_port()
    server = https_server.start_https_server(app, host='127.0.0.1', port=port)
    assert server is not None
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE        # self-signed, as on the device
        with urllib.request.urlopen(f'https://127.0.0.1:{port}/api/health', context=ctx, timeout=10) as r:
            assert r.status == 200
            assert json.loads(r.read())['status'] == 'healthy'
    finally:
        server.stop()


def test_start_https_server_off_when_port_zero(app):
    assert https_server.start_https_server(app, port=0) is None


def test_settings_qr_uses_https_when_enabled(auth_client, app, monkeypatch):
    import socket as s
    from collections import namedtuple
    Addr = namedtuple('Addr', 'family address netmask broadcast ptp')
    Stat = namedtuple('Stat', 'isup duplex speed mtu flags')
    monkeypatch.setattr('app.network_info.psutil.net_if_addrs',
                        lambda: {'wlan0': [Addr(s.AF_INET, '10.195.68.185', None, None, None)]})
    monkeypatch.setattr('app.network_info.psutil.net_if_stats', lambda: {'wlan0': Stat(True, 0, 0, 1500, '')})
    monkeypatch.setenv('PORT', '5000')
    app.config['HTTPS_PORT'] = 5443
    page = auth_client.get('/settings').get_data(as_text=True)
    assert 'data-qr-url="https://10.195.68.185:5443"' in page
    assert 'http://10.195.68.185:5000' in page
    assert 'with its microphone' in page
    assert 'window.TRUMPA_HTTPS_PORT = 5443' in page


def test_https_port_is_null_in_pages_when_disabled(auth_client, app):
    app.config.pop('HTTPS_PORT', None)
    page = auth_client.get('/settings').get_data(as_text=True)
    assert 'window.TRUMPA_HTTPS_PORT = null' in page
