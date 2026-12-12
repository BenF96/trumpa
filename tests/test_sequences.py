import os
import json
import time
import pytest
from app.models import db, AnnouncementSequence, AnnouncementSequenceItem, Log
from app.sequences import sequence_runner


def test_sequence_model_creation(app):
    with app.app_context():
        seq = AnnouncementSequence(name="Monday Flag Ceremony", status=AnnouncementSequence.STATUS_DRAFT)
        
        item1 = AnnouncementSequenceItem(
            item_order=1,
            item_type=AnnouncementSequenceItem.TYPE_TTS,
            tts_text="Good morning everyone.",
            tts_gender="Female",
            delay_after=2,
            duration=5.0
        )
        item2 = AnnouncementSequenceItem(
            item_order=2,
            item_type=AnnouncementSequenceItem.TYPE_AUDIO,
            audio_file="national_anthem.mp3",
            delay_after=3,
            duration=90.0
        )
        seq.items = [item1, item2]

        db.session.add(seq)
        db.session.commit()

        assert seq.id is not None
        assert seq.item_count == 2
        assert seq.total_duration == 100.0  # (5+2) + (90+3) = 100.0
        
        data = seq.to_dict()
        assert data['name'] == "Monday Flag Ceremony"
        assert len(data['items']) == 2
        assert data['items'][0]['item_type'] == "Text-to-Speech"
        assert data['items'][1]['audio_file'] == "national_anthem.mp3"


def test_sequences_index_route(auth_client):
    response = auth_client.get('/sequences')
    assert response.status_code == 200
    assert b'Announcement Sequence Builder' in response.data


def test_sequence_create_and_delete(auth_client, app):
    items_payload = json.dumps([
        {
            "item_type": "Text-to-Speech",
            "tts_text": "Attention all students.",
            "tts_gender": "Female",
            "delay_after": 1
        },
        {
            "item_type": "Audio File",
            "audio_file": "school_hymn.mp3",
            "delay_after": 2
        }
    ])

    # 1. Create sequence via JSON endpoint
    response = auth_client.post('/sequences/create', data={
        'name': 'Test Daily Sequence',
        'items_json': items_payload
    })
    assert response.status_code == 302  # redirect to index

    with app.app_context():
        seq = AnnouncementSequence.query.filter_by(name='Test Daily Sequence').first()
        assert seq is not None
        assert seq.item_count == 2
        assert seq.items[0].tts_text == "Attention all students."
        assert seq.items[1].audio_file == "school_hymn.mp3"

        seq_id = seq.id

    # 2. Delete sequence
    del_res = auth_client.post(f'/sequences/delete/{seq_id}')
    assert del_res.status_code == 302

    with app.app_context():
        assert db.session.get(AnnouncementSequence, seq_id) is None


def test_sequence_edit(auth_client, app):
    with app.app_context():
        seq = AnnouncementSequence(name="Initial Name")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Original text")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    updated_items = json.dumps([
        {"item_type": "Text-to-Speech", "tts_text": "Updated text", "delay_after": 0},
        {"item_type": "Audio File", "audio_file": "march.mp3", "delay_after": 5}
    ])

    response = auth_client.post(f'/sequences/edit/{seq_id}', data={
        'name': 'Updated Sequence Name',
        'items_json': updated_items
    })
    assert response.status_code == 302

    with app.app_context():
        updated_seq = db.session.get(AnnouncementSequence, seq_id)
        assert updated_seq.name == "Updated Sequence Name"
        assert updated_seq.item_count == 2
        assert updated_seq.items[0].tts_text == "Updated text"
        assert updated_seq.items[1].delay_after == 5


def test_sequence_duplicate(auth_client, app):
    with app.app_context():
        seq = AnnouncementSequence(name="Master Sequence")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Original text")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    response = auth_client.post(f'/sequences/duplicate/{seq_id}')
    assert response.status_code == 302

    with app.app_context():
        copy_seq = AnnouncementSequence.query.filter_by(name="Master Sequence (Copy)").first()
        assert copy_seq is not None
        assert copy_seq.item_count == 1
        assert copy_seq.items[0].tts_text == "Original text"


def test_sequence_schedule_and_cancel(auth_client, app):
    with app.app_context():
        seq = AnnouncementSequence(name="Schedulable Sequence")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Sample text")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    # 1. Schedule sequence
    sched_res = auth_client.post(f'/sequences/schedule/{seq_id}', data={
        'repeat_type': 'Daily',
        'schedule_time': '07:30'
    })
    assert sched_res.status_code == 302

    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Daily'
        assert seq.schedule_time == '07:30'

    # 2. Cancel schedule
    cancel_res = auth_client.post(f'/sequences/schedule/{seq_id}/cancel')
    assert cancel_res.status_code == 302

    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_DRAFT
        assert seq.repeat_type == 'None'


