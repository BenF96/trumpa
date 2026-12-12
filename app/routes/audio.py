import os
import time
import logging
from flask import Blueprint, render_template, redirect, url_for, flash, request, send_from_directory, current_app, jsonify
from werkzeug.utils import secure_filename
from app import csrf
from app.models import db, Recording, Announcement, Schedule, Log, \
    find_time_conflict, time_conflict_message, validate_schedule_input
from app.audio.player import AudioPlayerManager, audio_player
from app.audio.paths import folder_path, resolve_audio_path, sync_recordings_with_disk
from app.audio.recorder import audio_recorder
from app.audio.processor import audio_processor
from app.dates import nice_date, nice_time, nice_duration

logger = logging.getLogger(__name__)

audio_bp = Blueprint('audio', __name__)

PROTECTED_SYSTEM_FILES = {'ring_notification.mp3'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']

def _get_chime_files():
    """Finds all chime and notification audio files available on system."""
    chimes = []
    notif_dir = current_app.config.get('NOTIFICATIONS_FOLDER', os.path.join(current_app.config['BASE_DIR'], 'audio', 'notifications'))
    uploads_dir = current_app.config['UPLOAD_FOLDER']

    dirs_to_check = [(notif_dir, 'System Notification'), (uploads_dir, 'Uploaded Chime')]
    for d, source_type in dirs_to_check:
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.lower().endswith(('.mp3', '.wav', '.ogg')):
                    chimes.append({
                        'filename': f,
                        'name': f.rsplit('.', 1)[0].replace('_', ' ').title(),
                        'source': source_type,
                        'folder': 'notifications' if d == notif_dir else 'uploads'
                    })
    return chimes

@audio_bp.route('/audio/library')
def library():
    uploads_dir = current_app.config['UPLOAD_FOLDER']

    uploaded_files = []
    if os.path.exists(uploads_dir):
        for fname in os.listdir(uploads_dir):
            if allowed_file(fname):
                fpath = os.path.join(uploads_dir, fname)
                size_mb = round(os.path.getsize(fpath) / (1024 * 1024), 2)
                duration = AudioPlayerManager.get_audio_duration(fpath)
                uploaded_files.append({
                    'filename': fname,
                    'size_mb': size_mb,
                    'duration': round(duration, 1),
                    'type': 'Upload',
                    'folder': 'uploads'
                })

    sync_recordings_with_disk()

    recordings = Recording.query.order_by(Recording.recorded_at.desc(), Recording.id.desc()).all()

    return render_template(
        'audio_library.html',
        uploaded_files=uploaded_files,
        recordings=recordings
    )

@audio_bp.route('/audio/upload', methods=['POST'])
def upload():
    if 'audio_file' not in request.files:
        flash('No file part in request.', 'danger')
        return redirect(url_for('audio.library'))

    file = request.files['audio_file']
    if file.filename == '':
        flash('No selected file.', 'warning')
        return redirect(url_for('audio.library'))

    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        if not filename:
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'wav'
            filename = f"upload_{int(time.time())}.{ext}"
        save_path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        file.save(save_path)

        log = Log(event_type='Upload', description=f"Uploaded audio file '{filename}'.")
        db.session.add(log)
        db.session.commit()

        flash(f"Audio file '{filename}' uploaded successfully.", 'success')
    else:
        flash('Invalid file format. Allowed: MP3, WAV, OGG', 'danger')

    return redirect(url_for('audio.library'))

@audio_bp.route('/audio/recorder')
@audio_bp.route('/audio/studio')
def recorder_view():
    input_devices = audio_recorder.get_input_devices()
    chimes = _get_chime_files()

    sync_recordings_with_disk()

    recordings = Recording.query.order_by(Recording.recorded_at.desc(), Recording.id.desc()).all()
    session_takes = audio_recorder.get_session_takes()
    categories = ['General', 'Emergency', 'Daily Routine', 'Event', 'Safety', 'Custom']

    return render_template(
        'audio_recorder.html',
        devices=input_devices,
        chimes=chimes,
        recordings=recordings,
        session_takes=session_takes,
        categories=categories
    )

@audio_bp.route('/audio/studio/save', methods=['POST'])
@audio_bp.route('/audio/recorder/save', methods=['POST'])
@csrf.exempt
def studio_save():
    """Saves a voice recording / active take to the Recording library and database."""
    if request.is_json:
        data = request.get_json() or {}
        filename = os.path.basename(data.get('filename', '').strip())
        new_filename = data.get('new_filename', '').strip() or data.get('title', '').strip()
        notes = data.get('notes', '').strip()
    else:
        filename = os.path.basename(request.form.get('filename', '').strip())
        new_filename = request.form.get('new_filename', '').strip() or request.form.get('title', '').strip()
        notes = request.form.get('notes', '').strip()

    save_dir = current_app.config['RECORDINGS_FOLDER']
    os.makedirs(save_dir, exist_ok=True)

    final_filename = None
    duration = 0.0

    # 1. If active recording is in progress and no filename is passed, stop and capture it
    if not filename and audio_recorder.driver.status in ("recording", "paused"):
        success, msg, saved_filename, duration = audio_recorder.stop_recording(save_dir, new_filename)
        if not success:
            if request.is_json or request.headers.get('Accept') == 'application/json':
                return jsonify({'success': False, 'message': f"Failed to stop and save recording: {msg}"}), 400
            flash(f"Failed to save recording: {msg}", 'danger')
            return redirect(url_for('audio.recorder_view'))
        filename = saved_filename
        final_filename = saved_filename

    if not filename:
        if request.is_json or request.headers.get('Accept') == 'application/json':
            return jsonify({'success': False, 'message': 'No audio file specified'}), 400
        flash('No audio file specified.', 'warning')
        return redirect(url_for('audio.recorder_view'))

    # 2. Locate source file
    src_path = os.path.join(save_dir, filename)
    if not os.path.exists(src_path):
        resolved = resolve_audio_path(filename)
        if os.path.exists(resolved):
            src_path = resolved
        else:
            if request.is_json or request.headers.get('Accept') == 'application/json':
                return jsonify({'success': False, 'message': f"Recording file '{filename}' not found on server"}), 404
            flash(f"Recording file '{filename}' not found.", 'danger')
            return redirect(url_for('audio.recorder_view'))

    final_filename = os.path.basename(src_path)

    # 3. Handle file renaming if requested
    if new_filename:
        clean_stem = secure_filename(new_filename)
        if clean_stem:
            if not clean_stem.lower().endswith('.wav'):
                target_filename = f"{clean_stem}.wav"
            else:
                target_filename = clean_stem

            if target_filename != final_filename:
                target_path = os.path.join(save_dir, target_filename)
                # If a different file with target_name already exists, make unique
                if os.path.exists(target_path) and os.path.abspath(target_path) != os.path.abspath(src_path):
                    target_filename = f"{target_filename.rsplit('.', 1)[0]}_{int(time.time())}.wav"
                    target_path = os.path.join(save_dir, target_filename)

                try:
                    os.rename(src_path, target_path)
                    src_path = target_path
                    # Update active take / session takes references
                    if audio_recorder.active_take_file == final_filename:
                        audio_recorder.active_take_file = target_filename
                    for take in audio_recorder.session_takes:
                        if take.get('filename') == final_filename:
                            take['filename'] = target_filename
                    final_filename = target_filename
                except Exception as e:
                    logger.warning(f"Failed to rename recording file from {final_filename} to {target_filename}: {e}")

    # 4. Determine audio duration
    try:
        dur = audio_processor.get_duration(src_path)
        if dur > 0:
            duration = dur
        else:
            duration = AudioPlayerManager.get_audio_duration(src_path)
    except Exception:
        duration = 0.0

    # 5. Save or update DB Recording record. The file is already safely written to
    # disk at this point, so a DB hiccup here must not fail the request -
    # sync_recordings_with_disk() will pick up any orphaned file on the next page load.
    rec_dict = None
    try:
        rec = Recording.query.filter((Recording.filename == final_filename) | (Recording.filename == filename)).first()
        if rec:
            rec.filename = final_filename
            rec.duration = duration
            if notes:
                rec.notes = notes
        else:
            rec = Recording(
                filename=final_filename,
                duration=duration,
                notes=notes
            )
            db.session.add(rec)

        log = Log(event_type='Recording', description=f"Saved microphone recording '{final_filename}' ({nice_duration(duration)}).")
        db.session.add(log)
        db.session.commit()
        rec_dict = rec.to_dict()
    except Exception as e:
        logger.warning(f"Failed to register recording '{final_filename}' in library DB: {e}")
        db.session.rollback()

    if request.is_json or request.headers.get('Accept') == 'application/json':
        return jsonify({
            'success': True,
            'message': f"Recording '{final_filename}' saved to library successfully.",
            'recording': rec_dict,
            'audio_url': url_for('audio.serve_file', folder='recordings', filename=final_filename)
        })

    flash(f"Recording saved as '{final_filename}'.", 'success')
    return redirect(url_for('audio.recorder_view'))

@audio_bp.route('/audio/studio/upload', methods=['POST'])
@csrf.exempt
def studio_upload():
    """Uploads Web Audio API client browser recording blob directly into studio & saves to library."""
    if 'audio_data' not in request.files:
        return jsonify({'success': False, 'message': 'No audio data received'}), 400

    file = request.files['audio_data']
    custom_name = request.form.get('filename', '').strip()
    notes = request.form.get('notes', '').strip()

    timestamp_str = time.strftime('%Y%m%d_%H%M%S')
    if custom_name:
        stem = custom_name.rsplit('.', 1)[0].strip()
        clean_stem = secure_filename(stem)
        if not clean_stem:
            clean_stem = f"rec_{timestamp_str}"
        filename = f"{clean_stem}.wav"
    else:
        filename = f"rec_{timestamp_str}.wav"

    save_dir = current_app.config['RECORDINGS_FOLDER']
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, filename)

    # Stage the blob first so a silent/empty capture never replaces an existing take.
    part_path = save_path + '.part'
    try:
        file.save(part_path)
        level, peak_db, signal_msg = audio_processor.check_signal(part_path)
        if level == 'silent':
            os.remove(part_path)
            logger.warning(f"Rejected silent browser recording '{filename}' (peak {peak_db} dBFS)")
            return jsonify({'success': False, 'message': signal_msg, 'silent': True}), 422
        audio_processor.enhance_take(part_path)
        os.replace(part_path, save_path)

        duration = audio_processor.get_duration(save_path)
        peaks = audio_processor.extract_waveform_peaks(save_path, 100)

        # Directly save to Recording database library
        rec = Recording.query.filter_by(filename=filename).first()
        from datetime import datetime
        if not rec:
            rec = Recording(filename=filename, duration=duration, notes=notes or None, recorded_at=datetime.now())
            db.session.add(rec)
        else:
            rec.duration = duration
            rec.recorded_at = datetime.now()
            if notes:
                rec.notes = notes
        log = Log(event_type='Recording', description=f"Captured microphone recording '{filename}' ({nice_duration(duration)}).")
        db.session.add(log)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Web Audio recording captured and saved to library successfully',
            'filename': filename,
            'duration': duration,
            'peaks': peaks,
            'warning': signal_msg if level == 'low' else None,
            'recording': rec.to_dict(),
            'audio_url': url_for('audio.serve_file', folder='recordings', filename=filename)
        })
    except Exception as e:
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass
        return jsonify({'success': False, 'message': str(e)}), 500

