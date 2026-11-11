import numpy as np
import pytest

from app.audio.processor import audio_processor

SR = 44100


def db(x):
    return 20 * np.log10(np.asarray(x) + 1e-12)


def speech_like(seconds=6.0, amp=0.05):
    """Harmonic bursts with silent gaps, peaking at `amp`."""
    n = int(SR * seconds)
    t = np.arange(n) / SR
    env = np.zeros(n)
    for s, e in [(0.8, 2.0), (2.6, 4.0), (4.6, 5.4)]:
        m = (t >= s) & (t < e)
        env[m] = np.hanning(m.sum()) ** 0.5
    phase = 2 * np.pi * np.cumsum(150 + 25 * np.sin(2 * np.pi * 0.7 * t)) / SR
    sig = sum(np.sin(k * phase) / k for k in range(1, 20)) * env
    return sig / np.abs(sig).max() * amp, env > 0.05


def mic_noise(n, rms=6e-4, seed=0):
    """Low-frequency hum + rumble like the USB mic's measured noise (117/141/164 Hz lines)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / SR
    hum = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) * a
              for f, a in ((59, 1.0), (117, 1.4), (141, 1.8), (164, 1.2)))
    hum *= 1 + 0.25 * np.sin(2 * np.pi * 0.5 * t)  # slowly fluctuating, like the real rumble
    x = hum + 0.2 * rng.standard_normal(n)
    return x / x.std() * rms


def write(tmp_path, name, data):
    p = str(tmp_path / name)
    audio_processor.write_wav(p, SR, data.astype(np.float32), 1)
    return p


def test_voice_is_not_reduced(tmp_path):
    """No noise gate: speech and pauses keep their level (only sub-90 Hz rumble is cut)."""
    clean, active = speech_like(amp=0.5)   # loud enough that no auto-level is applied
    noisy = clean + mic_noise(len(clean))
    path = write(tmp_path, 'take.wav', noisy)

    res = audio_processor.enhance_take(path)
    _, out, _, _ = audio_processor.read_wav(path)

    assert res == {'noise_reduction_db': 0.0, 'gain_db': 0.0}
    assert abs(db(out[active].std()) - db(noisy[active].std())) < 0.5


def test_quiet_take_is_levelled(tmp_path):
    clean, active = speech_like(amp=0.03)   # ~ -30 dBFS peak, like the real mic
    path = write(tmp_path, 'quiet.wav', clean + mic_noise(len(clean)))

    res = audio_processor.enhance_take(path)
    _, out, _, _ = audio_processor.read_wav(path)

    assert res['gain_db'] > 15
    assert res['noise_reduction_db'] == 0.0
    assert db(np.abs(out).max()) == pytest.approx(-3.0, abs=0.5)


def test_steady_tone_is_left_alone(tmp_path):
    """No quiet section -> nothing to learn a noise profile from -> must not be gated."""
    t = np.arange(SR * 3) / SR
    tone = 0.4 * np.sin(2 * np.pi * 880 * t)
    path = write(tmp_path, 'tone.wav', tone)
    res = audio_processor.enhance_take(path)
    _, out, _, _ = audio_processor.read_wav(path)
    assert res == {'noise_reduction_db': 0.0, 'gain_db': 0.0}
    assert db(out.std()) == pytest.approx(db(tone.std()), abs=0.3)


def test_dead_mic_take_is_untouched(tmp_path):
    """Peak below the silence threshold (< -60 dBFS): completely silent takes are untouched."""
    path = write(tmp_path, 'dead.wav', np.zeros(SR * 2, dtype=np.float32))
    before = open(path, 'rb').read()
    res = audio_processor.enhance_take(path)
    assert res == {'noise_reduction_db': 0.0, 'gain_db': 0.0}
    assert open(path, 'rb').read() == before
    assert audio_processor.check_signal(path)[0] == 'silent'


def test_very_quiet_speech_take_is_boosted_to_broadcast_level(tmp_path):
    """Very quiet microphone takes (-50 dBFS) are cleanly auto-leveled to -3.0 dBFS broadcast level."""
    clean, active = speech_like(amp=0.003)
    noisy = clean + mic_noise(len(clean), rms=1e-4)
    path = write(tmp_path, 'very_quiet.wav', noisy)
    res = audio_processor.enhance_take(path)
    _, out, _, _ = audio_processor.read_wav(path)
    assert res['gain_db'] > 30.0
    assert db(np.abs(out).max()) == pytest.approx(-3.0, abs=0.5)


def test_stereo_take_keeps_its_channels(tmp_path):
    clean, active = speech_like()
    stereo = np.stack([clean + mic_noise(len(clean), seed=1), clean + mic_noise(len(clean), seed=2)], axis=1)
    p = str(tmp_path / 'stereo.wav')
    audio_processor.write_wav(p, SR, stereo.astype(np.float32), 2)
    audio_processor.enhance_take(p)
    _, out, ch, _ = audio_processor.read_wav(p)
    assert ch == 2 and out.shape == stereo.shape


def test_missing_or_bad_file_never_raises(tmp_path):
    bad = tmp_path / 'bad.wav'
    bad.write_bytes(b'not a wav')
    assert audio_processor.enhance_take(str(bad))['gain_db'] == 0.0
    assert audio_processor.enhance_take(str(tmp_path / 'nope.wav'))['gain_db'] == 0.0
