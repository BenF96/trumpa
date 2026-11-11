import json
from unittest.mock import patch

import pytest

from app.bluetooth.manager import BluetoothManager, bluetooth_manager, normalize_mac
from app.models import Setting

MAC = '9E:5D:62:C4:A1:50'

INFO = """Device 9E:5D:62:C4:A1:50 (public)
\tName: BT-WUZHI
\tAlias: BT-WUZHI
\tIcon: audio-headset
\tPaired: yes
\tTrusted: yes
\tBlocked: no
\tConnected: yes
\tUUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)
\tRSSI: 0xffffffc4 (-60)
\tBattery Percentage: 0x55 (85)
"""

SINKS = json.dumps([
    {'name': 'alsa_output.hdmi', 'description': 'HDMI', 'state': 'SUSPENDED', 'mute': False,
     'volume': {'front-left': {'value_percent': '100%'}}, 'properties': {'device.api': 'alsa'}},
    {'name': 'bluez_output.9E_5D_62_C4_A1_50.1', 'description': 'BT-WUZHI', 'state': 'RUNNING', 'mute': False,
     'volume': {'front-left': {'value_percent': '55%'}},
     'properties': {'device.api': 'bluez5', 'device.bus': 'bluetooth', 'api.bluez5.address': '9e:5d:62:c4:a1:50'}},
])


def fake_run(mapping):
    """Builds a _run_cmd replacement keyed on the bluetoothctl/pactl sub-command."""
    calls = []

    def _run(self, args, timeout=10):
        calls.append(list(args))
        for key, result in mapping.items():
            if key in args:
                return result
        return False, 'unmapped'
    _run.calls = calls
    return _run


def test_normalize_mac():
    assert normalize_mac(' 9e:5d:62:c4:a1:50 ') == MAC
    for bad in ('', None, 'nope', '9E:5D:62:C4:A1', '9E:5D:62:C4:A1:50; rm -rf /'):
        assert normalize_mac(bad) is None


def test_device_details_parsed():
    with patch.object(BluetoothManager, '_run_cmd', fake_run({'info': (True, INFO)})):
        d = bluetooth_manager._get_device_details(MAC)
    assert d['name'] == 'BT-WUZHI' and d['paired'] and d['connected'] and d['trusted']
    assert d['is_audio'] is True
    assert d['battery_percentage'] == 85
    assert d['rssi'] == -60


def test_audio_sinks_identify_bluetooth_by_address():
    with patch.object(BluetoothManager, '_run_cmd', fake_run({
            'get-default-sink': (True, 'alsa_output.hdmi'), 'list': (True, SINKS)})):
        sinks = bluetooth_manager.get_audio_sinks()
        bt = bluetooth_manager.get_sink_for_device(MAC)
    assert [s['is_bluetooth'] for s in sinks] == [False, True]
    assert sinks[0]['is_default'] is True
    assert bt['name'] == 'bluez_output.9E_5D_62_C4_A1_50.1'
    assert bt['bluetooth_address'] == MAC and bt['volume'] == 55


def test_pair_uses_agent_and_trusts():
    run = fake_run({'pair': (True, 'Pairing successful'), 'trust': (True, 'trust succeeded')})
    with patch.object(BluetoothManager, '_run_cmd', run):
        ok, msg = bluetooth_manager.pair(MAC)
    assert ok and msg == 'Pairing successful'
    pair_call = next(c for c in run.calls if 'pair' in c)
    assert '--agent' in pair_call and 'NoInputNoOutput' in pair_call
    assert any('trust' in c for c in run.calls)


def test_failure_reported_even_when_exit_code_is_zero():
    out = 'Attempting to connect to X\nFailed to connect: org.bluez.Error.Failed br-connection-page-timeout'
    with patch.object(BluetoothManager, '_run_cmd', fake_run({'connect': (True, out), 'trust': (True, '')})):
        ok, msg = bluetooth_manager.connect(MAC)
    assert ok is False
    assert 'page-timeout' in msg


def test_invalid_mac_never_reaches_a_command():
    run = fake_run({})
    with patch.object(BluetoothManager, '_run_cmd', run):
        for fn in (bluetooth_manager.pair, bluetooth_manager.connect,
                   bluetooth_manager.disconnect, bluetooth_manager.remove):
            assert fn('x; reboot')[0] is False
    assert run.calls == []


# ---------------- routes ----------------

def test_routes_require_login(client):
    assert client.get('/api/bluetooth/status').status_code == 401
    assert client.post('/api/bluetooth/connect', json={'mac': MAC}).status_code == 401


def test_page_and_nav_render(auth_client):
    res = auth_client.get('/bluetooth')
    assert res.status_code == 200
    assert b'bt-devices' in res.data
    assert b'href="/bluetooth"' in auth_client.get('/settings').data


def test_status_endpoint(auth_client):
    with patch('app.routes.bluetooth.bluetooth_manager') as m:
        m.get_adapter_info.return_value = {'available': True, 'powered': True}
        m.get_all_devices.return_value = [{'mac': MAC}]
        m.get_audio_sinks.return_value = []
        m.is_scanning.return_value = False
        data = auth_client.get('/api/bluetooth/status').get_json()
    assert data['adapter']['powered'] and data['devices'] == [{'mac': MAC}]
    assert data['audio_output'] == 'Default Output'


def test_bad_mac_rejected(auth_client):
    for path in ('pair', 'connect', 'disconnect', 'remove', 'use-output'):
        res = auth_client.post(f'/api/bluetooth/{path}', json={'mac': 'bogus'})
        assert res.status_code == 400, path


def test_connect_audio_device_routes_output(auth_client, app):
    sink = {'name': 'bluez_output.9E_5D_62_C4_A1_50.1', 'description': 'BT-WUZHI'}
    with patch('app.routes.bluetooth.bluetooth_manager') as m, \
            patch('app.routes.bluetooth.audio_player') as player:
        m.connect.return_value = (True, 'Connected successfully')
        m._get_device_details.return_value = {'is_audio': True}
        m.get_sink_for_device.return_value = sink
        res = auth_client.post('/api/bluetooth/connect', json={'mac': MAC})
        data = res.get_json()
        player.set_output_device.assert_called_once_with(sink['name'])
    assert res.status_code == 200 and data['success'] and data['routed']
    with app.app_context():
        assert Setting.get_val('audio_output') == sink['name']


def test_connect_non_audio_device_does_not_touch_output(auth_client):
    with patch('app.routes.bluetooth.bluetooth_manager') as m, \
            patch('app.routes.bluetooth.audio_player') as player:
        m.connect.return_value = (True, 'Connected successfully')
        m._get_device_details.return_value = {'is_audio': False}
        data = auth_client.post('/api/bluetooth/connect', json={'mac': MAC}).get_json()
        player.set_output_device.assert_not_called()
    assert data['success'] and not data['routed']


def test_connect_failure_returns_error(auth_client):
    with patch('app.routes.bluetooth.bluetooth_manager') as m:
        m.connect.return_value = (False, 'Failed to connect: page-timeout')
        res = auth_client.post('/api/bluetooth/connect', json={'mac': MAC})
    assert res.status_code == 502
    assert 'page-timeout' in res.get_json()['message']
