from datetime import datetime
from flask import Blueprint, render_template, redirect, url_for, flash, request
from app.models import db, Schedule, Announcement, AnnouncementSequence, TTSAnnouncement, Log

schedules_bp = Blueprint('schedules', __name__)

DAYS_OF_WEEK = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
REPEAT_TYPES = ('Once', 'Daily', 'Weekly', 'Monthly', 'Specific Date')


def _log(event_type, description):
    db.session.add(Log(event_type=event_type, description=description))
    db.session.commit()


@schedules_bp.route('/schedules', methods=['GET'])
def index():
    # 1. Standard Audio Announcement Schedules
    standard_schedules = Schedule.query.all()
    # 2. Announcement Sequence Schedules
    sequence_schedules = AnnouncementSequence.query.filter_by(
        status=AnnouncementSequence.STATUS_SCHEDULED
    ).all()
    # 3. TTS Announcement Schedules
    tts_schedules = TTSAnnouncement.query.filter_by(
        status=TTSAnnouncement.STATUS_SCHEDULED
    ).all()

    unified_schedules = []

    for s in standard_schedules:
        ann_title = s.announcement.title if s.announcement else 'Unknown Audio'
        audio_file = s.announcement.audio_file if s.announcement else ''
        unified_schedules.append({
            'item_type': 'Audio',
            'id': f"ann_{s.id}",
            'raw_id': s.id,
            'title': ann_title,
            'subtitle': f"Audio File: {audio_file}" if audio_file else "Audio Announcement",
            'repeat_type': s.repeat_type,
            'schedule_date': s.schedule_date or 'Everyday',
            'schedule_time': s.schedule_time[:5] if s.schedule_time else '00:00',
            'enabled': s.enabled,
            'last_played': s.last_played,
            'toggle_url': url_for('schedules.toggle_item', item_type='ann', id=s.id),
            'edit_url': url_for('schedules.edit_item', item_type='ann', id=s.id),
            'delete_url': url_for('schedules.delete_item', item_type='ann', id=s.id),
        })

    for seq in sequence_schedules:
        unified_schedules.append({
            'item_type': 'Sequence',
            'id': f"seq_{seq.id}",
            'raw_id': seq.id,
            'title': seq.name,
            'subtitle': f"Sequence • {seq.item_count} items ({seq.total_duration}s)",
            'repeat_type': seq.repeat_type or 'Daily',
            'schedule_date': seq.schedule_date or 'Everyday',
            'schedule_time': seq.schedule_time[:5] if seq.schedule_time else '00:00',
            'enabled': True,
            'last_played': seq.last_played,
            'toggle_url': url_for('schedules.toggle_item', item_type='seq', id=seq.id),
            'edit_url': url_for('schedules.edit_item', item_type='seq', id=seq.id),
            'delete_url': url_for('schedules.delete_item', item_type='seq', id=seq.id),
        })

    for tts in tts_schedules:
        unified_schedules.append({
            'item_type': 'TTS',
            'id': f"tts_{tts.id}",
            'raw_id': tts.id,
            'title': tts.title,
            'subtitle': f"Text-to-Speech • {tts.text_preview}",
            'repeat_type': tts.repeat_type or 'Daily',
            'schedule_date': tts.schedule_date or 'Everyday',
            'schedule_time': tts.schedule_time[:5] if tts.schedule_time else '00:00',
            'enabled': True,
            'last_played': tts.last_played,
            'toggle_url': url_for('schedules.toggle_item', item_type='tts', id=tts.id),
            'edit_url': url_for('schedules.edit_item', item_type='tts', id=tts.id),
            'delete_url': url_for('schedules.delete_item', item_type='tts', id=tts.id),
        })

    # Sort unified schedules by schedule_time
    unified_schedules.sort(key=lambda x: x['schedule_time'])

    # Dropdown Options for Create Modal
    announcements_list = Announcement.query.order_by(Announcement.title.asc()).all()
    sequences_list = AnnouncementSequence.query.filter(
        AnnouncementSequence.status != AnnouncementSequence.STATUS_ARCHIVED
    ).order_by(AnnouncementSequence.name.asc()).all()
    tts_list = TTSAnnouncement.query.filter(
        TTSAnnouncement.status.in_((TTSAnnouncement.STATUS_GENERATED, TTSAnnouncement.STATUS_SCHEDULED))
    ).order_by(TTSAnnouncement.title.asc()).all()

    return render_template(
        'schedules.html',
        schedules=unified_schedules,
        announcements=announcements_list,
        sequences=sequences_list,
        tts_announcements=tts_list,
        days_of_week=DAYS_OF_WEEK,
        repeat_types=REPEAT_TYPES
    )


