import os
import json
from datetime import datetime
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
    send_from_directory
)

from app.models import db, AnnouncementSequence, AnnouncementSequenceItem, Log, Announcement, Recording, Setting, TTSAnnouncement, \
    find_time_conflict, time_conflict_message
from app.tts import voice_registry, sanitize_text, generate_speech, build_output_filename, TTSGenerationError
from app.audio.player import AudioPlayerManager
from app.audio.paths import resolve_audio_path, locate_audio_folder
from app.sequences.runner import sequence_runner

sequences_bp = Blueprint('sequences', __name__)

PLAYLIST_CATEGORY = 'Sequence'
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def _log(event_type, description):
    db.session.add(Log(event_type=event_type, description=description))
    db.session.commit()


def _get_audio_library_files():
    """Returns list of real audio files (Uploads, Recordings) and saved TTS Announcements for selector dropdowns."""
    files = []
    seen_filenames = set()

    # 1. Saved TTS Announcements from DB
    try:
        tts_announcements = TTSAnnouncement.query.order_by(TTSAnnouncement.created_at.desc()).all()
        for tts in tts_announcements:
            if not tts.audio_filename or tts.audio_filename in seen_filenames:
                continue
            path = resolve_audio_path(tts.audio_filename, current_app.config)
            if os.path.exists(path):
                dur = tts.duration or AudioPlayerManager.get_audio_duration(path)
                seen_filenames.add(tts.audio_filename)
                files.append({
                    'filename': tts.audio_filename,
                    'title': f"[TTS] {tts.title}",
                    'duration': round(dur, 1)
                })
    except Exception as e:
        current_app.logger.warning(f"Error querying TTS announcements for audio library: {e}")

    # 2. Uploads directory files
    upload_dir = current_app.config['UPLOAD_FOLDER']
    if os.path.exists(upload_dir):
        for name in sorted(os.listdir(upload_dir)):
            if name.lower().endswith(('.wav', '.mp3', '.ogg', '.flac')) and name not in seen_filenames:
                path = os.path.join(upload_dir, name)
                dur = AudioPlayerManager.get_audio_duration(path)
                seen_filenames.add(name)
                files.append({
                    'filename': name,
                    'title': name,
                    'duration': round(dur, 1)
                })

    # 3. Recordings directory files
    rec_dir = current_app.config['RECORDINGS_FOLDER']
    if os.path.exists(rec_dir):
        for name in sorted(os.listdir(rec_dir)):
            if name.lower().endswith(('.wav', '.mp3', '.ogg', '.flac')) and name not in seen_filenames:
                path = os.path.join(rec_dir, name)
                dur = AudioPlayerManager.get_audio_duration(path)
                seen_filenames.add(name)
                files.append({
                    'filename': name,
                    'title': name,
                    'duration': round(dur, 1)
                })

    return files


