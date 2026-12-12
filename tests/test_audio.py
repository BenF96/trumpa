import os
import io
import pytest
from app.models import db, Recording

def test_audio_library_view(auth_client):
    res = auth_client.get('/audio/library')
    assert res.status_code == 200
    assert b'Audio File Manager' in res.data

def test_audio_upload_and_delete(auth_client, app):
    # Upload dummy WAV file
    file_content = b'RIFF4\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00'
    data = {
        'audio_file': (io.BytesIO(file_content), 'test_sample.wav')
    }
    res = auth_client.post('/audio/upload', data=data, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    assert b'uploaded successfully' in res.data

    upload_path = os.path.join(app.config['UPLOAD_FOLDER'], 'test_sample.wav')
    assert os.path.exists(upload_path)

    # Delete uploaded file
    res = auth_client.post('/audio/delete/uploads/test_sample.wav', follow_redirects=True)
    assert res.status_code == 200
    assert b'deleted successfully' in res.data
    assert not os.path.exists(upload_path)


def test_audio_library_grey_player_plays_on_pa(auth_client, app):
    # Library files can be played on the PA speakers, not only previewed in the browser
    path = os.path.join(app.config['UPLOAD_FOLDER'], 'pa_button_test.mp3')
    with open(path, 'wb') as f:
        f.write(b'\x00' * 64)
    try:
        page = auth_client.get('/audio/library').get_data(as_text=True)
        # The grey row player plays on the PA speakers; no browser-only preview
        assert 'class="pa-mini" data-file="pa_button_test.mp3"' in page
        assert 'Play on PA' not in page
        assert '<audio' not in page
    finally:
        os.remove(path)


def test_play_on_pa_sends_file_to_device_player(auth_client, app, monkeypatch):
    from app.audio.player import audio_player
    played = {}
    def fake_play(file_path, title, announcement_id=None):
        played.update(path=file_path, title=title)
        return True, 'Playing'
    monkeypatch.setattr(audio_player, 'play', fake_play)
    res = auth_client.post('/api/player/play', json={'announcement_id': '', 'audio_file': 'ring_notification.mp3',
                                                      'title': 'ring_notification.mp3'})
    assert res.get_json()['success'] is True
    assert played['path'].endswith('ring_notification.mp3')


def test_previews_are_found_for_the_pa_player(app):
    # TTS / sequence previews live in generated/previews; the PA player must find them by name
    from app.audio.paths import resolve_audio_path
    with app.app_context():
        d = os.path.join(app.config['GENERATED_FOLDER'], 'previews')
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, 'preview_123.wav')
        open(path, 'wb').close()
        try:
            assert resolve_audio_path('preview_123.wav') == path
        finally:
            os.remove(path)


def test_no_browser_only_players_left(auth_client):
    for page in ('/audio/library', '/audio/recorder', '/tts', '/settings', '/sequences'):
        assert b'<audio' not in auth_client.get(page).data, page
