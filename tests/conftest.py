import os
import tempfile
import pytest
from app import create_app
from app.config import Config
from app.models import db, User

class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SECRET_KEY = 'test-secret-key-12345'
    PRESERVE_CONTEXT_ON_EXCEPTION = False

@pytest.fixture
def app():
    temp_dir = tempfile.mkdtemp()
    test_config = TestConfig()
    test_config.UPLOAD_FOLDER = os.path.join(temp_dir, 'uploads')
    test_config.RECORDINGS_FOLDER = os.path.join(temp_dir, 'recordings')
    test_config.GENERATED_FOLDER = os.path.join(temp_dir, 'generated')
    test_config.VOICES_FOLDER = os.path.join(temp_dir, 'voices')
    test_config.LOG_FOLDER = os.path.join(temp_dir, 'logs')
    test_config.BACKUP_FOLDER = os.path.join(temp_dir, 'backups')
    test_config.DATABASE_FOLDER = os.path.join(temp_dir, 'database')

    os.makedirs(test_config.UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(test_config.RECORDINGS_FOLDER, exist_ok=True)
    os.makedirs(test_config.GENERATED_FOLDER, exist_ok=True)
    os.makedirs(test_config.VOICES_FOLDER, exist_ok=True)

    real_voices = getattr(Config, 'VOICES_FOLDER', os.path.join(Config.BASE_DIR, 'voices'))
    if os.path.isdir(real_voices):
        for item in os.listdir(real_voices):
            if item.endswith(('.onnx', '.onnx.json')):
                src = os.path.join(real_voices, item)
                dst = os.path.join(test_config.VOICES_FOLDER, item)
                if not os.path.exists(dst):
                    try:
                        os.symlink(src, dst)
                    except Exception:
                        pass

    app = create_app(test_config)
    yield app

    with app.app_context():
        db.session.remove()
        db.drop_all()

@pytest.fixture
def client(app):
    return app.test_client()

@pytest.fixture
def auth_client(client, app):
    client.post('/login', data={'username': 'admin', 'password': 'admin123'})
    return client


@pytest.fixture(autouse=True)
def _reset_scheduler_slot_guard():
    """The scheduler engine is a singleton; clear its per-minute slot claim between tests."""
    from app.scheduler.engine import scheduler_engine
    scheduler_engine._slot_minute = None
    scheduler_engine._slot_owner = None
    scheduler_engine._slot_owner_title = None
    scheduler_engine._slot_skipped = set()
    yield
