import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))

def _get_or_create_secret_key():
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key
    
    key_file = os.path.join(BASE_DIR, 'database', 'secret.key')
    if os.path.exists(key_file):
        try:
            with open(key_file, 'r', encoding='utf-8') as f:
                key = f.read().strip()
                if key:
                    return key
        except Exception:
            pass

    new_key = secrets.token_hex(32)
    try:
        os.makedirs(os.path.dirname(key_file), exist_ok=True)
        with open(key_file, 'w', encoding='utf-8') as f:
            f.write(new_key)
    except Exception:
        pass
    return new_key

class Config:
    BASE_DIR = BASE_DIR
    SECRET_KEY = _get_or_create_secret_key()
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or f"sqlite:///{os.path.join(BASE_DIR, 'database', 'trumpa.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'connect_args': {'timeout': 15}
    }

    # Storage Directories
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'audio', 'uploads')
    RECORDINGS_FOLDER = os.path.join(BASE_DIR, 'audio', 'recordings')
    GENERATED_FOLDER = os.path.join(BASE_DIR, 'audio', 'generated')
    NOTIFICATIONS_FOLDER = os.path.join(BASE_DIR, 'audio', 'notifications')
    VOICES_FOLDER = os.path.join(BASE_DIR, 'voices')
    LOG_FOLDER = os.path.join(BASE_DIR, 'logs')
    BACKUP_FOLDER = os.path.join(BASE_DIR, 'backups')
    DATABASE_FOLDER = os.path.join(BASE_DIR, 'database')

    # Notification Chime Defaults
    CHIME_DEFAULT_FILE = 'ring_notification.mp3'

    # Upload Security
    MAX_CONTENT_LENGTH = 100 * 1024 * 1024  # 100MB Max Audio Upload

    # Audio Recording defaults
    DEFAULT_SAMPLE_RATE = 44100
    DEFAULT_CHANNELS = 1
    ALLOWED_EXTENSIONS = {'mp3', 'wav', 'ogg'}

    # Offline Text-to-Speech (TTS) Engine defaults
    TTS_SAMPLE_RATE = 44100          # Output WAV sample rate (Hz)
    TTS_DEFAULT_RATE = 1.0           # Speech speed multiplier
    TTS_MIN_RATE = 0.5
    TTS_MAX_RATE = 2.0
    TTS_DEFAULT_VOLUME = 100         # Percent of engine output level (0-100)
    TTS_MAX_TEXT_LENGTH = 5000       # Max characters per announcement
    TTS_GENERATE_RETRIES = 2         # Retry attempts if synthesis is interrupted
    TTS_TIMEOUT_SECONDS = 120        # Hard timeout per synthesis subprocess
    TTS_PREVIEW_KEEP = 5             # Number of preview files retained on disk
    TTS_ENGINE_PREFERENCE = ('piper', 'edge', 'espeak-ng', 'pico', 'sapi')

    # Session & Security Hardening
    # The Settings page "Session Timeout" puts the screen into standby mode
    # (app/session_timeout.py); it never signs the user out. This only caps how
    # old a session cookie may get.
    PERMANENT_SESSION_LIFETIME = 31 * 24 * 3600
    SESSION_PROTECTION = 'strong'
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    # "Keep me signed in on this device" (ticked by default on the login page):
    # the sign-in survives closing the app for a year, until the user signs out.
    # (Do not enable REMEMBER_COOKIE_REFRESH_EACH_REQUEST: Flask-Login would then
    # keep users signed in even when they untick the box.)
    REMEMBER_COOKIE_DURATION = timedelta(days=365)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = 'Lax'
    WTF_CSRF_TIME_LIMIT = None  # tokens last as long as the login session

