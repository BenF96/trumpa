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
    assert b'2:30 PM' in res.data
    assert b'btn-play-sequence' in res.data
    assert f'data-seq-id="{seq_id}"'.encode('utf-8') in res.data



def test_duplicate_audio_schedule_is_declined(auth_client, app):
    with app.app_context():
        ann = Announcement(title='Lunch Bell', audio_file='lunch.wav')
        db.session.add(ann)
        db.session.commit()
        ann_id = ann.id

    form = {'announcement_id': ann_id, 'repeat_type': 'Daily', 'schedule_time': '12:00'}
    res = auth_client.post('/schedules/create', data=form, follow_redirects=True)
    assert b'Schedule created successfully' in res.data

    # Exact same setup, and an equivalent one written differently, are both declined.
    for dup in (form, {**form, 'schedule_time': '12:00:00', 'schedule_date': '2026-01-01'}):
        res = auth_client.post('/schedules/create', data=dup, follow_redirects=True)
        assert b'Duplicate schedule declined' in res.data

    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=ann_id).count() == 1

    # A different time for the same announcement is still allowed.
    res = auth_client.post('/schedules/create', data={**form, 'schedule_time': '12:30'}, follow_redirects=True)
    assert b'Schedule created successfully' in res.data

    # Weekly / Monthly: different day allowed, same day declined.
    weekly = {'announcement_id': ann_id, 'repeat_type': 'Weekly', 'weekly_day': 'Monday', 'schedule_time': '07:00'}
    assert b'created successfully' in auth_client.post('/schedules/create', data=weekly, follow_redirects=True).data
    assert b'Duplicate schedule declined' in auth_client.post('/schedules/create', data=weekly, follow_redirects=True).data
    assert b'created successfully' in auth_client.post(
        '/schedules/create', data={**weekly, 'weekly_day': 'Tuesday'}, follow_redirects=True).data

    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=ann_id).count() == 4


def test_disabled_duplicate_is_still_declined(auth_client, app):
    with app.app_context():
        ann = Announcement(title='Fire Drill', audio_file='drill.wav')
        db.session.add(ann)
        db.session.flush()
        db.session.add(Schedule(announcement_id=ann.id, repeat_type='Daily', schedule_time='09:00', enabled=False))
        db.session.commit()
        ann_id = ann.id

    res = auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Daily', 'schedule_time': '09:00'
    }, follow_redirects=True)
    assert b'Duplicate schedule declined' in res.data
    assert b'Enable the existing' in res.data


def test_edit_into_duplicate_is_declined(auth_client, app):
    with app.app_context():
        ann = Announcement(title='Dismissal', audio_file='dismiss.wav')
        db.session.add(ann)
        db.session.flush()
        a = Schedule(announcement_id=ann.id, repeat_type='Daily', schedule_time='15:00')
        b = Schedule(announcement_id=ann.id, repeat_type='Daily', schedule_time='16:00')
        db.session.add_all([a, b])
        db.session.commit()
        b_id = b.id

    res = auth_client.post(f'/schedules/edit/{b_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '15:00'
    }, follow_redirects=True)
    assert b'Duplicate schedule declined' in res.data
    with app.app_context():
        assert db.session.get(Schedule, b_id).schedule_time == '16:00'

    # Saving a schedule with its own unchanged setup is not a duplicate.
    res = auth_client.post(f'/schedules/edit/{b_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '16:00'
    }, follow_redirects=True)
    assert b'Schedule updated successfully' in res.data


def test_duplicate_sequence_and_tts_schedule_declined(auth_client, app):
    from app.models import AnnouncementSequence, AnnouncementSequenceItem, TTSAnnouncement

    with app.app_context():
        seq = AnnouncementSequence(name='Morning Assembly')
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type='Text-to-Speech', tts_text='Hello')]
        tts = TTSAnnouncement(title='Rain Notice', announcement_text='Bring umbrellas.')
        tts.status = TTSAnnouncement.STATUS_GENERATED
        db.session.add_all([seq, tts])
        db.session.commit()
        keys = (f'seq_{seq.id}', f'tts_{tts.id}')

    for key in keys:
        form = {'target_key': key, 'repeat_type': 'Daily', 'schedule_time': '08:15'}
        first = auth_client.post('/schedules/create', data=form, follow_redirects=True)
        assert b'Duplicate schedule declined' not in first.data
        second = auth_client.post('/schedules/create', data=form, follow_redirects=True)
        assert b'Duplicate schedule declined' in second.data
        # Rescheduling to a different time is allowed.
        third = auth_client.post('/schedules/create', data={**form, 'schedule_time': '08:45'}, follow_redirects=True)
        assert b'Duplicate schedule declined' not in third.data


