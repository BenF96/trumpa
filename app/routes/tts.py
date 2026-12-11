"""
Offline Text-to-Speech module for TRUMPA.

Administrators author an announcement as text; the local TTS engine renders it
to a WAV under `audio/generated/`, the metadata is stored in SQLite, and the
result can be played immediately, queued, or scheduled for automatic playback.

Every route in this blueprint works with no network connection.
"""

import os
import time
from datetime import datetime

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from app.audio.player import AudioPlayerManager, audio_player
from app.models import db, Announcement, Log, TTSAnnouncement, Setting, \
    find_time_conflict, time_conflict_message
from app.tts import (
    TTSGenerationError,
    build_output_filename,
    engine_status,
    generate_speech,
    sanitize_text,
    voice_registry,
)

tts_bp = Blueprint('tts', __name__)

# Category applied to the playlist entry mirroring a generated announcement.
PLAYLIST_CATEGORY = 'Text-to-Speech'

PREVIEW_SUBDIR = 'previews'

STATUS_FILTERS = ('All', 'Draft', 'Generated', 'Scheduled', 'Archived')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _generated_dir():
    path = current_app.config['GENERATED_FOLDER']
    os.makedirs(path, exist_ok=True)
    return path


def _preview_dir():
    path = os.path.join(current_app.config['GENERATED_FOLDER'], PREVIEW_SUBDIR)
    os.makedirs(path, exist_ok=True)
    return path


def _voices_dir():
    path = current_app.config['VOICES_FOLDER']
    os.makedirs(path, exist_ok=True)
    return path


def _log(event_type, description):
    db.session.add(Log(event_type=event_type, description=description))
    db.session.commit()


def _clamp_rate(value):
    cfg = current_app.config
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return cfg['TTS_DEFAULT_RATE']
    return max(cfg['TTS_MIN_RATE'], min(cfg['TTS_MAX_RATE'], rate))


def _clamp_volume(value):
    try:
        volume = int(float(value))
    except (TypeError, ValueError):
        return current_app.config['TTS_DEFAULT_VOLUME']
    return max(0, min(100, volume))


def _clean_text(raw):
    """Validates announcement text, returning (text, error_message)."""
    text = sanitize_text(raw, current_app.config['TTS_MAX_TEXT_LENGTH'])
    if not text:
        return '', 'Announcement text cannot be empty.'
    return text, None


def _validate_voice(voice_id):
    """Confirms a submitted voice id maps to an installed model."""
    if not voice_id:
        return None
    voice = voice_registry.get_voice(voice_id, _voices_dir())
    if voice is None:
        return f"Voice model '{voice_id}' is not installed on this device."
    return None


def _prune_previews():
    """Keeps only the most recent TTS_PREVIEW_KEEP preview files on disk."""
    keep = current_app.config['TTS_PREVIEW_KEEP']
    directory = _preview_dir()
    try:
        files = [
            os.path.join(directory, name)
            for name in os.listdir(directory)
            if name.lower().endswith('.wav')
        ]
    except OSError:
        return

    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for stale in files[keep:]:
        try:
            os.remove(stale)
        except OSError:
            pass


def _delete_audio(filename):
    """Removes a generated WAV, releasing the player's handle first on Windows."""
    if not filename:
        return
    path = os.path.join(_generated_dir(), os.path.basename(filename))
    if not os.path.exists(path):
        return

    try:
        if audio_player.current_file and os.path.samefile(audio_player.current_file, path):
            audio_player.stop()
            audio_player.force_release_file(path)
    except (OSError, ValueError):
        pass

    for _ in range(5):
        try:
            os.remove(path)
            return
        except OSError:
            time.sleep(0.15)


