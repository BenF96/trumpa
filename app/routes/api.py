import os
import logging
from flask import Blueprint, jsonify, request, current_app, url_for
from app.models import db, Announcement, Log, Recording
from app.audio.player import audio_player
from app.audio.paths import resolve_audio_path, folder_path, sync_recordings_with_disk
from app.audio.recorder import audio_recorder
from app.audio.processor import audio_processor
from app.dates import nice_duration

logger = logging.getLogger(__name__)

api_bp = Blueprint('api', __name__)

@api_bp.route('/api/player/status')
def player_status():
    return jsonify(audio_player.get_status())

@api_bp.route('/api/player/play', methods=['POST'])
def player_play():
    data = request.get_json() or {}
    announcement_id = data.get('announcement_id')
    audio_file = data.get('audio_file')
    title = data.get('title', 'Public Announcement')

    if announcement_id:
        ann = db.session.get(Announcement, announcement_id)
        if ann:
            audio_file = ann.audio_file
            title = ann.title

    if not audio_file:
        return jsonify({'success': False, 'message': 'No audio file specified'}), 400

    file_path = resolve_audio_path(audio_file)

    success, msg = audio_player.play(file_path, title, announcement_id)
    if success:
        log = Log(event_type='Playback', description=f"Manually triggered playback for '{title}'.")
        db.session.add(log)
        db.session.commit()

    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/pause', methods=['POST'])
def player_pause():
    success, msg = audio_player.pause()
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/resume', methods=['POST'])
def player_resume():
    success, msg = audio_player.resume()
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/stop', methods=['POST'])
def player_stop():
    success, msg = audio_player.stop()
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/restart', methods=['POST'])
def player_restart():
    success, msg = audio_player.restart()
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/volume', methods=['POST'])
def player_volume():
    data = request.get_json() or {}
    volume = data.get('volume', 80)
    audio_player.set_volume(volume)
    return jsonify({'success': True, 'volume': volume})

@api_bp.route('/api/player/seek', methods=['POST'])
def player_seek():
    data = request.get_json() or {}
    position = data.get('position', 0.0)
    success, msg = audio_player.seek(position)
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/player/test-output', methods=['POST'])
def player_test_output():
    data = request.get_json() or {}
    device_id = data.get('device_id')
    chime_file = data.get('chime_file', 'ring_notification.mp3')

    if device_id:
        audio_player.set_output_device(device_id)

    file_path = resolve_audio_path(chime_file)
    success, msg = audio_player.play(file_path, f"Output Test ({device_id or 'Default'})")
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

# Queue Management API Endpoints
@api_bp.route('/api/queue/add', methods=['POST'])
def queue_add():
    data = request.get_json() or {}
    announcement_id = data.get('announcement_id')
    audio_file = data.get('audio_file')
    title = data.get('title', 'Announcement')

    if announcement_id:
        ann = Announcement.query.get(announcement_id)
        if ann:
            audio_file = ann.audio_file
            title = ann.title

    if not audio_file:
        return jsonify({'success': False, 'message': 'No audio file specified'}), 400

    file_path = resolve_audio_path(audio_file)

    success, msg = audio_player.enqueue(file_path, title, announcement_id)
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/queue/remove', methods=['POST'])
def queue_remove():
    data = request.get_json() or {}
    index = data.get('index', 0)
    success, msg = audio_player.remove_from_queue(index)
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@api_bp.route('/api/queue/clear', methods=['POST'])
def queue_clear():
    success, msg = audio_player.clear_queue()
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

# Audio Recorder & Studio API Endpoints
@api_bp.route('/api/recorder/status')
def recorder_status():
    return jsonify(audio_recorder.get_status())

@api_bp.route('/api/recorder/start', methods=['POST'])
def recorder_start():
    data = request.get_json() or {}
    device_id = data.get('device_id')
    sample_rate = int(data.get('sample_rate', 44100))
    channels = int(data.get('channels', 1))
    gain = float(data.get('gain', 1.0))
    
    success, msg = audio_recorder.start_recording(device_id, sample_rate=sample_rate, channels=channels, gain=gain)
    return jsonify({'success': success, 'message': msg, 'status': audio_recorder.get_status()})

@api_bp.route('/api/recorder/pause', methods=['POST'])
def recorder_pause():
    success, msg = audio_recorder.pause_recording()
    return jsonify({'success': success, 'message': msg, 'status': audio_recorder.get_status()})

@api_bp.route('/api/recorder/resume', methods=['POST'])
def recorder_resume():
    success, msg = audio_recorder.resume_recording()
    return jsonify({'success': success, 'message': msg, 'status': audio_recorder.get_status()})

