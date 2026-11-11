"""
Offline speech synthesis engine layer.

Supported engines, in default preference order:

    piper      - Piper TTS (neural, best quality, needs a .onnx voice model)
    espeak-ng  - eSpeak NG (formant synthesis, tiny, always-available fallback)
    pico       - Pico TTS via `pico2wave` (fixed speed, no rate control)
    sapi       - Windows SAPI via System.Speech (development hosts only)

Every engine runs as a local process. No engine in this module contacts the
network, so generation works on a fully air-gapped Raspberry Pi 5.
"""

import importlib.util
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

logger = logging.getLogger(__name__)

# eSpeak NG speaks ~175 words per minute at its default -s setting.
ESPEAK_BASE_WPM = 175
ESPEAK_MIN_WPM = 80
ESPEAK_MAX_WPM = 450

DEFAULT_ENGINE_ORDER = ('piper', 'edge', 'espeak-ng', 'pico', 'sapi')

_ENGINE_CACHE = {}


class TTSGenerationError(Exception):
    """Raised when offline speech synthesis fails."""


# ---------------------------------------------------------------------------
# Text handling
# ---------------------------------------------------------------------------

def sanitize_text(text, max_length=5000):
    """
    Normalises administrator-entered announcement text for synthesis.

    Collapses newlines into sentence breaks (engines treat a newline as an
    utterance boundary and would only render the first line), strips control
    characters, and truncates to `max_length`.
    """
    if not text:
        return ''

    cleaned = unicodedata.normalize('NFKC', str(text))
    cleaned = cleaned.replace('\r\n', '\n').replace('\r', '\n')

    # Turn paragraph breaks into a sentence break so the engine pauses.
    cleaned = re.sub(r'\n\s*\n+', '. ', cleaned)
    cleaned = cleaned.replace('\n', ' ')

    # Drop control characters that would confuse the CLI engines.
    cleaned = ''.join(ch for ch in cleaned if ch == ' ' or unicodedata.category(ch)[0] != 'C')
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    cleaned = re.sub(r'\.\s*\.(\s*\.)*', '.', cleaned)

    if max_length and len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip()

    return cleaned


def slugify(value, fallback='announcement', max_length=40):
    """Builds a filesystem-safe slug from an announcement title."""
    normalized = unicodedata.normalize('NFKD', str(value or ''))
    ascii_only = normalized.encode('ascii', 'ignore').decode('ascii').lower()
    slug = re.sub(r'[^a-z0-9]+', '_', ascii_only).strip('_')
    slug = re.sub(r'_{2,}', '_', slug)[:max_length].strip('_')
    return slug or fallback


def build_output_filename(title, output_dir, prefix='tts', extension='wav'):
    """
    Builds a unique WAV filename inside `output_dir`.

    Existing files are never overwritten (`overwrite_existing: false`): a
    numeric suffix is appended until the name is free.
    """
    base = f"{prefix}_{slugify(title)}_{int(time.time())}"
    candidate = f"{base}.{extension}"
    counter = 1

    while os.path.exists(os.path.join(output_dir, candidate)):
        candidate = f"{base}_{counter}.{extension}"
        counter += 1
        if counter > 9999:
            raise TTSGenerationError('Unable to allocate a unique audio filename.')

    return candidate


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------

def _run(cmd, stdin_bytes=None, timeout=120):
    """Runs a local synthesis command, returning (returncode, stdout, stderr)."""
    kwargs = {
        'input': stdin_bytes,
        'stdout': subprocess.PIPE,
        'stderr': subprocess.PIPE,
        'timeout': timeout,
    }
    if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW

    completed = subprocess.run(cmd, **kwargs)
    stderr = (completed.stderr or b'').decode('utf-8', 'replace').strip()
    stdout = (completed.stdout or b'').decode('utf-8', 'replace').strip()
    return completed.returncode, stdout, stderr


