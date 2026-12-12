"""
Offline voice model discovery and registry.

Voices are discovered from locally installed engines and from the project
`voices/` directory. An optional `voices/voices.json` manifest lets an
administrator override the display name, language and gender of any voice.
"""

import json
import logging
import os
import re
import time

from app.tts.engine import (
    ENGINE_LABELS,
    _run,
    detect_engine,
)

logger = logging.getLogger(__name__)

MANIFEST_FILENAME = 'voices.json'
CACHE_TTL_SECONDS = 30

GENDER_MALE = 'Male'
GENDER_FEMALE = 'Female'
GENDER_NEUTRAL = 'Neutral'

# Language codes TRUMPA labels explicitly; anything else falls back to the code.
LANGUAGE_LABELS = {
    'en': 'English',
    'en-us': 'English (US)',
    'en-gb': 'English (UK)',
    'en_us': 'English (US)',
    'en_gb': 'English (UK)',
    'fil': 'Filipino',
    'fil-ph': 'Filipino',
    'fil_ph': 'Filipino',
    'tl': 'Filipino (Tagalog)',
    'tl-ph': 'Filipino (Tagalog)',
}

# eSpeak NG voice variants used to offer male/female timbres for any language.
ESPEAK_MALE_VARIANT = 'm3'
ESPEAK_FEMALE_VARIANT = 'f3'

# Languages TRUMPA surfaces for eSpeak NG when the engine reports them.
ESPEAK_PREFERRED_LANGUAGES = ('en', 'en-us', 'en-gb', 'fil', 'tl')

PICO_LANGUAGES = ('en-US', 'en-GB')

# Common Piper voice names whose gender is well known, used only when the
# manifest and model metadata are silent.
PIPER_KNOWN_FEMALE = ('amy', 'jenny', 'kathleen', 'lessac', 'ljspeech', 'hfc_female', 'kristin', 'libritts')
PIPER_KNOWN_MALE = ('alan', 'ryan', 'joe', 'danny', 'bryce', 'hfc_male', 'john', 'norman', 'kusal')


def language_label(code):
    """Maps a language code to a human-readable label."""
    if not code:
        return 'Unknown'
    key = str(code).strip().lower().replace('_', '-')
    if key in LANGUAGE_LABELS:
        return LANGUAGE_LABELS[key]
    base = key.split('-')[0]
    if base in LANGUAGE_LABELS:
        return LANGUAGE_LABELS[base]
    return str(code)


def normalize_gender(value):
    """Coerces arbitrary gender input to Male / Female / Neutral."""
    text = str(value or '').strip().lower()
    if text in ('m', 'male', 'man'):
        return GENDER_MALE
    if text in ('f', 'female', 'woman'):
        return GENDER_FEMALE
    return GENDER_NEUTRAL