def test_studio_schedule_duplicate_returns_409(auth_client, app):
    with app.app_context():
        db.session.add(Announcement(title='Studio Clip', audio_file='studio_clip.wav'))
        db.session.commit()

    payload = {'filename': 'studio_clip.wav', 'schedule_time': '10:10', 'repeat_type': 'Daily'}
    assert auth_client.post('/audio/studio/schedule', json=payload).status_code == 200
    res = auth_client.post('/audio/studio/schedule', json=payload)
    assert res.status_code == 409
    assert 'Duplicate schedule declined' in res.get_json()['message']


def test_different_announcements_cannot_share_a_time_slot(auth_client, app):
    from app.models import AnnouncementSequence, AnnouncementSequenceItem, TTSAnnouncement

    with app.app_context():
        a = Announcement(title='Bell A', audio_file='a.wav')
        b = Announcement(title='Bell B', audio_file='b.wav')
        seq = AnnouncementSequence(name='Seq Clash')
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type='Text-to-Speech', tts_text='hi')]
        tts = TTSAnnouncement(title='TTS Clash', announcement_text='hello')
        tts.status = TTSAnnouncement.STATUS_GENERATED
        db.session.add_all([a, b, seq, tts])
        db.session.commit()
        a_id, b_id, seq_id, tts_id = a.id, b.id, seq.id, tts.id

    ok = auth_client.post('/schedules/create', data={
        'announcement_id': a_id, 'repeat_type': 'Daily', 'schedule_time': '07:30'}, follow_redirects=True)
    assert b'Schedule created successfully' in ok.data

    # Daily 07:30 blocks every other item at 07:30, whatever its repeat pattern.
    for data in (
        {'announcement_id': b_id, 'repeat_type': 'Daily', 'schedule_time': '07:30'},
        {'announcement_id': b_id, 'repeat_type': 'Weekly', 'weekly_day': 'Friday', 'schedule_time': '7:30'},
        {'target_key': f'seq_{seq_id}', 'repeat_type': 'Monthly', 'monthly_day': '3', 'schedule_time': '07:30'},
        {'target_key': f'tts_{tts_id}', 'repeat_type': 'Once', 'schedule_date': '2099-01-01', 'schedule_time': '07:30'},
    ):
        res = auth_client.post('/schedules/create', data=data, follow_redirects=True)
        assert b'Time slot taken' in res.data, data

    # A different minute is fine.
    res = auth_client.post('/schedules/create', data={
        'announcement_id': b_id, 'repeat_type': 'Daily', 'schedule_time': '07:31'}, follow_redirects=True)
    assert b'Schedule created successfully' in res.data

    # Sequences / TTS pages enforce it too.
    res = auth_client.post(f'/sequences/schedule/{seq_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '07:31'}, follow_redirects=True)
    assert b'Time slot taken' in res.data
    with app.app_context():
        assert db.session.get(AnnouncementSequence, seq_id).status != AnnouncementSequence.STATUS_SCHEDULED


def test_non_overlapping_patterns_at_same_time_are_allowed(auth_client, app):
    with app.app_context():
        a = Announcement(title='Mon Bell', audio_file='m.wav')
        b = Announcement(title='Tue Bell', audio_file='t.wav')
        db.session.add_all([a, b])
        db.session.commit()
        a_id, b_id = a.id, b.id

    for ann_id, day in ((a_id, 'Monday'), (b_id, 'Tuesday')):
        res = auth_client.post('/schedules/create', data={
            'announcement_id': ann_id, 'repeat_type': 'Weekly', 'weekly_day': day, 'schedule_time': '06:00'
        }, follow_redirects=True)
        assert b'Schedule created successfully' in res.data

    # A one-off on a Monday at 06:00 clashes with the Monday bell; on a Wednesday it doesn't.
    res = auth_client.post('/schedules/create', data={
        'announcement_id': b_id, 'repeat_type': 'Once', 'schedule_date': '2099-01-05', 'schedule_time': '06:00'
    }, follow_redirects=True)  # 2099-01-05 is a Monday
    assert b'Time slot taken' in res.data
    res = auth_client.post('/schedules/create', data={
        'announcement_id': b_id, 'repeat_type': 'Once', 'schedule_date': '2099-01-07', 'schedule_time': '06:00'
    }, follow_redirects=True)
    assert b'Schedule created successfully' in res.data


def test_reenabling_into_taken_slot_is_declined(auth_client, app):
    with app.app_context():
        a = Announcement(title='Old Bell', audio_file='o.wav')
        b = Announcement(title='New Bell', audio_file='n.wav')
        db.session.add_all([a, b])
        db.session.flush()
        old = Schedule(announcement_id=a.id, repeat_type='Daily', schedule_time='13:00', enabled=False)
        new = Schedule(announcement_id=b.id, repeat_type='Daily', schedule_time='13:00', enabled=True)
        db.session.add_all([old, new])
        db.session.commit()
        old_id = old.id

    res = auth_client.post(f'/schedules/toggle/{old_id}', follow_redirects=True)
    assert b'Time slot taken' in res.data
    with app.app_context():
        assert db.session.get(Schedule, old_id).enabled is False


# ---------------------------------------------------------------------------
# Input validation: bad setups are declined instead of saved and never firing
# ---------------------------------------------------------------------------

def _make_ann(app, title='Validation Bell'):
    with app.app_context():
        ann = Announcement(title=title, audio_file='bell.wav', category='General')
        db.session.add(ann)
        db.session.commit()
        return ann.id


@pytest.mark.parametrize('form, message', [
    ({'repeat_type': 'Daily', 'schedule_time': '25:00'}, b'HH:MM 24-hour format'),
    ({'repeat_type': 'Daily', 'schedule_time': 'noon'}, b'HH:MM 24-hour format'),
    ({'repeat_type': 'Hourly', 'schedule_time': '08:00'}, b'Unsupported repeat type'),
    ({'repeat_type': 'Once', 'schedule_date': '2000-01-01', 'schedule_time': '08:00'}, b'already passed'),
    ({'repeat_type': 'Once', 'schedule_date': '01/02/2099', 'schedule_time': '08:00'}, b'YYYY-MM-DD'),
    ({'repeat_type': 'Weekly', 'weekly_day': 'Funday', 'schedule_time': '08:00'}, b'Select a weekday'),
    ({'repeat_type': 'Monthly', 'monthly_day': '40', 'schedule_time': '08:00'}, b'between 1 and 31'),
])
def test_invalid_schedule_input_is_declined(auth_client, app, form, message):
    ann_id = _make_ann(app)
    res = auth_client.post('/schedules/create', data={'announcement_id': ann_id, **form},
                           follow_redirects=True)
    assert message in res.data
    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=ann_id).count() == 0


