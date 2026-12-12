"""
Physical screen power for the Pi's own display.

Used by the idle standby (Settings > Session Timeout): when the kiosk browser
on the Pi goes idle, the screen is powered off; a tap powers it back on.
Wayland (labwc, Raspberry Pi OS / Debian trixie) uses wlopm; X11 falls back to
xset DPMS. On machines without either tool this does nothing.
"""
import logging
import os
import shutil
import subprocess

logger = logging.getLogger(__name__)

LOCAL_ADDRESSES = ('127.0.0.1', '::1', '::ffff:127.0.0.1')


def is_local_request(remote_addr):
    """Only the browser running on the Pi itself may switch the Pi's screen."""
    return remote_addr in LOCAL_ADDRESSES


def _session_env():
    env = dict(os.environ)
    uid = os.getuid() if hasattr(os, 'getuid') else None
    if uid is not None:
        env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{uid}')
    runtime = env.get('XDG_RUNTIME_DIR', '')
    if 'WAYLAND_DISPLAY' not in env and runtime and os.path.exists(os.path.join(runtime, 'wayland-0')):
        env['WAYLAND_DISPLAY'] = 'wayland-0'
    env.setdefault('DISPLAY', ':0')
    return env


def set_display_power(on):
    """Turns every connected screen on or off. Returns True if a command succeeded."""
    env = _session_env()
    commands = []
    if shutil.which('wlopm') and env.get('WAYLAND_DISPLAY'):
        commands.append(['wlopm', '--on' if on else '--off', '*'])
    if shutil.which('xset'):
        commands.append(['xset', 'dpms', 'force', 'on' if on else 'off'])

    for cmd in commands:
        try:
            res = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, timeout=5)
            if res.returncode == 0:
                return True
            logger.debug('Display power command %s failed: %s', cmd[0], res.stderr.strip())
        except (OSError, subprocess.TimeoutExpired) as e:
            logger.debug('Display power command %s failed: %s', cmd[0], e)
    return False