@schedules_bp.route('/schedules/create', methods=['POST'])
def create():
    target_key = (request.form.get('target_key') or '').strip()
    announcement_id = request.form.get('announcement_id', type=int)

    repeat_type = request.form.get('repeat_type', 'Daily').strip()
    schedule_date = request.form.get('schedule_date', '').strip()
    schedule_time = request.form.get('schedule_time', '').strip()
    weekly_day = request.form.get('weekly_day', 'Monday').strip()
    monthly_day = request.form.get('monthly_day', '1').strip()

    # If target_key is empty, check individual form fields for compatibility
    if not target_key:
        sequence_id = request.form.get('sequence_id', type=int)
        tts_id = request.form.get('tts_id', type=int)
        if sequence_id:
            target_key = f"seq_{sequence_id}"
        elif tts_id:
            target_key = f"tts_{tts_id}"
        elif announcement_id:
            target_key = f"ann_{announcement_id}"

    if not schedule_time:
        flash('Schedule playback time is required.', 'danger')
        return redirect(url_for('schedules.index'))

    if not target_key:
        flash('Please select an announcement or sequence to schedule.', 'danger')
        return redirect(url_for('schedules.index'))

    # Format date / weekday / day-of-month
    if repeat_type == 'Weekly':
        schedule_date = weekly_day or 'Monday'
    elif repeat_type == 'Monthly':
        try:
            day = int(monthly_day or schedule_date or '1')
            schedule_date = str(max(1, min(31, day)))
        except (TypeError, ValueError):
            schedule_date = '1'
    elif repeat_type in ('Once', 'Specific Date'):
        if not schedule_date:
            schedule_date = datetime.now().strftime('%Y-%m-%d')

    # Handle sequence scheduling
    if target_key.startswith('seq_') or request.form.get('sequence_id'):
        seq_id = int(target_key.replace('seq_', '')) if target_key.startswith('seq_') else request.form.get('sequence_id', type=int)
        seq = db.session.get(AnnouncementSequence, seq_id)
        if not seq:
            flash('Selected announcement sequence not found.', 'danger')
            return redirect(url_for('schedules.index'))

        seq.repeat_type = repeat_type if repeat_type != 'Specific Date' else 'Once'
        seq.schedule_date = schedule_date
        seq.schedule_time = schedule_time[:5]
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        db.session.commit()

        _log('Schedule', f"Created schedule for sequence '{seq.name}' ({seq.schedule_summary}).")
        flash(f"Scheduled sequence '{seq.name}': {seq.schedule_summary}.", 'success')
        return redirect(url_for('schedules.index'))

    # Handle TTS scheduling
    elif target_key.startswith('tts_') or request.form.get('tts_id'):
        tts_id = int(target_key.replace('tts_', '')) if target_key.startswith('tts_') else request.form.get('tts_id', type=int)
        tts = db.session.get(TTSAnnouncement, tts_id)
        if not tts:
            flash('Selected TTS announcement not found.', 'danger')
            return redirect(url_for('schedules.index'))

        tts.repeat_type = repeat_type if repeat_type != 'Specific Date' else 'Once'
        tts.schedule_date = schedule_date
        tts.schedule_time = schedule_time[:5]
        tts.status = TTSAnnouncement.STATUS_SCHEDULED
        db.session.commit()

        _log('Schedule', f"Created schedule for TTS announcement '{tts.title}' ({tts.schedule_summary}).")
        flash(f"Scheduled TTS announcement '{tts.title}': {tts.schedule_summary}.", 'success')
        return redirect(url_for('schedules.index'))

    # Handle standard Audio Announcement scheduling
    else:
        ann_id = int(target_key.replace('ann_', '')) if target_key.startswith('ann_') else announcement_id
        if not ann_id:
            flash('Please select an announcement or sequence to schedule.', 'danger')
            return redirect(url_for('schedules.index'))

        ann = db.session.get(Announcement, ann_id)
        if not ann:
            flash('Selected audio announcement not found.', 'danger')
            return redirect(url_for('schedules.index'))

        schedule = Schedule(
            announcement_id=ann.id,
            repeat_type=repeat_type,
            schedule_date=schedule_date if schedule_date else None,
            schedule_time=schedule_time[:5],
            enabled=True
        )
        db.session.add(schedule)
        db.session.commit()

        _log('Schedule', f"Created schedule for '{ann.title}' ({repeat_type} at {schedule_time}).")
        flash(f"Schedule created successfully for '{ann.title}'.", 'success')
        return redirect(url_for('schedules.index'))


