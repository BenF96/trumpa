import os
import wave
import struct
import math
import numpy as np
import scipy.signal
import scipy.io.wavfile
import logging

logger = logging.getLogger(__name__)

class AudioProcessor:
    """
    Studio-grade Audio DSP Post-Processing and Mastering Engine for TRUMPA Voice Studio.
    Supports audio trimming, silence removal, gain boosting, peak normalisation,
    equalizer presets, lead-in chime prepending, and waveform peak extraction.
    """

    @staticmethod
    def read_wav(file_path):
        """Reads a WAV file and returns (sample_rate, numpy_data_float32, num_channels, original_sampwidth)."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Audio file not found: {file_path}")

        with wave.open(file_path, 'rb') as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            raw_bytes = wf.readframes(n_frames)

        if sampwidth == 1:
            data = np.frombuffer(raw_bytes, dtype=np.uint8).astype(np.float32)
            data = (data - 128.0) / 128.0
        elif sampwidth == 2:
            data = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 3:
            # 24-bit PCM unpack
            data = np.zeros(len(raw_bytes) // 3, dtype=np.float32)
            for i in range(len(data)):
                sub = raw_bytes[i*3:i*3+3] + (b'\x00' if raw_bytes[i*3+2] < 128 else b'\xff')
                data[i] = struct.unpack('<i', sub)[0] / 8388608.0
        elif sampwidth == 4:
            data = np.frombuffer(raw_bytes, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            raise ValueError(f"Unsupported sample width: {sampwidth}")

        if n_channels > 1:
            data = data.reshape(-1, n_channels)

        return framerate, data, n_channels, sampwidth

    @staticmethod
    def write_wav(output_path, sample_rate, data_float32, num_channels=1):
        """Writes float32 audio data into a clean 16-bit PCM WAV file."""
        if isinstance(output_path, (str, os.PathLike)):
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        # Clip values to [-1.0, 1.0] to prevent integer overflow
        clipped = np.clip(data_float32, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype(np.int16)

        with wave.open(output_path, 'wb') as wf:
            wf.setnchannels(num_channels)
            wf.setsampwidth(2)  # 16-bit PCM
            wf.setframerate(sample_rate)
            wf.writeframes(pcm16.tobytes())

        return output_path

    @classmethod
    def get_duration(cls, file_path):
        """Calculates exact duration in seconds of a WAV file."""
        try:
            with wave.open(file_path, 'rb') as wf:
                return round(wf.getnframes() / float(wf.getframerate()), 2)
        except Exception as e:
            logger.warning(f"Error getting duration for {file_path}: {e}")
            return 0.0

    @classmethod
    def trim_audio(cls, input_path, output_path, start_sec=0.0, end_sec=None):
        """Trims audio from start_sec to end_sec."""
        sr, data, channels, _ = cls.read_wav(input_path)
        total_len = len(data)
        total_sec = total_len / sr

        start_frame = max(0, int(start_sec * sr))
        if end_sec is not None and end_sec > 0:
            end_frame = min(total_len, int(end_sec * sr))
        else:
            end_frame = total_len

        if start_frame >= end_frame:
            # Return at least 0.1s of audio if selection is invalid
            end_frame = min(total_len, start_frame + int(0.1 * sr))

        trimmed_data = data[start_frame:end_frame]
        return cls.write_wav(output_path, sr, trimmed_data, channels)

    @classmethod
    def strip_silence(cls, input_path, output_path, threshold_db=-40.0, margin_sec=0.05):
        """
        Strips leading and trailing silence below threshold_db with a small margin.
        """
        sr, data, channels, _ = cls.read_wav(input_path)
        if len(data) == 0:
            return cls.write_wav(output_path, sr, data, channels)

        # Calculate mono amplitude envelope
        if channels > 1:
            mono = np.mean(np.abs(data), axis=1)
        else:
            mono = np.abs(data)

        # Threshold in linear amplitude
        thresh_linear = 10 ** (threshold_db / 20.0)

        # Find non-silent frames
        non_silent = np.where(mono > thresh_linear)[0]
        if len(non_silent) == 0:
            # Entire file is silent, leave as is
            return cls.write_wav(output_path, sr, data, channels)

        margin_frames = int(margin_sec * sr)
        start_idx = max(0, non_silent[0] - margin_frames)
        end_idx = min(len(data), non_silent[-1] + margin_frames + 1)

        trimmed = data[start_idx:end_idx]
        return cls.write_wav(output_path, sr, trimmed, channels)

    @classmethod
    def normalize_audio(cls, input_path, output_path, gain_db=0.0, target_peak_db=-0.5):
        """
        Applies gain_db adjustment and optional peak normalization to target_peak_db (e.g. -0.5 dBFS).
        """
        sr, data, channels, _ = cls.read_wav(input_path)
        if len(data) == 0:
            return cls.write_wav(output_path, sr, data, channels)

        # Apply gain in dB if specified
        if gain_db != 0.0:
            gain_multiplier = 10.0 ** (gain_db / 20.0)
            data = data * gain_multiplier

        # Peak normalization if target_peak_db is provided
        if target_peak_db is not None:
            current_peak = np.max(np.abs(data))
            if current_peak > 1e-6:
                target_peak = 10.0 ** (target_peak_db / 20.0)
                norm_factor = target_peak / current_peak
                data = data * norm_factor

        return cls.write_wav(output_path, sr, data, channels)

    @classmethod
    def apply_preset(cls, input_path, output_path, preset='studio_clean'):
        """
        Applies voice DSP equalization and character filter presets:
        - 'studio_clean': High-pass 80Hz rumble cut + gentle presence polish
        - 'megaphone': Bandpass 400Hz - 3500Hz + mild saturation (PA Horn / Megaphone effect)
        - 'crisp_voice': High-pass 120Hz + presence peak at 3.5kHz (Crisp Public Address)
        - 'deep_warmth': Low-end boost at 150Hz + gentle top roll-off (Deep Warm Radio Voice)
        - 'radio_dispatch': Narrow bandpass 300Hz - 3000Hz with telephone/dispatch character
        """
        sr, data, channels, _ = cls.read_wav(input_path)
        if len(data) == 0:
            return cls.write_wav(output_path, sr, data, channels)

        preset = (preset or 'studio_clean').lower().strip()
        nyquist = sr / 2.0

        if preset == 'megaphone':
            # Bandpass 400Hz - 3500Hz
            low = max(0.01, min(0.99, 400.0 / nyquist))
            high = max(0.01, min(0.99, 3500.0 / nyquist))
            b, a = scipy.signal.butter(4, [low, high], btype='bandpass')
            data = scipy.signal.filtfilt(b, a, data, axis=0)
            # Mild soft-clipping saturation
            data = np.tanh(data * 1.5) / np.tanh(1.5)

        elif preset == 'radio_dispatch':
            # Narrow bandpass 300Hz - 3000Hz
            low = max(0.01, min(0.99, 300.0 / nyquist))
            high = max(0.01, min(0.99, 3000.0 / nyquist))
            b, a = scipy.signal.butter(3, [low, high], btype='bandpass')
            data = scipy.signal.filtfilt(b, a, data, axis=0)
            # Add slight crunch
            data = np.clip(data * 1.3, -0.9, 0.9)

        elif preset == 'crisp_voice':
            # Highpass at 120Hz
            hp_cutoff = max(0.01, min(0.99, 120.0 / nyquist))
            b, a = scipy.signal.butter(2, hp_cutoff, btype='highpass')
            data = scipy.signal.filtfilt(b, a, data, axis=0)

            # Peaking EQ boost around 3.5kHz
            w0 = 3500.0 / nyquist
            if 0 < w0 < 0.99:
                b_lp, a_lp = scipy.signal.butter(2, min(0.99, 2000.0 / nyquist), btype='lowpass')
                low_content = scipy.signal.filtfilt(b_lp, a_lp, data, axis=0)
                data = data + 0.3 * (data - low_content)

        elif preset == 'deep_warmth':
            # Gentle high-cut + low boost
            lp_cutoff = max(0.01, min(0.99, 7500.0 / nyquist))
            b, a = scipy.signal.butter(2, lp_cutoff, btype='lowpass')
            data = scipy.signal.filtfilt(b, a, data, axis=0)
            # Low warmth boost around 150Hz
            b_low, a_low = scipy.signal.butter(2, max(0.01, min(0.99, 250.0 / nyquist)), btype='lowpass')
            low_content = scipy.signal.filtfilt(b_low, a_low, data, axis=0)
            data = data + 0.4 * low_content

        else: # studio_clean
            # High-pass filter at 80Hz (sub-rumble removal)
            hp_cutoff = max(0.01, min(0.99, 80.0 / nyquist))
            b, a = scipy.signal.butter(2, hp_cutoff, btype='highpass')
            data = scipy.signal.filtfilt(b, a, data, axis=0)

        # Normalize mastered output to -0.5 dBFS peak
        peak = np.max(np.abs(data))
        if peak > 1e-6:
            target = 10 ** (-0.5 / 20.0)
            data = data * (target / peak)

        return cls.write_wav(output_path, sr, data, channels)

    @classmethod
    def prepend_chime(cls, voice_path, chime_path, output_path, delay_sec=0.4):
        """
        Attaches a lead-in alert chime / jingle before the voice recording,
        with a configurable gap (delay_sec) in between.
        """
        voice_sr, voice_data, voice_ch, _ = cls.read_wav(voice_path)

        # Read chime
        if not os.path.exists(chime_path):
            logger.warning(f"Chime file {chime_path} not found. Using original voice.")
            return cls.write_wav(output_path, voice_sr, voice_data, voice_ch)

        # If chime is MP3 or OGG, convert or load via mutagen/scipy/wave or ffmpeg
        if chime_path.lower().endswith('.wav'):
            chime_sr, chime_data, chime_ch, _ = cls.read_wav(chime_path)
        else:
            try:
                import subprocess, tempfile
                temp_chime_wav = tempfile.mktemp(suffix='.wav')
                subprocess.run(['ffmpeg', '-y', '-i', chime_path, '-ar', str(voice_sr), '-ac', str(voice_ch), temp_chime_wav],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                chime_sr, chime_data, chime_ch, _ = cls.read_wav(temp_chime_wav)
                try: os.remove(temp_chime_wav)
                except Exception: pass
            except Exception as e:
                logger.warning(f"Could not convert chime '{chime_path}' to wav: {e}")
                return cls.write_wav(output_path, voice_sr, voice_data, voice_ch)

        # Resample chime to match voice sample rate if needed
        if chime_sr != voice_sr:
            num_resampled = int(len(chime_data) * (voice_sr / float(chime_sr)))
            chime_data = scipy.signal.resample(chime_data, num_resampled, axis=0)

        # Match channel count
        if chime_ch == 1 and voice_ch == 2:
            chime_data = np.repeat(chime_data[:, np.newaxis], 2, axis=1)
        elif chime_ch == 2 and voice_ch == 1:
            if chime_data.ndim == 2:
                chime_data = np.mean(chime_data, axis=1)

        # Silence gap between chime and voice
        gap_frames = int(max(0.0, delay_sec) * voice_sr)
        if voice_ch == 2:
            gap_data = np.zeros((gap_frames, 2), dtype=np.float32)
        else:
            gap_data = np.zeros(gap_frames, dtype=np.float32)

        # Concatenate chime + gap + voice
        combined = np.concatenate([chime_data, gap_data, voice_data], axis=0)

        # Normalize combined output
        peak = np.max(np.abs(combined))
        if peak > 1e-6:
            target = 10 ** (-0.5 / 20.0)
            combined = combined * (target / peak)

        return cls.write_wav(output_path, voice_sr, combined, voice_ch)

    # Peak level (dBFS) below which a take is treated as "no signal" and rejected,
    # and below which it is saved but flagged as suspiciously quiet.
    SILENCE_REJECT_DB = -60.0
    LOW_LEVEL_WARN_DB = -45.0

    @classmethod
    def check_signal(cls, file_path):
        """
        Measures the peak level of a WAV take.
        Returns (level, peak_db, message) where level is 'silent', 'low', 'ok' or
        'unknown' (file unreadable / not a WAV), and message is a user-facing
        explanation for 'silent' and 'low' (else None).
        """
        try:
            _, data, _, _ = cls.read_wav(file_path)
        except Exception as e:
            logger.warning(f"Signal check skipped for {file_path}: {e}")
            return 'unknown', None, None

        peak = float(np.max(np.abs(data))) if len(data) > 0 else 0.0
        peak_db = round(20.0 * math.log10(max(peak, 1e-6)), 1)

        if peak_db < cls.SILENCE_REJECT_DB:
            return 'silent', peak_db, (
                "No audio signal was detected - the microphone is silent or not connected. "
                "Check the input device and try again."
            )
        if peak_db < cls.LOW_LEVEL_WARN_DB:
            return 'low', peak_db, (
                f"Recording level is very low (peak {peak_db} dBFS). "
                "The microphone may be muted, disconnected, or the gain too low."
            )
        return 'ok', peak_db, None

    # ---- Mic take clean-up (rumble cut + levelling) ------------------------------------
    # Takes peaking below QUIET_TAKE_DB are lifted toward AUTO_LEVEL_TARGET_DB, never by
    # more than AUTO_LEVEL_MAX_GAIN_DB. Quiet USB mic dongles and browser mic inputs
    # top out well below 0 dBFS, so auto-leveling boosts speech up to standard broadcast loudness.
    QUIET_TAKE_DB = -12.0
    AUTO_LEVEL_TARGET_DB = -3.0
    AUTO_LEVEL_MAX_GAIN_DB = 60.0

    # The measured noise on the USB mic is mains hum + rumble below ~300 Hz.
    RUMBLE_CUT_HZ = 90.0
    MAX_ENHANCE_SECONDS = 600.0  # longer takes are stored as recorded (the device has 4 GB)

    @classmethod
    def enhance_take(cls, file_path):
        """
        Cleans a fresh mic take in place: rumble high-pass, then auto-gain leveling
        so speech is clear, loud, and broadcast-ready (-3.0 dBFS target). Runs as one in-memory
        pass so the file is quantised only once.

        Returns {'noise_reduction_db': float, 'gain_db': float} (zeros when nothing changed).
        """
        result = {'noise_reduction_db': 0.0, 'gain_db': 0.0}
        try:
            sr, data, channels, _ = cls.read_wav(file_path)
            if len(data) == 0:
                return result
            if len(data) / sr > cls.MAX_ENHANCE_SECONDS:
                logger.info(f"Take {os.path.basename(file_path)} is longer than "
                            f"{cls.MAX_ENHANCE_SECONDS:.0f}s - stored without enhancement")
                return result
            peak_db = 20.0 * math.log10(max(float(np.max(np.abs(data))), 1e-6))
            if peak_db < cls.SILENCE_REJECT_DB:
                return result

            sos = scipy.signal.butter(4, cls.RUMBLE_CUT_HZ, btype='highpass', fs=sr, output='sos')
            out = scipy.signal.sosfiltfilt(sos, data, axis=0).astype(np.float32)

            o_peak = float(np.max(np.abs(out)))
            if o_peak < 1e-6:
                return {'noise_reduction_db': 0.0, 'gain_db': 0.0}
            if peak_db < cls.QUIET_TAKE_DB:
                gain_db = min(cls.AUTO_LEVEL_TARGET_DB - 20.0 * math.log10(o_peak),
                              cls.AUTO_LEVEL_MAX_GAIN_DB)
                if gain_db > 0.0:
                    out = out * (10.0 ** (gain_db / 20.0))
                    result['gain_db'] = round(gain_db, 1)

            cls.write_wav(file_path, sr, out, channels)
            logger.info(f"Enhanced take {os.path.basename(file_path)}: peak {peak_db:.1f} dBFS, "
                        f"gain +{result['gain_db']} dB")
            return result
        except Exception as e:
            logger.warning(f"Take enhancement skipped for {file_path}: {e}")
            return {'noise_reduction_db': 0.0, 'gain_db': 0.0}

    @classmethod
    def extract_waveform_peaks(cls, audio_path, num_points=100):
        """
        Extracts min/max normalized peaks (0.0 to 1.0) along the audio timeline
        for fast, ultra-smooth visual rendering of the audio waveform.
        """
        try:
            sr, data, channels, _ = cls.read_wav(audio_path)
            if len(data) == 0:
                return [0.0] * num_points

            if channels > 1:
                mono = np.mean(data, axis=1)
            else:
                mono = data

            total_frames = len(mono)
            if total_frames <= num_points:
                return [round(float(abs(val)), 3) for val in mono]

            chunk_size = total_frames / float(num_points)
            peaks = []
            for i in range(num_points):
                start = int(i * chunk_size)
                end = int((i + 1) * chunk_size)
                chunk = mono[start:end]
                if len(chunk) > 0:
                    peak_val = float(np.max(np.abs(chunk)))
                    peaks.append(round(min(1.0, peak_val), 3))
                else:
                    peaks.append(0.0)

            return peaks
        except Exception as e:
            logger.warning(f"Failed to extract peaks for {audio_path}: {e}")
            return [0.0] * num_points

    @classmethod
    def process_take(cls, input_path, output_path, start_sec=0.0, end_sec=None,
                     strip_silence_flag=False, gain_db=0.0, normalize_flag=True,
                     preset='studio_clean', chime_file=None, chime_folder=None):
        """
        Full mastering pipeline executing trimming, silence stripping, EQ preset,
        gain/normalization, and optional chime lead-in.
        """
        import tempfile
        temp_stage = input_path

        # 1. Trimming
        if (start_sec and start_sec > 0) or (end_sec and end_sec > 0):
            t1 = tempfile.mktemp(suffix='.wav')
            cls.trim_audio(temp_stage, t1, start_sec, end_sec)
            temp_stage = t1

        # 2. Silence Stripping
        if strip_silence_flag:
            t2 = tempfile.mktemp(suffix='.wav')
            cls.strip_silence(temp_stage, t2, threshold_db=-40.0)
            if temp_stage != input_path:
                try: os.remove(temp_stage)
                except Exception: pass
            temp_stage = t2

        # 3. Apply Preset EQ
        if preset and preset != 'none':
            t3 = tempfile.mktemp(suffix='.wav')
            cls.apply_preset(temp_stage, t3, preset=preset)
            if temp_stage != input_path:
                try: os.remove(temp_stage)
                except Exception: pass
            temp_stage = t3

        # 4. Gain and Peak Normalization
        target_peak = -0.5 if normalize_flag else None
        if gain_db != 0.0 or normalize_flag:
            t4 = tempfile.mktemp(suffix='.wav')
            cls.normalize_audio(temp_stage, t4, gain_db=gain_db, target_peak_db=target_peak)
            if temp_stage != input_path:
                try: os.remove(temp_stage)
                except Exception: pass
            temp_stage = t4

        # 5. Prepend Chime if provided
        if chime_file and chime_folder and os.path.exists(os.path.join(chime_folder, chime_file)):
            full_chime_path = os.path.join(chime_folder, chime_file)
            cls.prepend_chime(temp_stage, full_chime_path, output_path, delay_sec=0.4)
            if temp_stage != input_path:
                try: os.remove(temp_stage)
                except Exception: pass
        else:
            if temp_stage != input_path:
                import shutil
                shutil.copy2(temp_stage, output_path)
                try: os.remove(temp_stage)
                except Exception: pass
            else:
                import shutil
                shutil.copy2(input_path, output_path)

        duration = cls.get_duration(output_path)
        peaks = cls.extract_waveform_peaks(output_path, 100)
        return output_path, duration, peaks

audio_processor = AudioProcessor()
