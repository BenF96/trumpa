import logging
from flask import Blueprint, render_template, request, jsonify

from app.models import db, Setting, Log
from app.audio.player import audio_player
from app.bluetooth.manager import bluetooth_manager, normalize_mac

logger = logging.getLogger(__name__)

bluetooth_bp = Blueprint('bluetooth', __name__)


def _log(description):
    try:
        db.session.add(Log(event_type='System', description=description))
        db.session.commit()
    except Exception:
        db.session.rollback()


def _status_payload():
    adapter = bluetooth_manager.get_adapter_info()
    devices = bluetooth_manager.get_all_devices() if adapter['available'] else []
    sinks = bluetooth_manager.get_audio_sinks() if adapter['available'] else []
    output = Setting.get_val('audio_output', 'Default Output')
    return {
        'adapter': adapter,
        'devices': devices,
        'sinks': sinks,
        'scanning': bluetooth_manager.is_scanning(),
        'audio_output': output,
    }


def _route_audio_to(mac):
    """
    Makes the connected device's sink the PA output (default sink + saved setting),
    so announcements actually play through the speaker that was just connected.
    Returns (routed, message).
    """
    sink = bluetooth_manager.get_sink_for_device(mac, wait_secs=6)
    if not sink:
        return False, 'Connected, but no audio output appeared for this device (it may be a phone or keyboard).'
    Setting.set_val('audio_output', sink['name'])
    db.session.commit()
    audio_player.set_output_device(sink['name'])
    return True, f"Audio output set to {sink['description']}."


def _mac_from_request():
    data = request.get_json(silent=True) or {}
    return normalize_mac(data.get('mac')), data


@bluetooth_bp.route('/bluetooth')
def index():
    return render_template('bluetooth.html')


@bluetooth_bp.route('/api/bluetooth/status')
def status():
    return jsonify(_status_payload())


@bluetooth_bp.route('/api/bluetooth/scan', methods=['POST'])
def scan():
    data = request.get_json(silent=True) or {}
    try:
        duration = int(data.get('duration', 12))
    except (TypeError, ValueError):
        duration = 12
    ok, msg = bluetooth_manager.start_scan(duration)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 500)


@bluetooth_bp.route('/api/bluetooth/power', methods=['POST'])
def power():
    data = request.get_json(silent=True) or {}
    ok, msg = bluetooth_manager.set_power(bool(data.get('on', True)))
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 500)


@bluetooth_bp.route('/api/bluetooth/pair', methods=['POST'])
def pair():
    mac, data = _mac_from_request()
    if not mac:
        return jsonify({'success': False, 'message': 'Invalid Bluetooth address'}), 400
    ok, msg = bluetooth_manager.pair_and_connect(mac)
    routed = False
    if ok:
        dev = bluetooth_manager._get_device_details(mac)
        if dev['is_audio']:
            routed, route_msg = _route_audio_to(mac)
            msg = f'{msg}. {route_msg}'
    _log(f"Bluetooth pair {mac}: {msg}")
    return jsonify({'success': ok, 'message': msg, 'routed': routed}), (200 if ok else 502)


@bluetooth_bp.route('/api/bluetooth/connect', methods=['POST'])
def connect():
    mac, data = _mac_from_request()
    if not mac:
        return jsonify({'success': False, 'message': 'Invalid Bluetooth address'}), 400
    ok, msg = bluetooth_manager.connect(mac)
    routed = False
    if ok and bluetooth_manager._get_device_details(mac)['is_audio']:
        routed, route_msg = _route_audio_to(mac)
        msg = f'{msg}. {route_msg}'
    _log(f"Bluetooth connect {mac}: {msg}")
    return jsonify({'success': ok, 'message': msg, 'routed': routed}), (200 if ok else 502)


@bluetooth_bp.route('/api/bluetooth/disconnect', methods=['POST'])
def disconnect():
    mac, data = _mac_from_request()
    if not mac:
        return jsonify({'success': False, 'message': 'Invalid Bluetooth address'}), 400
    ok, msg = bluetooth_manager.disconnect(mac)
    _log(f"Bluetooth disconnect {mac}: {msg}")
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 502)


@bluetooth_bp.route('/api/bluetooth/remove', methods=['POST'])
def remove():
    mac, data = _mac_from_request()
    if not mac:
        return jsonify({'success': False, 'message': 'Invalid Bluetooth address'}), 400
    ok, msg = bluetooth_manager.remove(mac)
    _log(f"Bluetooth remove {mac}: {msg}")
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 502)


@bluetooth_bp.route('/api/bluetooth/use-output', methods=['POST'])
def use_output():
    mac, data = _mac_from_request()
    if not mac:
        return jsonify({'success': False, 'message': 'Invalid Bluetooth address'}), 400
    routed, msg = _route_audio_to(mac)
    return jsonify({'success': routed, 'message': msg}), (200 if routed else 404)
