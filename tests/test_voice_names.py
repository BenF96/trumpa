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
