import os
import tempfile
import wave
import numpy as np
import pytest
from app.audio.processor import audio_processor

@pytest.fixture
def sample_wav():
    """Generates a 2-second 44.1kHz 440Hz sine wave WAV file for testing."""
    tmp = tempfile.mktemp(suffix='.wav')
    sr = 44100
    duration = 2.0
    t = np.linspace(0, duration, int(sr * duration), False)
    # Sine wave with amplitude 0.6
    tone = np.sin(2 * np.pi * 440 * t) * 0.6
    audio_processor.write_wav(tmp, sr, tone, num_channels=1)
    yield tmp
    if os.path.exists(tmp):
        try: os.remove(tmp)
        except Exception: pass

@pytest.fixture
def silent_padded_wav():
    """Generates a WAV with 0.5s silence at start, 1s tone, and 0.5s silence at end."""
    tmp = tempfile.mktemp(suffix='.wav')
    sr = 44100
    silence = np.zeros(int(sr * 0.5), dtype=np.float32)
    t = np.linspace(0, 1.0, sr, False)
    tone = (np.sin(2 * np.pi * 440 * t) * 0.7).astype(np.float32)
    combined = np.concatenate([silence, tone, silence])
    audio_processor.write_wav(tmp, sr, combined, num_channels=1)
    yield tmp
    if os.path.exists(tmp):
        try: os.remove(tmp)
        except Exception: pass

def test_read_write_wav(sample_wav):
    sr, data, channels, sampwidth = audio_processor.read_wav(sample_wav)
    assert sr == 44100
    assert channels == 1
    assert sampwidth == 2
    assert len(data) == 44100 * 2
    assert audio_processor.get_duration(sample_wav) == 2.0

def test_trim_audio(sample_wav):
    out_tmp = tempfile.mktemp(suffix='.wav')
    # Trim to 0.5s -> 1.5s (1.0 second duration)
    audio_processor.trim_audio(sample_wav, out_tmp, start_sec=0.5, end_sec=1.5)
    
    assert os.path.exists(out_tmp)
    dur = audio_processor.get_duration(out_tmp)
    assert 0.95 <= dur <= 1.05
    if os.path.exists(out_tmp):
        os.remove(out_tmp)

def test_strip_silence(silent_padded_wav):
    out_tmp = tempfile.mktemp(suffix='.wav')
    initial_dur = audio_processor.get_duration(silent_padded_wav)
    assert 1.95 <= initial_dur <= 2.05

    audio_processor.strip_silence(silent_padded_wav, out_tmp, threshold_db=-30.0, margin_sec=0.05)
    assert os.path.exists(out_tmp)
    stripped_dur = audio_processor.get_duration(out_tmp)
    # Stripped duration should be around 1.1s (1.0s tone + 0.1s margin)
    assert 1.0 <= stripped_dur < initial_dur
    if os.path.exists(out_tmp):
        os.remove(out_tmp)

def test_normalize_audio(sample_wav):
    out_tmp = tempfile.mktemp(suffix='.wav')
    # Initial peak is 0.6 (~ -4.4 dBFS). Normalize to -0.5 dBFS
    audio_processor.normalize_audio(sample_wav, out_tmp, gain_db=0.0, target_peak_db=-0.5)
    
    assert os.path.exists(out_tmp)
    _, data, _, _ = audio_processor.read_wav(out_tmp)
    peak = np.max(np.abs(data))
    expected_peak = 10 ** (-0.5 / 20.0) # ~ 0.944
    assert np.isclose(peak, expected_peak, atol=0.02)
    if os.path.exists(out_tmp):
        os.remove(out_tmp)

def test_apply_presets(sample_wav):
    presets = ['studio_clean', 'megaphone', 'crisp_voice', 'deep_warmth', 'radio_dispatch']
    for p in presets:
        out_tmp = tempfile.mktemp(suffix='.wav')
        audio_processor.apply_preset(sample_wav, out_tmp, preset=p)
        assert os.path.exists(out_tmp)
        dur = audio_processor.get_duration(out_tmp)
        assert dur == 2.0
        if os.path.exists(out_tmp):
            os.remove(out_tmp)

def test_prepend_chime(sample_wav):
    chime_tmp = tempfile.mktemp(suffix='.wav')
    out_tmp = tempfile.mktemp(suffix='.wav')
    
    # 0.5s chime
    sr = 44100
    t = np.linspace(0, 0.5, int(sr * 0.5), False)
    chime_tone = np.sin(2 * np.pi * 880 * t) * 0.5
    audio_processor.write_wav(chime_tmp, sr, chime_tone, num_channels=1)

    audio_processor.prepend_chime(sample_wav, chime_tmp, out_tmp, delay_sec=0.3)
    assert os.path.exists(out_tmp)
    dur = audio_processor.get_duration(out_tmp)
    # 0.5s chime + 0.3s delay + 2.0s voice = ~2.8s
    assert 2.7 <= dur <= 2.9

    for f in [chime_tmp, out_tmp]:
        if os.path.exists(f): os.remove(f)

def test_waveform_peak_extraction(sample_wav):
    peaks = audio_processor.extract_waveform_peaks(sample_wav, num_points=50)
    assert isinstance(peaks, list)
    assert len(peaks) == 50
    assert all(0.0 <= p <= 1.0 for p in peaks)
    assert any(p > 0.4 for p in peaks)

def test_process_take_mastering_pipeline(sample_wav):
    out_tmp = tempfile.mktemp(suffix='.wav')
    out_path, dur, peaks = audio_processor.process_take(
        input_path=sample_wav,
        output_path=out_tmp,
        start_sec=0.2,
        end_sec=1.8,
        strip_silence_flag=True,
        gain_db=2.0,
        normalize_flag=True,
        preset='crisp_voice'
    )
    assert os.path.exists(out_path)
    assert 1.4 <= dur <= 1.7
    assert len(peaks) == 100
    if os.path.exists(out_tmp):
        os.remove(out_tmp)