@schedules_bp.route('/schedules/toggle/<item_type>/<int:id>', methods=['POST'])
@schedules_bp.route('/schedules/toggle/<int:id>', methods=['POST'])
def toggle_item(id, item_type='ann'):
    if item_type == 'seq':
        seq = AnnouncementSequence.query.get_or_404(id)
        if seq.status == AnnouncementSequence.STATUS_SCHEDULED:
            seq.status = AnnouncementSequence.STATUS_DRAFT
            msg = f"Disabled schedule for sequence '{seq.name}'."
        else:
            seq.status = AnnouncementSequence.STATUS_SCHEDULED
            msg = f"Enabled schedule for sequence '{seq.name}' ({seq.schedule_summary})."
        db.session.commit()
        _log('Schedule', msg)
        flash(msg, 'info')
    elif item_type == 'tts':
        tts = TTSAnnouncement.query.get_or_404(id)
        if tts.status == TTSAnnouncement.STATUS_SCHEDULED:
            tts.status = 'Draft'
            msg = f"Disabled schedule for TTS announcement '{tts.title}'."
        else:
            tts.status = TTSAnnouncement.STATUS_SCHEDULED
            msg = f"Enabled schedule for TTS announcement '{tts.title}' ({tts.schedule_summary})."
        db.session.commit()
        _log('Schedule', msg)
        flash(msg, 'info')
    else:
        schedule = Schedule.query.get_or_404(id)
        schedule.enabled = not schedule.enabled
        db.session.commit()
        status_str = "enabled" if schedule.enabled else "disabled"
        ann_title = schedule.announcement.title if schedule.announcement else f"ID {schedule.id}"
        flash(f"Schedule for '{ann_title}' is now {status_str}.", 'info')

    return redirect(url_for('schedules.index'))


@schedules_bp.route('/schedules/edit/<item_type>/<int:id>', methods=['POST'])
@schedules_bp.route('/schedules/edit/<int:id>', methods=['POST'])
def edit_item(id, item_type='ann'):
    repeat_type = request.form.get('repeat_type', 'Daily').strip()
    schedule_date = request.form.get('schedule_date', '').strip()
    schedule_time = request.form.get('schedule_time', '').strip()
    weekly_day = request.form.get('weekly_day', 'Monday').strip()
    monthly_day = request.form.get('monthly_day', '1').strip()

    if repeat_type == 'Weekly':
        schedule_date = weekly_day or 'Monday'
    elif repeat_type == 'Monthly':
        try:
            day = int(monthly_day or schedule_date or '1')
            schedule_date = str(max(1, min(31, day)))
        except (TypeError, ValueError):
            schedule_date = '1'

    if item_type == 'seq':
        seq = AnnouncementSequence.query.get_or_404(id)
        seq.repeat_type = repeat_type if repeat_type != 'Specific Date' else 'Once'
        seq.schedule_date = schedule_date
        if schedule_time:
            seq.schedule_time = schedule_time[:5]
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        db.session.commit()
        flash(f"Updated schedule for sequence '{seq.name}': {seq.schedule_summary}.", 'success')
    elif item_type == 'tts':
        tts = TTSAnnouncement.query.get_or_404(id)
        tts.repeat_type = repeat_type if repeat_type != 'Specific Date' else 'Once'
        tts.schedule_date = schedule_date
        if schedule_time:
            tts.schedule_time = schedule_time[:5]
        tts.status = TTSAnnouncement.STATUS_SCHEDULED
        db.session.commit()
        flash(f"Updated schedule for TTS announcement '{tts.title}': {tts.schedule_summary}.", 'success')
    else:
        schedule = Schedule.query.get_or_404(id)
        schedule.repeat_type = repeat_type
        if schedule_time:
            schedule.schedule_time = schedule_time[:5]
        schedule.schedule_date = schedule_date if schedule_date else None
        db.session.commit()
        flash('Schedule updated successfully.', 'success')

    return redirect(url_for('schedules.index'))


@schedules_bp.route('/schedules/delete/<item_type>/<int:id>', methods=['POST'])
@schedules_bp.route('/schedules/delete/<int:id>', methods=['POST'])
def delete_item(id, item_type='ann'):
    if item_type == 'seq':
        seq = AnnouncementSequence.query.get_or_404(id)
        seq.repeat_type = 'None'
        seq.schedule_date = None
        seq.schedule_time = None
        seq.status = AnnouncementSequence.STATUS_DRAFT
        db.session.commit()
        flash(f"Cancelled schedule for sequence '{seq.name}'.", 'info')
    elif item_type == 'tts':
        tts = TTSAnnouncement.query.get_or_404(id)
        tts.repeat_type = None
        tts.schedule_date = None
        tts.schedule_time = None
        tts.status = TTSAnnouncement.STATUS_GENERATED
        db.session.commit()
        flash(f"Cancelled schedule for TTS announcement '{tts.title}'.", 'info')
    else:
        schedule = Schedule.query.get_or_404(id)
        db.session.delete(schedule)
        db.session.commit()
        flash('Schedule deleted.', 'info')

    return redirect(url_for('schedules.index'))
