import os
import wave
from datetime import datetime, timedelta

import pytest

from app.models import db, Announcement, Log, TTSAnnouncement
from app.tts import available_engines, build_output_filename, sanitize_text
from app.tts.engine import TTSGenerationError, generate_speech
from app.tts.voices import voice_registry


def _write_silent_wav(path, seconds=0.2, rate=22050):
    """Creates a real, playable WAV so tests do not depend on an installed engine."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b'\x00\x00' * int(rate * seconds))


def _make_generated(app, title='Fire Drill', text='Attention. This is a fire drill.', **kwargs):
    """Creates a TTS announcement row backed by a real WAV on disk."""
    with app.app_context():
        filename = f'tts_test_{title.lower().replace(" ", "_")}.wav'
        path = os.path.join(app.config['GENERATED_FOLDER'], filename)
        _write_silent_wav(path)

        tts = TTSAnnouncement(
            title=title,
            announcement_text=text,
            gender='Neutral',
            speech_rate=1.0,
            volume=100,
            audio_filename=filename,
            audio_path=path,
            duration=0.2,
            status=TTSAnnouncement.STATUS_GENERATED,
            **kwargs
        )
        db.session.add(tts)
        db.session.commit()
        return tts.id


# ---------------------------------------------------------------------------
# Text handling & filenames
# ---------------------------------------------------------------------------

def test_sanitize_text_collapses_newlines_and_truncates():
    assert sanitize_text('Hello\nworld') == 'Hello world'
    # Paragraph breaks become a sentence break so the engine pauses.
    assert sanitize_text('First\n\nSecond') == 'First. Second'
    assert sanitize_text('  spaced   out  ') == 'spaced out'
    assert sanitize_text('') == ''
    assert sanitize_text(None) == ''
    assert len(sanitize_text('a' * 100, max_length=20)) == 20


def test_build_output_filename_never_overwrites(tmp_path):
    first = build_output_filename('Fire Drill', str(tmp_path))
    open(os.path.join(str(tmp_path), first), 'w').close()

    second = build_output_filename('Fire Drill', str(tmp_path))
    assert second != first
    assert not os.path.exists(os.path.join(str(tmp_path), second))
    assert first.startswith('tts_fire_drill_')


def test_generate_speech_rejects_empty_text(tmp_path):
    with pytest.raises(TTSGenerationError):
        generate_speech('   ', os.path.join(str(tmp_path), 'out.wav'))


def test_generate_speech_rejects_unknown_engine(tmp_path):
    with pytest.raises(TTSGenerationError):
        generate_speech('Hello', os.path.join(str(tmp_path), 'out.wav'),
                        voice={'engine': 'not-a-real-engine'})


# ---------------------------------------------------------------------------
# Page & CRUD
# ---------------------------------------------------------------------------

def test_tts_page_loads(auth_client):
    res = auth_client.get('/tts')
    assert res.status_code == 200
    assert b'New Announcement' in res.data


def test_create_requires_title_and_text(auth_client, app):
    res = auth_client.post('/tts/create', data={
        'title': '', 'announcement_text': 'Some text', 'generate_now': ''
    }, follow_redirects=True)
    assert b'title is required' in res.data

    res = auth_client.post('/tts/create', data={
        'title': 'Empty Body', 'announcement_text': '   ', 'generate_now': ''
    }, follow_redirects=True)
    assert b'cannot be empty' in res.data

    with app.app_context():
        assert TTSAnnouncement.query.count() == 0


def test_create_rejects_unknown_voice_model(auth_client, app):
    res = auth_client.post('/tts/create', data={
        'title': 'Bad Voice',
        'announcement_text': 'Hello there.',
        'voice_model': 'piper:does-not-exist',
    }, follow_redirects=True)
    assert b'is not installed on this device' in res.data

    with app.app_context():
        assert TTSAnnouncement.query.count() == 0


def test_create_draft_and_edit(auth_client, app):
    res = auth_client.post('/tts/create', data={
        'title': 'Morning Greeting',
        'announcement_text': 'Good morning\n\nClasses begin at eight.',
        'gender': 'Female',
        'speech_rate': '1.25',
        'volume': '90',
    }, follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        tts = TTSAnnouncement.query.filter_by(title='Morning Greeting').first()
        assert tts is not None
        assert tts.status == TTSAnnouncement.STATUS_DRAFT
        assert tts.gender == 'Female'
        assert tts.speech_rate == 1.25
        assert tts.volume == 90
        # Newlines are normalised into a sentence break at save time.
        assert tts.announcement_text == 'Good morning. Classes begin at eight.'
        tts_id = tts.id

        assert Log.query.filter(Log.description.like('Announcement Created%')).count() == 1

    res = auth_client.post(f'/tts/edit/{tts_id}', data={
        'title': 'Morning Greeting v2',
        'announcement_text': 'Good morning everyone.',
        'gender': 'Male',
        'speech_rate': '0.9',
        'volume': '75',
    }, follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.title == 'Morning Greeting v2'
        assert tts.gender == 'Male'
        assert tts.speech_rate == 0.9
        assert tts.volume == 75


def test_rate_and_volume_are_clamped(auth_client, app):
    auth_client.post('/tts/create', data={
        'title': 'Out Of Range',
        'announcement_text': 'Testing bounds.',
        'speech_rate': '9.5',
        'volume': '500',
    }, follow_redirects=True)

    with app.app_context():
        tts = TTSAnnouncement.query.filter_by(title='Out Of Range').first()
        assert tts.speech_rate == app.config['TTS_MAX_RATE']
        assert tts.volume == 100


def test_edit_warns_that_audio_is_stale(auth_client, app):
    tts_id = _make_generated(app, title='Stale Check')

    res = auth_client.post(f'/tts/edit/{tts_id}', data={
        'title': 'Stale Check',
        'announcement_text': 'Completely different wording now.',
        'gender': 'Neutral',
        'speech_rate': '1.0',
        'volume': '100',
    }, follow_redirects=True)
    assert b'Regenerate the audio' in res.data


def test_duplicate_creates_independent_draft(auth_client, app):
    tts_id = _make_generated(app, title='Original')

    res = auth_client.post(f'/tts/duplicate/{tts_id}', follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        copy = TTSAnnouncement.query.filter_by(title='Original (Copy)').first()
        assert copy is not None
        # The copy shares the settings but not the rendered audio.
        assert copy.announcement_text == db.session.get(TTSAnnouncement, tts_id).announcement_text
        assert copy.audio_filename is None
        assert copy.status == TTSAnnouncement.STATUS_DRAFT


def test_archive_and_restore(auth_client, app):
    tts_id = _make_generated(app, title='Seasonal Notice')

    auth_client.post(f'/tts/archive/{tts_id}', follow_redirects=True)
    with app.app_context():
        assert db.session.get(TTSAnnouncement, tts_id).status == TTSAnnouncement.STATUS_ARCHIVED

    # Archived rows are hidden from the default listing but visible when filtered.
    assert b'Seasonal Notice' not in auth_client.get('/tts').data
    assert b'Seasonal Notice' in auth_client.get('/tts?status=Archived').data

    auth_client.post(f'/tts/archive/{tts_id}', follow_redirects=True)
    with app.app_context():
        assert db.session.get(TTSAnnouncement, tts_id).status == TTSAnnouncement.STATUS_GENERATED


def test_search_filters_by_title_and_text(auth_client, app):
    _make_generated(app, title='Evacuation Notice', text='Please leave the building.')
    _make_generated(app, title='Lunch Break', text='Canteen is now open.')

    assert b'Evacuation Notice' in auth_client.get('/tts?search=evacuation').data
    assert b'Lunch Break' not in auth_client.get('/tts?search=evacuation').data
    # Search also matches the spoken text, not just the title.
    assert b'Lunch Break' in auth_client.get('/tts?search=canteen').data


def test_delete_removes_row_audio_and_playlist_entry(auth_client, app):
    tts_id = _make_generated(app, title='Temporary Notice')

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        announcement = Announcement(
            title=tts.title, audio_file=tts.audio_filename,
            duration=tts.duration, category='Text-to-Speech'
        )
        db.session.add(announcement)
        db.session.flush()
        tts.linked_announcement_id = announcement.id
        db.session.commit()
        audio_path = os.path.join(app.config['GENERATED_FOLDER'], tts.audio_filename)
        announcement_id = announcement.id

    assert os.path.exists(audio_path)

    res = auth_client.post(f'/tts/delete/{tts_id}', follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        assert db.session.get(TTSAnnouncement, tts_id) is None
        assert db.session.get(Announcement, announcement_id) is None
        assert Log.query.filter(Log.description.like('Announcement Deleted%')).count() == 1

    assert not os.path.exists(audio_path)


# ---------------------------------------------------------------------------
# Playback
# ---------------------------------------------------------------------------

def test_play_requires_generated_audio(auth_client, app):
    with app.app_context():
        tts = TTSAnnouncement(title='Draft Only', announcement_text='Not yet rendered.')
        db.session.add(tts)
        db.session.commit()
        tts_id = tts.id

    res = auth_client.post(f'/api/tts/play/{tts_id}')
    assert res.status_code == 400
    assert res.get_json()['success'] is False
    assert 'Generate the audio' in res.get_json()['message']


def test_play_reports_missing_file_on_disk(auth_client, app):
    tts_id = _make_generated(app, title='Vanishing Act')

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        os.remove(os.path.join(app.config['GENERATED_FOLDER'], tts.audio_filename))

    res = auth_client.post(f'/api/tts/play/{tts_id}')
    assert res.status_code == 400
    assert 'missing from disk' in res.get_json()['message']


def test_generated_audio_is_servable_and_exportable(auth_client, app):
    tts_id = _make_generated(app, title='Servable')

    with app.app_context():
        filename = db.session.get(TTSAnnouncement, tts_id).audio_filename

    res = auth_client.get(f'/tts/audio/{filename}')
    assert res.status_code == 200

    res = auth_client.get(f'/tts/export/{tts_id}')
    assert res.status_code == 200
    assert 'attachment' in res.headers['Content-Disposition']


def test_preview_rejects_empty_text(auth_client):
    res = auth_client.post('/api/tts/preview', json={'announcement_text': '  '})
    assert res.status_code == 400
    assert 'cannot be empty' in res.get_json()['message']


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------

def test_schedule_requires_generated_audio(auth_client, app):
    with app.app_context():
        tts = TTSAnnouncement(title='Unrendered', announcement_text='Text only.')
        db.session.add(tts)
        db.session.commit()
        tts_id = tts.id

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '07:30'
    }, follow_redirects=True)
    assert b'Generate the audio before scheduling' in res.data


def test_schedule_validation_rejects_bad_input(auth_client, app):
    tts_id = _make_generated(app, title='Validation Target')

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Yearly', 'schedule_time': '07:30'
    }, follow_redirects=True)
    assert b'Unsupported repeat type' in res.data

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Daily', 'schedule_time': ''
    }, follow_redirects=True)
    assert b'schedule time is required' in res.data

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Weekly', 'schedule_date': 'Funday', 'schedule_time': '07:30'
    }, follow_redirects=True)
    assert b'Select a weekday' in res.data

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Monthly', 'schedule_date': '45', 'schedule_time': '07:30'
    }, follow_redirects=True)
    assert b'between 1 and 31' in res.data

    with app.app_context():
        assert db.session.get(TTSAnnouncement, tts_id).status == TTSAnnouncement.STATUS_GENERATED


@pytest.mark.parametrize('repeat_type,schedule_date,expected_date', [
    ('Daily', '', None),
    ('Weekly', 'Monday', 'Monday'),
    ('Monthly', '15', '15'),
])
def test_schedule_accepts_each_repeat_type(auth_client, app, repeat_type, schedule_date, expected_date):
    tts_id = _make_generated(app, title=f'Repeat {repeat_type}')

    res = auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': repeat_type,
        'schedule_date': schedule_date,
        'schedule_time': '06:45',
    }, follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.status == TTSAnnouncement.STATUS_SCHEDULED
        assert tts.repeat_type == repeat_type
        assert tts.schedule_date == expected_date
        assert tts.schedule_time == '06:45'


def test_once_schedule_defaults_to_today_and_can_be_cancelled(auth_client, app):
    tts_id = _make_generated(app, title='One Off')

    auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Once', 'schedule_date': '', 'schedule_time': '23:59'
    }, follow_redirects=True)

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.schedule_date == datetime.now().strftime('%Y-%m-%d')
        assert tts.status == TTSAnnouncement.STATUS_SCHEDULED

    auth_client.post(f'/tts/schedule/{tts_id}/cancel', follow_redirects=True)

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.status == TTSAnnouncement.STATUS_GENERATED
        assert tts.schedule_time is None
        assert tts.repeat_type is None


def test_archiving_cancels_the_schedule(auth_client, app):
    tts_id = _make_generated(app, title='Archived Schedule')

    auth_client.post(f'/tts/schedule/{tts_id}', data={
        'repeat_type': 'Daily', 'schedule_time': '10:00'
    }, follow_redirects=True)
    auth_client.post(f'/tts/archive/{tts_id}', follow_redirects=True)

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.status == TTSAnnouncement.STATUS_ARCHIVED
        assert tts.schedule_time is None


# ---------------------------------------------------------------------------
# Scheduler engine
# ---------------------------------------------------------------------------

def test_scheduler_triggers_daily_tts_announcement(app):
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        now = datetime.now()
        filename = 'tts_scheduler_daily.wav'
        path = os.path.join(app.config['GENERATED_FOLDER'], filename)
        _write_silent_wav(path)

        tts = TTSAnnouncement(
            title='Daily Bell',
            announcement_text='The school day has started.',
            audio_filename=filename,
            audio_path=path,
            duration=0.2,
            repeat_type='Daily',
            schedule_time=now.strftime('%H:%M'),
            status=TTSAnnouncement.STATUS_SCHEDULED,
        )
        db.session.add(tts)
        db.session.commit()
        tts_id = tts.id

        scheduler_engine.check_and_trigger_schedules()
        # The scheduler commits from its own app context/session.
        db.session.expire_all()

        played = db.session.get(TTSAnnouncement, tts_id)
        assert played.last_played is not None
        # A repeating schedule stays armed for the next occurrence.
        assert played.status == TTSAnnouncement.STATUS_SCHEDULED
        assert Log.query.filter(Log.description.like('Schedule Executed%')).count() == 1


def test_scheduler_disarms_once_schedule_after_playing(app):
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        now = datetime.now()
        filename = 'tts_scheduler_once.wav'
        path = os.path.join(app.config['GENERATED_FOLDER'], filename)
        _write_silent_wav(path)

        tts = TTSAnnouncement(
            title='One Time Alert',
            announcement_text='This plays a single time.',
            audio_filename=filename,
            audio_path=path,
            duration=0.2,
            repeat_type='Once',
            schedule_date=now.strftime('%Y-%m-%d'),
            schedule_time=now.strftime('%H:%M'),
            status=TTSAnnouncement.STATUS_SCHEDULED,
        )
        db.session.add(tts)
        db.session.commit()
        tts_id = tts.id

        scheduler_engine.check_and_trigger_schedules()
        db.session.expire_all()

        played = db.session.get(TTSAnnouncement, tts_id)
        assert played.last_played is not None
        assert played.status == TTSAnnouncement.STATUS_GENERATED
        assert played.schedule_time is None


def test_scheduler_skips_non_matching_and_recently_played(app):
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        now = datetime.now()
        off_time = (now + timedelta(hours=2)).strftime('%H:%M')

        filename = 'tts_scheduler_skip.wav'
        path = os.path.join(app.config['GENERATED_FOLDER'], filename)
        _write_silent_wav(path)

        # Scheduled for a different time.
        not_due = TTSAnnouncement(
            title='Later Today', announcement_text='Not due yet.',
            audio_filename=filename, audio_path=path, duration=0.2,
            repeat_type='Daily', schedule_time=off_time,
            status=TTSAnnouncement.STATUS_SCHEDULED,
        )
        # Due now, but already played seconds ago.
        just_played = TTSAnnouncement(
            title='Already Ran', announcement_text='Duplicate guard.',
            audio_filename=filename, audio_path=path, duration=0.2,
            repeat_type='Daily', schedule_time=now.strftime('%H:%M'),
            status=TTSAnnouncement.STATUS_SCHEDULED,
        )
        just_played.last_played = now
        db.session.add_all([not_due, just_played])
        db.session.commit()
        not_due_id, just_played_id = not_due.id, just_played.id

        scheduler_engine.check_and_trigger_schedules()
        db.session.expire_all()

        assert db.session.get(TTSAnnouncement, not_due_id).last_played is None
        assert db.session.get(TTSAnnouncement, just_played_id).last_played == now
        assert Log.query.filter(Log.description.like('Schedule Executed%')).count() == 0


def test_scheduler_logs_missing_audio_instead_of_crashing(app):
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        now = datetime.now()
        tts = TTSAnnouncement(
            title='Ghost Announcement',
            announcement_text='The file is gone.',
            audio_filename='never_generated.wav',
            duration=1.0,
            repeat_type='Daily',
            schedule_time=now.strftime('%H:%M'),
            status=TTSAnnouncement.STATUS_SCHEDULED,
        )
        db.session.add(tts)
        db.session.commit()
        tts_id = tts.id

        scheduler_engine.check_and_trigger_schedules()
        db.session.expire_all()

        assert db.session.get(TTSAnnouncement, tts_id).last_played is None
        assert Log.query.filter(
            Log.event_type == 'Error',
            Log.description.like('%missing from disk%')
        ).count() == 1


# ---------------------------------------------------------------------------
# Voice registry
# ---------------------------------------------------------------------------

def test_voice_manifest_override_round_trip(app):
    with app.app_context():
        voices_dir = app.config['VOICES_FOLDER']
        voice_registry.save_manifest_entry(voices_dir, 'piper:en_US-test-medium', {
            'display_name': 'Reception Desk',
            'gender': 'female',
            'language': 'en-US',
        })

        entries = voice_registry.load_manifest(voices_dir)
        assert entries['piper:en_US-test-medium']['display_name'] == 'Reception Desk'

        voice_registry.remove_manifest_entry(voices_dir, 'piper:en_US-test-medium')
        assert voice_registry.load_manifest(voices_dir) == {}


def test_update_voice_rejects_unknown_model(auth_client):
    res = auth_client.post('/tts/voices/update', data={
        'voice_id': 'piper:ghost-voice', 'gender': 'Male'
    }, follow_redirects=True)
    assert b'is not installed on this device' in res.data


def test_voices_api_reports_engines(auth_client):
    res = auth_client.get('/api/tts/voices')
    assert res.status_code == 200

    payload = res.get_json()
    assert payload['success'] is True
    assert isinstance(payload['voices'], list)
    # Every supported engine is reported, installed or not.
    assert {e['key'] for e in payload['engines']} == {'edge', 'piper', 'espeak-ng', 'pico', 'sapi'}


# ---------------------------------------------------------------------------
# End-to-end synthesis (requires a locally installed engine)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not available_engines(), reason='No offline TTS engine installed on this host')
def test_end_to_end_generation_produces_playable_wav(auth_client, app):
    res = auth_client.post('/tts/create', data={
        'title': 'Integration Test',
        'announcement_text': 'Attention. This is an automated test announcement.',
        'speech_rate': '1.0',
        'volume': '100',
        'generate_now': 'on',
    }, follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        tts = TTSAnnouncement.query.filter_by(title='Integration Test').first()
        assert tts is not None, 'announcement row was not created'
        assert tts.status == TTSAnnouncement.STATUS_GENERATED
        assert tts.audio_filename

        path = os.path.join(app.config['GENERATED_FOLDER'], tts.audio_filename)
        assert os.path.exists(path)

        # The engine output is normalised to TRUMPA's canonical PA format.
        with wave.open(path, 'rb') as wav:
            assert wav.getnchannels() == 1
            assert wav.getsampwidth() == 2
            assert wav.getframerate() == app.config['TTS_SAMPLE_RATE']
            assert wav.getnframes() > 0

        assert tts.duration > 0
        # The generated audio is mirrored into the standard announcement playlist.
        assert tts.linked_announcement is not None
        assert tts.linked_announcement.audio_file == tts.audio_filename
        assert tts.linked_announcement.category == 'Text-to-Speech'

        assert Log.query.filter(Log.description.like('Audio Generated%')).count() == 1


@pytest.mark.skipif(not available_engines(), reason='No offline TTS engine installed on this host')
def test_regeneration_replaces_the_previous_wav(auth_client, app):
    auth_client.post('/tts/create', data={
        'title': 'Regenerate Me',
        'announcement_text': 'First version of the message.',
        'generate_now': 'on',
    }, follow_redirects=True)

    with app.app_context():
        tts = TTSAnnouncement.query.filter_by(title='Regenerate Me').first()
        tts_id, first_filename = tts.id, tts.audio_filename
        first_path = os.path.join(app.config['GENERATED_FOLDER'], first_filename)

    res = auth_client.post(f'/api/tts/generate/{tts_id}')
    assert res.status_code == 200
    assert res.get_json()['success'] is True

    with app.app_context():
        tts = db.session.get(TTSAnnouncement, tts_id)
        assert tts.audio_filename != first_filename, 'filenames must be unique, never overwritten'
        assert os.path.exists(os.path.join(app.config['GENERATED_FOLDER'], tts.audio_filename))
        # The superseded rendering is cleaned up.
        assert not os.path.exists(first_path)


@pytest.mark.skipif(not available_engines(), reason='No offline TTS engine installed on this host')
def test_preview_renders_audio_without_creating_a_row(auth_client, app):
    res = auth_client.post('/api/tts/preview', json={
        'announcement_text': 'Testing the preview button.',
        'speech_rate': '1.0',
        'volume': '80',
    })
    assert res.status_code == 200

    payload = res.get_json()
    assert payload['success'] is True
    assert payload['audio_url'].startswith('/tts/preview/')

    # The preview is playable but is not stored as an announcement.
    assert auth_client.get(payload['audio_url']).status_code == 200
    with app.app_context():
        assert TTSAnnouncement.query.count() == 0

