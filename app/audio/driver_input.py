import os
import tempfile
import time
import wave
import threading
import subprocess
import platform
import logging
import numpy as np

try:
    import sounddevice as sd  # type: ignore
except ImportError:
    sd = None

logger = logging.getLogger(__name__)

def _is_invalid_mic_device(name: str) -> bool:
    if not name:
        return True
    name_lower = str(name).lower()
    # Filter out non-audio internal sinks and dummy streams (while keeping HDMI, USB, and Soundcards)
    excluded_keywords = [
        'null-sink',
        'auto_null',
        'loopback',
        'dummy'
    ]
    return any(kw in name_lower for kw in excluded_keywords)


class HardwareAudioInputDriver:
    """
    Dedicated Hardware Audio Input Driver for TRUMPA.
    Provides direct low-level hardware capture from USB Microphones,
    Raspberry Pi hardware soundcards, I2S microphone HATs, ALSA capture interfaces,
    and HDMI Audio inputs.
    """
    def __init__(self):
        self.lock = threading.Lock()
        self.active_driver_name = "Hardware Audio Input Driver"
        self.status = "stopped"  # stopped, recording, paused, testing
        self.stream = None
        self.test_stream = None
        self.process = None
        self._temp_raw = None  # arecord scratch file (never user-controlled)
        self.raw_buffers = []
        self.sample_rate = 44100
        self.channels = 1
        self.device_id = None
        self.input_gain = 1.0
        self.current_rms_level = 0.0
        self.current_peak_level = 0.0
        self.is_clipping = False
        self._clip_counter = 0
        self._detect_driver()

    def _detect_driver(self):
        if sd is not None:
            self.active_driver_name = "PortAudio Hardware Sound Device Driver"
        elif platform.system() == "Linux" and self._check_cli("arecord"):
            self.active_driver_name = "ALSA Hardware Input Driver (arecord)"
        elif platform.system() == "Linux" and self._check_cli("ffmpeg"):
            self.active_driver_name = "PulseAudio Hardware Input Driver"
        else:
            self.active_driver_name = "System Hardware Audio Capture Driver"
        
        logger.info(f"Hardware Audio Input Driver initialized: {self.active_driver_name}")

    def _check_cli(self, tool):
        try:
            res = subprocess.run([tool, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return res.returncode == 0
        except Exception:
            return False

    def get_devices(self):
        """
        Enumerates physical hardware input devices connected to Raspberry Pi 5 / Host OS,
        including USB microphones, hardware soundcards/HATs, and HDMI Audio inputs.
        """
        devices = []
        seen_ids = set()

        # 1. Check PulseAudio / PipeWire sources (USB mics, Soundcards, and HDMI Audio inputs)
        if platform.system() == "Linux":
            try:
                res = subprocess.run(['pactl', 'list', 'sources'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if res.returncode == 0:
                    for block in res.stdout.split('Source #'):
                        if not block.strip(): continue
                        lines = block.strip().splitlines()
                        source_name = ''
                        source_desc = ''
                        for l in lines:
                            l_strip = l.strip()
                            if l_strip.startswith('Name:'):
                                source_name = l_strip.split('Name:', 1)[1].strip()
                            elif l_strip.startswith('Description:'):
                                source_desc = l_strip.split('Description:', 1)[1].strip()

                        if source_name and source_name not in seen_ids:
                            if _is_invalid_mic_device(source_name) or _is_invalid_mic_device(source_desc):
                                continue
                            
                            is_hdmi = 'hdmi' in source_name.lower() or 'hdmi' in source_desc.lower() or 'vc4' in source_name.lower()
                            # Non-HDMI monitor sinks are excluded, but HDMI audio monitor/capture sources are supported
                            if '.monitor' in source_name.lower() and not is_hdmi:
                                continue

                            seen_ids.add(source_name)
                            display_name = f"HDMI Audio: {source_desc}" if (is_hdmi and not source_desc.lower().startswith('hdmi')) else (source_desc or source_name)
                            devices.append({
                                'id': source_name,
                                'name': display_name,
                                'channels': 2 if is_hdmi else 1,
                                'samplerate': 48000 if is_hdmi else 44100,
                                'driver': 'PipeWire / PulseAudio (HDMI)' if is_hdmi else 'PipeWire / PulseAudio',
                                'is_hdmi': is_hdmi
                            })
            except Exception as e:
                logger.debug(f"pactl sources enumeration: {e}")

        # 2. Query PortAudio hardware sound devices (USB mics, Soundcards, and HDMI Audio)
        if sd is not None:
            try:
                all_devs = sd.query_devices()
                for idx, dev in enumerate(all_devs):
                    max_in = dev.get('max_input_channels', 0)
                    dev_name = dev.get('name', f'Input Device #{idx}')
                    if max_in > 0:
                        if _is_invalid_mic_device(dev_name):
                            continue
                        is_hdmi = 'hdmi' in dev_name.lower() or 'vc4' in dev_name.lower()
                        if is_hdmi:
                            display_name = f"HDMI Audio: {dev_name}" if not dev_name.lower().startswith('hdmi') else dev_name
                        elif dev_name.lower() == 'default':
                            display_name = "Default Hardware Microphone (USB / Soundcard)"
                        elif dev_name.lower() == 'pulse':
                            display_name = "PulseAudio / PipeWire Hardware Mic Capture"
                        else:
                            display_name = dev_name

                        devices.append({
                            'id': idx,
                            'name': display_name,
                            'channels': max_in,
                            'samplerate': 48000 if is_hdmi else int(dev.get('default_samplerate', 44100)),
                            'driver': 'PortAudio Hardware (HDMI)' if is_hdmi else 'PortAudio Hardware',
                            'is_hdmi': is_hdmi
                        })
            except Exception as e:
                logger.error(f"Error querying physical hardware sound devices: {e}")

        # 3. Linux ALSA hardware cards enumeration (USB mics, Soundcards, and HDMI Audio)
        if platform.system() == "Linux":
            try:
                res = subprocess.run(["arecord", "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        if line.startswith("card"):
                            card_id = line.split(":")[0]
                            if _is_invalid_mic_device(line) or _is_invalid_mic_device(card_id):
                                continue
                            if card_id not in seen_ids:
                                seen_ids.add(card_id)
                                is_hdmi = 'hdmi' in line.lower() or 'vc4' in line.lower()
                                display_name = f"HDMI Audio (ALSA): {line}" if is_hdmi else f"ALSA Soundcard: {line}"
                                devices.append({
                                    'id': card_id,
                                    'name': display_name,
                                    'channels': 2 if is_hdmi else 1,
                                    'samplerate': 48000 if is_hdmi else 44100,
                                    'driver': 'ALSA Hardware (HDMI)' if is_hdmi else 'ALSA Hardware',
                                    'is_hdmi': is_hdmi
                                })
            except Exception:
                pass

        # Sort: USB microphones -> Hardware Soundcards -> HDMI Audio inputs
        def dev_sort_key(d):
            name_low = d.get('name', '').lower()
            if d.get('is_hdmi'):
                return 2
            if 'usb' in name_low or 'mic' in name_low:
                return 0
            return 1

        devices.sort(key=dev_sort_key)

        if len(devices) == 0:
            devices.append({
                'id': 0,
                'name': 'Default Hardware Microphone (Raspberry Pi USB / Soundcard / HDMI)',
                'channels': 1,
                'samplerate': 44100,
                'driver': self.active_driver_name,
                'is_hdmi': False
            })

        return devices

    def set_input_gain(self, gain_factor):
        """Sets input gain multiplier (e.g. 1.0 = 100%, 1.5 = 150%)."""
        with self.lock:
            self.input_gain = max(0.1, min(5.0, float(gain_factor)))

    def _prepare_device_context(self, device_id):
        """Prepares sounddevice device argument and PULSE_SOURCE environment variable."""
        # PULSE_SOURCE is process-global and read when the stream opens, so it must be
        # cleared on every call or a previously chosen source sticks for later captures.
        os.environ.pop('PULSE_SOURCE', None)

        if device_id is None:
            return None
        dev_str = str(device_id).strip()

        if dev_str.isdigit():
            idx = int(dev_str)
            # A stale saved index can point at an output-only device (e.g. HDMI at 0),
            # which PortAudio rejects with "Invalid number of channels".
            if sd is not None:
                try:
                    if sd.query_devices(idx).get('max_input_channels', 0) > 0:
                        return idx
                except Exception:
                    pass
                logger.warning(f"Input device #{idx} is not a capture device; using system default")
                return None
            return idx

        if dev_str.lower() in ('pulse', 'default'):
            return dev_str

        # ALSA card id from `arecord -l` ("card 2") -> PortAudio matches the hw:N,0 name
        if dev_str.startswith('card '):
            return f"hw:{dev_str.split()[1]},0"

        # Anything else is a PipeWire / PulseAudio source name (alsa_input.*, bluez_input.*,
        # or a *.monitor); PortAudio reaches it through the 'pulse' device.
        os.environ['PULSE_SOURCE'] = dev_str
        return 'pulse' if sd is not None else None

    def start_test_monitor(self, device_id=None):
        """Starts live monitoring of audio levels without recording to file."""
        with self.lock:
            if self.status == "recording":
                return False, "Recorder is currently recording"
            
            self._stop_test_stream()
            self.device_id = device_id
            self.status = "testing"

            target_dev = self._prepare_device_context(device_id)

            if sd is not None:
                try:
                    def test_callback(indata, frames, time_info, status):
                        if self.status == "testing":
                            scaled = indata.astype(np.float32) * self.input_gain
                            rms = float(np.sqrt(np.mean(scaled**2))) if len(scaled) > 0 else 0.0
                            peak = float(np.max(np.abs(scaled))) if len(scaled) > 0 else 0.0
                            self.current_rms_level = rms / 32768.0
                            self.current_peak_level = min(1.0, peak / 32768.0)
                            self.is_clipping = self.current_peak_level >= 0.98

                    self.test_stream = sd.InputStream(
                        samplerate=self.sample_rate,
                        channels=self.channels,
                        dtype='int16',
                        device=target_dev,
                        callback=test_callback
                    )
                    self.test_stream.start()
                    return True, "Mic test monitor active"
                except Exception as e:
                    logger.warning(f"Could not start hardware mic test stream: {e}")
                    self.status = "stopped"
                    return False, str(e)
            
            return True, "Simulated mic test active"

    def stop_test_monitor(self):
        """Stops live test monitoring."""
        with self.lock:
            if self.status == "testing":
                self._stop_test_stream()
                self.status = "stopped"
                self.current_rms_level = 0.0
                self.current_peak_level = 0.0
                self.is_clipping = False
                return True, "Test monitor stopped"
            return True, "Not testing"

    def _stop_test_stream(self):
        if self.test_stream:
            try:
                self.test_stream.stop()
                self.test_stream.close()
            except Exception:
                pass
            self.test_stream = None

    def start_capture(self, device_id=None, sample_rate=44100, channels=1):
        with self.lock:
            if self.status == "recording":
                return False, "Hardware input driver is already recording"

            self._stop_test_stream()
            self.sample_rate = sample_rate
            self.channels = channels
            self.device_id = device_id
            self.raw_buffers = []
            self.current_rms_level = 0.0
            self.current_peak_level = 0.0
            self.is_clipping = False

            target_dev = self._prepare_device_context(device_id)

            # 1. PortAudio Hardware Stream
            if sd is not None:
                try:
                    def audio_callback(indata, frames, time_info, status):
                        if self.status == "recording":
                            applied = (indata.astype(np.float32) * self.input_gain)
                            clipped_int16 = np.clip(applied, -32768, 32767).astype(np.int16)
                            self.raw_buffers.append(clipped_int16.copy())
                            
                            rms = float(np.sqrt(np.mean(applied**2))) if len(applied) > 0 else 0.0
                            peak = float(np.max(np.abs(applied))) if len(applied) > 0 else 0.0
                            self.current_rms_level = rms / 32768.0
                            self.current_peak_level = min(1.0, peak / 32768.0)
                            if self.current_peak_level >= 0.98:
                                self.is_clipping = True
                                self._clip_counter = 5
                            elif self._clip_counter > 0:
                                self._clip_counter -= 1
                            else:
                                self.is_clipping = False

                    self.stream = sd.InputStream(
                        samplerate=self.sample_rate,
                        channels=self.channels,
                        dtype='int16',
                        device=target_dev,
                        callback=audio_callback
                    )
                    self.stream.start()
                    self.status = "recording"
                    logger.info(f"PortAudio hardware capture active on device #{target_dev}")
                    return True, "PortAudio Hardware Capture Active"
                except Exception as e:
                    logger.error(f"Failed to start PortAudio hardware input stream: {e}")

            # 2. Linux ALSA arecord process capture
            if platform.system() == "Linux" and self._check_cli("arecord"):
                try:
                    fd, temp_raw = tempfile.mkstemp(prefix="trumpa_rec_", suffix=".wav")
                    os.close(fd)
                    self._temp_raw = temp_raw
                    dev_str = str(device_id) if device_id is not None else ""
                    if dev_str.startswith('card '):
                        alsa_dev = f"plughw:{dev_str.split()[1]},0"
                    elif dev_str.startswith(('hw:', 'plughw:')):
                        alsa_dev = dev_str
                    elif 'PULSE_SOURCE' in os.environ:
                        alsa_dev = "pulse"  # honours PULSE_SOURCE
                    else:
                        alsa_dev = "default"
                    err_file = tempfile.TemporaryFile()
                    self.process = subprocess.Popen([
                        "arecord", "-D", alsa_dev, "-f", "S16_LE",
                        "-r", str(self.sample_rate), "-c", str(self.channels), temp_raw
                    ], stdout=subprocess.DEVNULL, stderr=err_file)
                    # arecord exits at once on a bad device/rate/channel count; don't report
                    # success and let the user record silence.
                    try:
                        self.process.wait(timeout=0.4)
                        err_file.seek(0)
                        err = err_file.read().decode(errors='replace').strip()
                        self.process = None
                        self._remove_temp_raw()
                        logger.error(f"arecord exited immediately on '{alsa_dev}': {err}")
                        return False, f"Could not open input device: {err or alsa_dev}"
                    except subprocess.TimeoutExpired:
                        pass
                    finally:
                        err_file.close()
                    self.status = "recording"
                    logger.info(f"ALSA hardware arecord stream active -> {temp_raw}")
                    return True, "ALSA Hardware Capture Active"
                except Exception as e:
                    logger.error(f"ALSA hardware capture failed: {e}")
                    self._remove_temp_raw()
                    return False, f"ALSA Hardware Capture Failed: {e}"

            logger.error("No usable audio input driver - refusing to start capture")
            return False, "No audio input device is available. Connect a microphone and try again."

    def pause_capture(self):
        with self.lock:
            if self.status == "recording":
                self.status = "paused"
                if self.stream:
                    try:
                        self.stream.stop()
                    except Exception as e:
                        logger.error(f"Error pausing hardware stream: {e}")
                return True, "Capture Paused"
            return False, "Not recording"

    def resume_capture(self):
        with self.lock:
            if self.status == "paused":
                self.status = "recording"
                if self.stream:
                    try:
                        self.stream.start()
                    except Exception as e:
                        logger.error(f"Error resuming hardware stream: {e}")
                return True, "Capture Resumed"
            return False, "Not paused"

    def stop_and_save(self, output_path):
        with self.lock:
            if self.status not in ("recording", "paused"):
                return False, "Hardware input driver is not recording"

            if self.stream:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception as e:
                    logger.error(f"Error closing hardware stream: {e}")
                self.stream = None

            self._stop_process()

            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

            try:
                if len(self.raw_buffers) > 0:
                    pcm_data = np.concatenate(self.raw_buffers, axis=0)
                    with wave.open(output_path, 'wb') as wf:
                        wf.setnchannels(self.channels)
                        wf.setsampwidth(2) # 16-bit PCM = 2 bytes
                        wf.setframerate(self.sample_rate)
                        wf.writeframes(pcm_data.tobytes())
                elif self._temp_raw and os.path.exists(self._temp_raw) and os.path.getsize(self._temp_raw) > 44:
                    import shutil
                    shutil.copy2(self._temp_raw, output_path)
                else:
                    self.status = "stopped"
                    self.raw_buffers = []
                    self._remove_temp_raw()
                    return False, "No audio was captured from the input device"

                self._remove_temp_raw()
                self.status = "stopped"
                self.raw_buffers = []
                self.current_rms_level = 0.0
                self.current_peak_level = 0.0
                self.is_clipping = False
                logger.info(f"Saved hardware recording -> {output_path}")
                return True, "Hardware recording saved successfully"
            except Exception as e:
                logger.error(f"Error writing WAV file: {e}")
                self.status = "stopped"
                self.raw_buffers = []
                self._remove_temp_raw()
                return False, str(e)

    def _stop_process(self):
        """Stops the arecord subprocess and waits so its WAV header is finalised."""
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=3)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None

    def _remove_temp_raw(self):
        if self._temp_raw:
            try:
                os.remove(self._temp_raw)
            except OSError:
                pass
            self._temp_raw = None

    def cancel_capture(self):
        with self.lock:
            self._stop_test_stream()
            if self.stream:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception as e:
                    logger.error(f"Error closing hardware stream on cancel: {e}")
                self.stream = None

            self._stop_process()
            self._remove_temp_raw()

            self.status = "stopped"
            self.raw_buffers = []
            self.current_rms_level = 0.0
            self.current_peak_level = 0.0
            self.is_clipping = False
            return True, "Capture cancelled"

    def get_levels(self):
        with self.lock:
            rms_linear = max(1e-5, self.current_rms_level)
            peak_linear = max(1e-5, self.current_peak_level)
            rms_db = round(20.0 * np.log10(rms_linear), 1)
            peak_db = round(20.0 * np.log10(peak_linear), 1)
            return {
                'rms': round(self.current_rms_level, 4),
                'peak': round(self.current_peak_level, 4),
                'rms_db': max(-60.0, rms_db),
                'peak_db': max(-60.0, min(0.0, peak_db)),
                'is_clipping': self.is_clipping
            }

hardware_input_driver = HardwareAudioInputDriver()