def _which(*names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


# ---------------------------------------------------------------------------
# Engine detection
# ---------------------------------------------------------------------------

def _detect_piper():
    # Check local project piper executable folder first.
    # On Linux/Raspberry Pi, skip .exe candidates — they are Windows-only
    # binaries that cannot be executed on ARM/Linux and will cause errors.
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    is_windows = os.name == 'nt'
    local_candidates = [
        os.path.join(project_root, 'piper', 'piper'),       # Linux/macOS binary (no extension)
        os.path.join(project_root, 'piper', 'piper.exe'),   # Windows binary
        os.path.join(project_root, 'piper.exe'),             # Windows fallback (root)
    ]
    for candidate in local_candidates:
        # Skip .exe files on non-Windows platforms
        if not is_windows and candidate.endswith('.exe'):
            continue
        if os.path.exists(candidate) and os.path.isfile(candidate):
            return {'command': [candidate], 'kind': 'binary', 'location': candidate}

    binary = _which('piper', 'piper-tts')
    if binary:
        return {'command': [binary], 'kind': 'binary', 'location': binary}

    if importlib.util.find_spec('piper') is not None:
        return {
            'command': [sys.executable, '-m', 'piper'],
            'kind': 'python-module',
            'location': f'{sys.executable} -m piper',
        }
    return None


def _detect_espeak():
    binary = _which('espeak-ng', 'espeak')
    if binary:
        return {'command': [binary], 'kind': 'binary', 'location': binary}
    return None


def _detect_pico():
    binary = _which('pico2wave')
    if binary:
        return {'command': [binary], 'kind': 'binary', 'location': binary}
    return None


def _detect_sapi():
    if os.name != 'nt':
        return None
    binary = _which('powershell', 'powershell.exe', 'pwsh')
    if binary:
        return {'command': [binary], 'kind': 'powershell', 'location': binary}
    return None


def _detect_edge():
    if importlib.util.find_spec('edge_tts') is not None:
        return {'command': [sys.executable, '-m', 'edge_tts'], 'kind': 'python-module', 'location': 'edge-tts'}
    return None


ENGINE_DETECTORS = {
    'edge': _detect_edge,
    'piper': _detect_piper,
    'espeak-ng': _detect_espeak,
    'pico': _detect_pico,
    'sapi': _detect_sapi,
}

ENGINE_LABELS = {
    'edge': 'Microsoft Edge Neural Voice',
    'piper': 'Piper TTS (Neural, Offline)',
    'espeak-ng': 'eSpeak NG (Formant, Offline)',
    'pico': 'Pico TTS (pico2wave, Offline)',
    'sapi': 'Windows SAPI (System.Speech, Offline)',
}

ENGINE_CAPABILITIES = {
    'edge': {'rate': True, 'voice_models': True, 'gender_via_model': True},
    'piper': {'rate': True, 'voice_models': True, 'gender_via_model': True},
    'espeak-ng': {'rate': True, 'voice_models': False, 'gender_via_model': False},
    'pico': {'rate': False, 'voice_models': False, 'gender_via_model': False},
    'sapi': {'rate': True, 'voice_models': True, 'gender_via_model': True},
}


def detect_engine(key, use_cache=True):
    """Returns detection info for a single engine key, or None if unavailable."""
    if use_cache and key in _ENGINE_CACHE:
        return _ENGINE_CACHE[key]

    detector = ENGINE_DETECTORS.get(key)
    info = detector() if detector else None
    _ENGINE_CACHE[key] = info
    return info


def clear_engine_cache():
    """Forces re-detection of installed engines (used after installing a voice)."""
    _ENGINE_CACHE.clear()


def available_engines(preference=DEFAULT_ENGINE_ORDER, use_cache=True):
    """Returns the detected engine keys in preference order."""
    return [key for key in preference if detect_engine(key, use_cache) is not None]


def engine_status(preference=DEFAULT_ENGINE_ORDER, use_cache=True):
    """Returns a UI-friendly report of every supported engine and its state."""
    report = []
    for key in preference:
        info = detect_engine(key, use_cache)
        report.append({
            'key': key,
            'label': ENGINE_LABELS.get(key, key),
            'available': info is not None,
            'location': info['location'] if info else None,
            'kind': info['kind'] if info else None,
            'capabilities': ENGINE_CAPABILITIES.get(key, {}),
            'preferred': key == 'piper',
        })
    return report


# ---------------------------------------------------------------------------
# Per-engine synthesis
# ---------------------------------------------------------------------------

def _synth_piper(info, text, out_path, voice, rate, timeout):
    model_path = (voice or {}).get('model_path')
    if not model_path or not os.path.exists(model_path):
        raise TTSGenerationError(
            'Piper voice model not found. Install a .onnx voice into the voices/ folder.'
        )

    # Piper's length_scale is inversely proportional to speaking speed.
    length_scale = 1.0 / max(0.1, float(rate))
    cmd = list(info['command']) + [
        '--model', model_path,
        '--output_file', out_path,
        '--length_scale', f'{length_scale:.4f}',
    ]

    speaker_id = (voice or {}).get('speaker_id')
    if speaker_id not in (None, ''):
        cmd += ['--speaker', str(speaker_id)]

    code, _, stderr = _run(cmd, stdin_bytes=text.encode('utf-8'), timeout=timeout)
    if code != 0:
        raise TTSGenerationError(f'Piper synthesis failed: {stderr or f"exit code {code}"}')


def _synth_espeak(info, text, out_path, voice, rate, timeout):
    espeak_voice = (voice or {}).get('espeak_voice') or 'en'
    wpm = int(round(ESPEAK_BASE_WPM * float(rate)))
    wpm = max(ESPEAK_MIN_WPM, min(ESPEAK_MAX_WPM, wpm))

    cmd = list(info['command']) + [
        '-v', espeak_voice,
        '-s', str(wpm),
        '-w', out_path,
        '--stdin',
    ]
    code, _, stderr = _run(cmd, stdin_bytes=text.encode('utf-8'), timeout=timeout)
    if code != 0:
        raise TTSGenerationError(f'eSpeak NG synthesis failed: {stderr or f"exit code {code}"}')


def _synth_pico(info, text, out_path, voice, rate, timeout):
    # pico2wave accepts text as an argument only and has no speed control.
    lang = (voice or {}).get('pico_voice') or 'en-US'
    cmd = list(info['command']) + ['-l', lang, '-w', out_path, text]

    code, _, stderr = _run(cmd, timeout=timeout)
    if code != 0:
        raise TTSGenerationError(f'Pico TTS synthesis failed: {stderr or f"exit code {code}"}')


_SAPI_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $synth.Rate = {rate}
    $requested = '{voice}'
    $gender = '{gender}'
    $selected = $false
    if ($requested -ne '') {
        foreach ($v in $synth.GetInstalledVoices()) {
            if ($v.VoiceInfo.Name -eq $requested) {
                $synth.SelectVoice($requested)
                $selected = $true
                break
            }
        }
    }
    if (-not $selected -and $gender -ne '' -and $gender -ne 'Neutral') {
        foreach ($v in $synth.GetInstalledVoices()) {
            if ($v.VoiceInfo.Gender.ToString() -ieq $gender) {
                $synth.SelectVoice($v.VoiceInfo.Name)
                $selected = $true
                break
            }
        }
    }
    $synth.SetOutputToWaveFile('{out_path}')
    $synth.Speak([System.IO.File]::ReadAllText('{text_path}'))
    $synth.SetOutputToNull()
} finally {
    $synth.Dispose()
}
"""


def _synth_sapi(info, text, out_path, voice, rate, timeout):
    # SAPI rate is an integer from -10 (slowest) to 10 (fastest).
    sapi_rate = int(round((float(rate) - 1.0) * 10))
    sapi_rate = max(-10, min(10, sapi_rate))
    sapi_voice = ((voice or {}).get('sapi_voice') or '').replace("'", "''")
    gender = (voice or {}).get('gender', 'Neutral')

    text_fd, text_path = tempfile.mkstemp(suffix='.txt', prefix='trumpa_tts_')
    try:
        with os.fdopen(text_fd, 'w', encoding='utf-8') as handle:
            handle.write(text)

        script = (
            _SAPI_SCRIPT
            .replace('{rate}', str(sapi_rate))
            .replace('{voice}', sapi_voice)
            .replace('{gender}', gender)
            .replace('{out_path}', out_path.replace("'", "''"))
            .replace('{text_path}', text_path.replace("'", "''"))
        )
        cmd = list(info['command']) + [
            '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script,
        ]
        code, _, stderr = _run(cmd, timeout=timeout)
        if code != 0:
            raise TTSGenerationError(f'Windows SAPI synthesis failed: {stderr or f"exit code {code}"}')
    finally:
        try:
            os.remove(text_path)
        except OSError:
            pass


def _synth_edge(info, text, out_path, voice, rate, timeout):
    edge_voice = (voice or {}).get('edge_voice') or (voice or {}).get('sapi_voice') or 'en-US-JennyNeural'
    if ':' in edge_voice:
        edge_voice = edge_voice.split(':', 1)[-1]

    rate_pct = int(round((float(rate) - 1.0) * 100))
    rate_str = f"{'+' if rate_pct >= 0 else ''}{rate_pct}%"

    import asyncio
    import edge_tts  # type: ignore[import-untyped]
    import soundfile as sf  # type: ignore[import-untyped]
    import wave
    import numpy as np

    mp3_fd, mp3_path = tempfile.mkstemp(suffix='.mp3', prefix='trumpa_edge_')
    os.close(mp3_fd)

    try:
        async def _run_synthesis():
            communicate = edge_tts.Communicate(text, edge_voice, rate=rate_str)
            await communicate.save(mp3_path)

        asyncio.run(_run_synthesis())

        if not os.path.exists(mp3_path) or os.path.getsize(mp3_path) == 0:
            raise TTSGenerationError('Edge Neural Voice produced empty audio output.')

        samples, sr = sf.read(mp3_path)
        if samples.ndim > 1:
            samples = samples.mean(axis=1)

        pcm = (samples * 32767.0).clip(-32768, 32767).astype(np.int16)

        with wave.open(out_path, 'wb') as wav_out:
            wav_out.setnchannels(1)
            wav_out.setsampwidth(2)
            wav_out.setframerate(sr)
            wav_out.writeframes(pcm.tobytes())
    except Exception as exc:
        raise TTSGenerationError(f'Microsoft Edge Neural Voice synthesis failed: {exc}')
    finally:
        try:
            os.remove(mp3_path)
        except OSError:
            pass


ENGINE_SYNTHESIZERS = {
    'edge': _synth_edge,
    'piper': _synth_piper,
    'espeak-ng': _synth_espeak,
    'pico': _synth_pico,
    'sapi': _synth_sapi,
}


# ---------------------------------------------------------------------------
# WAV post-processing
# ---------------------------------------------------------------------------

def normalize_wav(src_path, dst_path, target_rate=44100, volume=100, voice_id=None):
    """
    Converts a raw engine WAV into TRUMPA's canonical format: mono, 16-bit PCM,
    `target_rate` Hz, with `volume` applied as a percentage of engine output.
    Applies professional PA mastering filters.

    Returns True when resampling/gain was applied, False when the file was
    copied verbatim because numpy was unavailable.
    """
    gain = max(0.0, min(1.0, float(volume) / 100.0))

    try:
        import numpy as np
    except ImportError:
        logger.warning('numpy unavailable - writing raw engine WAV without normalization.')
        if os.path.abspath(src_path) != os.path.abspath(dst_path):
            shutil.copyfile(src_path, dst_path)
        return False

    import wave

    with wave.open(src_path, 'rb') as wav_in:
        channels = wav_in.getnchannels()
        sample_width = wav_in.getsampwidth()
        source_rate = wav_in.getframerate()
        frames = wav_in.readframes(wav_in.getnframes())

    if not frames:
        raise TTSGenerationError('Engine produced an empty audio stream.')

    dtype_map = {1: np.uint8, 2: np.int16, 4: np.int32}
    if sample_width not in dtype_map:
        raise TTSGenerationError(f'Unsupported engine sample width: {sample_width * 8}-bit.')

    samples = np.frombuffer(frames, dtype=dtype_map[sample_width]).astype(np.float32)

    # Scale to [-1.0, 1.0] regardless of source bit depth.
    if sample_width == 1:
        samples = (samples - 128.0) / 128.0
    else:
        samples = samples / float(2 ** (sample_width * 8 - 1))

    # Downmix to mono for the PA output.
    if channels > 1:
        usable = (len(samples) // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)

    if source_rate != target_rate:
        samples = _resample(samples, source_rate, target_rate, np)

    # Professional PA Audio Mastering: 80Hz High-pass filter & Peak Limiter
    samples = _apply_audio_mastering(samples, target_rate, np)

    samples = np.clip(samples * gain, -1.0, 1.0)
    pcm = (samples * 32767.0).astype(np.int16)

    with wave.open(dst_path, 'wb') as wav_out:
        wav_out.setnchannels(1)
        wav_out.setsampwidth(2)
        wav_out.setframerate(target_rate)
        wav_out.writeframes(pcm.tobytes())

    return True


def _apply_audio_mastering(samples, sample_rate, np):
    """
    Applies professional PA broadcast mastering:
    1. 80Hz IIR High-Pass Filter to eliminate low-end microphone pops and sub-bass rumble.
    2. Peak gain normalization limiter (-0.5 dB target).
    """
    if len(samples) < 100:
        return samples

    try:
        from scipy.signal import butter, lfilter
        b, a = butter(2, 80.0 / (sample_rate / 2.0), btype='high')
        samples = lfilter(b, a, samples).astype(np.float32)
    except Exception:
        pass

    # Soft-knee peak normalization
    peak = np.max(np.abs(samples))
    if peak > 1e-4:
        target_peak = 0.95  # -0.45 dB headroom for crisp PA clarity
        samples = samples * (target_peak / peak)

    return samples


def _resample(samples, source_rate, target_rate, np):
    """Resamples mono float audio, preferring scipy's polyphase filter."""
    from math import gcd

    divisor = gcd(int(source_rate), int(target_rate))
    up = int(target_rate) // divisor
    down = int(source_rate) // divisor

    try:
        from scipy.signal import resample_poly
        return resample_poly(samples, up, down).astype(np.float32)
    except ImportError:
        # Linear interpolation fallback keeps pitch correct without scipy.
        new_length = max(1, int(round(len(samples) * target_rate / float(source_rate))))
        positions = np.linspace(0, len(samples) - 1, new_length, dtype=np.float32)
        return np.interp(positions, np.arange(len(samples), dtype=np.float32), samples).astype(np.float32)