def test_valid_schedule_is_stored_normalized(auth_client, app):
    ann_id = _make_ann(app)
    auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Specific Date',
        'schedule_date': '2099-03-04', 'schedule_time': '7:05'
    }, follow_redirects=True)
    with app.app_context():
        s = Schedule.query.filter_by(announcement_id=ann_id).one()
        assert (s.repeat_type, s.schedule_date, s.schedule_time) == ('Once', '2099-03-04', '07:05')


def test_edit_with_invalid_time_is_not_saved(auth_client, app):
    ann_id = _make_ann(app)
    auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Daily', 'schedule_time': '06:10'
    }, follow_redirects=True)
    with app.app_context():
        sched_id = Schedule.query.filter_by(announcement_id=ann_id).one().id
    res = auth_client.post(f'/schedules/edit/{sched_id}', data={
        'repeat_type': 'Monthly', 'monthly_day': '0', 'schedule_time': '06:10'
    }, follow_redirects=True)
    assert b'Changes were not saved' in res.data
    with app.app_context():
        s = db.session.get(Schedule, sched_id)
        assert (s.repeat_type, s.schedule_time) == ('Daily', '06:10')


def test_reenabling_expired_one_off_is_declined(auth_client, app):
    ann_id = _make_ann(app)
    with app.app_context():
        s = Schedule(announcement_id=ann_id, repeat_type='Once', schedule_date='2000-01-01',
                     schedule_time='08:00', enabled=False)
        db.session.add(s)
        db.session.commit()
        sched_id = s.id
    res = auth_client.post(f'/schedules/toggle/{sched_id}', follow_redirects=True)
    assert b'already passed' in res.data
    with app.app_context():
        assert db.session.get(Schedule, sched_id).enabled is False


