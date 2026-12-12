from flask import Blueprint, render_template, redirect, url_for, flash, request
from app.models import db, Schedule, Announcement, AnnouncementSequence, TTSAnnouncement, Log, normalize_schedule_slot, \
    find_time_conflict, time_conflict_message, validate_schedule_input, SCHEDULE_REPEAT_TYPES, item_duration
from app.dates import nice_date, nice_time, nice_duration

schedules_bp = Blueprint('schedules', __name__)

DAYS_OF_WEEK = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
REPEAT_TYPES = SCHEDULE_REPEAT_TYPES
FREQUENCY_FILTERS = ('Once', 'Daily', 'Weekly', 'Monthly')
STATUS_FILTERS = ('Active', 'Disabled')
TYPE_FILTERS = ('Audio', 'Sequence', 'TTS')
ANNOUNCEMENT_CATEGORIES = ('General', 'Emergency', 'Daily Routine', 'Event', 'Safety', 'Custom')


def _log(event_type, description):
    db.session.add(Log(event_type=event_type, description=description))
    db.session.commit()


def _same_slot(item, repeat_type, schedule_date, schedule_time):
    """True if a sequence/TTS item is already scheduled with exactly this setup."""
    return normalize_schedule_slot(item.repeat_type, item.schedule_date, item.schedule_time) == \
        normalize_schedule_slot(repeat_type, schedule_date, schedule_time)


def _duplicate_message(title, existing_slot):
    repeat, date_str, time_str = existing_slot
    when = f"{repeat} {nice_date(date_str)} at {nice_time(time_str)}" if date_str else f"{repeat} at {nice_time(time_str)}"
    return f"Duplicate schedule declined: '{title}' is already scheduled ({when})."


def _reject_if_slot_taken(repeat_type, schedule_date, schedule_time, exclude=None, suffix='', duration=None):
    """Flashes and returns True if another schedule would be playing at the same time."""
    conflict = find_time_conflict(repeat_type, schedule_date, schedule_time, exclude=exclude, duration=duration)
    if conflict:
        flash(time_conflict_message(conflict) + suffix, 'danger')
        return True
    return False


def _date_field_for(repeat_type, schedule_date, weekly_day, monthly_day):
    """The schedule forms carry separate weekday / day-of-month inputs; pick the one that applies."""
    if repeat_type == 'Weekly':
        return weekly_day or schedule_date
    if repeat_type == 'Monthly':
        return monthly_day or schedule_date
    return schedule_date


def _validated_or_flash(repeat_type, schedule_date, schedule_time, suffix=' Changes were not saved.'):
    """Returns the cleaned (repeat, date, time) tuple, or flashes the error and returns None."""
    error, clean = validate_schedule_input(repeat_type, schedule_date, schedule_time)
    if error:
        flash(error + suffix, 'danger')
        return None
    return clean


def _frequency_of(repeat_type):
    """Groups stored repeat types for the frequency filter ('Specific Date' and 'None' are one-offs)."""
    if repeat_type in ('Specific Date', 'None', None, ''):
        return 'Once'
    return repeat_type


