"""Voice dropdowns show just the speaker's name, e.g. "Ryan"."""
from app.tts.voices import VoiceRegistry


def test_piper_name_is_just_the_speaker():
    assert VoiceRegistry._piper_display_name('en_US-ryan-high') == 'Ryan'
    assert VoiceRegistry._piper_display_name('en_GB-alba-medium') == 'Alba'
    assert VoiceRegistry._piper_display_name('en_US-libritts_r-medium') == 'Libritts R'


def test_same_name_gets_region_only_when_needed():
    voices = [
        {'display_name': 'Ryan', 'language': 'en_US'},
        {'display_name': 'Ryan', 'language': 'en_GB'},
        {'display_name': 'Amy', 'language': 'en_US'},
    ]
    names = [v['display_name'] for v in VoiceRegistry._disambiguate_names(voices)]
    assert names == ['Ryan (US)', 'Ryan (GB)', 'Amy']


def test_dropdowns_show_only_the_name(auth_client):
    for url in ('/tts', '/sequences'):
        html = auth_client.get(url).get_data(as_text=True)
        assert '&mdash; English' not in html
        assert ', medium)' not in html and ', high)' not in html


def test_tts_list_shows_voice_name_not_id(app, auth_client):
    from app import db
    from app.models import TTSAnnouncement
    with app.app_context():
        from app.tts.voices import voice_registry
        voices = voice_registry.list_voices(app.config['VOICES_FOLDER'], use_cache=False)
        voice_id = voices[0]['id'] if voices else 'piper:en_GB-alan-medium'
        db.session.add(TTSAnnouncement(title='Name test', announcement_text='hello', voice_model=voice_id))
        db.session.commit()
    html = auth_client.get('/tts').get_data(as_text=True)
    cell = html.split('data-label="Voice">', 1)[1].split('</div>', 1)[0]
    if voices:
        assert voices[0]['display_name'] in cell and voice_id not in cell
    else:
        assert voice_id in cell  # unknown voice falls back to its id


def test_sequences_page_has_voice_names(auth_client):
    html = auth_client.get('/sequences').get_data(as_text=True)
    assert 'const VOICE_NAMES = {' in html