def _parse_items_from_request(req):
    """Parses JSON or form data sequence items."""
    items_raw = req.form.get('items_json')
    if not items_raw and req.is_json:
        data = req.get_json(silent=True) or {}
        items_raw = data.get('items')

    if isinstance(items_raw, str):
        try:
            items_list = json.loads(items_raw)
        except Exception:
            items_list = []
    elif isinstance(items_raw, list):
        items_list = items_raw
    else:
        items_list = []

    parsed = []
    for order, item_data in enumerate(items_list, start=1):
        if not isinstance(item_data, dict):
            continue
        
        itype = item_data.get('item_type') or item_data.get('type')
        if itype in ('TTS', 'Text-to-Speech'):
            itype = AnnouncementSequenceItem.TYPE_TTS
        else:
            itype = AnnouncementSequenceItem.TYPE_AUDIO

        delay = 0
        try:
            delay = max(0, int(item_data.get('delay_after', 0)))
        except (TypeError, ValueError):
            delay = 0

        if itype == AnnouncementSequenceItem.TYPE_TTS:
            text = sanitize_text(item_data.get('tts_text') or item_data.get('text') or '', 5000)
            if not text:
                continue
            
            rate = 1.0
            try:
                rate = float(item_data.get('tts_speech_rate', 1.0))
                rate = max(0.5, min(2.0, rate))
            except (TypeError, ValueError):
                rate = 1.0

            vol = 100
            try:
                vol = max(0, min(100, int(item_data.get('tts_volume', 100))))
            except (TypeError, ValueError):
                vol = 100

            # Approximate duration for TTS: ~15 chars per second at 1.0 rate
            approx_dur = round(len(text) / (15.0 * rate), 1)

            parsed.append(AnnouncementSequenceItem(
                item_order=order,
                item_type=AnnouncementSequenceItem.TYPE_TTS,
                tts_text=text,
                tts_voice_model=(item_data.get('tts_voice_model') or item_data.get('voice_model') or '').strip() or None,
                tts_gender=(item_data.get('tts_gender') or item_data.get('gender') or 'Neutral').strip(),
                tts_speech_rate=rate,
                tts_volume=vol,
                delay_after=delay,
                duration=approx_dur
            ))
        else:
            audio_file = (item_data.get('audio_file') or item_data.get('file') or '').strip()
            if not audio_file:
                continue

            path = os.path.join(current_app.config['UPLOAD_FOLDER'], audio_file)
            if not os.path.exists(path):
                path = os.path.join(current_app.config['RECORDINGS_FOLDER'], audio_file)
            dur = AudioPlayerManager.get_audio_duration(path) if os.path.exists(path) else 0.0

            parsed.append(AnnouncementSequenceItem(
                item_order=order,
                item_type=AnnouncementSequenceItem.TYPE_AUDIO,
                audio_file=audio_file,
                delay_after=delay,
                duration=round(dur, 1)
            ))

    return parsed


@sequences_bp.route('/sequences')
def index():
    search_query = request.args.get('search', '').strip()
    status_filter = request.args.get('status', '').strip()

    query = AnnouncementSequence.query
    if search_query:
        query = query.outerjoin(AnnouncementSequence.items).filter(
            db.or_(
                AnnouncementSequence.name.ilike(f'%{search_query}%'),
                AnnouncementSequenceItem.tts_text.ilike(f'%{search_query}%'),
                AnnouncementSequenceItem.audio_file.ilike(f'%{search_query}%')
            )
        ).distinct()

    if status_filter and status_filter != 'All':
        query = query.filter(AnnouncementSequence.status == status_filter)
    else:
        query = query.filter(AnnouncementSequence.status != AnnouncementSequence.STATUS_ARCHIVED)

    sequences = query.order_by(AnnouncementSequence.created_at.desc()).all()

    voices_dir = current_app.config['VOICES_FOLDER']
    os.makedirs(voices_dir, exist_ok=True)
    voices = voice_registry.list_voices(voices_dir)
    audio_files = _get_audio_library_files()

    return render_template(
        'sequences.html',
        sequences=sequences,
        voices=voices,
        audio_files=audio_files,
        weekdays=WEEKDAYS,
        statuses=('All', 'Draft', 'Scheduled', 'Archived'),
        search_query=search_query,
        selected_status=status_filter or 'All',
        runner_status=sequence_runner.get_status()
    )


@sequences_bp.route('/sequences/archive/<int:id>', methods=['POST'])
def archive(id):
    seq = AnnouncementSequence.query.get_or_404(id)
    if seq.status == AnnouncementSequence.STATUS_ARCHIVED:
        seq.status = AnnouncementSequence.STATUS_DRAFT
        msg = f"Sequence '{seq.name}' unarchived."
    else:
        seq.status = AnnouncementSequence.STATUS_ARCHIVED
        msg = f"Sequence '{seq.name}' archived."

    db.session.commit()
    _log('Sequence', msg)

    if request.is_json:
        return jsonify({'success': True, 'message': msg, 'status': seq.status})

    flash(msg, 'info')
    return redirect(url_for('sequences.index'))