@schedules_bp.route('/schedules', methods=['GET'])
def index():
    # 1. Standard Audio Announcement Schedules
    standard_schedules = Schedule.query.all()
    # 2. Announcement Sequence Schedules (disabled ones keep their time, so list them too)
    sequence_schedules = AnnouncementSequence.query.filter(
        AnnouncementSequence.status != AnnouncementSequence.STATUS_ARCHIVED,
        AnnouncementSequence.schedule_time.isnot(None)
    ).all()
    # 3. TTS Announcement Schedules
    tts_schedules = TTSAnnouncement.query.filter(
        TTSAnnouncement.status != TTSAnnouncement.STATUS_ARCHIVED,
        TTSAnnouncement.schedule_time.isnot(None)
    ).all()

    unified_schedules = []

    for s in standard_schedules:
        ann_title = s.announcement.title if s.announcement else 'Unknown Audio'
        audio_file = s.announcement.audio_file if s.announcement else ''
        unified_schedules.append({
            'item_type': 'Audio',
            'category': s.announcement.category if s.announcement else None,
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
            'category': None,
            'id': f"seq_{seq.id}",
            'raw_id': seq.id,
            'title': seq.name,
            'subtitle': f"Sequence • {seq.item_count} items ({nice_duration(seq.total_duration)})",
            'repeat_type': seq.repeat_type or 'Daily',
            'schedule_date': seq.schedule_date or 'Everyday',
            'schedule_time': seq.schedule_time[:5] if seq.schedule_time else '00:00',
            'enabled': seq.status == AnnouncementSequence.STATUS_SCHEDULED,
            'last_played': seq.last_played,
            'toggle_url': url_for('schedules.toggle_item', item_type='seq', id=seq.id),
            'edit_url': url_for('schedules.edit_item', item_type='seq', id=seq.id),
            'delete_url': url_for('schedules.delete_item', item_type='seq', id=seq.id),
        })

    for tts in tts_schedules:
        unified_schedules.append({
            'item_type': 'TTS',
            'category': None,
            'id': f"tts_{tts.id}",
            'raw_id': tts.id,
            'title': tts.title,
            'subtitle': f"Text-to-Speech • {tts.text_preview}",
            'repeat_type': tts.repeat_type or 'Daily',
            'schedule_date': tts.schedule_date or 'Everyday',
            'schedule_time': tts.schedule_time[:5] if tts.schedule_time else '00:00',
            'enabled': tts.status == TTSAnnouncement.STATUS_SCHEDULED,
            'last_played': tts.last_played,
            'toggle_url': url_for('schedules.toggle_item', item_type='tts', id=tts.id),
            'edit_url': url_for('schedules.edit_item', item_type='tts', id=tts.id),
            'delete_url': url_for('schedules.delete_item', item_type='tts', id=tts.id),
        })

    # Type / category / frequency / status filters
    total_count = len(unified_schedules)
    category_filters = list(ANNOUNCEMENT_CATEGORIES) + sorted(
        {s['category'] for s in unified_schedules if s['category']} - set(ANNOUNCEMENT_CATEGORIES))
    type_filter = request.args.get('type', '').strip()
    category_filter = request.args.get('category', '').strip()
    frequency_filter = request.args.get('frequency', '').strip()
    status_filter = request.args.get('status', '').strip()
    if type_filter not in TYPE_FILTERS:
        type_filter = ''
    if category_filter not in category_filters:
        category_filter = ''
    if frequency_filter not in FREQUENCY_FILTERS:
        frequency_filter = ''
    if status_filter not in STATUS_FILTERS:
        status_filter = ''
    if type_filter:
        unified_schedules = [s for s in unified_schedules if s['item_type'] == type_filter]
    if category_filter:
        # Only audio announcements carry a category
        unified_schedules = [s for s in unified_schedules if s['category'] == category_filter]
    if frequency_filter:
        unified_schedules = [s for s in unified_schedules if _frequency_of(s['repeat_type']) == frequency_filter]
    if status_filter:
        want_enabled = status_filter == 'Active'
        unified_schedules = [s for s in unified_schedules if bool(s['enabled']) == want_enabled]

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
        repeat_types=REPEAT_TYPES,
        frequency_filters=FREQUENCY_FILTERS,
        status_filters=STATUS_FILTERS,
        type_filters=TYPE_FILTERS,
        category_filters=category_filters,
        selected_type=type_filter,
        selected_category=category_filter,
        selected_frequency=frequency_filter,
        selected_status=status_filter,
        filters_active=bool(type_filter or category_filter or frequency_filter or status_filter),
        total_count=total_count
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

    # Pick the weekday / day-of-month field, then validate the whole setup
    schedule_date = _date_field_for(repeat_type, schedule_date, weekly_day, monthly_day)
    error, clean = validate_schedule_input(repeat_type, schedule_date, schedule_time)
    if error:
        flash(error, 'danger')
        return redirect(url_for('schedules.index'))
    repeat_type, schedule_date, schedule_time = clean

    # Handle sequence scheduling
    if target_key.startswith('seq_') or request.form.get('sequence_id'):
        seq_id = int(target_key.replace('seq_', '')) if target_key.startswith('seq_') else request.form.get('sequence_id', type=int)
        seq = db.session.get(AnnouncementSequence, seq_id)
        if not seq:
            flash('Selected announcement sequence not found.', 'danger')
            return redirect(url_for('schedules.index'))

        if seq.status == AnnouncementSequence.STATUS_SCHEDULED and \
                _same_slot(seq, repeat_type, schedule_date, schedule_time):
            flash(_duplicate_message(seq.name, normalize_schedule_slot(
                seq.repeat_type, seq.schedule_date, seq.schedule_time)), 'danger')
            return redirect(url_for('schedules.index'))

        if _reject_if_slot_taken(repeat_type, schedule_date, schedule_time, exclude=('seq', seq.id)):
            return redirect(url_for('schedules.index'))

        seq.repeat_type = repeat_type
        seq.schedule_date = schedule_date
        seq.schedule_time = schedule_time
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        seq.last_played = None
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

        if tts.status == TTSAnnouncement.STATUS_SCHEDULED and \
                _same_slot(tts, repeat_type, schedule_date, schedule_time):
            flash(_duplicate_message(tts.title, normalize_schedule_slot(
                tts.repeat_type, tts.schedule_date, tts.schedule_time)), 'danger')
            return redirect(url_for('schedules.index'))

        if _reject_if_slot_taken(repeat_type, schedule_date, schedule_time, exclude=('tts', tts.id)):
            return redirect(url_for('schedules.index'))

        tts.repeat_type = repeat_type
        tts.schedule_date = schedule_date
        tts.schedule_time = schedule_time
        tts.status = TTSAnnouncement.STATUS_SCHEDULED
        tts.last_played = None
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

        duplicate = Schedule.find_duplicate(ann.id, repeat_type, schedule_date, schedule_time)
        if duplicate:
            msg = _duplicate_message(ann.title, duplicate.slot)
            if not duplicate.enabled:
                msg += ' Enable the existing (disabled) schedule instead.'
            flash(msg, 'danger')
            return redirect(url_for('schedules.index'))

        if _reject_if_slot_taken(repeat_type, schedule_date, schedule_time, duration=item_duration(ann)):
            return redirect(url_for('schedules.index'))

        schedule = Schedule(
            announcement_id=ann.id,
            repeat_type=repeat_type,
            schedule_date=schedule_date,
            schedule_time=schedule_time,
            enabled=True
        )
        db.session.add(schedule)
        db.session.commit()

        _log('Schedule', f"Created schedule for '{ann.title}' ({repeat_type} at {nice_time(schedule_time)}).")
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
            if not _validated_or_flash(seq.repeat_type, seq.schedule_date, seq.schedule_time,
                                       suffix=' Schedule left disabled.') or \
                    _reject_if_slot_taken(seq.repeat_type, seq.schedule_date, seq.schedule_time,
                                          exclude=('seq', seq.id), suffix=' Schedule left disabled.'):
                return redirect(url_for('schedules.index'))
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
            if not _validated_or_flash(tts.repeat_type, tts.schedule_date, tts.schedule_time,
                                       suffix=' Schedule left disabled.') or \
                    _reject_if_slot_taken(tts.repeat_type, tts.schedule_date, tts.schedule_time,
                                          exclude=('tts', tts.id), suffix=' Schedule left disabled.'):
                return redirect(url_for('schedules.index'))
            tts.status = TTSAnnouncement.STATUS_SCHEDULED
            msg = f"Enabled schedule for TTS announcement '{tts.title}' ({tts.schedule_summary})."
        db.session.commit()
        _log('Schedule', msg)
        flash(msg, 'info')
    else:
        schedule = Schedule.query.get_or_404(id)
        if not schedule.enabled and (
                not _validated_or_flash(schedule.repeat_type, schedule.schedule_date, schedule.schedule_time,
                                        suffix=' Schedule left disabled.')
                or _reject_if_slot_taken(schedule.repeat_type, schedule.schedule_date, schedule.schedule_time,
                                         exclude=('ann', schedule.id), suffix=' Schedule left disabled.')):
            return redirect(url_for('schedules.index'))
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

    schedule_date = _date_field_for(repeat_type, schedule_date, weekly_day, monthly_day)

    if item_type == 'seq':
        seq = AnnouncementSequence.query.get_or_404(id)
        clean = _validated_or_flash(repeat_type, schedule_date, schedule_time or seq.schedule_time)
        if not clean:
            return redirect(url_for('schedules.index'))
        repeat_type, schedule_date, schedule_time = clean
        if _reject_if_slot_taken(repeat_type, schedule_date, schedule_time,
                                 exclude=('seq', seq.id), suffix=' Changes were not saved.'):
            return redirect(url_for('schedules.index'))
        seq.repeat_type = repeat_type
        seq.schedule_date = schedule_date
        seq.schedule_time = schedule_time
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        db.session.commit()
        flash(f"Updated schedule for sequence '{seq.name}': {seq.schedule_summary}.", 'success')
    elif item_type == 'tts':
        tts = TTSAnnouncement.query.get_or_404(id)
        clean = _validated_or_flash(repeat_type, schedule_date, schedule_time or tts.schedule_time)
        if not clean:
            return redirect(url_for('schedules.index'))
        repeat_type, schedule_date, schedule_time = clean
        if _reject_if_slot_taken(repeat_type, schedule_date, schedule_time,
                                 exclude=('tts', tts.id), suffix=' Changes were not saved.'):
            return redirect(url_for('schedules.index'))
        tts.repeat_type = repeat_type
        tts.schedule_date = schedule_date
        tts.schedule_time = schedule_time
        tts.status = TTSAnnouncement.STATUS_SCHEDULED
        db.session.commit()
        flash(f"Updated schedule for TTS announcement '{tts.title}': {tts.schedule_summary}.", 'success')
    else:
        schedule = Schedule.query.get_or_404(id)
        clean = _validated_or_flash(repeat_type, schedule_date, schedule_time or schedule.schedule_time)
        if not clean:
            return redirect(url_for('schedules.index'))
        repeat_type, schedule_date, new_time = clean
        duplicate = Schedule.find_duplicate(
            schedule.announcement_id, repeat_type, schedule_date, new_time, exclude_id=schedule.id
        )
        if duplicate:
            ann_title = schedule.announcement.title if schedule.announcement else f"ID {schedule.announcement_id}"
            flash(_duplicate_message(ann_title, duplicate.slot) + ' Changes were not saved.', 'danger')
            return redirect(url_for('schedules.index'))
        if _reject_if_slot_taken(
                repeat_type, schedule_date, new_time,
                exclude=('ann', schedule.id), suffix=' Changes were not saved.'):
            return redirect(url_for('schedules.index'))
        schedule.repeat_type = repeat_type
        schedule.schedule_time = new_time
        schedule.schedule_date = schedule_date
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
