import os
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app

from app.models import db, Setting, Log, TTSAnnouncement
from app.audio.player import audio_player
from app.audio.recorder import audio_recorder
from app.audio.paths import audio_folders
from app import session_timeout
from app.network_info import get_access_urls

settings_bp = Blueprint('settings', __name__)

@settings_bp.route('/settings', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        default_volume = request.form.get('default_volume', '80')
        audio_output = request.form.get('audio_output', 'Default Output')
        audio_input = request.form.get('audio_input', '0')
        timezone = request.form.get('timezone', 'Asia/Manila')

        # Chime / Alert Bell settings
        chime_enabled = 'true' if request.form.get('chime_enabled') in ('on', 'true', '1') else 'false'
        chime_before = 'true' if request.form.get('chime_before') in ('on', 'true', '1') else 'false'
        chime_after = 'true' if request.form.get('chime_after') in ('on', 'true', '1') else 'false'
        chime_file = request.form.get('chime_file', 'ring_notification.mp3').strip() or 'ring_notification.mp3'
        chime_on_manual = 'true' if request.form.get('chime_on_manual') in ('on', 'true', '1') else 'false'

        Setting.set_val('default_volume', default_volume)
        Setting.set_val('audio_output', audio_output)
        Setting.set_val('audio_input', audio_input)
        Setting.set_val('timezone', timezone)
        Setting.set_val('chime_enabled', chime_enabled)
        Setting.set_val('chime_before', chime_before)
        Setting.set_val('chime_after', chime_after)
        Setting.set_val('chime_file', chime_file)
        Setting.set_val('chime_on_manual', chime_on_manual)

        try:
            timeout = int(request.form.get('session_timeout_minutes', session_timeout.timeout_minutes()))
        except (TypeError, ValueError):
            timeout = session_timeout.timeout_minutes()
        if timeout in session_timeout.TIMEOUT_CHOICES:
            Setting.set_val(session_timeout.SETTING_KEY, str(timeout))

        # Apply default volume, output device, and input device immediately
        try:
            audio_player.set_volume(int(default_volume))
            audio_player.set_output_device(audio_output)
            audio_recorder.set_device(int(audio_input) if str(audio_input).isdigit() else str(audio_input))
        except Exception:
            pass

        log = Log(event_type='System', description="Updated system settings, alert chime, audio hardware and session timeout preferences.")
        db.session.add(log)
        db.session.commit()

        flash('System settings updated successfully.', 'success')
        return redirect(url_for('settings.index'))

    settings_dict = {
        'default_volume': Setting.get_val('default_volume', '80'),
        'audio_output': Setting.get_val('audio_output', 'Default Output'),
        'audio_input': Setting.get_val('audio_input', '0'),
        'timezone': Setting.get_val('timezone', 'Asia/Manila'),
        'chime_enabled': Setting.get_val('chime_enabled', 'true'),
        'chime_before': Setting.get_val('chime_before', 'true'),
        'chime_after': Setting.get_val('chime_after', 'true'),
        'chime_file': Setting.get_val('chime_file', 'ring_notification.mp3'),
        'chime_on_manual': Setting.get_val('chime_on_manual', 'false'),
        'session_timeout_minutes': session_timeout.timeout_minutes(),
    }

    input_devices = audio_recorder.get_input_devices()
    output_devices = audio_player.get_output_devices()

    # Discover chime audio files. The 'generated' store also holds ad-hoc TTS
    # test renders left on disk outside the app's normal flow - only offer
    # ones backed by an actual saved TTSAnnouncement as chime candidates.
    valid_generated = {
        t.audio_filename for t in TTSAnnouncement.query.filter(
            TTSAnnouncement.audio_filename.isnot(None)
        ).all()
    }

    chime_options = []
    seen = set()
    for folder_name, f_dir in audio_folders(current_app.config):
        if os.path.isdir(f_dir):
            for f in sorted(os.listdir(f_dir)):
                if f in seen or not f.lower().endswith(('.mp3', '.wav', '.ogg')):
                    continue
                if folder_name == 'generated' and f not in valid_generated:
                    continue
                chime_options.append(f)
                seen.add(f)

    if 'ring_notification.mp3' not in chime_options:
        chime_options.insert(0, 'ring_notification.mp3')

    return render_template(
        'settings.html',
        settings=settings_dict,
        input_devices=input_devices,
        output_devices=output_devices,
        chime_options=chime_options,
        session_timeout_choices=[(m, session_timeout.describe(m)) for m in session_timeout.TIMEOUT_CHOICES],
        access_urls=get_access_urls(_server_port(), current_app.config.get('HTTPS_PORT')),
    )


def _server_port():
    """Port TRUMPA listens on: PORT from the service, else the one this page was opened on."""
    env_port = os.environ.get('PORT')
    if env_port and env_port.isdigit():
        return int(env_port)
    host = request.host or ''
    if ':' in host and host.rsplit(':', 1)[1].isdigit():
        return int(host.rsplit(':', 1)[1])
    return 5000