def _apply_sequence_schedule(seq, repeat_type, schedule_date, schedule_time):
    """Validates and stores schedule fields for an announcement sequence. Returns error message or None."""
    if repeat_type not in AnnouncementSequence.REPEAT_TYPES:
        return f"Unsupported repeat type '{repeat_type}'."

    if not schedule_time:
        return 'Schedule time is required.'

    try:
        datetime.strptime(schedule_time[:5], '%H:%M')
    except ValueError:
        return 'Schedule time must use the HH:MM 24-hour format.'

    if repeat_type == 'Once':
        if not schedule_date:
            schedule_date = datetime.now().strftime('%Y-%m-%d')
        try:
            datetime.strptime(schedule_date, '%Y-%m-%d')
        except ValueError:
            return 'Schedule date must use the YYYY-MM-DD format.'
    elif repeat_type == 'Weekly':
        if schedule_date not in WEEKDAYS:
            return 'Select a weekday for a weekly schedule.'
    elif repeat_type == 'Monthly':
        try:
            day = int(schedule_date)
            if not 1 <= day <= 31:
                raise ValueError()
            schedule_date = str(day)
        except (TypeError, ValueError):
            return 'Select a day of the month (1-31) for a monthly schedule.'
    else:  # Daily
        schedule_date = None

    conflict = find_time_conflict(repeat_type, schedule_date, schedule_time,
                                  exclude=('seq', seq.id) if seq.id else None)
    if conflict:
        return time_conflict_message(conflict)

    seq.repeat_type = repeat_type
    seq.schedule_date = schedule_date
    seq.schedule_time = schedule_time[:5]
    seq.status = AnnouncementSequence.STATUS_SCHEDULED
    return None


@sequences_bp.route('/sequences/create', methods=['POST'])
def create():
    name = request.form.get('name', '').strip()
    if not name and request.is_json:
        data = request.get_json(silent=True) or {}
        name = data.get('name', '').strip()

    if not name:
        if request.is_json:
            return jsonify({'success': False, 'message': 'Sequence name is required.'}), 400
        flash('Sequence name is required.', 'danger')
        return redirect(url_for('sequences.index'))

    items = _parse_items_from_request(request)
    if not items:
        msg = 'At least one valid Text-to-Speech or Audio item is required.'
        if request.is_json:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('sequences.index'))

    seq = AnnouncementSequence(name=name, status=AnnouncementSequence.STATUS_DRAFT)
    seq.items = items

    # Check for optional schedule parameters directly submitted from the form
    schedule_now = request.form.get('schedule_now') == 'on'
    if schedule_now:
        repeat_type = request.form.get('repeat_type', 'Once').strip()
        schedule_date = (request.form.get('schedule_date') or '').strip()
        schedule_time = (request.form.get('schedule_time') or '').strip()
        err = _apply_sequence_schedule(seq, repeat_type, schedule_date, schedule_time)
        if err:
            flash(f"Sequence created, but scheduling failed: {err}", 'warning')

    db.session.add(seq)
    db.session.commit()

    _log('Sequence', f"Announcement Sequence Created - '{name}' with {len(items)} items.")

    if request.is_json:
        return jsonify({
            'success': True,
            'message': f"Sequence '{name}' created with {len(items)} items.",
            'sequence': seq.to_dict()
        })

    msg = f"Sequence '{name}' created with {len(items)} items."
    if seq.status == AnnouncementSequence.STATUS_SCHEDULED:
        msg += f" Scheduled: {seq.schedule_summary}."
    flash(msg, 'success')
    return redirect(url_for('sequences.index'))


@sequences_bp.route('/sequences/edit/<int:id>', methods=['POST'])
def edit(id):
    seq = AnnouncementSequence.query.get_or_404(id)

    name = request.form.get('name', '').strip()
    if not name and request.is_json:
        data = request.get_json(silent=True) or {}
        name = data.get('name', '').strip()

    if not name:
        msg = 'Sequence name cannot be empty.'
        if request.is_json:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('sequences.index'))

    items = _parse_items_from_request(request)
    if not items:
        msg = 'Sequence must have at least one item.'
        if request.is_json:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('sequences.index'))

    seq.name = name
    # Replace items
    for old_item in list(seq.items):
        db.session.delete(old_item)
    seq.items = items

    schedule_error = None
    schedule_now = request.form.get('schedule_now') == 'on'
    if schedule_now:
        repeat_type = request.form.get('repeat_type', 'Once').strip()
        schedule_date = (request.form.get('schedule_date') or '').strip()
        schedule_time = (request.form.get('schedule_time') or '').strip()
        schedule_error = _apply_sequence_schedule(seq, repeat_type, schedule_date, schedule_time)

    db.session.commit()
    _log('Sequence', f"Announcement Sequence Updated - '{name}' ({len(items)} items).")

    if request.is_json:
        return jsonify({
            'success': True,
            'message': f"Sequence '{name}' updated successfully."
                       + (f" Schedule not changed: {schedule_error}" if schedule_error else ''),
            'sequence': seq.to_dict()
        })

    if schedule_error:
        flash(f"Sequence '{name}' updated, but the schedule was not changed: {schedule_error}", 'warning')
    else:
        flash(f"Sequence '{name}' updated successfully.", 'success')
    return redirect(url_for('sequences.index'))