def test_studio_promote_with_clashing_schedule_saves_nothing(auth_client, app):
    from app.models import Recording
    ann_id = _make_ann(app, 'Existing')
    auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Daily', 'schedule_time': '05:45'
    }, follow_redirects=True)
    res = auth_client.post('/audio/studio/promote', json={
        'filename': 'promo_clash.wav', 'title': 'Promo Clash',
        'schedule_now': True, 'repeat_type': 'Daily', 'schedule_time': '05:45'
    })
    assert res.status_code == 409
    with app.app_context():
        assert Announcement.query.filter_by(title='Promo Clash').count() == 0
        assert Recording.query.filter_by(filename='promo_clash.wav').count() == 0


def test_studio_promote_with_bad_time_returns_400(auth_client, app):
    res = auth_client.post('/audio/studio/promote', json={
        'filename': 'promo_bad.wav', 'title': 'Promo Bad',
        'schedule_now': True, 'repeat_type': 'Daily', 'schedule_time': '99:99'
    })
    assert res.status_code == 400
    with app.app_context():
        assert Announcement.query.filter_by(title='Promo Bad').count() == 0


# ---------------------------------------------------------------------------
# Same date and time is never allowed, even next to a disabled schedule
# ---------------------------------------------------------------------------

def test_disabled_schedule_still_holds_its_time_slot(auth_client, app):
    a_id = _make_ann(app, 'Holder')
    b_id = _make_ann(app, 'Newcomer')
    with app.app_context():
        db.session.add(Schedule(announcement_id=a_id, repeat_type='Daily',
                                schedule_time='14:20', enabled=False))
        db.session.commit()

    res = auth_client.post('/schedules/create', data={
        'announcement_id': b_id, 'repeat_type': 'Once',
        'schedule_date': '2099-06-01', 'schedule_time': '14:20'
    }, follow_redirects=True)
    assert b'Time slot taken' in res.data
    assert b'currently disabled' in res.data
    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=b_id).count() == 0


def test_editing_disabled_schedule_into_taken_slot_is_declined(auth_client, app):
    a_id = _make_ann(app, 'Taken')
    b_id = _make_ann(app, 'Mover')
    with app.app_context():
        db.session.add(Schedule(announcement_id=a_id, repeat_type='Daily',
                                schedule_time='15:30', enabled=True))
        mover = Schedule(announcement_id=b_id, repeat_type='Daily',
                         schedule_time='16:30', enabled=False)
        db.session.add(mover)
        db.session.commit()
        mover_id = mover.id

    res = auth_client.post(f'/schedules/edit/{mover_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '15:30'
    }, follow_redirects=True)
    assert b'Time slot taken' in res.data
    with app.app_context():
        assert db.session.get(Schedule, mover_id).schedule_time == '16:30'


def test_disabled_sequence_holds_its_time_slot(auth_client, app):
    from app.models import AnnouncementSequence
    ann_id = _make_ann(app, 'Seq Neighbour')
    with app.app_context():
        seq = AnnouncementSequence(name='Paused Sequence')
        seq.status = AnnouncementSequence.STATUS_DRAFT
        seq.repeat_type, seq.schedule_date, seq.schedule_time = 'Weekly', 'Friday', '09:40'
        db.session.add(seq)
        db.session.commit()

    res = auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Weekly',
        'weekly_day': 'Friday', 'schedule_time': '09:40'
    }, follow_redirects=True)
    assert b'Time slot taken' in res.data
    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=ann_id).count() == 0


