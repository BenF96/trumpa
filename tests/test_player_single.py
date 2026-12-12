"""Only one sound plays at a time on the device."""
import signal
import subprocess
import sys
import time

import pytest

from app.audio.player import audio_player


class FakeProc:
    def __init__(self, hang=False):
        self.calls = []
        self.hang = hang
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def terminate(self):
        self.calls.append('terminate')

    def send_signal(self, sig):
        self.calls.append(('signal', sig))

    def wait(self, timeout=None):
        self.calls.append('wait')
        if self.hang and 'kill' not in self.calls:
            raise subprocess.TimeoutExpired('paplay', timeout)
        self.done = True
        return 0

    def kill(self):
        self.calls.append('kill')


def test_stop_wakes_a_paused_player_so_it_really_ends():
    proc = FakeProc()
    audio_player.cli_process = proc
    audio_player._stop_cli_process()
    assert proc.calls[0] == 'terminate'
    if hasattr(signal, 'SIGCONT'):
        assert ('signal', signal.SIGCONT) in proc.calls
    assert 'wait' in proc.calls
    assert audio_player.cli_process is None


def test_stop_kills_a_player_that_ignores_terminate():
    proc = FakeProc(hang=True)
    audio_player.cli_process = proc
    audio_player._stop_cli_process()
    assert 'kill' in proc.calls
    assert audio_player.cli_process is None


def test_new_play_ends_the_previous_sound(tmp_path, monkeypatch):
    old = FakeProc()
    audio_player.cli_process = old
    f = tmp_path / 'b.wav'
    f.write_bytes(b'RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00')
    audio_player.play(str(f), 'second')
    assert 'terminate' in old.calls and old.done
    audio_player.stop()


@pytest.mark.skipif(not hasattr(signal, 'SIGSTOP'), reason='needs POSIX signals')
def test_paused_real_process_is_ended():
    proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    proc.send_signal(signal.SIGSTOP)           # what pause() does
    audio_player.cli_process = proc
    started = time.time()
    audio_player._stop_cli_process()
    assert proc.poll() is not None
    assert time.time() - started < 3