def test_sequence_schedule_types(auth_client, app):
    """Tests Weekly and Monthly schedule options."""
    with app.app_context():
        seq = AnnouncementSequence(name="Weekly Sequence")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Monday notice")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    # 1. Weekly schedule
    auth_client.post(f'/sequences/schedule/{seq_id}', data={
        'repeat_type': 'Weekly',
        'schedule_date': 'Monday',
        'schedule_time': '08:00'
    })
    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Weekly'
        assert seq.schedule_date == 'Monday'
        assert 'Every Monday at 8:00 AM' in seq.schedule_summary

    # 2. Monthly schedule
    auth_client.post(f'/sequences/schedule/{seq_id}', data={
        'repeat_type': 'Monthly',
        'schedule_date': '15',
        'schedule_time': '09:30'
    })
    with app.app_context():
        seq = db.session.get(AnnouncementSequence, seq_id)
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Monthly'
        assert seq.schedule_date == '15'
        assert 'Day 15 monthly at 9:30 AM' in seq.schedule_summary


def test_sequence_create_with_inline_schedule(auth_client, app):
    """Tests scheduling a sequence directly inside the sequence builder form during creation."""
    items_payload = json.dumps([
        {"item_type": "Text-to-Speech", "tts_text": "Scheduled announcement item", "delay_after": 0}
    ])

    res = auth_client.post('/sequences/create', data={
        'name': 'Inline Scheduled Sequence',
        'items_json': items_payload,
        'schedule_now': 'on',
        'repeat_type': 'Daily',
        'schedule_time': '12:00'
    })
    assert res.status_code == 302

    with app.app_context():
        seq = AnnouncementSequence.query.filter_by(name='Inline Scheduled Sequence').first()
        assert seq is not None
        assert seq.status == AnnouncementSequence.STATUS_SCHEDULED
        assert seq.repeat_type == 'Daily'
        assert seq.schedule_time == '12:00'


def test_sequence_scheduler_engine_trigger(app):
    """Tests background scheduler engine triggering a scheduled announcement sequence."""
    from datetime import datetime
    from app.scheduler.engine import scheduler_engine

    with app.app_context():
        seq = AnnouncementSequence(
            name="Scheduled Auto Sequence",
            status=AnnouncementSequence.STATUS_SCHEDULED,
            repeat_type="Daily",
            schedule_time="08:00"
        )
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Audio File", audio_file="missing_test.mp3")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

        scheduler_engine.app = app
        mock_now = datetime.strptime("2026-08-07 08:00:00", "%Y-%m-%d %H:%M:%S")

        # Trigger schedule check loop
        scheduler_engine.check_sequence_schedules(mock_now)
        if sequence_runner.worker_thread:
            sequence_runner.worker_thread.join(timeout=10)

        updated_seq = db.session.get(AnnouncementSequence, seq_id)
        assert updated_seq.last_played is not None
        
        # Verify log entry created for schedule execution
        log = Log.query.filter(Log.description.contains("Scheduled Auto Sequence")).first()
        assert log is not None


def test_sequence_play_control_apis(auth_client, app):
    with app.app_context():
        seq = AnnouncementSequence(name="API Test Sequence")
        # Dummy audio item that will be handled by sequence_runner
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Audio File", audio_file="missing_test.mp3")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    # Test Play API
    play_res = auth_client.post(f'/api/sequences/play/{seq_id}')
    assert play_res.status_code == 200
    play_data = play_res.get_json()
    assert play_data['success'] is True

    # Test Pause API
    pause_res = auth_client.post('/api/sequences/pause')
    assert pause_res.status_code == 200

    # Test Resume API
    resume_res = auth_client.post('/api/sequences/resume')
    assert resume_res.status_code == 200

    # Test Skip API
    skip_res = auth_client.post('/api/sequences/skip')
    assert skip_res.status_code == 200

    # Test Stop API
    stop_res = auth_client.post('/api/sequences/stop')
    assert stop_res.status_code == 200

    # Test Status API
    status_res = auth_client.get('/api/sequences/status')
    assert status_res.status_code == 200
    status_data = status_res.get_json()
    assert status_data['success'] is True