@api_bp.route('/api/recorder/stop', methods=['POST'])
def recorder_stop():
    data = request.get_json() or {}
    filename = data.get('filename')
    notes = data.get('notes', '').strip()
    save_dir = current_app.config['RECORDINGS_FOLDER']
    os.makedirs(save_dir, exist_ok=True)
    success, msg, saved_filename, duration = audio_recorder.stop_recording(save_dir, filename)
    
    peaks = []
    audio_url = None
    rec_dict = None
    if success and saved_filename:
        full_path = os.path.join(save_dir, saved_filename)
        peaks = audio_processor.extract_waveform_peaks(full_path, 100)
        audio_url = url_for('audio.serve_file', folder='recordings', filename=saved_filename)

        # Directly save to Recording library database. The take is already safely
        # written to disk at this point, so a DB hiccup here must not fail the
        # request - sync_recordings_with_disk() will pick up any orphaned file.
        try:
            rec = Recording.query.filter_by(filename=saved_filename).first()
            if not rec:
                rec = Recording(filename=saved_filename, duration=duration, notes=notes or None)
                db.session.add(rec)
            else:
                rec.duration = duration
                if notes:
                    rec.notes = notes
            log = Log(event_type='Recording', description=f"Captured microphone recording '{saved_filename}' ({nice_duration(duration)}).")
            db.session.add(log)
            db.session.commit()
            rec_dict = rec.to_dict()
        except Exception as e:
            logger.warning(f"Failed to register recording '{saved_filename}' in library DB: {e}")
            db.session.rollback()

    warning = audio_recorder.last_signal_warning

    return jsonify({
        'success': success,
        'message': msg,
        'filename': saved_filename,
        'duration': duration,
        'peaks': peaks,
        'warning': warning,
        'audio_url': audio_url,
        'recording': rec_dict,
        'status': audio_recorder.get_status()
    })

@api_bp.route('/api/recorder/cancel', methods=['POST'])
def recorder_cancel():
    success, msg = audio_recorder.cancel_recording()
    return jsonify({'success': success, 'message': msg, 'status': audio_recorder.get_status()})

@api_bp.route('/api/recorder/test-input', methods=['POST'])
def recorder_test_input():
    data = request.get_json() or {}
    active = data.get('active', True)
    device_id = data.get('device_id')
    gain = float(data.get('gain', 1.0))
    audio_recorder.set_gain(gain)

    if active:
        success, msg = audio_recorder.start_test(device_id)
    else:
        success, msg = audio_recorder.stop_test()

    return jsonify({'success': success, 'message': msg, 'status': audio_recorder.get_status()})

@api_bp.route('/api/recorder/gain', methods=['POST'])
def recorder_set_gain():
    data = request.get_json() or {}
    gain = float(data.get('gain', 1.0))
    audio_recorder.set_gain(gain)
    return jsonify({'success': True, 'gain': gain})

@api_bp.route('/api/recorder/save', methods=['POST'])
def api_recorder_save():
    from app.routes.audio import studio_save
    return studio_save()

@api_bp.route('/api/recorder/upload', methods=['POST'])
def api_recorder_upload():
    """Uploads Web Audio API client browser recording blob directly into studio & saves to library."""
    from app.routes.audio import studio_upload
    return studio_upload()

@api_bp.route('/api/recorder/library')
def api_recorder_library():
    """Returns all voice recordings in the library, automatically synced with disk files."""
    sync_recordings_with_disk()

    recordings = Recording.query.order_by(Recording.recorded_at.desc(), Recording.id.desc()).all()
    rec_list = []
    for r in recordings:
        d = r.to_dict()
        d['audio_url'] = url_for('audio.serve_file', folder='recordings', filename=r.filename)
        rec_list.append(d)

    return jsonify({
        'success': True,
        'count': len(rec_list),
        'recordings': rec_list
    })

@api_bp.route('/api/recorder/delete/<filename>', methods=['POST', 'DELETE'])
def api_recorder_delete(filename):
    """Deletes a recording file from the library."""
    from app.routes.audio import delete_file
    return delete_file('recordings', filename)

@api_bp.route('/api/recorder/session-takes')
def recorder_session_takes():
    return jsonify({
        'success': True,
        'takes': audio_recorder.get_session_takes()
    })

@api_bp.route('/api/recorder/peaks/<folder>/<filename>')
def get_audio_peaks(folder, filename):
    base_dir = folder_path(folder)
    if not base_dir:
        return jsonify({'success': False, 'message': 'Invalid folder'}), 400

    target_path = os.path.join(base_dir, os.path.basename(filename))
    if not os.path.exists(target_path):
        return jsonify({'success': False, 'message': 'File not found'}), 404

    peaks = audio_processor.extract_waveform_peaks(target_path, 100)
    duration = audio_processor.get_duration(target_path)
    return jsonify({
        'success': True,
        'filename': filename,
        'duration': duration,
        'peaks': peaks
    })

# Health Check & Diagnostics Endpoint
@api_bp.route('/api/health')
def health_check():
    db_ok = True
    try:
        db.session.execute(db.select(1))
    except Exception:
        db_ok = False

    from app.scheduler.engine import scheduler_engine
    return jsonify({
        'status': 'healthy' if db_ok else 'unhealthy',
        'version': current_app.config.get('TRUMPA_VERSION'),
        'database': 'connected' if db_ok else 'error',
        'scheduler': 'running' if scheduler_engine.is_running else 'stopped',
        'audio_player': audio_player.status,
        'audio_recorder': audio_recorder.get_status()['status']
    }), (200 if db_ok else 500)