def _sync_playlist_entry(tts):
    """
    Mirrors a generated announcement into the standard announcement playlist so
    it appears alongside uploads/recordings and can use the existing scheduler.
    """
    if not tts.audio_filename:
        return None

    announcement = tts.linked_announcement
    if announcement is None:
        announcement = Announcement(
            title=tts.title,
            description=tts.text_preview,
            audio_file=tts.audio_filename,
            duration=tts.duration,
            category=PLAYLIST_CATEGORY,
        )
        db.session.add(announcement)
        db.session.flush()
        tts.linked_announcement_id = announcement.id
    else:
        announcement.title = tts.title
        announcement.description = tts.text_preview
        announcement.audio_file = tts.audio_filename
        announcement.duration = tts.duration

    return announcement


def _generate_for(tts):
    """
    Renders `tts.announcement_text` to a WAV and updates the row in place.

    Returns the engine metadata dict. Raises TTSGenerationError on failure; the
    caller is responsible for logging and reporting.
    """
    cfg = current_app.config
    voices_dir = _voices_dir()
    output_dir = _generated_dir()

    voice, warning = voice_registry.resolve(tts.voice_model, tts.gender, voices_dir)
    if voice is None:
        raise TTSGenerationError(
            'No offline voice models are available. Install Piper TTS or eSpeak NG.'
        )

    filename = build_output_filename(tts.title, output_dir)
    out_path = os.path.join(output_dir, filename)

    result = generate_speech(
        tts.announcement_text,
        out_path,
        voice=voice,
        rate=tts.speech_rate,
        volume=tts.volume,
        sample_rate=cfg['TTS_SAMPLE_RATE'],
        engine_preference=cfg['TTS_ENGINE_PREFERENCE'],
        retries=cfg['TTS_GENERATE_RETRIES'],
        timeout=cfg['TTS_TIMEOUT_SECONDS'],
        max_text_length=cfg['TTS_MAX_TEXT_LENGTH'],
    )

    # Replace any previous rendering only once the new one succeeded.
    previous = tts.audio_filename
    if previous and previous != filename:
        _delete_audio(previous)

    tts.audio_filename = filename
    tts.audio_path = out_path
    tts.duration = AudioPlayerManager.get_audio_duration(out_path)
    tts.voice_model = voice['id']
    if tts.status in (TTSAnnouncement.STATUS_DRAFT, TTSAnnouncement.STATUS_ARCHIVED):
        tts.status = TTSAnnouncement.STATUS_GENERATED

    _sync_playlist_entry(tts)

    result['warning'] = warning
    result['filename'] = filename
    result['duration'] = round(tts.duration, 1)
    result['voice_display'] = voice['display_name']
    return result


def _apply_schedule(tts, repeat_type, schedule_date, schedule_time):
    """Validates and stores schedule fields. Returns an error string or None."""
    if repeat_type not in TTSAnnouncement.REPEAT_TYPES:
        return f"Unsupported repeat type '{repeat_type}'."

    if not schedule_time:
        return 'A schedule time is required.'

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
        weekdays = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
        if schedule_date not in weekdays:
            return 'Select a weekday for a weekly schedule.'
    elif repeat_type == 'Monthly':
        try:
            day = int(schedule_date)
        except (TypeError, ValueError):
            return 'Select a day of the month for a monthly schedule.'
        if not 1 <= day <= 31:
            return 'Day of month must be between 1 and 31.'
        schedule_date = str(day)
    else:  # Daily
        schedule_date = None

    conflict = find_time_conflict(repeat_type, schedule_date, schedule_time,
                                  exclude=('tts', tts.id) if tts.id else None)
    if conflict:
        return time_conflict_message(conflict)

    tts.repeat_type = repeat_type
    tts.schedule_date = schedule_date
    tts.schedule_time = schedule_time[:5]
    tts.status = TTSAnnouncement.STATUS_SCHEDULED
    tts.last_played = None
    return None


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

