import pytest
from app.models import db, Announcement, Schedule

def test_schedules_crud_and_toggle(auth_client, app):
    # 1. Create announcement dependency
    with app.app_context():
        ann = Announcement(title='Morning Bell', audio_file='bell.wav', category='Daily Routine')
        db.session.add(ann)
        db.session.commit()
        ann_id = ann.id

    # 2. Create Schedule
    res = auth_client.post('/schedules/create', data={
        'announcement_id': ann_id,
        'repeat_type': 'Daily',
        'schedule_time': '08:00',
        'schedule_date': ''
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Schedule created successfully' in res.data

    with app.app_context():
        sched = Schedule.query.filter_by(announcement_id=ann_id).first()
        assert sched is not None
        assert sched.schedule_time == '08:00'
        assert sched.enabled is True
        sched_id = sched.id

    # 3. Toggle Schedule (disable/enable)
    res = auth_client.post(f'/schedules/toggle/{sched_id}', follow_redirects=True)
    assert res.status_code == 200
    with app.app_context():
        sched = db.session.get(Schedule, sched_id)
        assert sched.enabled is False

    # 4. Edit Schedule
    res = auth_client.post(f'/schedules/edit/{sched_id}', data={
        'announcement_id': ann_id,
        'repeat_type': 'Weekly',
        'weekly_day': 'Monday',
        'schedule_time': '09:30'
    }, follow_redirects=True)
    assert res.status_code == 200
    with app.app_context():
        sched = db.session.get(Schedule, sched_id)
        assert sched.repeat_type == 'Weekly'
        assert sched.schedule_date == 'Monday'
        assert sched.schedule_time == '09:30'

    # 5. Delete Schedule
    res = auth_client.post(f'/schedules/delete/{sched_id}', follow_redirects=True)
    assert res.status_code == 200
    with app.app_context():
        sched = db.session.get(Schedule, sched_id)
        assert sched is None

def test_once_schedule_execution(auth_client, app):
    from datetime import datetime
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        ann = Announcement(title='One Time Alert', audio_file='alert.wav', category='General')
        db.session.add(ann)
        db.session.commit()

        now_str = datetime.now().strftime('%H:%M')
        today_str = datetime.now().strftime('%Y-%m-%d')

        # Create a 'Once' schedule without explicit date specified (should auto-default to today)
        sched = Schedule(
            announcement_id=ann.id,
            repeat_type='Once',
            schedule_date=None,
            schedule_time=now_str,
            enabled=True
        )
        db.session.add(sched)
        db.session.commit()

        # Trigger scheduler check
        scheduler_engine.check_and_trigger_schedules()

        # Verify it auto-disables after triggering once
        updated_sched = db.session.get(Schedule, sched.id)
        assert updated_sched.enabled is False
        assert updated_sched.last_played is not None


def test_sequence_scheduling_via_schedule_manager(auth_client, app):
    """Verifies scheduling, toggling, editing, and deleting an Announcement Sequence from Schedule Manager."""
    from app.models import AnnouncementSequence, AnnouncementSequenceItem

    with app.app_context():
        seq = AnnouncementSequence(name="School Assembly Sequence")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Assembly starts in 5 minutes.")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    # 1. Create schedule for sequence via Schedule Manager
    res = auth_client.post('/schedules/create', data={
        'target_key': f'seq_{seq_id}',
        'repeat_type': 'Daily',
        'schedule_time': '10:00'
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Scheduled sequence' in res.data or b'School Assembly Sequence' in res.data

    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Daily'
        assert seq.schedule_time == '10:00'

    # 2. View in Schedule Manager list
    get_res = auth_client.get('/schedules')
    assert get_res.status_code == 200
    assert b'School Assembly Sequence' in get_res.data
    assert b'SEQUENCE' in get_res.data

    # 3. Toggle sequence schedule (disable)
    toggle_res = auth_client.post(f'/schedules/toggle/seq/{seq_id}', follow_redirects=True)
    assert toggle_res.status_code == 200
    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_DRAFT

    # 4. Edit sequence schedule
    edit_res = auth_client.post(f'/schedules/edit/seq/{seq_id}', data={
        'repeat_type': 'Weekly',
        'weekly_day': 'Friday',
        'schedule_time': '11:15'
    }, follow_redirects=True)
    assert edit_res.status_code == 200
    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Weekly'
        assert seq.schedule_date == 'Friday'
        assert seq.schedule_time == '11:15'

    # 5. Delete/Cancel sequence schedule
    del_res = auth_client.post(f'/schedules/delete/seq/{seq_id}', follow_redirects=True)
    assert del_res.status_code == 200
    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_DRAFT
        assert seq.repeat_type == 'None'


def test_dashboard_includes_scheduled_sequences(auth_client, app):
    """Verifies that scheduled Announcement Sequences appear on the Dashboard hero table and active schedule metric."""
    from app.models import AnnouncementSequence, AnnouncementSequenceItem

    with app.app_context():
        seq = AnnouncementSequence(name="Dashboard Test Sequence")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Testing dashboard sequence integration.")]
        seq.repeat_type = 'Daily'
        seq.schedule_time = '14:30'
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    res = auth_client.get('/')
    assert res.status_code == 200
    assert b'Dashboard Test Sequence' in res.data
    assert b'SEQUENCE' in res.data
    assert b'14:30' in res.data
    assert b'btn-play-sequence' in res.data
    assert f'data-seq-id="{seq_id}"'.encode('utf-8') in res.data