@audio_bp.route('/audio/studio/process', methods=['POST'])
@csrf.exempt
def studio_process():
    """Applies DSP processing (trim, normalize, EQ presets, chime lead-in) to a voice take & saves to library."""
    data = request.get_json() or {}
    filename = os.path.basename(data.get('filename', '').strip())
    if not filename:
        return jsonify({'success': False, 'message': 'No filename provided'}), 400

    recordings_dir = current_app.config['RECORDINGS_FOLDER']
    input_path = os.path.join(recordings_dir, filename)
    if not os.path.exists(input_path):
        return jsonify({'success': False, 'message': f'File {filename} not found'}), 404

    start_sec = float(data.get('start_sec', 0.0))
    end_sec = float(data.get('end_sec', 0.0)) if data.get('end_sec') else None
    strip_silence = bool(data.get('strip_silence', False))
    gain_db = float(data.get('gain_db', 0.0))
    normalize = bool(data.get('normalize', True))
    preset = data.get('preset', 'studio_clean')
    chime_file = os.path.basename(data.get('chime_file') or '') or None

    # Resolve chime folder
    chime_folder = None
    if chime_file:
        notif_dir = current_app.config.get('NOTIFICATIONS_FOLDER', os.path.join(current_app.config['BASE_DIR'], 'audio', 'notifications'))
        uploads_dir = current_app.config['UPLOAD_FOLDER']
        if os.path.exists(os.path.join(notif_dir, chime_file)):
            chime_folder = notif_dir
        elif os.path.exists(os.path.join(uploads_dir, chime_file)):
            chime_folder = uploads_dir

    # Master output file
    base_stem = filename.rsplit('.', 1)[0]
    out_filename = f"{base_stem}_mastered.wav"
    out_path = os.path.join(recordings_dir, out_filename)

    try:
        _, duration, peaks = audio_processor.process_take(
            input_path=input_path,
            output_path=out_path,
            start_sec=start_sec,
            end_sec=end_sec,
            strip_silence_flag=strip_silence,
            gain_db=gain_db,
            normalize_flag=normalize,
            preset=preset,
            chime_file=chime_file,
            chime_folder=chime_folder
        )

        # Directly save/update mastered recording in database library
        rec = Recording.query.filter_by(filename=out_filename).first()
        if not rec:
            rec = Recording(filename=out_filename, duration=duration, notes=f"Mastered ({preset})")
            db.session.add(rec)
        else:
            rec.duration = duration
            rec.notes = f"Mastered ({preset})"
        log = Log(event_type='Recording', description=f"DSP Mastered voice recording '{out_filename}' ({nice_duration(duration)}).")
        db.session.add(log)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Audio processed and mastered successfully',
            'filename': out_filename,
            'duration': duration,
            'peaks': peaks,
            'recording': rec.to_dict(),
            'audio_url': url_for('audio.serve_file', folder='recordings', filename=out_filename)
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f'DSP error: {str(e)}'}), 500

