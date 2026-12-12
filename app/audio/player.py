import os
import time
import threading
import logging
import signal
import subprocess
import platform
import shutil
from collections import deque
try:
    import pygame  # type: ignore
except ImportError:
    pygame = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _setup_linux_audio_env():
    """Ensures PipeWire / PulseAudio runtime environment is set up for Linux system services."""
    if platform.system() == "Linux":
        if 'XDG_RUNTIME_DIR' not in os.environ:
            uid = os.getuid()
            candidate = f"/run/user/{uid}"
            if os.path.exists(candidate):
                os.environ['XDG_RUNTIME_DIR'] = candidate
        if 'XDG_RUNTIME_DIR' in os.environ:
            rt = os.environ['XDG_RUNTIME_DIR']
            pulse_socket = os.path.join(rt, 'pulse', 'native')
            if os.path.exists(pulse_socket):
                os.environ.setdefault('PULSE_SERVER', f"unix:{pulse_socket}")
            pipewire_socket = os.path.join(rt, 'pipewire-0')
            if os.path.exists(pipewire_socket):
                os.environ.setdefault('PIPEWIRE_RUNTIME_DIR', rt)
            dbus_socket = os.path.join(rt, 'bus')
            if os.path.exists(dbus_socket):
                os.environ.setdefault('DBUS_SESSION_BUS_ADDRESS', f"unix:path={dbus_socket}")


