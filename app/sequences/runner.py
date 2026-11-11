import os
import time
import threading
import logging
from datetime import datetime

from app.models import db, AnnouncementSequence, AnnouncementSequenceItem, Log
from app.audio.player import audio_player
from app.audio.paths import resolve_audio_path

logger = logging.getLogger(__name__)


class SequenceRunnerManager:
    """
    Multi-item Sequence Execution Manager for TRUMPA.
    Runs ordered combinations of Text-to-Speech and audio files continuously.
    Handles item-level delays, skips missing files or failed TTS renders, and
    provides thread-safe control (play, pause, resume, stop, skip).
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(SequenceRunnerManager, cls).__new__(cls)
                cls._instance._init_runner()
            return cls._instance

    def _init_runner(self):
        self.lock = threading.Lock()
        self.worker_thread = None
        self.stop_requested = threading.Event()
        self.skip_requested = threading.Event()

        self.is_running = False
        self.is_paused = False
        self.current_sequence_id = None
        self.current_sequence_name = None
        self.current_item_index = 0
        self.total_items = 0
        self.current_item_type = None
        self.current_item_label = None

    def get_status(self):
        with self.lock:
            player_status = audio_player.get_status()
            return {
                'is_running': self.is_running,
                'is_paused': self.is_paused or (player_status.get('status') == 'paused'),
                'current_sequence_id': self.current_sequence_id,
                'current_sequence_name': self.current_sequence_name,
                'current_item_index': self.current_item_index,
                'total_items': self.total_items,
                'current_item_type': self.current_item_type,
                'current_item_label': self.current_item_label,
                'player_status': player_status
            }

    def play_sequence(self, sequence_id, app):
        """Starts executing sequence_id in a background thread."""
        with self.lock:
            if self.is_running:
                self.stop_internal()

            self.stop_requested.clear()
            self.skip_requested.clear()
            self.is_running = True
            self.is_paused = False
            self.current_sequence_id = sequence_id

            self.worker_thread = threading.Thread(
                target=self._run_sequence_thread,
                args=(sequence_id, app),
                daemon=True
            )
            self.worker_thread.start()
            return True, f"Started execution of announcement sequence #{sequence_id}."

    def pause(self):
        with self.lock:
            if not self.is_running:
                return False, "No active sequence playing."
            self.is_paused = True
            audio_player.pause()
            return True, "Sequence playback paused."

    def resume(self):
        with self.lock:
            if not self.is_running:
                return False, "No active sequence to resume."
            self.is_paused = False
            audio_player.resume()
            return True, "Sequence playback resumed."

    def stop(self):
        with self.lock:
            return self.stop_internal()

    def stop_internal(self):
        if not self.is_running:
            return False, "No sequence running."

        self.stop_requested.set()
        self.skip_requested.set()
        audio_player.stop()

        self.is_running = False
        self.is_paused = False
        self.current_sequence_id = None
        self.current_sequence_name = None
        self.current_item_index = 0
        self.total_items = 0
        self.current_item_type = None
        self.current_item_label = None

        return True, "Sequence execution stopped."

    def skip_item(self):
        with self.lock:
            if not self.is_running:
                return False, "No active sequence running."
            self.skip_requested.set()
            audio_player.stop()
            return True, "Skipping current item."

    def _run_sequence_thread(self, sequence_id, app):
        with app.app_context():
            sequence = db.session.get(AnnouncementSequence, sequence_id)
            if not sequence or not sequence.items:
                logger.error(f"Sequence #{sequence_id} not found or empty.")
                with self.lock:
                    self.is_running = False
                return

            seq_name = sequence.name
            items = [
                {
                    'id': item.id,
                    'item_order': item.item_order,
                    'item_type': item.item_type,
                    'tts_text': item.tts_text,
                    'tts_voice_model': item.tts_voice_model,
                    'tts_gender': item.tts_gender,
                    'tts_speech_rate': item.tts_speech_rate,
                    'tts_volume': item.tts_volume,
                    'audio_file': item.audio_file,
                    'delay_after': item.delay_after,
                }
                for item in sequence.items
            ]
            total = len(items)

            with self.lock:
                self.current_sequence_name = seq_name
                self.total_items = total

            db.session.add(Log(
                event_type='Playback',
                description=f"Announcement Sequence Started - '{seq_name}' ({total} items)."
            ))
            db.session.commit()

            # Chime configuration
            from app.models import Setting
            chime_enabled = Setting.get_val('chime_enabled', 'true').lower() == 'true'
            chime_before = Setting.get_val('chime_before', 'true').lower() == 'true'
            chime_after = Setting.get_val('chime_after', 'true').lower() == 'true'
            chime_file = Setting.get_val('chime_file', 'ring_notification.mp3')
            chime_path = resolve_audio_path(chime_file, app.config)
            has_chime = bool(chime_path and os.path.exists(chime_path))

            # 1. Play intro notification chime before sequence items
            if chime_enabled and chime_before and has_chime and not self.stop_requested.is_set():
                with self.lock:
                    self.current_item_type = 'Chime'
                    self.current_item_label = '🔔 Notification Chime (Intro)'

                logger.info(f"Playing sequence intro chime: {chime_path}")
                audio_player.play(chime_path, title=f"🔔 Chime - {seq_name}", announcement_id=sequence_id)

                while not self.stop_requested.is_set() and not self.skip_requested.is_set():
                    st = audio_player.get_status()
                    if st.get('status') == 'stopped':
                        break
                    time.sleep(0.15)

                if self.skip_requested.is_set():
                    self.skip_requested.clear()
                time.sleep(0.2)

            completed_count = 0

            for idx, item in enumerate(items, start=1):
                if self.stop_requested.is_set():
                    logger.info("Sequence runner received stop signal.")
                    break

                self.skip_requested.clear()
                item_type = item['item_type']
                item_label = f"Item {idx}/{total}: {item_type}"
                if item_type == AnnouncementSequenceItem.TYPE_TTS:
                    item_label += f" ({item['tts_text'][:30] if item.get('tts_text') else ''}...)"
                else:
                    item_label += f" ({item.get('audio_file') or ''})"

                with self.lock:
                    self.current_item_index = idx
                    self.current_item_type = item_type
                    self.current_item_label = item_label

                audio_path = None

                # 1. Resolve / Synthesise item audio
                if item_type == AnnouncementSequenceItem.TYPE_TTS:
                    try:
                        from app.tts import generate_speech, voice_registry, build_output_filename
                        voices_dir = app.config['VOICES_FOLDER']
                        output_dir = app.config['GENERATED_FOLDER']

                        text = (item.get('tts_text') or '').strip()
                        if not text:
                            raise ValueError("TTS text is empty.")

                        voice, warning = voice_registry.resolve(item.get('tts_voice_model'), item.get('tts_gender'), voices_dir)
                        if voice is None:
                            raise ValueError("No offline voice available.")

                        filename = build_output_filename(f"seq_{sequence_id}_item_{idx}", output_dir)
                        out_path = os.path.join(output_dir, filename)

                        generate_speech(
                            text,
                            out_path,
                            voice=voice,
                            rate=item.get('tts_speech_rate') or 1.0,
                            volume=item.get('tts_volume') or 100,
                            sample_rate=app.config['TTS_SAMPLE_RATE'],
                            engine_preference=app.config['TTS_ENGINE_PREFERENCE'],
                            retries=app.config['TTS_GENERATE_RETRIES'],
                            timeout=app.config['TTS_TIMEOUT_SECONDS'],
                            max_text_length=app.config['TTS_MAX_TEXT_LENGTH']
                        )
                        audio_path = out_path
                    except Exception as e:
                        logger.error(f"Sequence '{seq_name}' TTS generation failed for item #{idx}: {e}")
                        db.session.add(Log(
                            event_type='Error',
                            description=f"Sequence '{seq_name}' - skipped item #{idx} (TTS failure): {e}"
                        ))
                        db.session.commit()
                        continue

                elif item_type == AnnouncementSequenceItem.TYPE_AUDIO:
                    audio_file = item.get('audio_file')
                    if not audio_file:
                        logger.error(f"Sequence '{seq_name}' item #{idx} has no audio file specified.")
                        db.session.add(Log(
                            event_type='Error',
                            description=f"Sequence '{seq_name}' - skipped item #{idx}: no audio file specified."
                        ))
                        db.session.commit()
                        continue

                    audio_path = resolve_audio_path(audio_file, app.config)
                    if not os.path.exists(audio_path):
                        logger.error(f"Sequence '{seq_name}' item #{idx} file missing: {audio_path}")
                        db.session.add(Log(
                            event_type='Error',
                            description=f"Sequence '{seq_name}' - skipped item #{idx}: audio file '{audio_file}' missing from disk."
                        ))
                        db.session.commit()
                        continue

                if not audio_path or self.stop_requested.is_set():
                    continue

                # 2. Trigger audio playback
                success, msg = audio_player.play(
                    audio_path,
                    title=f"{seq_name} ({idx}/{total})",
                    announcement_id=sequence.id
                )

                if not success:
                    logger.error(f"Failed to play item #{idx} in sequence '{seq_name}': {msg}")
                    db.session.add(Log(
                        event_type='Error',
                        description=f"Sequence '{seq_name}' - item #{idx} playback failed: {msg}"
                    ))
                    db.session.commit()
                    continue

                # 3. Wait for current item to finish playback (or skip/stop)
                while not self.stop_requested.is_set() and not self.skip_requested.is_set():
                    st = audio_player.get_status()
                    if st.get('status') == 'stopped':
                        break
                    time.sleep(0.15)

                if self.stop_requested.is_set():
                    break

                if self.skip_requested.is_set():
                    logger.info(f"Skipped item #{idx} in sequence '{seq_name}'.")
                    self.skip_requested.clear()
                else:
                    completed_count += 1

                # 4. Apply delay_after buffer if specified
                delay = item.get('delay_after', 0) or 0
                if delay > 0 and not self.stop_requested.is_set():
                    logger.info(f"Waiting delay_after {delay}s for item #{idx}.")
                    delay_start = time.time()
                    while (time.time() - delay_start) < delay:
                        if self.stop_requested.is_set() or self.skip_requested.is_set():
                            break
                        time.sleep(0.1)

            # Play outro notification chime after sequence items finish
            if chime_enabled and chime_after and has_chime and not self.stop_requested.is_set():
                with self.lock:
                    self.current_item_type = 'Chime'
                    self.current_item_label = '🔔 Notification Chime (Outro)'

                logger.info(f"Playing sequence outro chime: {chime_path}")
                audio_player.play(chime_path, title=f"🔔 Chime - {seq_name}", announcement_id=sequence_id)

                while not self.stop_requested.is_set() and not self.skip_requested.is_set():
                    st = audio_player.get_status()
                    if st.get('status') == 'stopped':
                        break
                    time.sleep(0.15)

                if self.skip_requested.is_set():
                    self.skip_requested.clear()

            # Update sequence last_played timestamp
            try:
                seq_obj = db.session.get(AnnouncementSequence, sequence_id)
                if seq_obj:
                    seq_obj.last_played = datetime.now()
                db.session.add(Log(
                    event_type='Playback',
                    description=f"Announcement Sequence Played - '{seq_name}' finished ({completed_count}/{total} items executed)."
                ))
                db.session.commit()
            except Exception as db_err:
                logger.warning(f"Could not record completion log for sequence #{sequence_id}: {db_err}")

            with self.lock:
                self.is_running = False
                self.is_paused = False
                self.current_sequence_id = None
                self.current_sequence_name = None
                self.current_item_index = 0
                self.total_items = 0
                self.current_item_type = None
                self.current_item_label = None


sequence_runner = SequenceRunnerManager()
