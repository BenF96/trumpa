import os
import logging

from flask import current_app

logger = logging.getLogger(__name__)

# Logical folder name -> Flask config key holding its absolute path.
AUDIO_FOLDER_KEYS = (
    ('uploads', 'UPLOAD_FOLDER'),
    ('recordings', 'RECORDINGS_FOLDER'),
    ('generated', 'GENERATED_FOLDER'),
    ('notifications', 'NOTIFICATIONS_FOLDER'),
)


def _config(config=None):
    return config if config is not None else current_app.config


def audio_folders(config=None):
    """Returns [(logical_name, absolute_path)] for every TRUMPA audio store."""
    cfg = _config(config)
    folders = []
    for name, key in AUDIO_FOLDER_KEYS:
        path = cfg.get(key)
        if path:
            folders.append((name, path))
    return folders


def folder_path(folder_name, config=None):
    """Maps a logical folder name to its absolute path, or None if unknown."""
    for name, path in audio_folders(config):
        if name == folder_name:
            return path
    return None


def resolve_audio_path(filename, config=None):
    """
    Resolves a bare audio filename to an absolute path by searching every audio
    store (uploads, recordings, generated).

    Falls back to the uploads path when the file exists nowhere, so callers can
    still report a meaningful "file not found" against a concrete location.
    """
    if not filename:
        return ''

    cfg = _config(config)
    name = os.path.basename(filename)

    for _, folder in audio_folders(cfg):
        candidate = os.path.join(folder, name)
        if os.path.exists(candidate):
            return candidate

    # Previews from Text-to-Speech and the sequence builder (played on the PA by the grey player)
    if cfg.get('GENERATED_FOLDER'):
        candidate = os.path.join(cfg['GENERATED_FOLDER'], 'previews', name)
        if os.path.exists(candidate):
            return candidate

    return os.path.join(cfg['UPLOAD_FOLDER'], name)


def locate_audio_folder(filename, config=None):
    """Returns the logical folder name containing the file, or None."""
    if not filename:
        return None

    name = os.path.basename(filename)
    for folder_name, folder in audio_folders(config):
        if os.path.exists(os.path.join(folder, name)):
            return folder_name
    return None


def sync_recordings_with_disk():
    """
    Registers any voice recording file sitting in RECORDINGS_FOLDER that is not
    yet tracked in the Recording library table (e.g. a take whose live DB write
    failed or was interrupted). Safe to call repeatedly - only inserts what is
    missing. Returns the number of recordings newly registered.
    """
    from app.models import db, Recording
    from app.audio.processor import audio_processor

    rec_dir = current_app.config['RECORDINGS_FOLDER']
    if not os.path.isdir(rec_dir):
        return 0

    try:
        existing_filenames = {r.filename for r in Recording.query.all()}
        added = 0
        for fname in os.listdir(rec_dir):
            if fname.lower().endswith(('.wav', '.mp3', '.ogg')) and fname not in existing_filenames:
                fpath = os.path.join(rec_dir, fname)
                dur = audio_processor.get_duration(fpath)
                db.session.add(Recording(filename=fname, duration=round(dur, 1) if dur > 0 else 0.0))
                added += 1

        if added:
            db.session.commit()
        return added
    except Exception as e:
        logger.warning(f"Error syncing recordings with disk: {e}")
        db.session.rollback()
        return 0
