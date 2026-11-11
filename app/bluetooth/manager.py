import os
import re
import json
import time
import shutil
import logging
import threading
import subprocess
import platform

logger = logging.getLogger(__name__)

MAC_RE = re.compile(r'^([0-9A-F]{2}:){5}[0-9A-F]{2}$')

AUDIO_ICONS = ('audio-card', 'audio-headset', 'audio-headphones', 'audio-speakers')
AUDIO_UUID_HINTS = ('audio sink', 'audio source', 'headset', 'handsfree')


def _get_audio_env():
    """Returns environment with XDG_RUNTIME_DIR and PULSE_SERVER configured for Linux."""
    env = os.environ.copy()
    if platform.system() == "Linux":
        runtime_dir = f"/run/user/{os.getuid()}"
        if os.path.exists(runtime_dir):
            env.setdefault('XDG_RUNTIME_DIR', runtime_dir)
            pulse_socket = os.path.join(runtime_dir, 'pulse', 'native')
            if os.path.exists(pulse_socket):
                env.setdefault('PULSE_SERVER', f"unix:{pulse_socket}")
    return env


def normalize_mac(mac):
    """Returns an upper-case MAC address, or None if it is not a valid one."""
    mac = (mac or '').strip().upper()
    return mac if MAC_RE.match(mac) else None