def test_engine_plays_only_one_of_two_clashing_schedules(app, monkeypatch):
    """Clashes saved before the checks existed must not play on top of each other."""
    from app.models import Log, scheduler_now
    from app.scheduler.engine import scheduler_engine

    from datetime import datetime
    played = []

    def fake_play(sched):
        played.append(sched.id)
        sched.last_played = datetime.now()
        db.session.commit()

    monkeypatch.setattr(scheduler_engine, 'execute_announcement', fake_play)
    with app.app_context():
        now_str = scheduler_now().strftime('%H:%M')
        a = Announcement(title='First Clash', audio_file='a.wav')
        b = Announcement(title='Second Clash', audio_file='b.wav')
        db.session.add_all([a, b])
        db.session.flush()
        db.session.add_all([
            Schedule(announcement_id=a.id, repeat_type='Daily', schedule_time=now_str, enabled=True),
            Schedule(announcement_id=b.id, repeat_type='Daily', schedule_time=now_str, enabled=True),
        ])
        db.session.commit()

        scheduler_engine.check_and_trigger_schedules()
        scheduler_engine.check_and_trigger_schedules()  # a second tick in the same minute

        assert len(played) == 1
        assert Log.query.filter(Log.description.like('Schedule Skipped%')).count() == 1


# ---------------------------------------------------------------------------
# Playing time: a schedule may not start while another is still playing
# ---------------------------------------------------------------------------

def _no_chimes(app):
    from app.models import Setting
    with app.app_context():
        Setting.set_val('chime_enabled', 'false')
        db.session.commit()


def _make_ann_len(app, title, seconds):
    with app.app_context():
        ann = Announcement(title=title, audio_file=f'{title}.wav', duration=seconds)
        db.session.add(ann)
        db.session.commit()
        return ann.id


def test_start_during_another_schedules_playing_time_is_declined(auth_client, app):
    _no_chimes(app)
    long_id = _make_ann_len(app, 'Long Prayer', 300)   # 5 minutes
    short_id = _make_ann_len(app, 'Short Bell', 20)
    auth_client.post('/schedules/create', data={
        'announcement_id': long_id, 'repeat_type': 'Daily', 'schedule_time': '07:00'
    }, follow_redirects=True)

    res = auth_client.post('/schedules/create', data={
        'announcement_id': short_id, 'repeat_type': 'Daily', 'schedule_time': '07:03'
    }, follow_redirects=True)
    assert b'Schedule overlap' in res.data
    assert b'until about 07:05' in res.data
    with app.app_context():
        assert Schedule.query.filter_by(announcement_id=short_id).count() == 0

    # Once the long one has finished, the slot is free
    res = auth_client.post('/schedules/create', data={
        'announcement_id': short_id, 'repeat_type': 'Daily', 'schedule_time': '07:06'
    }, follow_redirects=True)
    assert b'Schedule created successfully' in res.data


def test_long_new_schedule_running_into_existing_one_is_declined(auth_client, app):
    _no_chimes(app)
    bell_id = _make_ann_len(app, 'Fixed Bell', 20)
    long_id = _make_ann_len(app, 'Long Speech', 600)   # 10 minutes
    auth_client.post('/schedules/create', data={
        'announcement_id': bell_id, 'repeat_type': 'Weekly', 'weekly_day': 'Monday', 'schedule_time': '09:05'
    }, follow_redirects=True)

    res = auth_client.post('/schedules/create', data={
        'announcement_id': long_id, 'repeat_type': 'Once',
        'schedule_date': '2099-01-05', 'schedule_time': '09:00'   # a Monday
    }, follow_redirects=True)
    assert b'Schedule overlap' in res.data

    res = auth_client.post('/schedules/create', data={
        'announcement_id': long_id, 'repeat_type': 'Once',
        'schedule_date': '2099-01-06', 'schedule_time': '09:00'   # a Tuesday
    }, follow_redirects=True)
    assert b'Schedule created successfully' in res.data


