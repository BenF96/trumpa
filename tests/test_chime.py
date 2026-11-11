import os
import pytest
from app.models import db, Setting, Announcement, AnnouncementSequence, AnnouncementSequenceItem, TTSAnnouncement, Schedule
from app.audio.paths import resolve_audio_path, audio_folders, folder_path
from app.audio.player import audio_player
from app.sequences.runner import sequence_runner
from app.scheduler.engine import scheduler_engine


def test_chime_file_exists_and_resolves(app):
    with app.app_context():
        # Check folder mapping
        folders = [name for name, _ in audio_folders()]
        assert 'notifications' in folders
        assert folder_path('notifications') == app.config['NOTIFICATIONS_FOLDER']

        # Verify ring_notification.mp3 resolves to absolute path
        path = resolve_audio_path('ring_notification.mp3')
        assert path != ''
        assert os.path.exists(path)
        assert path.endswith('ring_notification.mp3')


def test_audio_player_play_with_chimes(app):
    with app.app_context():
        # Create a dummy wav file if not present
        dummy_wav = os.path.join(app.config['UPLOAD_FOLDER'], 'test_announcement.wav')
        if not os.path.exists(dummy_wav):
            import wave
            with wave.open(dummy_wav, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b'\x00' * 4410)  # 0.2s of silence

        # Test play with chimes before and after
        success, msg = audio_player.play_with_chimes(
            file_path=dummy_wav,
            title='Morning Bell',
            announcement_id=1,
            before=True,
            after=True,
            chime_file='ring_notification.mp3',
            config=app.config
        )

        assert success is True
        queue = audio_player.get_queue()
        # Should have main track and outro chime queued
        assert len(queue) == 2
        assert queue[0]['file_path'] == dummy_wav
        assert queue[0]['title'] == 'Morning Bell'
        assert queue[1]['title'] == '🔔 Chime - Morning Bell'

        # Stop player and verify queue cleared
        audio_player.stop()
        assert len(audio_player.get_queue()) == 0


def test_settings_chime_configuration(auth_client, app):
    # Test updating chime configuration via settings POST
    response = auth_client.post('/settings', data={
        'default_volume': '85',
        'audio_output': 'Default Output',
        'audio_input': '0',
        'timezone': 'Asia/Manila',
        'chime_enabled': 'on',
        'chime_before': 'on',
        'chime_after': 'on',
        'chime_file': 'ring_notification.mp3',
        'chime_on_manual': 'on'
    })
    assert response.status_code == 302

    with app.app_context():
        assert Setting.get_val('chime_enabled') == 'true'
        assert Setting.get_val('chime_before') == 'true'
        assert Setting.get_val('chime_after') == 'true'
        assert Setting.get_val('chime_file') == 'ring_notification.mp3'
        assert Setting.get_val('chime_on_manual') == 'true'

    # Test settings index page renders chime preferences
    resp_get = auth_client.get('/settings')
    assert resp_get.status_code == 200
    assert b'Notification Chime' in resp_get.data
    assert b'ring_notification.mp3' in resp_get.data





def test_scheduler_execute_announcement_with_chimes(app):
    with app.app_context():
        # Enable chimes in settings
        Setting.set_val('chime_enabled', 'true')
        Setting.set_val('chime_before', 'true')
        Setting.set_val('chime_after', 'true')
        Setting.set_val('chime_file', 'ring_notification.mp3')
        db.session.commit()

        # Create dummy audio file
        dummy_wav = os.path.join(app.config['UPLOAD_FOLDER'], 'scheduled_ann.wav')
        if not os.path.exists(dummy_wav):
            import wave
            with wave.open(dummy_wav, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b'\x00' * 4410)

        ann = Announcement(
            title='Scheduled Test Announcement',
            audio_file='scheduled_ann.wav',
            category='General'
        )
        db.session.add(ann)
        db.session.commit()

        schedule_obj = Schedule(
            announcement_id=ann.id,
            schedule_time='12:00',
            repeat_type='Daily',
            enabled=True
        )
        db.session.add(schedule_obj)
        db.session.commit()

        scheduler_engine.execute_announcement(schedule_obj)

        # Verify last_played was updated and player triggered
        assert schedule_obj.last_played is not None
        queue = audio_player.get_queue()
        assert len(queue) == 2  # Announcement + Outro chime
        audio_player.stop()


def test_scheduler_execute_tts_with_chimes(app):
    with app.app_context():
        Setting.set_val('chime_enabled', 'true')
        Setting.set_val('chime_before', 'true')
        Setting.set_val('chime_after', 'true')
        Setting.set_val('chime_file', 'ring_notification.mp3')
        db.session.commit()

        # Create dummy TTS audio file
        tts_wav = os.path.join(app.config['GENERATED_FOLDER'], 'tts_scheduled_test.wav')
        if not os.path.exists(tts_wav):
            import wave
            with wave.open(tts_wav, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b'\x00' * 4410)

        tts = TTSAnnouncement(
            title='Scheduled TTS Bell Test',
            announcement_text='Attention please, this is a test.',
            audio_filename='tts_scheduled_test.wav',
            schedule_time='14:00',
            repeat_type='Daily',
            status=TTSAnnouncement.STATUS_SCHEDULED
        )
        db.session.add(tts)
        db.session.commit()

        scheduler_engine.execute_tts_announcement(tts)
        assert tts.last_played is not None
        queue = audio_player.get_queue()
        assert len(queue) == 2
        audio_player.stop()


def test_sequence_runner_with_chimes(app):
    with app.app_context():
        Setting.set_val('chime_enabled', 'true')
        Setting.set_val('chime_before', 'true')
        Setting.set_val('chime_after', 'true')
        Setting.set_val('chime_file', 'ring_notification.mp3')
        db.session.commit()

        dummy_wav = os.path.join(app.config['UPLOAD_FOLDER'], 'seq_step.wav')
        if not os.path.exists(dummy_wav):
            import wave
            with wave.open(dummy_wav, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b'\x00' * 2200)

        seq = AnnouncementSequence(name='Chime Sequence Test', status=AnnouncementSequence.STATUS_DRAFT)
        seq.items = [
            AnnouncementSequenceItem(
                item_order=1,
                item_type=AnnouncementSequenceItem.TYPE_AUDIO,
                audio_file='seq_step.wav',
                delay_after=0
            )
        ]
        db.session.add(seq)
        db.session.commit()

        # Run sequence thread directly for testing
        sequence_runner.stop_requested.clear()
        sequence_runner.skip_requested.clear()
        sequence_runner._run_sequence_thread(seq.id, app)

        db.session.expire_all()
        updated_seq = db.session.get(AnnouncementSequence, seq.id)
        assert updated_seq.last_played is not None
        audio_player.stop()