class VoiceRegistry:
    """
    Discovers every offline voice available on the device.
    """

    def __init__(self):
        self._cache = None
        self._cache_time = 0.0
        self._cache_key = None

    # -- manifest ---------------------------------------------------------

    # -- manifest ---------------------------------------------------------

    def manifest_path(self, voices_dir):
        return os.path.join(voices_dir, MANIFEST_FILENAME)

    def load_manifest(self, voices_dir):
        path = self.manifest_path(voices_dir)
        if not os.path.exists(path):
            return {}
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            logger.error('Unable to read voice manifest %s: %s', path, exc)
            return {}

        entries = data.get('voices', data) if isinstance(data, dict) else {}
        return entries if isinstance(entries, dict) else {}

    def save_manifest_entry(self, voices_dir, voice_id, updates):
        """Persists administrator overrides (display name, language, gender)."""
        os.makedirs(voices_dir, exist_ok=True)
        entries = self.load_manifest(voices_dir)
        entry = dict(entries.get(voice_id) or {})
        entry.update({k: v for k, v in updates.items() if v not in (None, '')})
        entries[voice_id] = entry

        path = self.manifest_path(voices_dir)
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'voices': entries}, handle, indent=2, sort_keys=True)

        self.invalidate()
        return entry

    def remove_manifest_entry(self, voices_dir, voice_id):
        entries = self.load_manifest(voices_dir)
        if voice_id in entries:
            del entries[voice_id]
            with open(self.manifest_path(voices_dir), 'w', encoding='utf-8') as handle:
                json.dump({'voices': entries}, handle, indent=2, sort_keys=True)
            self.invalidate()

    # -- caching ----------------------------------------------------------

    def invalidate(self):
        self._cache = None
        self._cache_time = 0.0
        self._cache_key = None

    def list_voices(self, voices_dir, use_cache=True):
        """Returns every discoverable voice, Piper first."""
        now = time.time()
        if (
            use_cache
            and self._cache is not None
            and self._cache_key == voices_dir
            and (now - self._cache_time) < CACHE_TTL_SECONDS
        ):
            return self._cache

        manifest = self.load_manifest(voices_dir)
        voices = []
        voices += self._discover_piper(voices_dir, manifest)
        voices += self._discover_espeak(manifest)
        voices += self._discover_pico(manifest)
        voices += self._discover_sapi(manifest)
        voices = self._disambiguate_names(voices)

        self._cache = voices
        self._cache_time = now
        self._cache_key = voices_dir
        return voices

    # -- discovery --------------------------------------------------------

    def _apply_manifest(self, voice, manifest):
        override = manifest.get(voice['id'])
        if not override:
            return voice
        if override.get('display_name'):
            voice['display_name'] = override['display_name']
        if override.get('language'):
            voice['language'] = override['language']
        if override.get('gender'):
            voice['gender'] = normalize_gender(override['gender'])
        if override.get('speaker_id') not in (None, ''):
            voice['speaker_id'] = override['speaker_id']
        voice['language_label'] = language_label(voice.get('language'))
        voice['customized'] = True
        return voice

    def _discover_piper(self, voices_dir, manifest):
        if not voices_dir or not os.path.isdir(voices_dir):
            return []

        voices = []
        discovered_stems = set()

        for root, _dirs, files in os.walk(voices_dir):
            for filename in sorted(files):
                if not filename.lower().endswith('.onnx'):
                    continue

                model_path = os.path.join(root, filename)
                stem = filename[:-len('.onnx')]
                discovered_stems.add(stem)
                metadata = self._read_piper_metadata(model_path)

                voice = {
                    'id': f'piper:{stem}',
                    'engine': 'piper',
                    'engine_label': ENGINE_LABELS['piper'],
                    'display_name': self._piper_display_name(stem),
                    'language': metadata.get('language') or self._language_from_stem(stem),
                    'gender': self._piper_gender(stem),
                    'model_path': model_path,
                    'speaker_id': None,
                    'sample_rate': metadata.get('sample_rate'),
                    'available': True,
                    'customized': False,
                    'source': os.path.relpath(model_path, voices_dir),
                }
                voice['language_label'] = language_label(voice['language'])
                voices.append(self._apply_manifest(voice, manifest))

        # Include voice models configured in manifest (e.g. Angelo Filipino Male)
        if manifest and isinstance(manifest, dict):
            for v_id, meta in manifest.items():
                if not isinstance(meta, dict):
                    continue
                stem = v_id.split(':', 1)[-1] if ':' in v_id else v_id
                if stem in discovered_stems:
                    continue

                voice = {
                    'id': v_id,
                    'engine': meta.get('engine', 'piper'),
                    'engine_label': meta.get('engine_label') or ENGINE_LABELS.get(meta.get('engine', 'piper'), 'Piper TTS'),
                    'display_name': meta.get('display_name') or stem.replace('_', ' ').title(),
                    'language': meta.get('language') or 'fil-PH',
                    'gender': meta.get('gender') or GENDER_MALE,
                    'model_path': meta.get('model_path'),
                    'audio_sample': meta.get('audio_sample'),
                    'speaker_id': meta.get('speaker_id'),
                    'sample_rate': meta.get('sample_rate', 22050),
                    'available': True,
                    'customized': True,
                    'source': 'Voice Manifest',
                }
                voice['language_label'] = language_label(voice['language'])
                voices.append(voice)

        return voices

    def _read_piper_metadata(self, model_path):
        """Reads the companion `<model>.onnx.json` config shipped with Piper voices."""
        for candidate in (model_path + '.json', os.path.splitext(model_path)[0] + '.json'):
            if not os.path.exists(candidate):
                continue
            try:
                with open(candidate, 'r', encoding='utf-8') as handle:
                    config = json.load(handle)
            except (OSError, ValueError):
                continue

            language = None
            lang_block = config.get('language')
            if isinstance(lang_block, dict):
                language = lang_block.get('code') or lang_block.get('name_english')
            elif isinstance(lang_block, str):
                language = lang_block
            if not language:
                language = config.get('espeak', {}).get('voice') if isinstance(config.get('espeak'), dict) else None

            audio = config.get('audio') if isinstance(config.get('audio'), dict) else {}
            return {
                'language': language,
                'sample_rate': audio.get('sample_rate'),
            }
        return {}

    @staticmethod
    def _piper_display_name(stem):
        # Piper models are named like `en_US-amy-medium`.
        parts = stem.split('-')
        # Shown as just the speaker's name, e.g. `en_US-ryan-high` -> "Ryan".
        if len(parts) >= 2:
            return parts[1].replace('_', ' ').title()
        return stem.replace('_', ' ').title()

    @staticmethod
    def _disambiguate_names(voices):
        """Two voices with the same name (e.g. Ryan US and Ryan GB) get the
        region added so they can be told apart; unique names stay plain."""
        counts = {}
        for v in voices:
            counts[v.get('display_name')] = counts.get(v.get('display_name'), 0) + 1
        for v in voices:
            if counts.get(v.get('display_name'), 0) > 1:
                lang = (v.get('language') or '').replace('-', '_')
                region = lang.split('_')[1].upper() if '_' in lang else lang.upper()
                if region:
                    v['display_name'] = f"{v['display_name']} ({region})"
        return voices

    @staticmethod
    def _language_from_stem(stem):
        match = re.match(r'^([a-zA-Z]{2,3}(?:[_-][a-zA-Z]{2})?)', stem)
        return match.group(1) if match else None

    @staticmethod
    def _piper_gender(stem):
        lowered = stem.lower()
        for token in PIPER_KNOWN_FEMALE:
            if token in lowered:
                return GENDER_FEMALE
        for token in PIPER_KNOWN_MALE:
            if token in lowered:
                return GENDER_MALE
        return GENDER_NEUTRAL

    def _discover_espeak(self, manifest):
        info = detect_engine('espeak-ng')
        if info is None:
            return []

        languages = self._espeak_languages(info)
        voices = []
        for code in languages:
            for gender, variant in ((GENDER_MALE, ESPEAK_MALE_VARIANT), (GENDER_FEMALE, ESPEAK_FEMALE_VARIANT)):
                voice = {
                    'id': f'espeak-ng:{code}:{gender.lower()}',
                    'engine': 'espeak-ng',
                    'engine_label': ENGINE_LABELS['espeak-ng'],
                    'display_name': f'eSpeak {language_label(code)} {gender}',
                    'language': code,
                    'language_label': language_label(code),
                    'gender': gender,
                    'espeak_voice': f'{code}+{variant}',
                    'model_path': None,
                    'available': True,
                    'customized': False,
                    'source': 'eSpeak NG built-in',
                }
                voices.append(self._apply_manifest(voice, manifest))
        return voices

    def _espeak_languages(self, info):
        """Parses `espeak-ng --voices` and keeps the languages TRUMPA offers."""
        try:
            code, stdout, _ = _run(list(info['command']) + ['--voices'], timeout=15)
        except Exception as exc:  # noqa: BLE001 - engine probing must never break the page
            logger.error('Unable to enumerate eSpeak NG voices: %s', exc)
            return ['en']

        if code != 0 or not stdout:
            return ['en']

        detected = []
        for line in stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2:
                continue
            lang_code = parts[1].strip().lower()
            if lang_code and lang_code not in detected:
                detected.append(lang_code)

        offered = [code for code in ESPEAK_PREFERRED_LANGUAGES if code in detected]
        if not offered:
            offered = ['en'] if 'en' in detected else detected[:1] or ['en']
        return offered

    def _discover_pico(self, manifest):
        if detect_engine('pico') is None:
            return []

        voices = []
        for lang in PICO_LANGUAGES:
            voice = {
                'id': f'pico:{lang}',
                'engine': 'pico',
                'engine_label': ENGINE_LABELS['pico'],
                'display_name': f'Pico {language_label(lang)}',
                'language': lang,
                'language_label': language_label(lang),
                'gender': GENDER_FEMALE,  # Pico ships a single female-sounding voice per locale.
                'pico_voice': lang,
                'model_path': None,
                'available': True,
                'customized': False,
                'source': 'Pico TTS built-in',
            }
            voices.append(self._apply_manifest(voice, manifest))
        return voices

    _SAPI_LIST_SCRIPT = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.GetInstalledVoices() | ForEach-Object { "
        "\"$($_.VoiceInfo.Name)|$($_.VoiceInfo.Gender)|$($_.VoiceInfo.Culture.Name)\" }; "
        "$s.Dispose()"
    )

    def _discover_sapi(self, manifest):
        info = detect_engine('sapi')
        if info is None:
            return []

        try:
            cmd = list(info['command']) + [
                '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                '-Command', self._SAPI_LIST_SCRIPT,
            ]
            code, stdout, _ = _run(cmd, timeout=25)
        except Exception as exc:  # noqa: BLE001
            logger.error('Unable to enumerate Windows SAPI voices: %s', exc)
            return []

        if code != 0 or not stdout:
            return []

        voices = []
        for line in stdout.splitlines():
            parts = [p.strip() for p in line.split('|')]
            if len(parts) < 3 or not parts[0]:
                continue
            name, gender, culture = parts[0], parts[1], parts[2]
            voice = {
                'id': f'sapi:{name}',
                'engine': 'sapi',
                'engine_label': ENGINE_LABELS['sapi'],
                'display_name': f'{name} (SAPI)',
                'language': culture,
                'language_label': language_label(culture),
                'gender': normalize_gender(gender),
                'sapi_voice': name,
                'model_path': None,
                'available': True,
                'customized': False,
                'source': 'Windows SAPI built-in',
            }
            voices.append(self._apply_manifest(voice, manifest))
        return voices

    # -- lookup -----------------------------------------------------------

    def get_voice(self, voice_id, voices_dir, use_cache=True):
        if not voice_id:
            return None
        for voice in self.list_voices(voices_dir, use_cache):
            if voice['id'] == voice_id:
                return voice
        return None

    def resolve(self, voice_id, gender, voices_dir, use_cache=True):
        """
        Resolves the voice to synthesise with.

        Prefers the exact stored voice model; if it is gone (voice pack removed),
        falls back to any available voice of the requested gender, then to the
        first available voice at all. Returns (voice, warning_or_None).
        """
        voices = self.list_voices(voices_dir, use_cache)
        if not voices:
            return None, 'No offline voice models are available on this device.'

        exact = next((v for v in voices if v['id'] == voice_id), None)
        wanted_gender = normalize_gender(gender)

        if exact:
            if wanted_gender == GENDER_NEUTRAL or exact['gender'] == wanted_gender:
                return exact, None
            # Same engine, requested gender - keeps the admin's engine choice.
            same_engine = next(
                (v for v in voices if v['engine'] == exact['engine'] and v['gender'] == wanted_gender),
                None,
            )
            if same_engine:
                return same_engine, None
            return exact, (
                f"Voice '{exact['display_name']}' does not offer a {wanted_gender.lower()} "
                f'variant; using its default timbre.'
            )

        working_voices = [v for v in voices if v.get('engine') != 'piper' or v.get('model_path')]
        if not working_voices:
            working_voices = voices

        by_gender = next((v for v in working_voices if v['gender'] == wanted_gender), None)
        if by_gender:
            return by_gender, (
                f"Voice model '{voice_id}' is no longer installed; "
                f"substituted '{by_gender['display_name']}'."
                if voice_id else None
            )

        fallback = working_voices[0]
        return fallback, (
            f"Voice model '{voice_id}' is no longer installed; "
            f"substituted '{fallback['display_name']}'."
            if voice_id else None
        )

    def default_voice(self, voices_dir, gender=None, use_cache=True):
        voices = self.list_voices(voices_dir, use_cache)
        if not voices:
            return None
        if gender:
            wanted = normalize_gender(gender)
            match = next((v for v in voices if v['gender'] == wanted), None)
            if match:
                return match
        return voices[0]

    def genders_available(self, voices_dir, use_cache=True):
        found = {v['gender'] for v in self.list_voices(voices_dir, use_cache)}
        return sorted(found)


voice_registry = VoiceRegistry()