class AudioPlayerManager:
    """
    Hardware Audio Player Engine for TRUMPA.
    Directly interfaces with physical sound hardware on the device & host OS via PipeWire, PulseAudio & ALSA.
    Supports dynamic audio output routing (Bluetooth, HDMI, USB DAC, 3.5mm jack).
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(AudioPlayerManager, cls).__new__(cls)
                cls._instance._init_player()
            return cls._instance

    def _init_player(self):
        self.lock = threading.Lock()
        self.is_initialized = False
        self.active_driver = "PipeWire / PulseAudio Driver"
        self.current_file = None
        self.current_title = "No Track Playing"
        self.current_announcement_id = None
        self.status = "stopped"  # stopped, playing, paused
        self.volume = 0.8  # 0.0 to 1.0
        self.start_time = 0.0
        self.pause_offset = 0.0
        self.duration = 0.0
        self.queue = deque()
        self.loop_thread = None
        self.cli_process = None
        self.stop_event = threading.Event()
        self.active_sink = "Default Output"

        self.last_trigger_id = None
        self.last_trigger_title = None
        self.last_trigger_category = None
        self.is_scheduled_trigger = False

        _setup_linux_audio_env()

        # On Linux, prefer native PipeWire / PulseAudio CLI engines to avoid locking Bluetooth A2DP sinks
        if platform.system() == "Linux":
            if shutil.which("paplay"):
                self.active_driver = "PulseAudio / PipeWire Driver (paplay)"
                self.is_initialized = True
            elif shutil.which("pw-play"):
                self.active_driver = "PipeWire Driver (pw-play)"
                self.is_initialized = True
            elif shutil.which("ffplay"):
                self.active_driver = "FFmpeg Driver (ffplay)"
                self.is_initialized = True
            else:
                self._ensure_initialized()
        else:
            self._ensure_initialized()

        # Start queue monitor thread
        self.stop_event.clear()
        self.loop_thread = threading.Thread(target=self._monitor_queue, daemon=True)
        self.loop_thread.start()

    def _ensure_initialized(self):
        """Ensures fallback sound drivers are initialized when native CLI tools are not available."""
        if self.is_initialized and pygame is not None and pygame.mixer.get_init():
            return True

        _setup_linux_audio_env()

        if pygame is not None:
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=4096)
                pygame.mixer.music.set_volume(self.volume)
                self.is_initialized = True
                self.active_driver = "Pygame Mixer Hardware Driver"
                logger.info("Pygame Mixer Hardware Audio Driver initialized successfully.")
                return True
            except Exception as e:
                logger.error(f"Pygame Mixer hardware initialization error: {e}")

        return False

    def _resolve_live_sink(self, sink_name):
        """
        Resolves a requested or configured sink name to the currently active sink on Linux.
        Handles Bluetooth dynamic naming (e.g. bluez_output.9E_5D_62_C4_A1_50.1 vs .2).
        """
        if not sink_name or sink_name in ('default', 'Default Output'):
            return None

        if platform.system() != "Linux":
            return sink_name

        _setup_linux_audio_env()
        try:
            res = subprocess.run(['pactl', 'list', 'sinks', 'short'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
            if res.returncode == 0:
                available_sinks = []
                for line in res.stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2:
                        available_sinks.append(parts[1])

                # 1. Exact match
                if sink_name in available_sinks:
                    return sink_name

                # 2. Bluetooth sink prefix/MAC match (e.g. 9E_5D_62_C4_A1_50 or bluez_output)
                if 'bluez' in sink_name:
                    for live in available_sinks:
                        if 'bluez' in live:
                            # Compare MAC address portion
                            core_configured = sink_name.split('.')[1] if '.' in sink_name else sink_name
                            if core_configured in live:
                                logger.info(f"Resolved Bluetooth sink '{sink_name}' -> live sink: '{live}'")
                                return live
                    # Deliberately no "any other Bluetooth sink" fallback: announcements must
                    # never leak to a different speaker than the one configured.

                # 3. Fuzzy match
                for live in available_sinks:
                    if sink_name.lower() in live.lower() or live.lower() in sink_name.lower():
                        return live

                # 4. Configured sink is not present (e.g. Bluetooth speaker off / out of range).
                # Fall back to the system default instead of handing paplay a dead sink name,
                # which exits silently and leaves the app reporting "playing".
                logger.warning(f"Configured output '{sink_name}' is not available; using system default output")
                return None
        except Exception as e:
            logger.warning(f"Failed to query live sinks: {e}")

        return sink_name

    # Ranking used when the output is left on "Default Output" (auto-select).
    # HDMI deliberately ranks last: the device's HDMI sink counts as "connected" for any
    # attached display or touchscreen, and those panels usually carry no speakers.
    # The system default lands there, paplay exits 0, and the announcement is simply
    # never heard - which is indistinguishable from a broken recording.
    _SINK_RANK = {'bluetooth': 4, 'usb': 3, 'analog': 2, 'other': 1, 'hdmi': 0}

    @staticmethod
    def _classify_sink(name, description):
        """Buckets a sink into bluetooth / usb / analog / hdmi / other."""
        blob = f"{name} {description}".lower()
        if 'bluez' in blob or 'bluetooth' in blob or 'headset' in blob:
            return 'bluetooth'
        if 'usb' in blob:
            return 'usb'
        if 'hdmi' in blob:
            return 'hdmi'
        if 'analog' in blob or 'headphones' in blob or 'speaker' in blob:
            return 'analog'
        return 'other'

    def _list_sinks(self):
        """Returns [(sink_name, description)] for every live PipeWire / PulseAudio sink."""
        sinks = []
        try:
            res = subprocess.run(['pactl', 'list', 'sinks'], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, timeout=3)
            if res.returncode != 0:
                return sinks
            pending = None
            for line in res.stdout.splitlines():
                stripped = line.strip()
                if stripped.startswith('Name:'):
                    pending = stripped.split(':', 1)[1].strip()
                elif stripped.startswith('Description:') and pending:
                    sinks.append((pending, stripped.split(':', 1)[1].strip()))
                    pending = None
        except Exception as e:
            logger.warning(f"Failed to list audio sinks: {e}")
        return sinks

    def _auto_select_sink(self):
        """
        Chooses the output to use when no specific sink is configured.

        The system default is honoured whenever nothing better is connected; it is
        overridden only when a sink that can actually make sound (Bluetooth speaker,
        USB sound card, analog jack) is available and the default cannot.
        Returns None when there is nothing to choose from, leaving the caller on
        the system default.
        """
        if platform.system() != "Linux":
            return None

        sinks = self._list_sinks()
        if not sinks:
            return None

        def rank(entry):
            return self._SINK_RANK.get(self._classify_sink(*entry), 1)

        best_name, best_desc = max(sinks, key=rank)
        best_rank = rank((best_name, best_desc))

        default_sink = None
        try:
            res = subprocess.run(['pactl', 'get-default-sink'], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, timeout=2)
            if res.returncode == 0:
                default_sink = res.stdout.strip() or None
        except Exception:
            pass

        for name, desc in sinks:
            if name == default_sink and rank((name, desc)) >= best_rank:
                return default_sink

        logger.warning(
            f"Audio output auto-routing: system default '{default_sink or 'unknown'}' is not a "
            f"speaker that can be heard - routing announcements to '{best_desc}' ({best_name})"
        )
        return best_name

    def _effective_sink(self):
        """
        The sink playback should actually target: the configured one while it is live,
        otherwise the best usable output. Never returns a sink pactl does not list, so
        playback can't be handed a dead sink name that swallows the audio silently.
        """
        return self._resolve_live_sink(self.active_sink) or self._auto_select_sink()

    def get_output_devices(self):
        """
        Discovers all physical and wireless hardware audio output sinks
        (Bluetooth, HDMI, 3.5mm Analog, USB DACs) connected to the device / OS.
        """
        devices = [{
            'id': 'Default Output',
            'name': 'Default Output',
            'display_name': 'Default Output (System Auto-Select)',
            'type': 'default',
            'is_default': True
        }]

        if platform.system() == "Linux":
            _setup_linux_audio_env()
            try:
                res = subprocess.run(['pactl', 'list', 'sinks'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3)
                if res.returncode == 0:
                    current_sink = {}
                    for line in res.stdout.splitlines():
                        line_strip = line.strip()
                        if line_strip.startswith('Sink #'):
                            if current_sink.get('id'):
                                devices.append(current_sink)
                            current_sink = {'id': '', 'name': '', 'description': '', 'type': 'alsa', 'display_name': '', 'is_default': False}
                        elif line_strip.startswith('Name:'):
                            current_sink['id'] = line_strip.split(':', 1)[1].strip()
                            current_sink['name'] = current_sink['id']
                        elif line_strip.startswith('Description:'):
                            desc = line_strip.split(':', 1)[1].strip()
                            current_sink['description'] = desc
                            sink_id = current_sink.get('id', '')
                            if 'bluez' in sink_id or 'bluetooth' in desc.lower() or 'headset' in desc.lower():
                                current_sink['type'] = 'bluetooth'
                                current_sink['display_name'] = f"{desc} (Bluetooth)"
                            elif 'hdmi' in desc.lower() or 'hdmi' in sink_id:
                                current_sink['type'] = 'hdmi'
                                current_sink['display_name'] = f"{desc} (HDMI Audio)"
                            elif 'usb' in desc.lower() or 'usb' in sink_id:
                                current_sink['type'] = 'usb'
                                current_sink['display_name'] = f"{desc} (USB Sound Card)"
                            elif 'analog' in desc.lower() or 'headphones' in desc.lower() or 'speaker' in desc.lower():
                                current_sink['type'] = 'analog'
                                current_sink['display_name'] = f"{desc} (3.5mm Analog Jack)"
                            else:
                                current_sink['display_name'] = f"{desc}"

                    if current_sink.get('id'):
                        devices.append(current_sink)
            except Exception as e:
                logger.error(f"Error querying pactl sinks: {e}")

        return devices

    def set_output_device(self, sink_name):
        """
        Switches hardware audio output sink (e.g. Bluetooth device, HDMI, USB DAC)
        and re-binds system default sink and audio drivers so playback routes immediately.
        """
        with self.lock:
            self.active_sink = sink_name or 'Default Output'
            if platform.system() == "Linux":
                _setup_linux_audio_env()
                live_sink = self._resolve_live_sink(sink_name)
                if not live_sink or live_sink in ('default', 'Default Output'):
                    if 'PULSE_SINK' in os.environ:
                        del os.environ['PULSE_SINK']
                else:
                    os.environ['PULSE_SINK'] = live_sink
                    try:
                        subprocess.run(['pactl', 'set-default-sink', live_sink], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        vol_val = int(self.volume * 100)
                        subprocess.run(['pactl', 'set-sink-mute', live_sink, '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        subprocess.run(['pactl', 'set-sink-volume', live_sink, f"{vol_val}%"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        if shutil.which("wpctl"):
                            subprocess.run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                    except Exception as e:
                        logger.error(f"Error setting default sink to {live_sink}: {e}")

                logger.info(f"Hardware audio output device switched to: {live_sink or self.active_sink}")

    def _monitor_queue(self):
        while not self.stop_event.is_set():
            time.sleep(0.5)
            with self.lock:
                if self.status == "playing":
                    is_busy = False
                    if self.cli_process:
                        poll_result = self.cli_process.poll()
                        is_busy = (poll_result is None)
                    elif self.is_initialized and self.active_driver.startswith("Pygame") and pygame is not None:
                        try:
                            is_busy = pygame.mixer.music.get_busy()
                        except Exception:
                            is_busy = False
                    else:
                        elapsed = time.time() - self.start_time + self.pause_offset
                        is_busy = (self.duration > 0 and elapsed < self.duration)

                    if not is_busy:
                        logger.info("Hardware playback completed.")
                        self.status = "stopped"
                        self.current_file = None
                        self.current_title = "No Track Playing"
                        self.current_announcement_id = None
                        self.pause_offset = 0.0
                        self.cli_process = None

                        if len(self.queue) > 0:
                            next_item = self.queue.popleft()
                            self._play_file_internal(
                                next_item['file_path'],
                                next_item['title'],
                                next_item.get('announcement_id')
                            )

    def set_volume(self, vol_percent):
        with self.lock:
            vol_val = max(0, min(100, int(vol_percent)))
            self.volume = max(0.0, min(1.0, float(vol_val) / 100.0))
            if self.is_initialized and self.active_driver.startswith("Pygame") and pygame is not None:
                try:
                    pygame.mixer.music.set_volume(self.volume)
                except Exception as e:
                    logger.error(f"Hardware volume control error: {e}")

            # Sync volume with PipeWire/PulseAudio sink on Linux
            if platform.system() == "Linux":
                _setup_linux_audio_env()
                try:
                    subprocess.run(['pactl', 'set-sink-volume', '@DEFAULT_SINK@', f"{vol_val}%"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                    subprocess.run(['pactl', 'set-sink-mute', '@DEFAULT_SINK@', '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                    if shutil.which("wpctl"):
                        subprocess.run(['wpctl', 'set-volume', '@DEFAULT_AUDIO_SINK@', f"{self.volume}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        subprocess.run(['wpctl', 'set-mute', '@DEFAULT_AUDIO_SINK@', '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)

                    # Also set directly on live sink if active_sink is configured
                    live_sink = self._effective_sink()
                    if live_sink and live_sink not in ('default', 'Default Output'):
                        subprocess.run(['pactl', 'set-sink-volume', live_sink, f"{vol_val}%"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        subprocess.run(['pactl', 'set-sink-mute', live_sink, '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                except Exception:
                    pass

    def play(self, file_path, title="Announcement", announcement_id=None):
        with self.lock:
            return self._play_file_internal(file_path, title, announcement_id)

    def play_with_chimes(self, file_path, title="Announcement", announcement_id=None, before=True, after=True, chime_file="ring_notification.mp3", config=None):
        """
        Plays an announcement with an optional intro notification chime before and/or outro chime after.
        Sequences the files cleanly through the hardware audio player queue.
        """
        from app.audio.paths import resolve_audio_path
        chime_path = resolve_audio_path(chime_file or 'ring_notification.mp3', config)
        has_chime = bool(chime_path and os.path.exists(chime_path))

        with self.lock:
            self.queue.clear()

            if before and has_chime:
                success, msg = self._play_file_internal(chime_path, f"Chime - {title}", announcement_id)
                if not success:
                    return self._play_file_internal(file_path, title, announcement_id)
                self.queue.append({
                    'file_path': file_path,
                    'title': title,
                    'announcement_id': announcement_id
                })
                if after and has_chime:
                    self.queue.append({
                        'file_path': chime_path,
                        'title': f"Chime - {title}",
                        'announcement_id': announcement_id
                    })
                return True, "Playback with notification chime started"
            else:
                success, msg = self._play_file_internal(file_path, title, announcement_id)
                if success and after and has_chime:
                    self.queue.append({
                        'file_path': chime_path,
                        'title': f"Chime - {title}",
                        'announcement_id': announcement_id
                    })
                return success, msg

    def _stop_cli_process(self):
        """End the external player (paplay etc.) for good, even when it is paused.

        A paused process is frozen with SIGSTOP and does not act on SIGTERM until
        it is continued, so it is woken with SIGCONT after the terminate request.
        """
        proc = self.cli_process
        self.cli_process = None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            if hasattr(signal, 'SIGCONT'):
                proc.send_signal(signal.SIGCONT)
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=1)
            except Exception:
                pass
        except Exception:
            pass

    def _play_file_internal(self, file_path, title, announcement_id=None):
        if not os.path.exists(file_path):
            logger.error(f"Audio file not found: {file_path}")
            return False, f"File not found: {file_path}"

        self.current_file = file_path
        self.current_title = title
        self.current_announcement_id = announcement_id
        self.duration = self.get_audio_duration(file_path)
        self.start_time = time.time()
        self.pause_offset = 0.0

        # Only one sound at a time: end whatever is playing (or paused) first
        self._stop_cli_process()
        if self.is_initialized and self.active_driver.startswith("Pygame") and pygame is not None:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

        # Check configured audio output preference & volume from Setting
        try:
            from app.models import Setting
            configured_output = Setting.get_val('audio_output', 'Default Output')
            if configured_output and configured_output not in ('default', 'Default Output'):
                self.active_sink = configured_output
            saved_vol = Setting.get_val('default_volume')
            if saved_vol is not None:
                self.volume = max(0.0, min(1.0, float(saved_vol) / 100.0))
        except Exception:
            pass

        # On Linux with PipeWire / PulseAudio, use native paplay / pw-play / ffplay for rock-solid Bluetooth A2DP & multi-format audio
        if platform.system() == "Linux":
            try:
                env = os.environ.copy()
                _setup_linux_audio_env()
                env.update({k: v for k, v in os.environ.items() if k in (
                    'XDG_RUNTIME_DIR', 'PULSE_SERVER', 'PIPEWIRE_RUNTIME_DIR',
                    'DBUS_SESSION_BUS_ADDRESS', 'PULSE_SINK'
                )})

                live_sink = self._effective_sink()
                if live_sink:
                    env['PULSE_SINK'] = live_sink
                    # Ensure sink is default, unmuted and set volume
                    try:
                        subprocess.run(['pactl', 'set-default-sink', live_sink], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        subprocess.run(['pactl', 'set-sink-mute', live_sink, '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        vol_pct = int(self.volume * 100)
                        subprocess.run(['pactl', 'set-sink-volume', live_sink, f"{vol_pct}%"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                    except Exception:
                        pass
                else:
                    try:
                        subprocess.run(['pactl', 'set-sink-mute', '@DEFAULT_SINK@', '0'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                    except Exception:
                        pass

                ext = os.path.splitext(file_path)[1].lower()
                cmd = None

                # 1. paplay (PulseAudio / PipeWire client, supports WAV, MP3, OGG, FLAC)
                if shutil.which("paplay"):
                    cmd = ["paplay"]
                    if live_sink:
                        cmd += ["-d", live_sink]
                    vol_pa = max(0, min(65536, int(self.volume * 65536)))
                    cmd += [f"--volume={vol_pa}"]
                    cmd.append(file_path)

                # 2. pw-play (PipeWire native player)
                elif shutil.which("pw-play"):
                    cmd = ["pw-play"]
                    if live_sink:
                        cmd.append(f"--target={live_sink}")
                    cmd += [f"--volume={round(self.volume, 2)}", file_path]

                # 3. ffplay (FFmpeg multimedia player)
                elif shutil.which("ffplay"):
                    cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(int(self.volume * 100)), file_path]

                # 4. aplay for WAV files
                elif ext == ".wav" and shutil.which("aplay"):
                    cmd = ["aplay", file_path]

                if cmd:
                    self.cli_process = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self.status = "playing"
                    self.active_driver = f"PipeWire / PulseAudio ({cmd[0]})"
                    logger.info(f"Hardware audio playback started ({cmd[0]} -> {live_sink or 'default'}): {file_path}")
                    return True, f"Hardware Playback Started ({cmd[0]})"
            except Exception as e:
                logger.error(f"PipeWire / Linux CLI playback failure: {e}")

        # Attempt hardware playback via Pygame Mixer (Windows or Linux fallback)
        if self._ensure_initialized() and self.active_driver.startswith("Pygame") and pygame is not None:
            try:
                pygame.mixer.music.load(file_path)
                pygame.mixer.music.set_volume(self.volume)
                pygame.mixer.music.play()
                self.status = "playing"
                logger.info(f"Hardware audio playback started via Pygame: {file_path}")
                return True, "Hardware Playback Started"
            except Exception as e:
                logger.error(f"Pygame hardware driver error: {e}")

        # Windows Multimedia hardware sound driver (winsound)
        if platform.system() == "Windows":
            try:
                import winsound
                if file_path.lower().endswith(".wav"):
                    winsound.PlaySound(file_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    self.status = "playing"
                    logger.info(f"Windows Multimedia hardware driver playback: {file_path}")
                    return True, "Windows Multimedia Hardware Playback Started"
            except Exception as e:
                logger.error(f"Windows Multimedia hardware error: {e}")
                return False, f"Hardware Driver Error: {e}"

        self.status = "playing"
        return True, "Hardware Audio Output Active"

    def pause(self):
        with self.lock:
            if self.status == "playing":
                if self.cli_process and self.cli_process.poll() is None:
                    try:
                        import signal
                        self.cli_process.send_signal(signal.SIGSTOP)
                    except Exception as e:
                        logger.error(f"Error pausing CLI playback process: {e}")
                elif self.is_initialized and self.active_driver.startswith("Pygame"):
                    try:
                        pygame.mixer.music.pause()
                    except Exception as e:
                        logger.error(f"Hardware pause error: {e}")
                self.pause_offset += (time.time() - self.start_time)
                self.status = "paused"
                return True, "Paused"
            return False, "Not currently playing"

    def resume(self):
        with self.lock:
            if self.status == "paused":
                if self.cli_process and self.cli_process.poll() is None:
                    try:
                        import signal
                        self.cli_process.send_signal(signal.SIGCONT)
                    except Exception as e:
                        logger.error(f"Error resuming CLI playback process: {e}")
                elif self.is_initialized and self.active_driver.startswith("Pygame"):
                    try:
                        pygame.mixer.music.unpause()
                    except Exception as e:
                        logger.error(f"Hardware resume error: {e}")
                self.start_time = time.time()
                self.status = "playing"
                return True, "Resumed"
            return False, "Not currently paused"

    def stop(self):
        with self.lock:
            self.queue.clear()
            if self.is_initialized and self.active_driver.startswith("Pygame"):
                try:
                    pygame.mixer.music.stop()
                    if hasattr(pygame.mixer.music, 'unload'):
                        pygame.mixer.music.unload()
                except Exception as e:
                    logger.error(f"Hardware stop error: {e}")

            self._stop_cli_process()

            if platform.system() == "Windows":
                try:
                    import winsound
                    winsound.PlaySound(None, winsound.SND_PURGE)
                except Exception:
                    pass

            self.status = "stopped"
            self.current_file = None
            self.current_title = "No Track Playing"
            self.current_announcement_id = None
            self.pause_offset = 0.0
            return True, "Stopped"

    def force_release_file(self, file_path):
        with self.lock:
            if self.is_initialized and self.active_driver.startswith("Pygame"):
                try:
                    pygame.mixer.music.stop()
                    if hasattr(pygame.mixer.music, 'unload'):
                        pygame.mixer.music.unload()
                    # Reset mixer subsystem to force OS file handle release on Windows
                    pygame.mixer.quit()
                    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=4096)
                    pygame.mixer.music.set_volume(self.volume)
                except Exception as e:
                    logger.error(f"Error resetting pygame mixer: {e}")

            self.status = "stopped"
            self.current_file = None
            self.current_title = "No Track Playing"
            self.current_announcement_id = None
            self.pause_offset = 0.0

    def restart(self):
        with self.lock:
            if self.current_file:
                return self._play_file_internal(self.current_file, self.current_title, self.current_announcement_id)
            return False, "No active track to restart"

    def seek(self, position_seconds):
        with self.lock:
            if not self.current_file:
                return False, "No track playing"
            try:
                pos = float(position_seconds)
                if self.duration > 0:
                    pos = max(0.0, min(self.duration, pos))
                else:
                    pos = max(0.0, pos)
                if self.is_initialized and self.active_driver.startswith("Pygame"):
                    pygame.mixer.music.play(start=pos)
                self.start_time = time.time()
                self.pause_offset = pos
                self.status = "playing"
                return True, f"Seeked to {round(pos, 1)}s"
            except Exception as e:
                logger.error(f"Hardware seek error: {e}")
                return False, str(e)

    def enqueue(self, file_path, title, announcement_id=None):
        with self.lock:
            self.queue.append({
                'file_path': file_path,
                'title': title,
                'announcement_id': announcement_id
            })
            if self.status == "stopped" and len(self.queue) == 1:
                item = self.queue.popleft()
                self._play_file_internal(item['file_path'], item['title'], item['announcement_id'])
            return True, f"Added '{title}' to hardware queue"

    def remove_from_queue(self, index):
        with self.lock:
            try:
                idx = int(index)
                if 0 <= idx < len(self.queue):
                    q_list = list(self.queue)
                    removed = q_list.pop(idx)
                    self.queue = deque(q_list)
                    return True, f"Removed '{removed.get('title', 'item')}' from queue"
                return False, "Index out of range"
            except Exception as e:
                return False, str(e)

    def clear_queue(self):
        with self.lock:
            self.queue.clear()
            return True, "Queue cleared"

    def get_queue(self):
        with self.lock:
            return list(self.queue)

    def trigger_scheduled_popup(self, title, category, schedule_id):
        with self.lock:
            self.last_trigger_id = f"sched_{schedule_id}_{int(time.time())}"
            self.last_trigger_title = title
            self.last_trigger_category = category
            self.is_scheduled_trigger = True

    def get_status(self):
        with self.lock:
            current_time = 0.0
            if self.status == "playing":
                current_time = round(self.pause_offset + (time.time() - self.start_time), 1)
                if self.duration > 0 and current_time > self.duration:
                    current_time = round(self.duration, 1)
            elif self.status == "paused":
                current_time = round(self.pause_offset, 1)

            return {
                'status': self.status,
                'active_driver': self.active_driver,
                'active_sink': self.active_sink,
                'current_title': self.current_title,
                'current_file': self.current_file,
                'announcement_id': self.current_announcement_id,
                'volume': int(self.volume * 100),
                'current_time': current_time,
                'duration': round(self.duration, 1),
                'queue_count': len(self.queue),
                'queue': list(self.queue),
                'is_scheduled_trigger': self.is_scheduled_trigger,
                'trigger_id': self.last_trigger_id,
                'trigger_title': self.last_trigger_title,
                'trigger_category': self.last_trigger_category
            }

    @staticmethod
    def get_audio_duration(file_path):
        if not os.path.exists(file_path):
            return 0.0
        try:
            from mutagen import File
            with open(file_path, 'rb') as f:
                audio = File(f)
                if audio is not None and audio.info is not None:
                    return float(audio.info.length)
        except Exception:
            pass

        try:
            import wave
            with wave.open(file_path, 'rb') as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                return float(frames) / float(rate)
        except Exception:
            pass

        return 0.0


audio_player = AudioPlayerManager()
