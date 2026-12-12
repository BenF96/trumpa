import os
from flask import Flask, redirect, url_for, request, session
from flask_wtf.csrf import CSRFProtect
from flask_login import LoginManager, current_user, user_loaded_from_cookie
from sqlalchemy import event
from sqlalchemy.engine import Engine
from app.config import Config
from app.models import db, User, Setting, Log
from app.scheduler.engine import scheduler_engine

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message = None

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@user_loaded_from_cookie.connect
def _bind_restored_session(sender, user):
    """"Keep me signed in": a sign-in restored from the remember cookie gets the
    same browser fingerprint login_user() records. Without it, strong session
    protection rejects the very next request, logs the user out and deletes the
    remember cookie, so reopening the app always ended at the login page."""
    session['_id'] = login_manager._session_identifier_generator()

@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enables WAL mode and sets busy timeout for SQLite to handle multi-threaded concurrency safely."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=10000;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.close()
    except Exception:
        cursor.close()

def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.jinja_env.auto_reload = True
    from app.dates import nice_date, nice_datetime, nice_time
    app.jinja_env.filters['nice_time'] = nice_time
    from app.dates import nice_duration
    app.jinja_env.filters['nice_duration'] = nice_duration
    from app.dates import nice_log
    app.jinja_env.filters['nice_log'] = nice_log
    app.jinja_env.filters['nice_date'] = nice_date
    app.jinja_env.filters['nice_datetime'] = nice_datetime
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0


    @app.after_request
    def add_headers(response):
        response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        return response

    # Ensure system directories exist
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    os.makedirs(app.config['RECORDINGS_FOLDER'], exist_ok=True)
    os.makedirs(app.config['GENERATED_FOLDER'], exist_ok=True)
    os.makedirs(app.config.get('NOTIFICATIONS_FOLDER', os.path.join(app.config['BASE_DIR'], 'audio', 'notifications')), exist_ok=True)
    os.makedirs(app.config['VOICES_FOLDER'], exist_ok=True)
    os.makedirs(app.config['LOG_FOLDER'], exist_ok=True)
    os.makedirs(app.config['BACKUP_FOLDER'], exist_ok=True)
    os.makedirs(app.config['DATABASE_FOLDER'], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    @app.before_request
    def require_login():
        if request.endpoint is None:
            return None
        if request.endpoint == 'static' or request.endpoint == 'auth.login' or request.path == '/api/health':
            return None
        if not current_user.is_authenticated:
            if request.path.startswith('/api/'):
                from flask import jsonify
                return jsonify({'error': 'Authentication required'}), 401
            return redirect(url_for('auth.login', next=request.path))
        return None

    # Idle standby timeout setting (exposed to templates)
    from app import session_timeout
    session_timeout.init_app(app)

    from app.version import __version__
    app.config['TRUMPA_VERSION'] = __version__

    @app.context_processor
    def inject_version():
        # HTTPS_PORT is set by run.py only when the HTTPS listener really started
        return {'trumpa_version': __version__, 'trumpa_https_port': app.config.get('HTTPS_PORT')}

    # Register Blueprints
    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.announcements import announcements_bp
    from app.routes.audio import audio_bp
    from app.routes.tts import tts_bp
    from app.routes.schedules import schedules_bp
    from app.routes.queue import queue_bp
    from app.routes.logs import logs_bp
    from app.routes.settings import settings_bp
    from app.routes.bluetooth import bluetooth_bp
    from app.routes.sequences import sequences_bp
    from app.routes.api import api_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(announcements_bp)
    app.register_blueprint(audio_bp)
    app.register_blueprint(tts_bp)
    app.register_blueprint(sequences_bp)
    app.register_blueprint(schedules_bp)
    app.register_blueprint(queue_bp)
    app.register_blueprint(logs_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(bluetooth_bp)
    app.register_blueprint(api_bp)
    csrf.exempt(api_bp)

    with app.app_context():
        db.create_all()

        # Seed default Admin user if none exists
        if User.query.count() == 0:
            admin = User(username='admin', role='Admin')
            admin.set_password('admin123')
            db.session.add(admin)

            log = Log(event_type='System', description="TRUMPA initialized database and seeded default admin user.")
            db.session.add(log)
            db.session.commit()

        # Seed default system settings
        default_settings = {
            'default_volume': '80',
            'recording_quality': 'High',
            'audio_output': 'Default Output',
            'audio_input': '0',
            'timezone': 'Asia/Manila',
            'chime_enabled': 'true',
            'chime_before': 'true',
            'chime_after': 'true',
            'chime_file': 'ring_notification.mp3',
            'chime_on_manual': 'false'
        }
        for k, v in default_settings.items():
            if not Setting.query.filter_by(setting_name=k).first():
                db.session.add(Setting(setting_name=k, setting_value=v))
        db.session.commit()

        # Apply hardware audio output and volume settings immediately on startup
        try:
            from app.audio.player import audio_player
            saved_output = Setting.get_val('audio_output', 'Default Output')
            saved_vol = Setting.get_val('default_volume', '80')
            audio_player.set_volume(int(saved_vol))
            audio_player.set_output_device(saved_output)
        except Exception as e:
            app.logger.warning(f"Could not apply startup audio hardware settings: {e}")

        # Reconcile the Voice Recordings library with disk: registers any take whose
        # DB write failed or was interrupted (e.g. a prior crash mid-save) so it still
        # shows up in the library instead of sitting as an orphaned file forever.
        try:
            from app.audio.paths import sync_recordings_with_disk
            synced = sync_recordings_with_disk()
            if synced:
                app.logger.info(f"Voice Recordings library: registered {synced} recording(s) found on disk but missing from the database.")
        except Exception as e:
            app.logger.warning(f"Could not sync voice recordings library on startup: {e}")

    # Initialize Scheduler Engine
    scheduler_engine.init_app(app)
    scheduler_engine.start()

    return app