@audio_bp.route('/audio/studio/broadcast', methods=['POST'])
@csrf.exempt
def studio_broadcast():
    """Immediately broadcasts a studio take over hardware speakers."""
    data = request.get_json() or {}
    filename = data.get('filename')
    title = data.get('title', 'Live Voice Broadcast')

    if not filename:
        return jsonify({'success': False, 'message': 'No audio file specified'}), 400

    file_path = resolve_audio_path(filename)
    success, msg = audio_player.play(file_path, f"{title}")
    if success:
        log = Log(event_type='Playback', description=f"Live broadcast from Voice Studio: '{title}' ({filename}).")
        db.session.add(log)
        db.session.commit()

    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@audio_bp.route('/audio/studio/queue', methods=['POST'])
@csrf.exempt
def studio_queue():
    """Adds a studio recording to the PA playback queue."""
    data = request.get_json() or {}
    filename = data.get('filename')
    title = data.get('title', 'Voice Announcement')

    if not filename:
        return jsonify({'success': False, 'message': 'No audio file specified'}), 400

    file_path = resolve_audio_path(filename)
    success, msg = audio_player.enqueue(file_path, f"{title}")
    return jsonify({'success': success, 'message': msg, 'status': audio_player.get_status()})

@audio_bp.route('/audio/studio/promote', methods=['POST'])
@csrf.exempt
def studio_promote():
    """Saves recording into Library and registers as a full Announcement."""
    data = request.get_json() or {}
    filename = os.path.basename(data.get('filename') or '')
    title = data.get('title', '').strip()
    category = data.get('category', 'General')
    description = data.get('description', '').strip()
    notes = data.get('notes', '').strip()

    if not filename:
        return jsonify({'success': False, 'message': 'No audio file specified'}), 400
    if not title:
        return jsonify({'success': False, 'message': 'Announcement title is required'}), 400

    # Validate the optional schedule up front so nothing is saved if it's bad
    schedule_now = data.get('schedule_now', False)
    clean_schedule = None
    if schedule_now:
        error, clean_schedule = validate_schedule_input(
            data.get('repeat_type', 'Daily'), data.get('schedule_date', ''), data.get('schedule_time', '08:00'))
        if error:
            return jsonify({'success': False, 'message': error}), 400
    file_path = resolve_audio_path(filename)
    duration = AudioPlayerManager.get_audio_duration(file_path)

    if clean_schedule:
        conflict = find_time_conflict(*clean_schedule, duration=duration)
        if conflict:
            return jsonify({'success': False, 'message': time_conflict_message(conflict)}), 409

    # 1. Save Recording model if not exists
    rec = Recording.query.filter_by(filename=filename).first()
    if not rec:
        rec = Recording(filename=filename, duration=duration, notes=notes or description)
        db.session.add(rec)

    # 2. Create Announcement model
    ann = Announcement(
        title=title,
        category=category,
        description=description,
        audio_file=filename,
        duration=duration
    )
    db.session.add(ann)

    log = Log(event_type='System', description=f"Promoted Voice Recording '{filename}' to Announcement '{title}' ({category}).")
    db.session.add(log)
    db.session.commit()

    # 3. Handle optional immediate schedule (validated above)
    if clean_schedule:
        repeat_type, schedule_date, schedule_time = clean_schedule
        sched = Schedule(
            announcement_id=ann.id,
            repeat_type=repeat_type,
            schedule_date=schedule_date,
            schedule_time=schedule_time,
            enabled=True
        )
        db.session.add(sched)
        db.session.commit()

    return jsonify({
        'success': True,
        'message': f"Announcement '{title}' created successfully!",
        'announcement_id': ann.id
    })