@tts_bp.route('/tts')
def index():
    search_query = request.args.get('search', '').strip()
    status_filter = request.args.get('status', '').strip()

    query = TTSAnnouncement.query
    if search_query:
        query = query.filter(
            (TTSAnnouncement.title.ilike(f'%{search_query}%'))
            | (TTSAnnouncement.announcement_text.ilike(f'%{search_query}%'))
        )

    if status_filter and status_filter != 'All':
        query = query.filter_by(status=status_filter)
    else:
        # Archived announcements stay out of the default view.
        query = query.filter(TTSAnnouncement.status != TTSAnnouncement.STATUS_ARCHIVED)

    announcements = query.order_by(TTSAnnouncement.created_at.desc()).all()

    voices_dir = _voices_dir()
    voices = voice_registry.list_voices(voices_dir, use_cache=False)
    engines = engine_status(current_app.config['TTS_ENGINE_PREFERENCE'], use_cache=False)

    return render_template(
        'tts.html',
        announcements=announcements,
        voices=voices,
        engines=engines,
        engine_ready=any(e['available'] for e in engines),
        voices_dir=voices_dir,
        statuses=STATUS_FILTERS,
        search_query=search_query,
        selected_status=status_filter or 'All',
        min_rate=current_app.config['TTS_MIN_RATE'],
        max_rate=current_app.config['TTS_MAX_RATE'],
        default_rate=current_app.config['TTS_DEFAULT_RATE'],
        default_volume=current_app.config['TTS_DEFAULT_VOLUME'],
        max_text_length=current_app.config['TTS_MAX_TEXT_LENGTH'],
        weekdays=('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'),
    )


# ---------------------------------------------------------------------------
# Announcement CRUD
# ---------------------------------------------------------------------------

@tts_bp.route('/tts/create', methods=['POST'])
def create():
    title = request.form.get('title', '').strip()
    text, text_error = _clean_text(request.form.get('announcement_text', ''))
    voice_model = request.form.get('voice_model', '').strip()
    gender = request.form.get('gender', 'Neutral').strip() or 'Neutral'
    generate_now = request.form.get('generate_now') == 'on'

    if not title:
        flash('Announcement title is required.', 'danger')
        return redirect(url_for('tts.index'))

    if text_error:
        flash(text_error, 'danger')
        return redirect(url_for('tts.index'))

    voice_error = _validate_voice(voice_model)
    if voice_error:
        flash(voice_error, 'danger')
        return redirect(url_for('tts.index'))

    tts = TTSAnnouncement(
        title=title,
        announcement_text=text,
        voice_model=voice_model or None,
        gender=gender,
        speech_rate=_clamp_rate(request.form.get('speech_rate')),
        volume=_clamp_volume(request.form.get('volume')),
    )
    db.session.add(tts)
    db.session.commit()

    _log('TTS', f"Announcement Created - text-to-speech announcement '{title}'.")

    if generate_now:
        try:
            result = _generate_for(tts)
            db.session.commit()
            _log(
                'TTS',
                f"Audio Generated - '{tts.title}' rendered by {result['engine_label']} "
                f"({result['duration']}s, {result['characters']} characters)."
            )
            message = f"Announcement '{title}' created and audio generated successfully."
            if result.get('warning'):
                message += f" {result['warning']}"
            flash(message, 'success')
        except TTSGenerationError as exc:
            db.session.rollback()
            _log('Error', f"Generation Failed - '{title}': {exc}")
            flash(f'Announcement saved, but audio generation failed: {exc}', 'danger')
    else:
        flash(f"Announcement '{title}' saved as a draft.", 'success')

    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/edit/<int:id>', methods=['POST'])
