import os
import io
import json
import pytest
from app.models import db, Announcement, Schedule, Recording, Log
from app.audio.processor import audio_processor
import numpy as np

@pytest.fixture
def fake_mic(monkeypatch):
    """Makes the hardware driver 'capture' a 440 Hz tone at a chosen amplitude (0-1)."""
    from app.audio.driver_input import hardware_input_driver as drv

    def install(amplitude):
        def fake_start(device_id=None, sample_rate=44100, channels=1):
            drv.sample_rate = sample_rate
            drv.channels = channels
            t = np.linspace(0, 0.5, int(sample_rate * 0.5), False)
            tone = np.sin(2 * np.pi * 440 * t) * amplitude * 32767
            drv.raw_buffers = [tone.astype(np.int16).reshape(-1, 1)]
            drv.status = "recording"
            return True, "fake capture"
        monkeypatch.setattr(drv, "start_capture", fake_start)

    yield install
    drv.cancel_capture()

def _wav_bytes(amplitude, sr=44100, seconds=0.5):
    import wave
    t = np.linspace(0, seconds, int(sr * seconds), False)
    pcm = (np.sin(2 * np.pi * 440 * t) * amplitude * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    buf.seek(0)
    return buf

@pytest.fixture
def test_audio_file(app):
    """Creates a sample WAV file in recordings directory."""
    with app.app_context():
        rec_dir = app.config['RECORDINGS_FOLDER']
        os.makedirs(rec_dir, exist_ok=True)
        filename = "studio_test_take.wav"
        full_path = os.path.join(rec_dir, filename)
        
        sr = 44100
        duration = 1.5
        t = np.linspace(0, duration, int(sr * duration), False)
        tone = (np.sin(2 * np.pi * 440 * t) * 0.7).astype(np.float32)
        audio_processor.write_wav(full_path, sr, tone, num_channels=1)
        
        yield filename
        if os.path.exists(full_path):
            try: os.remove(full_path)
            except Exception: pass

def test_studio_index_view(auth_client):
    res = auth_client.get('/audio/studio')
    assert res.status_code == 200
    assert b'Microphone Voice Studio' in res.data
    assert b'Hardware Mic' in res.data
    assert b'Web Browser Mic' not in res.data

def test_studio_recorder_alias_view(auth_client):
    res = auth_client.get('/audio/recorder')
    assert res.status_code == 200
    assert b'Microphone Voice Studio' in res.data

def test_studio_upload_web_audio(auth_client, app):
    # Create an in-memory 16-bit WAV file buffer
    sr = 44100
    t = np.linspace(0, 1.0, sr, False)
    tone = (np.sin(2 * np.pi * 500 * t) * 0.6).astype(np.float32)
    
    bio = io.BytesIO()
    audio_processor.write_wav(bio, sr, tone, num_channels=1)
    bio.seek(0)

    data = {
        'audio_data': (bio, 'browser_mic_test.wav', 'audio/wav'),
        'filename': 'browser_mic_test.wav'
    }

    res = auth_client.post('/audio/studio/upload', data=data, content_type='multipart/form-data')
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['filename'] == 'browser_mic_test.wav'
    assert 0.95 <= json_data['duration'] <= 1.05
    assert len(json_data['peaks']) == 100

def test_studio_process_dsp(auth_client, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'start_sec': 0.2,
        'end_sec': 1.2,
        'strip_silence': True,
        'normalize': True,
        'preset': 'megaphone'
    }

    res = auth_client.post('/audio/studio/process', json=payload)
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert 'mastered.wav' in json_data['filename']
    assert 0.8 <= json_data['duration'] <= 1.1

def test_studio_promote_to_announcement(auth_client, app, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'title': 'Emergency Evacuation Practice',
        'category': 'Emergency',
        'description': 'Live recorded emergency message',
        'schedule_now': True,
        'repeat_type': 'Daily',
        'schedule_time': '09:15'
    }

    res = auth_client.post('/audio/studio/promote', json=payload)
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True

    with app.app_context():
        ann = Announcement.query.filter_by(title='Emergency Evacuation Practice').first()
        assert ann is not None
        assert ann.category == 'Emergency'
        assert ann.audio_file == test_audio_file
        
        sched = Schedule.query.filter_by(announcement_id=ann.id).first()
        assert sched is not None
        assert sched.schedule_time == '09:15'
        assert sched.repeat_type == 'Daily'

def test_studio_direct_schedule(auth_client, app, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'title': 'Classroom Voice Notice',
        'repeat_type': 'Weekly',
        'schedule_time': '14:00'
    }

    # Weekly without a weekday would never fire, so it is declined
    res = auth_client.post('/audio/studio/schedule', json=payload)
    assert res.status_code == 400
    assert 'weekday' in res.get_json()['message']

    payload['schedule_date'] = 'Wednesday'
    res = auth_client.post('/audio/studio/schedule', json=payload)
    assert res.status_code == 200
    assert res.get_json()['success'] is True

    with app.app_context():
        sched = Schedule.query.filter_by(schedule_time='14:00').first()
        assert sched is not None
        assert sched.repeat_type == 'Weekly'
        assert sched.schedule_date == 'Wednesday'

def test_studio_broadcast_and_queue(auth_client, test_audio_file):
    # Test Broadcast
    res_bcast = auth_client.post('/audio/studio/broadcast', json={
        'filename': test_audio_file,
        'title': 'Live Test Broadcast'
    })
    assert res_bcast.status_code == 200
    assert res_bcast.get_json()['success'] is True

    # Test Queue
    res_queue = auth_client.post('/audio/studio/queue', json={
        'filename': test_audio_file,
        'title': 'Queued Announcement'
    })
    assert res_queue.status_code == 200
    assert res_queue.get_json()['success'] is True

def test_api_recorder_test_input(auth_client):
    res = auth_client.post('/api/recorder/test-input', json={'active': True, 'gain': 1.2})
    assert res.status_code == 200
    assert res.get_json()['success'] is True

    res_stop = auth_client.post('/api/recorder/test-input', json={'active': False})
    assert res_stop.status_code == 200
    assert res_stop.get_json()['success'] is True

def test_api_recorder_peaks_endpoint(auth_client, test_audio_file):
    res = auth_client.get(f'/api/recorder/peaks/recordings/{test_audio_file}')
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert len(json_data['peaks']) == 100
    assert json_data['duration'] == 1.5

def test_studio_save_recording_json(auth_client, app, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'notes': 'Test note for voice recording'
    }
    res = auth_client.post('/audio/studio/save', json=payload)
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['recording']['filename'] == test_audio_file
    assert json_data['recording']['notes'] == 'Test note for voice recording'
    assert json_data['recording']['duration'] == 1.5

    with app.app_context():
        rec = Recording.query.filter_by(filename=test_audio_file).first()
        assert rec is not None
        assert rec.notes == 'Test note for voice recording'
        log = Log.query.filter_by(event_type='Recording').first()
        assert log is not None
        assert test_audio_file in log.description

def test_studio_save_recording_with_rename(auth_client, app, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'new_filename': 'assembly_speech_memo.wav',
        'notes': 'Renamed take memo'
    }
    res = auth_client.post('/audio/studio/save', json=payload)
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['recording']['filename'] == 'assembly_speech_memo.wav'
    assert json_data['recording']['notes'] == 'Renamed take memo'

    with app.app_context():
        rec = Recording.query.filter_by(filename='assembly_speech_memo.wav').first()
        assert rec is not None
        rec_dir = app.config['RECORDINGS_FOLDER']
        renamed_path = os.path.join(rec_dir, 'assembly_speech_memo.wav')
        assert os.path.exists(renamed_path)
        # Cleanup renamed file
        if os.path.exists(renamed_path):
            try: os.remove(renamed_path)
            except Exception: pass

def test_studio_save_recording_missing_file(auth_client):
    res = auth_client.post('/audio/studio/save', json={'filename': 'non_existent_take.wav'})
    assert res.status_code == 404
    json_data = res.get_json()
    assert json_data['success'] is False

def test_api_recorder_save_endpoint(auth_client, test_audio_file):
    payload = {
        'filename': test_audio_file,
        'notes': 'Saved via api endpoint'
    }
    res = auth_client.post('/api/recorder/save', json=payload)
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['recording']['filename'] == test_audio_file

def test_api_recorder_stop_direct_save(auth_client, app, fake_mic):
    fake_mic(0.5)
    # Start and stop recorder
    auth_client.post('/api/recorder/start', json={'sample_rate': 44100})
    res = auth_client.post('/api/recorder/stop', json={'filename': 'direct_saved_take.wav', 'notes': 'Direct saved memo'})
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['filename'] == 'direct_saved_take.wav'
    assert json_data['recording']['filename'] == 'direct_saved_take.wav'

    with app.app_context():
        rec = Recording.query.filter_by(filename='direct_saved_take.wav').first()
        assert rec is not None
        assert rec.notes == 'Direct saved memo'

def test_api_recorder_stop_with_title_and_spaces(auth_client, app, fake_mic):
    fake_mic(0.5)
    auth_client.post('/api/recorder/start', json={'sample_rate': 44100})
    res = auth_client.post('/api/recorder/stop', json={'filename': 'Special Assembly Notice', 'notes': 'Assembly announcement memo'})
    assert res.status_code == 200
    json_data = res.get_json()
    assert json_data['success'] is True
    assert json_data['filename'] == 'Special_Assembly_Notice.wav'
    assert json_data['recording']['filename'] == 'Special_Assembly_Notice.wav'

    with app.app_context():
        rec = Recording.query.filter_by(filename='Special_Assembly_Notice.wav').first()
        assert rec is not None
        assert rec.notes == 'Assembly announcement memo'

def test_api_recorder_library_endpoint(auth_client, app, test_audio_file):
    # Ensure test_audio_file is synced into library
    res = auth_client.get('/api/recorder/library')
    assert res.status_code == 200
    data = res.get_json()
    assert data['success'] is True
    assert data['count'] >= 1
    found = any(r['filename'] == test_audio_file for r in data['recordings'])
    assert found is True

def test_api_recorder_upload_endpoint(auth_client, app):
    buf = _wav_bytes(0.5)

    data = {
        'audio_data': (buf, 'uploaded_browser_take.wav'),
        'filename': 'uploaded_browser_take.wav',
        'notes': 'Recorded via browser mic'
    }
    res = auth_client.post('/api/recorder/upload', data=data, content_type='multipart/form-data')
    assert res.status_code == 200
    res_data = res.get_json()
    assert res_data['success'] is True
    assert res_data['filename'] == 'uploaded_browser_take.wav'
    assert res_data['recording']['notes'] == 'Recorded via browser mic'

    with app.app_context():
        rec = Recording.query.filter_by(filename='uploaded_browser_take.wav').first()
        assert rec is not None
        rec_dir = app.config['RECORDINGS_FOLDER']
        saved_file = os.path.join(rec_dir, 'uploaded_browser_take.wav')
        assert os.path.exists(saved_file)

def test_api_recorder_delete_endpoint(auth_client, app):
    # Create a temporary file to delete
    rec_dir = app.config['RECORDINGS_FOLDER']
    del_file = os.path.join(rec_dir, 'temp_take_to_delete.wav')
    with open(del_file, 'wb') as f:
        f.write(b'RIFF....WAVEfmt ')

    with app.app_context():
        rec = Recording(filename='temp_take_to_delete.wav', duration=1.0, notes='To be deleted')
        db.session.add(rec)
        db.session.commit()

    res = auth_client.post('/api/recorder/delete/temp_take_to_delete.wav')
    assert res.status_code == 200
    data = res.get_json()
    assert data['success'] is True

    with app.app_context():
        rec = Recording.query.filter_by(filename='temp_take_to_delete.wav').first()
        assert rec is None
        assert not os.path.exists(del_file)

def test_audio_library_view_syncs_recordings(auth_client, app):
    # Place a WAV file directly in recordings folder
    rec_dir = app.config['RECORDINGS_FOLDER']
    os.makedirs(rec_dir, exist_ok=True)
    fpath = os.path.join(rec_dir, 'direct_disk_sync_test.wav')
    with open(fpath, 'wb') as f:
        f.write(b'RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00')

    try:
        res = auth_client.get('/audio/library')
        assert res.status_code == 200
        assert b'direct_disk_sync_test.wav' in res.data

        with app.app_context():
            rec = Recording.query.filter_by(filename='direct_disk_sync_test.wav').first()
            assert rec is not None
    finally:
        if os.path.exists(fpath):
            try: os.remove(fpath)
            except Exception: pass

def test_studio_recorder_view_has_preview(auth_client, test_audio_file):
    res = auth_client.get('/audio/recorder')
    assert res.status_code == 200
    # Grey player plays the recording on the PA speakers, not in the browser
    assert b'class="pa-mini"' in res.data
    assert b'<audio' not in res.data
    assert test_audio_file.encode() in res.data




# ---------------- Silent-recording protection ----------------

def test_recorder_start_fails_without_any_input_driver(monkeypatch):
    from app.audio import driver_input
    drv = driver_input.hardware_input_driver
    monkeypatch.setattr(driver_input, "sd", None)
    monkeypatch.setattr(drv, "_check_cli", lambda tool: False)
    ok, msg = drv.start_capture()
    assert ok is False
    assert "No audio input" in msg
    assert drv.status == "stopped"

def test_driver_stop_without_audio_does_not_invent_silence(tmp_path):
    from app.audio.driver_input import hardware_input_driver as drv
    drv.status = "recording"
    drv.raw_buffers = []
    drv._temp_raw = None
    out = tmp_path / "empty.wav"
    ok, msg = drv.stop_and_save(str(out))
    assert ok is False
    assert not out.exists()

def test_api_recorder_stop_rejects_silent_take(auth_client, app, fake_mic):
    fake_mic(0.0)
    auth_client.post('/api/recorder/start', json={'sample_rate': 44100})
    res = auth_client.post('/api/recorder/stop', json={'filename': 'silent_take'})
    data = res.get_json()
    assert data['success'] is False
    assert 'No audio signal' in data['message']
    rec_dir = app.config['RECORDINGS_FOLDER']
    assert not os.path.exists(os.path.join(rec_dir, 'silent_take.wav'))
    assert not os.path.exists(os.path.join(rec_dir, 'silent_take.wav.part'))
    with app.app_context():
        assert Recording.query.filter_by(filename='silent_take.wav').first() is None

def test_silent_stop_does_not_clobber_existing_take(auth_client, app, fake_mic, test_audio_file):
    fake_mic(0.0)
    rec_dir = app.config['RECORDINGS_FOLDER']
    path = os.path.join(rec_dir, test_audio_file)
    size_before = os.path.getsize(path)
    auth_client.post('/api/recorder/start', json={'sample_rate': 44100})
    res = auth_client.post('/api/recorder/stop', json={'filename': test_audio_file})
    assert res.get_json()['success'] is False
    assert os.path.getsize(path) == size_before

def test_api_recorder_stop_warns_on_low_level(auth_client, fake_mic):
    fake_mic(0.002)  # about -54 dBFS
    auth_client.post('/api/recorder/start', json={'sample_rate': 44100})
    res = auth_client.post('/api/recorder/stop', json={'filename': 'quiet_take'})
    data = res.get_json()
    assert data['success'] is True
    assert 'very low' in data['warning']

def test_upload_rejects_silent_blob_and_keeps_existing_take(auth_client, app, test_audio_file):
    rec_dir = app.config['RECORDINGS_FOLDER']
    path = os.path.join(rec_dir, test_audio_file)
    size_before = os.path.getsize(path)
    res = auth_client.post('/api/recorder/upload', data={
        'audio_data': (_wav_bytes(0.0), test_audio_file),
        'filename': test_audio_file,
    }, content_type='multipart/form-data')
    assert res.status_code == 422
    assert res.get_json()['success'] is False
    assert os.path.getsize(path) == size_before
    assert not os.path.exists(path + '.part')

def test_upload_warns_on_low_level(auth_client):
    res = auth_client.post('/api/recorder/upload', data={
        'audio_data': (_wav_bytes(0.002), 'quiet_upload.wav'),
        'filename': 'quiet_upload.wav',
    }, content_type='multipart/form-data')
    data = res.get_json()
    assert data['success'] is True
    assert 'very low' in data['warning']

def test_check_signal_levels(tmp_path):
    for amp, expected in ((0.0, 'silent'), (0.0005, 'silent'), (0.002, 'low'), (0.5, 'ok')):
        p = tmp_path / f"a{amp}.wav"
        p.write_bytes(_wav_bytes(amp).read())
        assert audio_processor.check_signal(str(p))[0] == expected
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    assert audio_processor.check_signal(str(bad))[0] == 'unknown'

# ---------------- Path traversal ----------------

def test_studio_process_rejects_traversal_in_filename(auth_client, app, test_audio_file):
    rec_dir = app.config['RECORDINGS_FOLDER']
    outside = os.path.join(os.path.dirname(rec_dir), 'outside.wav')
    audio_processor.write_wav(outside, 44100, np.zeros(4410, dtype=np.float32) + 0.3)
    res = auth_client.post('/audio/studio/process', json={'filename': '../outside.wav'})
    assert res.status_code == 404  # only recordings/outside.wav is considered, and it doesn't exist
    assert not os.path.exists(os.path.join(os.path.dirname(rec_dir), 'outside_mastered.wav'))

def test_studio_process_output_stays_in_recordings(auth_client, app, test_audio_file):
    rec_dir = app.config['RECORDINGS_FOLDER']
    res = auth_client.post('/audio/studio/process', json={'filename': f'../recordings/{test_audio_file}'})
    assert res.status_code == 200
    stem = test_audio_file.rsplit('.', 1)[0]
    assert os.path.exists(os.path.join(rec_dir, f'{stem}_mastered.wav'))

def test_studio_process_chime_traversal_ignored(auth_client, app, test_audio_file):
    res = auth_client.post('/audio/studio/process', json={
        'filename': test_audio_file,
        'chime_file': '../../../../etc/hostname',
    })
    assert res.status_code == 200  # traversal collapsed to a bare name that doesn't exist -> no chime

def test_studio_save_traversal_cannot_move_outside_files(auth_client, app):
    rec_dir = app.config['RECORDINGS_FOLDER']
    victim = os.path.join(os.path.dirname(rec_dir), 'victim.wav')
    audio_processor.write_wav(victim, 44100, np.zeros(4410, dtype=np.float32) + 0.3)
    res = auth_client.post('/audio/studio/save', json={'filename': '../victim.wav', 'new_filename': 'stolen'})
    assert res.status_code == 404
    assert os.path.exists(victim)
    assert not os.path.exists(os.path.join(rec_dir, 'stolen.wav'))

def test_cancel_never_deletes_file_named_by_device_id(tmp_path):
    from app.audio.recorder import audio_recorder
    victim = tmp_path / "precious.txt"
    victim.write_text("keep me")
    audio_recorder.set_device(str(victim))  # what Settings does with an arbitrary form value
    audio_recorder.cancel_recording()
    assert victim.exists()
