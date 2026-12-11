import os
from datetime import datetime, timedelta
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app
from werkzeug.utils import secure_filename
from app.models import db, Announcement, Log, Schedule, TTSAnnouncement
from app.audio.player import AudioPlayerManager
from app.audio.paths import resolve_audio_path

announcements_bp = Blueprint('announcements', __name__)

def _parse_date_range(raw_from, raw_to):
    """Reads the YYYY-MM-DD From/To filter values; ignores bad ones and swaps a reversed range."""
    def parse(raw):
        try:
            return datetime.strptime((raw or '').strip(), '%Y-%m-%d').date()
        except ValueError:
            return None
    date_from, date_to = parse(raw_from), parse(raw_to)
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    return date_from, date_to


@announcements_bp.route('/announcements', methods=['GET'])
def index():
    search_query = request.args.get('search', '').strip()
    category_filter = request.args.get('category', '').strip()
    date_from, date_to = _parse_date_range(request.args.get('date_from'), request.args.get('date_to'))

    query = Announcement.query

    if search_query:
        query = query.filter(
            (Announcement.title.ilike(f'%{search_query}%')) |
            (Announcement.description.ilike(f'%{search_query}%'))
        )
    if category_filter and category_filter != 'All':
        query = query.filter_by(category=category_filter)
    if date_from:
        query = query.filter(Announcement.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        # Inclusive: everything created on the "to" day counts
        query = query.filter(Announcement.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))

    announcements_list = query.order_by(Announcement.created_at.desc()).all()

    # Get available audio files from uploads & recordings
    sources = (
        (current_app.config['UPLOAD_FOLDER'], 'Upload'),
        (current_app.config['RECORDINGS_FOLDER'], 'Recording'),
    )

    audio_files = []
    for directory, label in sources:
        if not os.path.isdir(directory):
            continue
        for f in sorted(os.listdir(directory)):
            if f.lower().endswith(('.mp3', '.wav', '.ogg')):
                audio_files.append({'name': f, 'type': label})

    # TTS-generated audio: sourced from saved TTSAnnouncement records only, so
    # ad-hoc test renders left on disk in GENERATED_FOLDER never show up here.
    tts_rows = TTSAnnouncement.query.filter(
        TTSAnnouncement.audio_filename.isnot(None)
    ).order_by(TTSAnnouncement.created_at.desc()).all()
    for tts in tts_rows:
        audio_files.append({'name': tts.audio_filename, 'type': 'Text-to-Speech'})

    categories = ['General', 'Emergency', 'Daily Routine', 'Event', 'Safety', 'Custom']

    return render_template(
        'announcements.html',
        announcements=announcements_list,
        audio_files=audio_files,
        categories=categories,
        search_query=search_query,
        selected_category=category_filter,
        date_from=date_from.isoformat() if date_from else '',
        date_to=date_to.isoformat() if date_to else '',
        filters_active=bool(search_query or (category_filter and category_filter != 'All') or date_from or date_to)
    )

@announcements_bp.route('/announcements/create', methods=['POST'])
def create():
    title = request.form.get('title', '').strip()
    category = request.form.get('category', 'General')
    description = request.form.get('description', '').strip()
    audio_file = request.form.get('audio_file', '')

    # Check file upload option if provided directly
    file = request.files.get('new_audio_file')
    if file and file.filename:
        filename = secure_filename(file.filename)
        if not filename:
            import time
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'wav'
            filename = f"ann_{int(time.time())}.{ext}"
        save_path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        file.save(save_path)
        audio_file = filename

    if not title:
        flash('Title is required.', 'danger')
        return redirect(url_for('announcements.index'))

    if not audio_file:
        flash('An audio file must be assigned to the announcement.', 'danger')
        return redirect(url_for('announcements.index'))

    # Calculate audio duration
    duration = AudioPlayerManager.get_audio_duration(resolve_audio_path(audio_file))

    announcement = Announcement(
        title=title,
        category=category,
        description=description,
        audio_file=audio_file,
        duration=duration
    )
    db.session.add(announcement)
    db.session.commit()

    log = Log(event_type='System', description=f"Created announcement '{announcement.title}' (Category: {category}).")
    db.session.add(log)
    db.session.commit()

    flash(f"Announcement '{title}' created successfully.", 'success')
    return redirect(url_for('announcements.index'))

@announcements_bp.route('/announcements/edit/<int:id>', methods=['POST'])
def edit(id):
    announcement = Announcement.query.get_or_404(id)

    title = request.form.get('title', '').strip()
    category = request.form.get('category', 'General')
    description = request.form.get('description', '').strip()
    audio_file = request.form.get('audio_file', announcement.audio_file)

    if not title:
        flash('Title cannot be empty.', 'danger')
        return redirect(url_for('announcements.index'))

    announcement.title = title
    announcement.category = category
    announcement.description = description
    announcement.audio_file = audio_file

    announcement.duration = AudioPlayerManager.get_audio_duration(resolve_audio_path(audio_file))

    db.session.commit()

    flash(f"Announcement '{title}' updated successfully.", 'success')
    return redirect(url_for('announcements.index'))

@announcements_bp.route('/announcements/delete/<int:id>', methods=['POST'])
def delete(id):
    announcement = Announcement.query.get_or_404(id)
    title = announcement.title

    db.session.delete(announcement)
    db.session.commit()

    log = Log(event_type='System', description=f"Deleted announcement '{title}'.")
    db.session.add(log)
    db.session.commit()

    flash(f"Announcement '{title}' deleted successfully.", 'info')
    return redirect(url_for('announcements.index'))