@sequences_bp.route('/sequences/delete/<int:id>', methods=['POST'])
def delete(id):
    seq = AnnouncementSequence.query.get_or_404(id)
    name = seq.name

    db.session.delete(seq)
    db.session.commit()

    _log('Sequence', f"Announcement Sequence Deleted - '{name}'.")
    
    if request.is_json:
        return jsonify({'success': True, 'message': f"Sequence '{name}' deleted."})

    flash(f"Sequence '{name}' deleted.", 'info')
    return redirect(url_for('sequences.index'))


@sequences_bp.route('/sequences/duplicate/<int:id>', methods=['POST'])
def duplicate(id):
    source = AnnouncementSequence.query.get_or_404(id)

    copy_seq = AnnouncementSequence(name=f"{source.name} (Copy)")
    copy_items = []
    for item in source.items:
        copy_items.append(AnnouncementSequenceItem(
            item_order=item.item_order,
            item_type=item.item_type,
            tts_text=item.tts_text,
            tts_voice_model=item.tts_voice_model,
            tts_gender=item.tts_gender,
            tts_speech_rate=item.tts_speech_rate,
            tts_volume=item.tts_volume,
            audio_file=item.audio_file,
            delay_after=item.delay_after,
            duration=item.duration
        ))
    copy_seq.items = copy_items
    db.session.add(copy_seq)
    db.session.commit()

    _log('Sequence', f"Announcement Sequence Duplicated - '{source.name}' to '{copy_seq.name}'.")

    if request.is_json:
        return jsonify({'success': True, 'message': f"Duplicated sequence as '{copy_seq.name}'.", 'sequence': copy_seq.to_dict()})

    flash(f"Duplicated sequence as '{copy_seq.name}'.", 'success')
    return redirect(url_for('sequences.index'))


@sequences_bp.route('/sequences/schedule/<int:id>', methods=['POST'])
def schedule(id):
    seq = AnnouncementSequence.query.get_or_404(id)

    repeat_type = request.form.get('repeat_type', 'Once').strip()
    schedule_date = (request.form.get('schedule_date') or '').strip()
    schedule_time = (request.form.get('schedule_time') or '').strip()

    err = _apply_sequence_schedule(seq, repeat_type, schedule_date, schedule_time)
    if err:
        flash(err, 'danger')
        return redirect(url_for('sequences.index'))

    db.session.commit()
    _log('Schedule', f"Sequence Schedule Created - '{seq.name}' set to {seq.schedule_summary}.")

    flash(f"Sequence '{seq.name}' scheduled: {seq.schedule_summary}.", 'success')
    return redirect(url_for('sequences.index'))


@sequences_bp.route('/sequences/schedule/<int:id>/cancel', methods=['POST'])
def cancel_schedule(id):
    seq = AnnouncementSequence.query.get_or_404(id)

    seq.repeat_type = 'None'
    seq.schedule_date = None
    seq.schedule_time = None
    seq.status = AnnouncementSequence.STATUS_DRAFT
    db.session.commit()

    _log('Schedule', f"Cancelled automatic schedule for sequence '{seq.name}'.")
    flash(f"Schedule cancelled for sequence '{seq.name}'.", 'info')
    return redirect(url_for('sequences.index'))