class BluetoothManager:
    """
    Hardware Bluetooth Manager for TRUMPA on Raspberry Pi 5 / Linux.
    Interfaces directly with BlueZ (bluetoothctl) and PipeWire/PulseAudio (pactl).
    Handles scanning, pairing, trust, connection, device status, and live audio sink routing.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(BluetoothManager, cls).__new__(cls)
                cls._instance._init_manager()
            return cls._instance

    def _init_manager(self):
        self.lock = threading.Lock()
        self._scan_thread = None
        self._scan_end_time = 0.0
        self._scan_active = False

    # ------------------------------------------------------------------ helpers

    def _run_cmd(self, args, timeout=10):
        """Executes a command and returns (success: bool, output: str)."""
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                                 env=_get_audio_env())
            out = (res.stdout or '').strip()
            err = (res.stderr or '').strip()
            if res.returncode == 0:
                return True, out
            return False, err or out
        except subprocess.TimeoutExpired:
            return False, 'Command timed out'
        except Exception as e:
            logger.error(f"Error executing Bluetooth command {args}: {e}")
            return False, str(e)

    @staticmethod
    def _failed(output):
        """bluetoothctl can exit 0 while reporting 'Failed to ...' - treat that as failure."""
        low = (output or '').lower()
        return 'failed' in low or 'not available' in low or 'no default controller' in low

    @staticmethod
    def _reason(output):
        """Picks the most useful line from bluetoothctl output for a user-facing message."""
        for line in reversed((output or '').splitlines()):
            if 'failed' in line.lower() or 'error' in line.lower():
                return re.sub(r'^\[[^\]]*\]#?\s*', '', line).strip()
        return (output or '').strip().splitlines()[-1] if (output or '').strip() else 'Unknown error'

    # ------------------------------------------------------------------ adapter

    def is_bluetooth_available(self):
        """Checks if bluetoothctl is installed and Bluetooth controller exists."""
        if not shutil.which('bluetoothctl'):
            return False
        ok, out = self._run_cmd(['bluetoothctl', 'show'], timeout=5)
        return ok and 'Controller' in out

    def get_adapter_info(self):
        """Returns metadata for the default Bluetooth controller."""
        info = {
            'available': False, 'controller_mac': '', 'name': 'Bluetooth Controller',
            'alias': 'Bluetooth Controller', 'powered': False, 'discoverable': False,
            'pairable': False, 'discovering': False, 'discovering_time_left': 0,
        }
        if not shutil.which('bluetoothctl'):
            return info
        ok, out = self._run_cmd(['bluetoothctl', 'show'], timeout=5)
        if not ok or 'Controller' not in out:
            return info

        info['available'] = True
        for line in out.splitlines():
            line = line.strip()
            if line.startswith('Controller'):
                parts = line.split()
                if len(parts) > 1:
                    info['controller_mac'] = parts[1]
            elif line.startswith('Name:'):
                info['name'] = line.split(':', 1)[1].strip()
            elif line.startswith('Alias:'):
                info['alias'] = line.split(':', 1)[1].strip()
            elif line.startswith('Powered:'):
                info['powered'] = 'yes' in line.lower()
            elif line.startswith('Discoverable:'):
                info['discoverable'] = 'yes' in line.lower()
            elif line.startswith('Pairable:'):
                info['pairable'] = 'yes' in line.lower()
            elif line.startswith('Discovering:'):
                info['discovering'] = 'yes' in line.lower()

        # Our own scan runs in a bluetoothctl one-shot, so BlueZ may report
        # Discovering between its start/stop; the local flag is the source of truth.
        scanning = self.is_scanning()
        info['discovering'] = info['discovering'] or scanning
        if scanning:
            info['discovering_time_left'] = max(0, int(self._scan_end_time - time.time()))
        return info

    def set_power(self, power_on):
        """Turns the Bluetooth adapter ON or OFF."""
        ok, out = self._run_cmd(['bluetoothctl', 'power', 'on' if power_on else 'off'], timeout=8)
        ok = ok and not self._failed(out)
        logger.info(f"Bluetooth power set to {'on' if power_on else 'off'}: {out}")
        return ok, ('Bluetooth powered ' + ('on' if power_on else 'off')) if ok else self._reason(out)

    def set_discoverable(self, discoverable, timeout_secs=180):
        """Toggles discoverable mode on the Bluetooth adapter."""
        if discoverable:
            self._run_cmd(['bluetoothctl', 'discoverable-timeout', str(int(timeout_secs))], timeout=5)
        ok, out = self._run_cmd(['bluetoothctl', 'discoverable', 'on' if discoverable else 'off'], timeout=8)
        return ok and not self._failed(out), out

    def set_pairable(self, pairable):
        """Toggles pairable mode on the Bluetooth adapter."""
        ok, out = self._run_cmd(['bluetoothctl', 'pairable', 'on' if pairable else 'off'], timeout=8)
        return ok and not self._failed(out), out

    # ------------------------------------------------------------------ scanning

    def is_scanning(self):
        """Checks if a background discovery scan is currently running."""
        with self.lock:
            if self._scan_active and self._scan_thread is not None and self._scan_thread.is_alive() \
                    and time.time() < self._scan_end_time + 5:
                return True
            return False

    def start_scan(self, duration_secs=12):
        """Initiates an asynchronous background Bluetooth scan."""
        if self.is_scanning():
            return True, 'Scan already in progress'

        duration_secs = max(3, min(60, int(duration_secs)))
        info = self.get_adapter_info()
        if not info['available']:
            return False, 'No Bluetooth adapter found'
        if not info['powered']:
            ok, msg = self.set_power(True)
            if not ok:
                return False, f'Bluetooth adapter is off and could not be powered on: {msg}'

        def _scan_worker(duration):
            logger.info(f"Starting Bluetooth discovery scan ({duration}s)...")
            try:
                self._run_cmd(['bluetoothctl', '--timeout', str(duration), 'scan', 'on'],
                              timeout=duration + 5)
            except Exception as e:
                logger.error(f"Error during scan worker: {e}")
            finally:
                with self.lock:
                    self._scan_active = False
                logger.info("Bluetooth discovery scan completed.")

        with self.lock:
            self._scan_active = True
            self._scan_end_time = time.time() + duration_secs
            self._scan_thread = threading.Thread(target=_scan_worker, args=(duration_secs,), daemon=True)
            self._scan_thread.start()
        return True, f'Scan started for {duration_secs} seconds'

    # ------------------------------------------------------------------ devices

    def get_all_devices(self):
        """Parses all known/discovered Bluetooth devices from bluetoothctl."""
        ok, out = self._run_cmd(['bluetoothctl', 'devices'], timeout=8)
        devices = []
        if not ok:
            return devices
        for line in out.splitlines():
            parts = line.strip().split(' ', 2)
            if len(parts) >= 2 and parts[0] == 'Device':
                mac = normalize_mac(parts[1])
                if mac:
                    devices.append(self._get_device_details(mac, parts[2] if len(parts) > 2 else mac))
        devices.sort(key=lambda d: (not d['connected'], not d['paired'], d['name'].lower()))
        return devices

    def _get_device_details(self, mac, fallback_name=''):
        """Fetches detailed properties for a specific MAC address from bluetoothctl info."""
        dev = {
            'mac': mac, 'name': fallback_name or mac, 'alias': fallback_name or mac,
            'icon': 'generic', 'class': '', 'paired': False, 'connected': False,
            'trusted': False, 'blocked': False, 'rssi': None, 'is_audio': False,
            'battery_percentage': None, 'uuids': [],
        }
        ok, out = self._run_cmd(['bluetoothctl', 'info', mac], timeout=6)
        if not ok:
            return dev

        for line in out.splitlines():
            line = line.strip()
            key, _, val = line.partition(':')
            val = val.strip()
            if key == 'Name':
                dev['name'] = val
            elif key == 'Alias':
                dev['alias'] = val
            elif key == 'Icon':
                dev['icon'] = val
            elif key == 'Class':
                dev['class'] = val
            elif key == 'Paired':
                dev['paired'] = val == 'yes'
            elif key == 'Connected':
                dev['connected'] = val == 'yes'
            elif key == 'Trusted':
                dev['trusted'] = val == 'yes'
            elif key == 'Blocked':
                dev['blocked'] = val == 'yes'
            elif key == 'RSSI':
                m = re.search(r'(-?\d+)\)?$', val)
                if m:
                    dev['rssi'] = int(m.group(1))
            elif key == 'Battery Percentage':
                m = re.search(r'\((\d+)\)', val)
                if m:
                    dev['battery_percentage'] = int(m.group(1))
            elif key == 'UUID':
                dev['uuids'].append(val)

        dev['is_audio'] = dev['icon'] in AUDIO_ICONS or any(
            hint in u.lower() for u in dev['uuids'] for hint in AUDIO_UUID_HINTS)
        return dev

    def get_paired_devices(self):
        """Returns all paired devices."""
        return [d for d in self.get_all_devices() if d['paired']]

    def get_connected_devices(self):
        """Returns all currently connected devices."""
        return [d for d in self.get_all_devices() if d['connected']]

    def get_discovered_devices(self):
        """Returns all discovered, unpaired devices."""
        return [d for d in self.get_all_devices() if not d['paired']]

    # ------------------------------------------------------------------ pairing / connection

    def pair(self, mac):
        """Pairs with a Bluetooth device (headless agent, 'Just Works' pairing)."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        logger.info(f"Pairing with Bluetooth device {mac}...")
        # A one-shot bluetoothctl has no agent unless asked for one; without it every
        # pairing that needs confirmation fails with AuthenticationFailed.
        ok, out = self._run_cmd(['bluetoothctl', '--agent', 'NoInputNoOutput', 'pair', mac], timeout=25)
        low = out.lower()
        if 'already' in low and 'paired' in low or 'pairing successful' in low:
            self.trust(mac)
            return True, 'Pairing successful'
        if ok and not self._failed(out):
            self.trust(mac)
            return True, 'Pairing successful'
        return False, self._reason(out)

    def trust(self, mac):
        """Sets a Bluetooth device as trusted (allows automatic reconnection)."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        ok, out = self._run_cmd(['bluetoothctl', 'trust', mac], timeout=10)
        return ok and not self._failed(out), out

    def connect(self, mac):
        """Connects to a Bluetooth device."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        logger.info(f"Connecting to Bluetooth device {mac}...")
        self.trust(mac)
        ok, out = self._run_cmd(['bluetoothctl', 'connect', mac], timeout=25)
        if (ok and not self._failed(out)) or 'connection successful' in out.lower():
            time.sleep(1.0)
            return True, 'Connected successfully'
        return False, self._reason(out)

    def disconnect(self, mac):
        """Disconnects from a Bluetooth device."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        logger.info(f"Disconnecting Bluetooth device {mac}...")
        ok, out = self._run_cmd(['bluetoothctl', 'disconnect', mac], timeout=15)
        if (ok and not self._failed(out)) or 'successful' in out.lower():
            return True, 'Disconnected successfully'
        return False, self._reason(out)

    def remove(self, mac):
        """Unpairs and removes a Bluetooth device."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        logger.info(f"Removing Bluetooth device {mac}...")
        self._run_cmd(['bluetoothctl', 'disconnect', mac], timeout=5)
        ok, out = self._run_cmd(['bluetoothctl', 'remove', mac], timeout=10)
        if (ok and not self._failed(out)) or 'has been removed' in out.lower():
            return True, 'Device removed successfully'
        return False, self._reason(out)

    def pair_and_connect(self, mac):
        """Performs full pairing, trusting, and connection sequence."""
        mac = normalize_mac(mac)
        if not mac:
            return False, 'Invalid Bluetooth address'
        logger.info(f"Initiating full pair & connect sequence for {mac}...")
        ok, msg = self.pair(mac)
        if not ok:
            return False, f'Pairing failed: {msg}'
        ok, msg = self.connect(mac)
        if ok:
            return True, f'Successfully paired and connected to {mac}'
        return False, f'Paired with {mac}, but connection pending or retry needed ({msg})'

    # ------------------------------------------------------------------ audio routing

    def get_audio_sinks(self):
        """Enumerates all available audio sinks (HDMI, 3.5mm ALSA, USB DAC, Bluetooth)."""
        sinks = []
        default = self.get_default_sink()
        ok, out = self._run_cmd(['pactl', '-f', 'json', 'list', 'sinks'], timeout=6)
        if not ok:
            return sinks
        try:
            for s in json.loads(out):
                props = s.get('properties', {}) or {}
                name = s.get('name', '')
                is_bt = name.startswith('bluez_output') or props.get('device.bus') == 'bluetooth' \
                    or props.get('device.api') == 'bluez5'
                vol = 100
                for ch in (s.get('volume') or {}).values():
                    try:
                        vol = int(str(ch.get('value_percent', '100%')).rstrip('%'))
                    except ValueError:
                        pass
                    break
                sinks.append({
                    'name': name,
                    'description': s.get('description', name),
                    'is_default': name == default,
                    'is_bluetooth': is_bt,
                    'bluetooth_address': (props.get('api.bluez5.address') or '').upper() if is_bt else '',
                    'state': s.get('state', 'UNKNOWN'),
                    'mute': bool(s.get('mute', False)),
                    'volume': vol,
                })
        except Exception as e:
            logger.error(f"Error parsing pactl json sinks: {e}")
        return sinks

    def get_sink_for_device(self, mac, wait_secs=0):
        """Returns the live audio sink of a connected Bluetooth device (waiting for it to appear)."""
        mac = normalize_mac(mac)
        deadline = time.time() + wait_secs
        while True:
            for s in self.get_audio_sinks():
                if s['is_bluetooth'] and s['bluetooth_address'] == mac:
                    return s
            if time.time() >= deadline:
                return None
            time.sleep(0.5)

    def get_default_sink(self):
        """Returns the name of current default audio sink."""
        ok, out = self._run_cmd(['pactl', 'get-default-sink'], timeout=5)
        return out.strip() if ok else ''

    def set_default_sink(self, sink_name):
        """
        Sets the active default audio output sink in PipeWire / PulseAudio.
        Routes all PA announcements, chimes, and playback to the chosen sink.
        """
        sink_name = (sink_name or '').strip()
        if not sink_name:
            return False, 'Sink name cannot be empty'
        logger.info(f"Setting default audio sink to: {sink_name}")
        ok, out = self._run_cmd(['pactl', 'set-default-sink', sink_name], timeout=6)
        return (True, f'Default audio output routed to {sink_name}') if ok \
            else (False, f'Failed to set audio sink: {out}')

    def set_sink_volume(self, sink_name, volume_percent):
        """Sets the volume percentage (0-100) for a given audio sink."""
        vol = max(0, min(100, int(volume_percent)))
        return self._run_cmd(['pactl', 'set-sink-volume', sink_name, f'{vol}%'], timeout=6)


bluetooth_manager = BluetoothManager()