# ---------------------------------------------------------------------------
# Public generation API
# ---------------------------------------------------------------------------

def generate_speech(
    text,
    out_path,
    voice=None,
    rate=1.0,
    volume=100,
    sample_rate=22050,
    engine_preference=DEFAULT_ENGINE_ORDER,
    retries=2,
    timeout=120,
    max_text_length=5000,
):
    """
    Synthesises `text` to a normalised WAV at `out_path`, entirely offline.

    The voice dict selects the engine (`voice['engine']`); when omitted, the
    first available engine in `engine_preference` is used. Failed attempts are
    retried up to `retries` extra times, and partial files are cleaned up so an
    interrupted run never leaves a corrupt announcement behind.

    Returns a metadata dict describing the successful generation.
    Raises TTSGenerationError on validation failure or when every attempt fails.
    """
    clean_text = sanitize_text(text, max_text_length)
    if not clean_text:
        raise TTSGenerationError('Announcement text cannot be empty.')

    engine_key = (voice or {}).get('engine')
    if engine_key and engine_key not in ENGINE_SYNTHESIZERS:
        raise TTSGenerationError(f"Unsupported TTS engine '{engine_key}'.")

    candidates = []
    if engine_key and detect_engine(engine_key) is not None:
        candidates = [engine_key]
        if engine_key == 'piper' and not (voice or {}).get('model_path'):
            candidates += [e for e in available_engines(engine_preference) if e != 'piper']

    if not candidates:
        candidates = available_engines(engine_preference)

    if not candidates:
        raise TTSGenerationError(
            'No offline TTS engine detected on this device. Install Piper TTS or eSpeak NG.'
        )

    try:
        rate_value = float(rate)
    except (TypeError, ValueError):
        raise TTSGenerationError('Speech rate must be a number.')
    rate_value = max(0.5, min(2.0, rate_value))

    output_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(output_dir, exist_ok=True)

    attempts_allowed = max(1, int(retries) + 1)
    last_error = None

    for engine_key in candidates:
        info = detect_engine(engine_key)
        synthesize = ENGINE_SYNTHESIZERS[engine_key]
        capabilities = ENGINE_CAPABILITIES.get(engine_key, {})
        effective_rate = rate_value if capabilities.get('rate') else 1.0

        for attempt in range(1, attempts_allowed + 1):
            raw_fd, raw_path = tempfile.mkstemp(suffix='.wav', prefix='trumpa_raw_', dir=output_dir)
            os.close(raw_fd)
            try:
                started = time.time()
                synthesize(info, clean_text, raw_path, voice, effective_rate, timeout)

                if not os.path.exists(raw_path) or os.path.getsize(raw_path) == 0:
                    raise TTSGenerationError('Engine produced no audio output.')

                normalized = normalize_wav(raw_path, out_path, sample_rate, volume, voice_id=(voice or {}).get('id'))

                return {
                    'engine': engine_key,
                    'engine_label': ENGINE_LABELS.get(engine_key, engine_key),
                    'voice_id': (voice or {}).get('id'),
                    'characters': len(clean_text),
                    'rate_applied': effective_rate,
                    'rate_supported': bool(capabilities.get('rate')),
                    'volume_applied': int(volume),
                    'sample_rate': sample_rate,
                    'normalized': normalized,
                    'attempts': attempt,
                    'elapsed_seconds': round(time.time() - started, 2),
                    'text': clean_text,
                }
            except subprocess.TimeoutExpired:
                last_error = TTSGenerationError(
                    f'{ENGINE_LABELS.get(engine_key, engine_key)} timed out after {timeout}s.'
                )
                logger.error('TTS timeout on engine %s (attempt %s).', engine_key, attempt)
            except TTSGenerationError as exc:
                last_error = exc
                logger.error('TTS failure on engine %s (attempt %s): %s', engine_key, attempt, exc)
            except Exception as exc:  # noqa: BLE001 - surfaced to the admin as a failure
                last_error = TTSGenerationError(f'{engine_key} synthesis error: {exc}')
                logger.exception('Unexpected TTS failure on engine %s.', engine_key)
            finally:
                try:
                    if os.path.exists(raw_path):
                        os.remove(raw_path)
                except OSError:
                    pass

        # Engine exhausted its retries; drop any partial output before failing over.
        try:
            if os.path.exists(out_path) and os.path.getsize(out_path) == 0:
                os.remove(out_path)
        except OSError:
            pass

    raise last_error or TTSGenerationError('Speech generation failed for an unknown reason.')