def test_chimes_count_towards_playing_time(auth_client, app, monkeypatch):
    import app.models as models
    monkeypatch.setattr(models, 'chime_seconds', lambda: 60.0)
    a_id = _make_ann_len(app, 'Chimed', 50)    # 50 s + 60 s chimes = 1 min 50 s
    b_id = _make_ann_len(app, 'After Chimes', 10)
    auth_client.post('/schedules/create', data={
        'announcement_id': a_id, 'repeat_type': 'Daily', 'schedule_time': '10:00'
    }, follow_redirects=True)
    res = auth_client.post('/schedules/create', data={
        'announcement_id': b_id, 'repeat_type': 'Daily', 'schedule_time': '10:01'
    }, follow_redirects=True)
    assert b'Schedule overlap' in res.data


def test_playing_past_midnight_blocks_next_day(auth_client, app):
    _no_chimes(app)
    late_id = _make_ann_len(app, 'Late Notice', 300)
    early_id = _make_ann_len(app, 'Early Notice', 10)
    auth_client.post('/schedules/create', data={
        'announcement_id': late_id, 'repeat_type': 'Weekly', 'weekly_day': 'Sunday', 'schedule_time': '23:58'
    }, follow_redirects=True)
    res = auth_client.post('/schedules/create', data={
        'announcement_id': early_id, 'repeat_type': 'Weekly', 'weekly_day': 'Monday', 'schedule_time': '00:01'
    }, follow_redirects=True)
    assert b'Schedule overlap' in res.data


def test_sequence_length_is_used(auth_client, app):
    from app.models import AnnouncementSequence, AnnouncementSequenceItem
    _no_chimes(app)
    ann_id = _make_ann_len(app, 'After Sequence', 10)
    with app.app_context():
        seq = AnnouncementSequence(name='Long Sequence')
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type=AnnouncementSequenceItem.TYPE_AUDIO, audio_file='x.wav',
                                              duration=200, delay_after=40)]   # 4 minutes
        seq.status = AnnouncementSequence.STATUS_SCHEDULED
        seq.repeat_type, seq.schedule_time = 'Daily', '12:00'
        db.session.add(seq)
        db.session.commit()

    res = auth_client.post('/schedules/create', data={
        'announcement_id': ann_id, 'repeat_type': 'Daily', 'schedule_time': '12:03'
    }, follow_redirects=True)
    assert b'Schedule overlap' in res.data


def test_engine_skips_item_due_while_another_is_still_playing(app, monkeypatch):
    from datetime import datetime, timedelta
    from app.models import Log, Setting
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        Setting.set_val('chime_enabled', 'false')
        db.session.commit()
        start = datetime(2099, 1, 5, 7, 0, 5)
        assert scheduler_engine._claim_slot(start, 'ann_1', 'Long', 300)
        # 3 minutes later, still playing: another item is skipped and logged once
        later = start + timedelta(minutes=3)
        assert not scheduler_engine._claim_slot(later, 'ann_2', 'Other', 10)
        assert not scheduler_engine._claim_slot(later + timedelta(seconds=10), 'ann_2', 'Other', 10)
        assert Log.query.filter(Log.description.like('Schedule Skipped%')).count() == 1
        # after it finishes, the next item plays
        assert scheduler_engine._claim_slot(start + timedelta(minutes=6), 'ann_2', 'Other', 10)


# ---------------------------------------------------------------------------
# Schedule list filters: frequency and status
# ---------------------------------------------------------------------------

def _seed_filter_schedules(app):
    from app.models import AnnouncementSequence, TTSAnnouncement
    with app.app_context():
        anns = [Announcement(title=t, audio_file=f'{t}.wav') for t in
                ('Daily On', 'Weekly Off', 'Once Legacy')]
        db.session.add_all(anns)
        db.session.flush()
        db.session.add_all([
            Schedule(announcement_id=anns[0].id, repeat_type='Daily', schedule_time='06:00', enabled=True),
            Schedule(announcement_id=anns[1].id, repeat_type='Weekly', schedule_date='Monday',
                     schedule_time='06:10', enabled=False),
            Schedule(announcement_id=anns[2].id, repeat_type='Specific Date', schedule_date='2099-02-02',
                     schedule_time='06:20', enabled=True),
        ])
        seq = AnnouncementSequence(name='Paused Monthly Seq')
        seq.status = AnnouncementSequence.STATUS_DRAFT
        seq.repeat_type, seq.schedule_date, seq.schedule_time = 'Monthly', '15', '06:30'
        tts = TTSAnnouncement(title='Active Daily TTS', announcement_text='hello')
        tts.status = TTSAnnouncement.STATUS_SCHEDULED
        tts.repeat_type, tts.schedule_time = 'Daily', '06:40'
        db.session.add_all([seq, tts])
        db.session.commit()