# ---------------------------------------------------------------------------
# Execution & Control APIs
# ---------------------------------------------------------------------------

@sequences_bp.route('/api/sequences/play/<int:id>', methods=['POST'])
def play_api(id):
    seq = AnnouncementSequence.query.get_or_404(id)
    if not seq.items:
        return jsonify({'success': False, 'message': 'Sequence has no items.'}), 400

    app_obj = current_app._get_current_object()
    success, msg = sequence_runner.play_sequence(seq.id, app_obj)
    return jsonify({
        'success': success,
        'message': msg,
        'status': sequence_runner.get_status()
    })


@sequences_bp.route('/api/sequences/pause', methods=['POST'])
def pause_api():
    success, msg = sequence_runner.pause()
    return jsonify({'success': success, 'message': msg, 'status': sequence_runner.get_status()})


@sequences_bp.route('/api/sequences/resume', methods=['POST'])
def resume_api():
    success, msg = sequence_runner.resume()
    return jsonify({'success': success, 'message': msg, 'status': sequence_runner.get_status()})


@sequences_bp.route('/api/sequences/stop', methods=['POST'])
def stop_api():
    success, msg = sequence_runner.stop()
    return jsonify({'success': success, 'message': msg, 'status': sequence_runner.get_status()})


@sequences_bp.route('/api/sequences/skip', methods=['POST'])
def skip_api():
    success, msg = sequence_runner.skip_item()
    return jsonify({'success': success, 'message': msg, 'status': sequence_runner.get_status()})


@sequences_bp.route('/api/sequences/status')
def status_api():
    return jsonify({'success': True, 'status': sequence_runner.get_status()})


@sequences_bp.route('/api/sequences/preview_item', methods=['POST'])
def preview_item():
    """Generates preview audio for a single sequence item."""
    data = request.get_json(silent=True) or request.form
    itype = data.get('item_type') or data.get('type')
    
    if itype in ('TTS', 'Text-to-Speech'):
        text = sanitize_text(data.get('tts_text') or data.get('text') or '', 5000)
        if not text:
            return jsonify({'success': False, 'message': 'Text cannot be empty.'}), 400
        
        voice_id = (data.get('tts_voice_model') or data.get('voice_model') or '').strip()
        gender = (data.get('tts_gender') or data.get('gender') or 'Neutral').strip()
        rate = float(data.get('tts_speech_rate', 1.0))
        vol = int(data.get('tts_volume', 100))

        voices_dir = current_app.config['VOICES_FOLDER']
        voice, warning = voice_registry.resolve(voice_id, gender, voices_dir)
        if voice is None:
            return jsonify({'success': False, 'message': 'No offline voice models available.'}), 400

        preview_dir = os.path.join(current_app.config['GENERATED_FOLDER'], 'previews')
        os.makedirs(preview_dir, exist_ok=True)
        filename = f'seq_item_preview_{int(datetime.now().timestamp()*1000)}.wav'
        out_path = os.path.join(preview_dir, filename)

        try:
            generate_speech(
                text,
                out_path,
                voice=voice,
                rate=rate,
                volume=vol,
                sample_rate=current_app.config['TTS_SAMPLE_RATE'],
                engine_preference=current_app.config['TTS_ENGINE_PREFERENCE']
            )
            return jsonify({
                'success': True,
                'audio_url': url_for('tts.serve_preview', filename=filename),
                'duration': round(AudioPlayerManager.get_audio_duration(out_path), 1)
            })
        except TTSGenerationError as e:
            return jsonify({'success': False, 'message': str(e)}), 400

    else:
        audio_file = (data.get('audio_file') or data.get('file') or '').strip()
        if not audio_file:
            return jsonify({'success': False, 'message': 'No audio file selected.'}), 400

        path = resolve_audio_path(audio_file, current_app.config)
        if os.path.exists(path):
            folder = locate_audio_folder(audio_file, current_app.config) or 'uploads'
            audio_url = url_for('audio.serve_file', folder=folder, filename=os.path.basename(path))
        else:
            return jsonify({'success': False, 'message': f"Audio file '{audio_file}' not found."}), 404

        return jsonify({'success': True, 'audio_url': audio_url})