@audio_bp.route('/audio/studio/schedule', methods=['POST'])
@csrf.exempt
def studio_schedule():
    """Schedules a voice recording directly."""
    data = request.get_json() or {}
    filename = os.path.basename(data.get('filename') or '')
    title = data.get('title', 'Voice Announcement')
    schedule_time = data.get('schedule_time', '').strip()
    repeat_type = data.get('repeat_type', 'Daily')
    schedule_date = data.get('schedule_date', '')

    if not filename or not schedule_time:
        return jsonify({'success': False, 'message': 'Filename and playback time are required'}), 400

    error, clean = validate_schedule_input(repeat_type, schedule_date, schedule_time)
    if error:
        return jsonify({'success': False, 'message': error}), 400
    repeat_type, schedule_date, schedule_time = clean

    ann = Announcement.query.filter_by(audio_file=filename).first()
    if ann:
        duplicate = Schedule.find_duplicate(ann.id, repeat_type, schedule_date, schedule_time)
        if duplicate:
            repeat, date_str, time_str = duplicate.slot
            when = f"{repeat} {nice_date(date_str)} at {nice_time(time_str)}" if date_str else f"{repeat} at {nice_time(time_str)}"
            return jsonify({
                'success': False,
                'message': f"Duplicate schedule declined: '{ann.title}' is already scheduled ({when})."
            }), 409

    duration = ann.duration if ann and ann.duration else \
        AudioPlayerManager.get_audio_duration(resolve_audio_path(filename))
    conflict = find_time_conflict(repeat_type, schedule_date, schedule_time, duration=duration)
    if conflict:
        return jsonify({'success': False, 'message': time_conflict_message(conflict)}), 409

    if not ann:
        ann = Announcement(
            title=title,
            category='General',
            description=f"Auto-created from voice recording {filename}",
            audio_file=filename,
            duration=duration
        )
        db.session.add(ann)
        db.session.commit()

    sched = Schedule(
        announcement_id=ann.id,
        repeat_type=repeat_type,
        schedule_date=schedule_date,
        schedule_time=schedule_time,
        enabled=True
    )
    db.session.add(sched)
    db.session.commit()

    _log_event = Log(event_type='Schedule', description=f"Scheduled voice announcement '{ann.title}' ({repeat_type} at {nice_time(schedule_time)}).")
    db.session.add(_log_event)
    db.session.commit()

    return jsonify({'success': True, 'message': f"Scheduled '{ann.title}' for {repeat_type} at {nice_time(schedule_time)}"})