def edit(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    title = request.form.get('title', '').strip()
    text, text_error = _clean_text(request.form.get('announcement_text', ''))
    voice_model = request.form.get('voice_model', '').strip()

    if not title:
        flash('Announcement title cannot be empty.', 'danger')
        return redirect(url_for('tts.index'))

    if text_error:
        flash(text_error, 'danger')
        return redirect(url_for('tts.index'))

    voice_error = _validate_voice(voice_model)
    if voice_error:
        flash(voice_error, 'danger')
        return redirect(url_for('tts.index'))

    # Any change to the spoken content or voice invalidates the rendered audio.
    speech_rate = _clamp_rate(request.form.get('speech_rate'))
    volume = _clamp_volume(request.form.get('volume'))
    gender = request.form.get('gender', tts.gender).strip() or 'Neutral'

    audio_is_stale = (
        tts.has_audio
        and (
            text != tts.announcement_text
            or (voice_model or None) != tts.voice_model
            or gender != tts.gender
            or abs(speech_rate - (tts.speech_rate or 1.0)) > 1e-6
            or volume != tts.volume
        )
    )

    tts.title = title
    tts.announcement_text = text
    tts.voice_model = voice_model or None
    tts.gender = gender
    tts.speech_rate = speech_rate
    tts.volume = volume

    if tts.has_audio:
        _sync_playlist_entry(tts)

    db.session.commit()

    if audio_is_stale:
        flash(
            f"Announcement '{title}' updated. Regenerate the audio to apply the new "
            'text or voice settings.',
            'warning'
        )
    else:
        flash(f"Announcement '{title}' updated successfully.", 'success')

    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/delete/<int:id>', methods=['POST'])
def delete(id):
    tts = TTSAnnouncement.query.get_or_404(id)
    title = tts.title

    _delete_audio(tts.audio_filename)

    # Remove the mirrored playlist entry (and its schedules) alongside it.
    if tts.linked_announcement:
        db.session.delete(tts.linked_announcement)

    db.session.delete(tts)
    db.session.commit()

    _log('TTS', f"Announcement Deleted - text-to-speech announcement '{title}'.")
    flash(f"Announcement '{title}' deleted successfully.", 'info')
    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/duplicate/<int:id>', methods=['POST'])
def duplicate(id):
    source = TTSAnnouncement.query.get_or_404(id)

    copy = TTSAnnouncement(
        title=f'{source.title} (Copy)',
        announcement_text=source.announcement_text,
        voice_model=source.voice_model,
        gender=source.gender,
        speech_rate=source.speech_rate,
        volume=source.volume,
    )
    db.session.add(copy)
    db.session.commit()

    _log('TTS', f"Announcement Created - duplicated '{source.title}' as '{copy.title}'.")
    flash(f"Duplicated '{source.title}'. Generate audio for the copy when ready.", 'success')
    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/archive/<int:id>', methods=['POST'])
def archive(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    if tts.status == TTSAnnouncement.STATUS_ARCHIVED:
        tts.status = (
            TTSAnnouncement.STATUS_GENERATED if tts.has_audio else TTSAnnouncement.STATUS_DRAFT
        )
        message = f"Announcement '{tts.title}' restored from the archive."
    else:
        # Archiving cancels automatic playback.
        tts.status = TTSAnnouncement.STATUS_ARCHIVED
        tts.repeat_type = None
        tts.schedule_date = None
        tts.schedule_time = None
        message = f"Announcement '{tts.title}' archived."

    db.session.commit()
    _log('TTS', message)
    flash(message, 'info')
    return redirect(url_for('tts.index'))


# ---------------------------------------------------------------------------
# Generation & preview
# ---------------------------------------------------------------------------

@tts_bp.route('/api/tts/generate/<int:id>', methods=['POST'])
def generate(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    try:
        result = _generate_for(tts)
        db.session.commit()
    except TTSGenerationError as exc:
        db.session.rollback()
        _log('Error', f"Generation Failed - '{tts.title}': {exc}")
        return jsonify({'success': False, 'message': str(exc)}), 400

    _log(
        'TTS',
        f"Audio Generated - '{tts.title}' rendered by {result['engine_label']} "
        f"({result['duration']}s, {result['characters']} characters)."
    )

    return jsonify({
        'success': True,
        'message': f"Audio generated with {result['engine_label']}.",
        'warning': result.get('warning'),
        'announcement': tts.to_dict(),
        'audio_url': url_for('tts.serve_generated', filename=tts.audio_filename),
        'engine': result['engine_label'],
        'duration': result['duration'],
    })


@tts_bp.route('/api/tts/preview', methods=['POST'])
def preview():
    """Renders a throwaway WAV so the admin can hear the settings before saving."""
    data = request.get_json(silent=True) or request.form

    text, text_error = _clean_text(data.get('announcement_text', ''))
    if text_error:
        return jsonify({'success': False, 'message': text_error}), 400

    voice_id = (data.get('voice_model') or '').strip()
    voice_error = _validate_voice(voice_id)
    if voice_error:
        return jsonify({'success': False, 'message': voice_error}), 400

    gender = (data.get('gender') or 'Neutral').strip()
    rate = _clamp_rate(data.get('speech_rate'))
    volume = _clamp_volume(data.get('volume'))

    voice, warning = voice_registry.resolve(voice_id, gender, _voices_dir())
    if voice is None:
        return jsonify({
            'success': False,
            'message': 'No offline voice models are available. Install Piper TTS or eSpeak NG.',
        }), 400

    cfg = current_app.config
    preview_dir = _preview_dir()
    filename = f'preview_{int(time.time() * 1000)}.wav'
    out_path = os.path.join(preview_dir, filename)

    try:
        result = generate_speech(
            text,
            out_path,
            voice=voice,
            rate=rate,
            volume=volume,
            sample_rate=cfg['TTS_SAMPLE_RATE'],
            engine_preference=cfg['TTS_ENGINE_PREFERENCE'],
            retries=cfg['TTS_GENERATE_RETRIES'],
            timeout=cfg['TTS_TIMEOUT_SECONDS'],
            max_text_length=cfg['TTS_MAX_TEXT_LENGTH'],
        )
    except TTSGenerationError as exc:
        _log('Error', f'Generation Failed - preview synthesis: {exc}')
        return jsonify({'success': False, 'message': str(exc)}), 400

    _prune_previews()
    _log('TTS', f"Preview Played - previewed speech using {result['engine_label']}.")

    return jsonify({
        'success': True,
        'message': f"Preview rendered with {result['engine_label']}.",
        'warning': warning,
        'audio_url': url_for('tts.serve_preview', filename=filename),
        'engine': result['engine_label'],
        'voice': voice['display_name'],
        'duration': round(AudioPlayerManager.get_audio_duration(out_path), 1),
    })


@tts_bp.route('/tts/audio/<filename>')
def serve_generated(filename):
    return send_from_directory(_generated_dir(), os.path.basename(filename))


@tts_bp.route('/tts/preview/<filename>')
def serve_preview(filename):
    return send_from_directory(_preview_dir(), os.path.basename(filename))


@tts_bp.route('/tts/export/<int:id>')
def export(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    if not tts.has_audio:
        flash('Generate the audio before exporting this announcement.', 'warning')
        return redirect(url_for('tts.index'))

    directory = _generated_dir()
    if not os.path.exists(os.path.join(directory, tts.audio_filename)):
        flash('The generated audio file is missing from disk. Regenerate it first.', 'danger')
        return redirect(url_for('tts.index'))

    _log('TTS', f"Exported generated audio for '{tts.title}'.")
    return send_from_directory(
        directory,
        tts.audio_filename,
        as_attachment=True,
        download_name=f'{tts.title}.wav',
    )


# ---------------------------------------------------------------------------
# Playback
# ---------------------------------------------------------------------------

def _playable_path(tts):
    """Returns (path, error_message) for a generated announcement."""
    if not tts.has_audio:
        return None, 'Generate the audio before playing this announcement.'

    path = os.path.join(_generated_dir(), tts.audio_filename)
    if not os.path.exists(path):
        return None, 'The generated audio file is missing from disk. Regenerate it first.'
    return path, None


@tts_bp.route('/api/tts/play/<int:id>', methods=['POST'])
def play(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    path, error = _playable_path(tts)
    if error:
        return jsonify({'success': False, 'message': error}), 400

    success, message = audio_player.play(path, tts.title, tts.linked_announcement_id)
    if success:
        _log('Playback', f"Announcement Played - text-to-speech announcement '{tts.title}'.")

    return jsonify({
        'success': success,
        'message': message,
        'status': audio_player.get_status(),
    })


@tts_bp.route('/api/tts/queue/<int:id>', methods=['POST'])
def enqueue(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    path, error = _playable_path(tts)
    if error:
        return jsonify({'success': False, 'message': error}), 400

    success, message = audio_player.enqueue(path, tts.title, tts.linked_announcement_id)
    return jsonify({
        'success': success,
        'message': message,
        'status': audio_player.get_status(),
    })


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------

@tts_bp.route('/tts/schedule/<int:id>', methods=['POST'])
def schedule(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    if not tts.has_audio:
        flash('Generate the audio before scheduling this announcement.', 'warning')
        return redirect(url_for('tts.index'))

    repeat_type = request.form.get('repeat_type', 'Once').strip()
    schedule_date = (request.form.get('schedule_date') or '').strip()
    schedule_time = (request.form.get('schedule_time') or '').strip()

    error = _apply_schedule(tts, repeat_type, schedule_date, schedule_time)
    if error:
        flash(error, 'danger')
        return redirect(url_for('tts.index'))

    db.session.commit()

    _log('Schedule', f"Schedule Created - '{tts.title}' set to {tts.schedule_summary}.")
    flash(f"'{tts.title}' scheduled: {tts.schedule_summary}.", 'success')
    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/schedule/<int:id>/cancel', methods=['POST'])
def cancel_schedule(id):
    tts = TTSAnnouncement.query.get_or_404(id)

    tts.repeat_type = None
    tts.schedule_date = None
    tts.schedule_time = None
    if tts.status == TTSAnnouncement.STATUS_SCHEDULED:
        tts.status = (
            TTSAnnouncement.STATUS_GENERATED if tts.has_audio else TTSAnnouncement.STATUS_DRAFT
        )
    db.session.commit()

    _log('Schedule', f"Cancelled the automatic schedule for '{tts.title}'.")
    flash(f"Schedule cancelled for '{tts.title}'.", 'info')
    return redirect(url_for('tts.index'))


# ---------------------------------------------------------------------------
# Voice model management
# ---------------------------------------------------------------------------

@tts_bp.route('/api/tts/voices')
def list_voices():
    refresh = request.args.get('refresh') == '1'
    if refresh:
        from app.tts.engine import clear_engine_cache
        clear_engine_cache()
        voice_registry.invalidate()

    voices = voice_registry.list_voices(_voices_dir(), use_cache=not refresh)
    return jsonify({
        'success': True,
        'voices': voices,
        'engines': engine_status(current_app.config['TTS_ENGINE_PREFERENCE'], use_cache=not refresh),
    })


@tts_bp.route('/tts/voices/rescan', methods=['POST'])
def rescan_voices():
    from app.tts.engine import clear_engine_cache

    clear_engine_cache()
    voice_registry.invalidate()
    voices = voice_registry.list_voices(_voices_dir(), use_cache=False)

    flash(f'Voice scan complete: {len(voices)} offline voice(s) available.', 'info')
    _log('System', f'Rescanned offline TTS voice models ({len(voices)} found).')
    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/voices/update', methods=['POST'])
def update_voice():
    """Stores administrator overrides for a voice's label, language, or gender."""
    voice_id = request.form.get('voice_id', '').strip()
    if not voice_id:
        flash('Select a voice model to update.', 'danger')
        return redirect(url_for('tts.index'))

    voices_dir = _voices_dir()
    if voice_registry.get_voice(voice_id, voices_dir) is None:
        flash(f"Voice model '{voice_id}' is not installed on this device.", 'danger')
        return redirect(url_for('tts.index'))

    voice_registry.save_manifest_entry(voices_dir, voice_id, {
        'display_name': request.form.get('display_name', '').strip(),
        'language': request.form.get('language', '').strip(),
        'gender': request.form.get('gender', '').strip(),
    })

    _log('System', f"Updated voice model settings for '{voice_id}'.")
    flash('Voice model settings saved.', 'success')
    return redirect(url_for('tts.index'))


@tts_bp.route('/tts/voices/upload', methods=['POST'])
def upload_voice_model():
    """Allows administrators to upload local Piper neural .onnx and .onnx.json model files."""
    if 'model_file' not in request.files:
        flash('No voice model file selected.', 'danger')
        return redirect(url_for('tts.index'))

    file = request.files['model_file']
    if not file or not file.filename:
        flash('No file selected.', 'danger')
        return redirect(url_for('tts.index'))

    filename = os.path.basename(file.filename)
    if not filename.lower().endswith(('.onnx', '.json')):
        flash('Invalid model format. Please upload a Piper .onnx or .onnx.json file.', 'danger')
        return redirect(url_for('tts.index'))

    voices_dir = _voices_dir()
    save_path = os.path.join(voices_dir, filename)
    file.save(save_path)

    from app.tts.engine import clear_engine_cache
    clear_engine_cache()
    voice_registry.invalidate()

    _log('System', f"Uploaded professional voice model file '{filename}'.")
    flash(f"Uploaded voice model file '{filename}' successfully.", 'success')
    return redirect(url_for('tts.index'))


PIPER_HUGGINGFACE_VOICES = {
    'en_US-amy-medium': {
        'name': 'Amy â€” US Female (Studio HD)',
        'onnx_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx',
        'json_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx.json',
    },
    'en_US-ryan-high': {
        'name': 'Ryan â€” US Male (Broadcast High Quality)',
        'onnx_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/en_US-ryan-high.onnx',
        'json_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/en_US-ryan-high.onnx.json',
    },
    'en_US-lessac-medium': {
        'name': 'Lessac â€” US Female (Narrator Studio)',
        'onnx_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx',
        'json_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json',
    },
    'en_GB-alan-medium': {
        'name': 'Alan â€” UK Male (BBC Radio Style)',
        'onnx_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/en_GB-alan-medium.onnx',
        'json_url': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/en_GB-alan-medium.onnx.json',
    }
}


@tts_bp.route('/tts/voices/download', methods=['POST'])
def download_voice_pack():
    """Downloads an official open-source Piper neural voice pack from HuggingFace into voices/."""
    voice_key = request.form.get('voice_key', '').strip()
    if voice_key not in PIPER_HUGGINGFACE_VOICES:
        flash('Invalid voice pack selected.', 'danger')
        return redirect(url_for('tts.index'))

    info = PIPER_HUGGINGFACE_VOICES[voice_key]
    voices_dir = _voices_dir()

    import urllib.request
    try:
        onnx_dest = os.path.join(voices_dir, f'{voice_key}.onnx')
        json_dest = os.path.join(voices_dir, f'{voice_key}.onnx.json')

        urllib.request.urlretrieve(info['onnx_url'], onnx_dest)
        urllib.request.urlretrieve(info['json_url'], json_dest)

        from app.tts.engine import clear_engine_cache
        clear_engine_cache()
        voice_registry.invalidate()

        _log('System', f"Downloaded Piper neural voice pack '{info['name']}'.")
        flash(f"Downloaded '{info['name']}' voice model successfully.", 'success')
    except Exception as exc:
        _log('Error', f"Failed to download voice pack '{voice_key}': {exc}")
        flash(f"Download failed: {exc}", 'danger')

    return redirect(url_for('tts.index'))