ALL_TITLES = (b'Daily On', b'Weekly Off', b'Once Legacy', b'Paused Monthly Seq', b'Active Daily TTS')


def _shown(res):
    """Titles listed in the schedule table (the Add dialog lists every item regardless)."""
    html = res.data
    start = html.find(b'<tbody>')
    table = html[start:html.find(b'</tbody>', start)] if start != -1 else b''
    return {t for t in ALL_TITLES if t in table}


def test_schedule_list_shows_disabled_sequences_and_tts(auth_client, app):
    _seed_filter_schedules(app)
    res = auth_client.get('/schedules')
    assert _shown(res) == set(ALL_TITLES)


def test_filter_schedules_by_frequency(auth_client, app):
    _seed_filter_schedules(app)
    assert _shown(auth_client.get('/schedules?frequency=Daily')) == {b'Daily On', b'Active Daily TTS'}
    # 'Specific Date' counts as a one-off
    assert _shown(auth_client.get('/schedules?frequency=Once')) == {b'Once Legacy'}
    assert _shown(auth_client.get('/schedules?frequency=Monthly')) == {b'Paused Monthly Seq'}


def test_filter_schedules_by_status(auth_client, app):
    _seed_filter_schedules(app)
    assert _shown(auth_client.get('/schedules?status=Active')) == {b'Daily On', b'Once Legacy', b'Active Daily TTS'}
    assert _shown(auth_client.get('/schedules?status=Disabled')) == {b'Weekly Off', b'Paused Monthly Seq'}


def test_filter_schedules_combined_and_empty(auth_client, app):
    _seed_filter_schedules(app)
    res = auth_client.get('/schedules?frequency=Daily&status=Disabled')
    assert _shown(res) == set()
    assert b'No schedules match these filters' in res.data
    res = auth_client.get('/schedules?frequency=Weekly&status=Disabled')
    assert _shown(res) == {b'Weekly Off'}
    assert b'Showing 1 of 5 schedules' in res.data


def test_unknown_filter_values_are_ignored(auth_client, app):
    _seed_filter_schedules(app)
    res = auth_client.get('/schedules?frequency=Hourly&status=Maybe')
    assert res.status_code == 200
    assert _shown(res) == set(ALL_TITLES)



def test_filter_schedules_by_type(auth_client, app):
    _seed_filter_schedules(app)
    assert _shown(auth_client.get('/schedules?type=Audio')) == {b'Daily On', b'Weekly Off', b'Once Legacy'}
    assert _shown(auth_client.get('/schedules?type=Sequence')) == {b'Paused Monthly Seq'}
    assert _shown(auth_client.get('/schedules?type=TTS')) == {b'Active Daily TTS'}


def test_filter_schedules_by_category(auth_client, app):
    _seed_filter_schedules(app)
    with app.app_context():
        ann = Announcement.query.filter_by(title='Weekly Off').one()
        ann.category = 'Emergency'
        db.session.commit()
    # Only audio announcements have a category; sequences and TTS drop out
    assert _shown(auth_client.get('/schedules?category=Emergency')) == {b'Weekly Off'}
    assert _shown(auth_client.get('/schedules?category=General')) == {b'Daily On', b'Once Legacy'}
    # Combined with status
    res = auth_client.get('/schedules?category=General&status=Disabled')
    assert _shown(res) == set()
    assert b'No schedules match these filters' in res.data
    # The category is shown on audio rows
    assert b'Emergency' in auth_client.get('/schedules?type=Audio').data


def test_custom_category_in_use_is_offered(auth_client, app):
    _seed_filter_schedules(app)
    with app.app_context():
        Announcement.query.filter_by(title='Daily On').one().category = 'Assembly'
        db.session.commit()
    assert _shown(auth_client.get('/schedules?category=Assembly')) == {b'Daily On'}
    # An unknown category or type is ignored
    assert _shown(auth_client.get('/schedules?category=Nope&type=Video')) == set(ALL_TITLES)
