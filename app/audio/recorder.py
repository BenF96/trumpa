import os
import time
import threading
import logging
from app.audio.driver_input import hardware_input_driver
from app.audio.processor import audio_processor

logger = logging.getLogger(__name__)

class AudioRecorderManager:
    """
    High-level Recording & Voice Studio Manager interfacing with hardware drivers
    and managing active takes, sessions, and live metrics.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(AudioRecorderManager, cls).__new__(cls)
                cls._instance._init_recorder()
            return cls._instance

    def _init_recorder(self):
        self.lock = threading.Lock()
        self.driver = hardware_input_driver
        self.start_timestamp = None
        self.pause_duration = 0.0
        self.pause_start = 0.0
        self.active_take_file = None
        self.active_take_duration = 0.0
        self.active_take_peaks = []
        self.session_takes = []

    def get_input_devices(self):
        """Returns physical hardware input devices from HardwareAudioInputDriver."""
        return self.driver.get_devices()

    def set_device(self, device_id):
        with self.lock:
            self.driver.device_id = device_id

    def set_gain(self, gain_factor):
        with self.lock:
            self.driver.set_input_gain(gain_factor)

    def start_test(self, device_id=None):
        return self.driver.start_test_monitor(device_id)

    def stop_test(self):
        return self.driver.stop_test_monitor()

    def start_recording(self, device_id=None, sample_rate=44100, channels=1, gain=1.0):
        with self.lock:
            self.driver.set_input_gain(gain)
            success, msg = self.driver.start_capture(device_id, sample_rate=sample_rate, channels=channels)
            if success:
                self.start_timestamp = time.time()
                self.pause_duration = 0.0
                self.pause_start = 0.0
            return success, msg

    def pause_recording(self):
        with self.lock:
            success, msg = self.driver.pause_capture()
            if success:
                self.pause_start = time.time()
            return success, msg

    def resume_recording(self):
        with self.lock:
            success, msg = self.driver.resume_capture()
            if success:
                self.pause_duration += (time.time() - self.pause_start)
                self.pause_start = 0.0
            return success, msg

    def stop_recording(self, save_dir, filename=None):
        with self.lock:
            if self.driver.status not in ("recording", "paused"):
                return False, "Recorder is not active", None, 0.0

            total_duration = time.time() - (self.start_timestamp or time.time()) - self.pause_duration
            if total_duration < 0:
                total_duration = 0.0

            if not filename:
                timestamp_str = time.strftime('%Y%m%d_%H%M%S')
                filename = f"rec_{timestamp_str}.wav"
            else:
                stem = filename.rsplit('.', 1)[0].strip()
                clean = "".join([c if c.isalnum() or c in ('-', '_', '.') else '_' for c in stem]).strip('_')
                if not clean:
                    clean = f"rec_{time.strftime('%Y%m%d_%H%M%S')}"
                filename = f"{clean}.wav"

            output_path = os.path.join(save_dir, filename)
            # Capture into a scratch file so a rejected (silent) take can never
            # clobber an existing recording with the same name.
            part_path = output_path + '.part'
            success, msg = self.driver.stop_and_save(part_path)

            self.last_signal_warning = None
            if success:
                level, peak_db, signal_msg = audio_processor.check_signal(part_path)
                if level == 'silent':
                    logger.warning(f"Discarding silent take (peak {peak_db} dBFS): {filename}")
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                    self.start_timestamp = None
                    self.pause_duration = 0.0
                    self.pause_start = 0.0
                    return False, signal_msg, None, 0.0

                if level == 'low':
                    self.last_signal_warning = signal_msg

                audio_processor.enhance_take(part_path)
                os.replace(part_path, output_path)
                dur = audio_processor.get_duration(output_path)
                if dur > 0:
                    total_duration = dur
                peaks = audio_processor.extract_waveform_peaks(output_path, 100)
                
                self.active_take_file = filename
                self.active_take_duration = round(total_duration, 1)
                self.active_take_peaks = peaks
                
                take_entry = {
                    'filename': filename,
                    'duration': round(total_duration, 1),
                    'created_at': time.strftime('%H:%M:%S'),
                    'peaks': peaks
                }
                self.session_takes.insert(0, take_entry)
                if len(self.session_takes) > 20:
                    self.session_takes.pop()

            self.start_timestamp = None
            self.pause_duration = 0.0
            self.pause_start = 0.0

            return success, msg, filename, round(total_duration, 1)

    def cancel_recording(self):
        with self.lock:
            self.start_timestamp = None
            self.pause_duration = 0.0
            self.pause_start = 0.0
            return self.driver.cancel_capture()

    def get_session_takes(self):
        with self.lock:
            return list(self.session_takes)

    def get_status(self):
        with self.lock:
            elapsed = 0.0
            st = self.driver.status
            if st == "recording" and self.start_timestamp:
                elapsed = time.time() - self.start_timestamp - self.pause_duration
                # Auto-stop safeguard if recording exceeds 30 minutes (1800 seconds)
                if elapsed > 1800:
                    logger.warning("Recording exceeded 30 minute auto-stop threshold.")
                    self.driver.cancel_capture()
                    st = "stopped"
                    elapsed = 0.0
            elif st == "paused" and self.start_timestamp:
                elapsed = self.pause_start - self.start_timestamp - self.pause_duration

            levels = self.driver.get_levels()

            return {
                'status': st,
                'active_driver': self.driver.active_driver_name,
                'elapsed_seconds': round(max(0.0, elapsed), 2),
                'device_id': self.driver.device_id,
                'sample_rate': self.driver.sample_rate,
                'channels': self.driver.channels,
                'gain': self.driver.input_gain,
                'rms_level': levels['rms'],
                'peak_level': levels['peak'],
                'rms_db': levels['rms_db'],
                'peak_db': levels['peak_db'],
                'is_clipping': levels['is_clipping'],
                'active_take': self.active_take_file,
                'active_duration': self.active_take_duration,
                'session_takes_count': len(self.session_takes)
            }

audio_recorder = AudioRecorderManager()