@audio_bp.route('/audio/file/<folder>/<filename>')
def serve_file(folder, filename):
    target_dir = folder_path(folder)
    if not target_dir:
        return "Invalid folder", 400

    return send_from_directory(target_dir, os.path.basename(filename))

@audio_bp.route('/audio/delete/<folder>/<filename>', methods=['POST'])
@csrf.exempt
def delete_file(folder, filename):
    filename = os.path.basename(filename)
    is_json_req = request.is_json or request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.path.startswith('/api/')

    if filename in PROTECTED_SYSTEM_FILES:
        if is_json_req:
            return jsonify({'success': False, 'message': f"'{filename}' is a protected system file and cannot be deleted."}), 403
        flash(f"'{filename}' is the default system notification sound and cannot be deleted.", 'warning')
        return redirect(url_for('audio.library'))

    if folder == 'uploads':
        target_dir = current_app.config['UPLOAD_FOLDER']
    elif folder == 'recordings':
        target_dir = current_app.config['RECORDINGS_FOLDER']
        rec = Recording.query.filter_by(filename=filename).first()
        if rec:
            db.session.delete(rec)
            db.session.commit()
    else:
        if is_json_req:
            return jsonify({'success': False, 'message': 'Invalid folder'}), 400
        flash('Invalid request.', 'danger')
        return redirect(url_for('audio.library'))

    filepath = os.path.join(target_dir, filename)
    if os.path.exists(filepath):
        import gc
        try:
            audio_player.stop()
            audio_player.force_release_file(filepath)
            gc.collect()
        except Exception:
            pass

        deleted = False
        for attempt in range(8):
            try:
                os.remove(filepath)
                deleted = True
                break
            except Exception:
                gc.collect()
                time.sleep(0.15)

        if not deleted:
            try:
                trash_dir = os.path.join(target_dir, ".trash")
                os.makedirs(trash_dir, exist_ok=True)
                trash_path = os.path.join(trash_dir, f"{filename}_{int(time.time())}.tmp")
                os.rename(filepath, trash_path)
                deleted = True
            except Exception:
                pass

        if deleted:
            log = Log(event_type='System', description=f"Deleted audio file '{filename}' from {folder}.")
            db.session.add(log)
            db.session.commit()
            if is_json_req:
                return jsonify({'success': True, 'message': f"File '{filename}' deleted successfully."})
            flash(f"File '{filename}' deleted successfully.", 'info')
        else:
            if is_json_req:
                return jsonify({'success': False, 'message': f"File '{filename}' is currently locked. Please stop playback and try again."}), 409
            flash(f"File '{filename}' is currently locked. Please stop playback and try again.", 'warning')
    else:
        if is_json_req:
            return jsonify({'success': True, 'message': f"File '{filename}' removed."})
        flash(f"File '{filename}' removed.", 'info')

    return redirect(request.referrer or url_for('audio.library'))