def test_sequence_runner_missing_file_skip_graceful(app):
    """Verifies that missing files are skipped gracefully without crashing the runner."""
    with app.app_context():
        seq = AnnouncementSequence(name="Graceful Skip Test")
        seq.items = [
            AnnouncementSequenceItem(item_order=1, item_type="Audio File", audio_file="non_existent_file_123.mp3", delay_after=0),
            AnnouncementSequenceItem(item_order=2, item_type="Audio File", audio_file="another_missing_file.mp3", delay_after=0)
        ]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

        # Execute sequence in background thread and wait for completion
        sequence_runner.play_sequence(seq_id, app)
        if sequence_runner.worker_thread:
            sequence_runner.worker_thread.join(timeout=15)

        # Check logs for error entries
        logs = Log.query.filter(Log.description.contains("non_existent_file_123")).all()
        assert len(logs) > 0


def test_audio_library_files_includes_tts_and_uploads(app):
    """Verifies selector dropdown includes saved TTS announcements and uploaded audio files, but excludes raw disk voice test files."""
    from app.models import TTSAnnouncement
    from app.routes.sequences import _get_audio_library_files

    with app.app_context():
        upload_dir = app.config['UPLOAD_FOLDER']
        gen_dir = app.config['GENERATED_FOLDER']
        os.makedirs(upload_dir, exist_ok=True)
        os.makedirs(gen_dir, exist_ok=True)

        upload_file = "test_real_audio_upload.wav"
        gen_file = "test_raw_voice_disk_file.wav"
        tts_file = "saved_tts_announcement.wav"

        with open(os.path.join(upload_dir, upload_file), "wb") as f:
            f.write(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
        with open(os.path.join(gen_dir, gen_file), "wb") as f:
            f.write(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
        with open(os.path.join(gen_dir, tts_file), "wb") as f:
            f.write(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")

        tts = TTSAnnouncement(
            title="School Bell Notice",
            announcement_text="School is over.",
            audio_filename=tts_file,
            audio_path=os.path.join(gen_dir, tts_file),
            duration=4.0
        )
        db.session.add(tts)
        db.session.commit()

        library_files = _get_audio_library_files()
        filenames = [item['filename'] for item in library_files]
        titles = [item['title'] for item in library_files]

        assert upload_file in filenames
        assert tts_file in filenames
        assert any("School Bell Notice" in t for t in titles)
        assert gen_file not in filenames


def test_sequence_deep_search_and_archive(auth_client, app):
    """Verifies searching sequences by item TTS content and archiving sequences."""
    with app.app_context():
        seq = AnnouncementSequence(name="Class Dismissal")
        seq.items = [AnnouncementSequenceItem(item_order=1, item_type="Text-to-Speech", tts_text="Pack your bags for home time.")]
        db.session.add(seq)
        db.session.commit()
        seq_id = seq.id

    # 1. Search by item text "bags"
    res = auth_client.get('/sequences?search=bags')
    assert res.status_code == 200
    assert b'Class Dismissal' in res.data

    # 2. Archive sequence
    res_arch = auth_client.post(f'/sequences/archive/{seq_id}', follow_redirects=True)
    assert res_arch.status_code == 200
    with app.app_context():
        updated_seq = db.session.get(AnnouncementSequence, seq_id)
        assert updated_seq.status == AnnouncementSequence.STATUS_ARCHIVED

    # 3. Unarchive sequence
    res_unarch = auth_client.post(f'/sequences/archive/{seq_id}', follow_redirects=True)
    assert res_unarch.status_code == 200
    with app.app_context():
        updated_seq = db.session.get(AnnouncementSequence, seq_id)
        assert updated_seq.status == AnnouncementSequence.STATUS_DRAFT


def test_sequence_page_voice_gender_pair_and_monthly_day(auth_client):
    page = auth_client.get('/sequences').get_data(as_text=True)
    # Voice model and gender selects are paired so main.js keeps them in step
    assert 'data-voice-pair' in page
    assert 'id="modal-tts-voice" class="form-select form-select-custom" data-voice-select' in page
    assert 'id="modal-tts-gender" class="form-select form-select-custom" data-gender-select' in page
    # Monthly schedules can choose the day of the month
    assert 'id="modal-sched-monthday"' in page and 'id="inline-sched-monthday"' in page
    # The schedule dialog code no longer dereferences a null wrapper
    assert 'const monthWrap = null' not in page


def test_tts_page_voice_gender_pairs(auth_client):
    page = auth_client.get('/tts').get_data(as_text=True)
    assert 'id="tts-voice" class="form-select form-select-custom" data-voice-select' in page
    assert 'id="tts-gender" class="form-select form-select-custom" data-gender-select' in page
