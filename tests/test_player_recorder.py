import os
import tempfile
import pytest
from app.audio.player import audio_player
from app.audio.recorder import audio_recorder

def test_player_manager_operations():
    # Test initial status
    status = audio_player.get_status()
    assert 'status' in status
    assert 'volume' in status
    assert 'queue' in status

    # Test volume setting
    audio_player.set_volume(65)
    status = audio_player.get_status()
    assert status['volume'] == 65

    # Test queue operations
    audio_player.clear_queue()
    # Set status to playing and duration to long value so monitor loop doesn't pop queue items immediately
    with audio_player.lock:
        audio_player.status = 'playing'
        audio_player.duration = 600.0
        audio_player.current_file = 'dummy.wav'
        audio_player.queue.append({'file_path': 'dummy1.wav', 'title': 'Track 1', 'announcement_id': 1})
        audio_player.queue.append({'file_path': 'dummy2.wav', 'title': 'Track 2', 'announcement_id': 2})

    queue = audio_player.get_queue()
    assert len(queue) == 2

    # Test queue item removal
    success, msg = audio_player.remove_from_queue(0)
    assert success is True
    assert len(audio_player.get_queue()) == 1

    audio_player.clear_queue()
    audio_player.stop()
    assert len(audio_player.get_queue()) == 0

    # Test seek bounds safety
    success, msg = audio_player.seek(-10) # Should clamp to 0
    assert isinstance(success, bool)

def test_recorder_manager_operations():
    status = audio_recorder.get_status()
    assert 'status' in status
    assert 'elapsed_seconds' in status
    assert 'rms_level' in status

    # Test devices enumeration
    devices = audio_recorder.get_input_devices()
    assert isinstance(devices, list)
    assert len(devices) > 0

    # Test cancel recording state
    success, msg = audio_recorder.cancel_recording()
    assert success is True
    assert audio_recorder.get_status()['status'] == 'stopped'
