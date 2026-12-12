import os
import time
import logging
from datetime import datetime, timedelta
import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from app.models import db, Schedule, Announcement, Log, Setting, TTSAnnouncement, AnnouncementSequence, \
    item_duration, play_seconds
from app.audio.player import audio_player
from app.audio.paths import resolve_audio_path
from app.sequences import sequence_runner
from app.dates import nice_date, nice_time

logger = logging.getLogger(__name__)

class SchedulerEngine:
    """
    APScheduler background engine for TRUMPA.
    Runs periodic checks against SQLite schedule rules to execute automatic public announcements.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(SchedulerEngine, cls).__new__(cls)
            cls._instance.scheduler = BackgroundScheduler(daemon=True)
            cls._instance.is_running = False
            cls._instance._slot_owner = None
            cls._instance._slot_owner_title = None
            cls._instance._busy_until = None
            cls._instance._slot_skipped = set()
        return cls._instance

    def _claim_slot(self, now, key, title, duration):
        """
        Only one schedule may play at a time. The first item to fire holds the
        speakers for its length (plus chimes); any other item due while it is
        still playing (a clash saved before clash checks existed) is skipped and
        logged once instead of playing over it.
        """
        now = now.replace(tzinfo=None)
        if self._busy_until is None or now >= self._busy_until:
            self._slot_owner, self._slot_owner_title = key, title
            self._busy_until = now + timedelta(seconds=play_seconds(duration))
            self._slot_skipped = set()
            return True
        if self._slot_owner == key:
            return True
        due = now.strftime('%Y-%m-%d %H:%M')
        if (key, due) not in self._slot_skipped:
            self._slot_skipped.add((key, due))
            msg = (f"Schedule Skipped - '{title}' was due at {due} but '{self._slot_owner_title}' "
                   f"is still playing (until about {self._busy_until.strftime('%H:%M:%S')}). "
                   f"Move one of them to a different time.")
            logger.warning(msg)
            db.session.add(Log(event_type='Error', description=msg))
            db.session.commit()
        return False

    def init_app(self, app):
        self.app = app

        # Schedule job loop every 10 seconds
        self.scheduler.add_job(
            func=self.check_and_trigger_schedules,
            trigger='interval',
            seconds=10,
            id='trumpa_schedule_checker',
            replace_existing=True
        )

    def start(self):
        if not self.is_running:
            self.scheduler.start()
            self.is_running = True
            logger.info("APScheduler Engine started successfully.")
            self.recover_missed_schedules()

    def shutdown(self):
        if self.is_running:
            self.scheduler.shutdown(wait=False)
            self.is_running = False
            logger.info("APScheduler Engine shut down.")

    def check_and_trigger_schedules(self):
        """Checks database for any schedules matching current time in configured timezone."""
        if not hasattr(self, 'app'):
            return

        try:
            with self.app.app_context():
                tz_setting = Setting.get_val('timezone', 'Asia/Manila')
                try:
                    tz = pytz.timezone(tz_setting)
                    now = datetime.now(tz)
                except Exception:
                    now = datetime.now()

                current_date_str = now.strftime('%Y-%m-%d') # YYYY-MM-DD
                current_time_str = now.strftime('%H:%M')    # HH:MM
                current_weekday = now.strftime('%A')        # Monday, Tuesday...

                active_schedules = Schedule.query.filter_by(enabled=True).all()

                for sched in active_schedules:
                    if not sched.announcement or not sched.announcement.audio_file:
                        continue

                    # Avoid duplicate trigger within the same minute
                    if sched.last_played:
                        # Make last_played tz naive or localized for comparison
                        last_p = sched.last_played
                        now_naive = now.replace(tzinfo=None)
                        if (now_naive - last_p) < timedelta(seconds=55):
                            continue

                    should_trigger = False

                    if sched.repeat_type == 'Once':
                        date_matches = (not sched.schedule_date) or (sched.schedule_date == current_date_str)
                        if date_matches and sched.schedule_time[:5] == current_time_str:
                            should_trigger = True
                            sched.enabled = False # Auto disable one-time schedule after triggering

                    elif sched.repeat_type == 'Daily':
                        if sched.schedule_time[:5] == current_time_str:
                            should_trigger = True

                    elif sched.repeat_type == 'Weekly':
                        # schedule_date stores the weekday name, e.g. 'Monday'
                        if sched.schedule_date == current_weekday and sched.schedule_time[:5] == current_time_str:
                            should_trigger = True

                    elif sched.repeat_type == 'Monthly':
                        current_day_of_month = str(int(now.strftime('%d')))
                        if (sched.schedule_date == current_day_of_month or sched.schedule_date == now.strftime('%d')) and sched.schedule_time[:5] == current_time_str:
                            should_trigger = True

                    elif sched.repeat_type == 'Specific Date':
                        date_matches = (not sched.schedule_date) or (sched.schedule_date == current_date_str)
                        if date_matches and sched.schedule_time[:5] == current_time_str:
                            should_trigger = True

                    if should_trigger:
                        title = sched.announcement.title
                        if self._claim_slot(now, f"ann_{sched.id}", title, item_duration(sched)):
                            self.execute_announcement(sched)

                self.check_tts_schedules(now)
                self.check_sequence_schedules(now)
        except Exception as e:
            logger.error(f"Error in schedule check loop: {e}", exc_info=True)

    def check_sequence_schedules(self, now):
        """
        Triggers announcement sequences whose schedule matches the current minute.
        """
        current_date_str = now.strftime('%Y-%m-%d')
        current_time_str = now.strftime('%H:%M')
        current_weekday = now.strftime('%A')
        current_day_of_month = str(int(now.strftime('%d')))

        scheduled = AnnouncementSequence.query.filter_by(
            status=AnnouncementSequence.STATUS_SCHEDULED
        ).all()

        for seq in scheduled:
            if not seq.schedule_time or not seq.items:
                continue

            if seq.schedule_time[:5] != current_time_str:
                continue

            # Guard against duplicate triggers within the same minute
            if seq.last_played:
                if (now.replace(tzinfo=None) - seq.last_played) < timedelta(seconds=55):
                    continue

            should_trigger = False

            if seq.repeat_type in ('Once', 'None'):
                if (not seq.schedule_date) or seq.schedule_date == current_date_str:
                    should_trigger = True
            elif seq.repeat_type == 'Daily':
                should_trigger = True
            elif seq.repeat_type == 'Weekly':
                should_trigger = seq.schedule_date == current_weekday
            elif seq.repeat_type == 'Monthly':
                should_trigger = seq.schedule_date == current_day_of_month

            if should_trigger and not self._claim_slot(now, f"seq_{seq.id}", seq.name, item_duration(seq)):
                continue

            if should_trigger:
                logger.info(f"Triggering scheduled Announcement Sequence '{seq.name}' (ID: {seq.id})")
                audio_player.trigger_scheduled_popup(seq.name, 'Sequence', f'seq_{seq.id}')
                sequence_runner.play_sequence(seq.id, self.app)

                seq.last_played = datetime.now()
                if seq.repeat_type in ('Once', 'None'):
                    seq.status = AnnouncementSequence.STATUS_DRAFT
                    seq.repeat_type = 'None'
                    seq.schedule_date = None
                    seq.schedule_time = None

                db.session.add(Log(
                    event_type='Schedule',
                    description=f"Schedule Executed - Announcement Sequence '{seq.name}' played automatically."
                ))
                db.session.commit()

    def check_tts_schedules(self, now):
        """
        Triggers text-to-speech announcements whose schedule matches the current
        minute. Schedule rules live on the tts_announcements row itself, so a
        generated announcement plays automatically without a Schedule entry.
        """
        current_date_str = now.strftime('%Y-%m-%d')
        current_time_str = now.strftime('%H:%M')
        current_weekday = now.strftime('%A')
        current_day_of_month = str(int(now.strftime('%d')))

        scheduled = TTSAnnouncement.query.filter_by(
            status=TTSAnnouncement.STATUS_SCHEDULED
        ).all()

        for tts in scheduled:
            if not tts.audio_filename or not tts.schedule_time:
                continue

            if tts.schedule_time[:5] != current_time_str:
                continue

            # Avoid re-triggering the same announcement within the same minute
            if tts.last_played:
                if (now.replace(tzinfo=None) - tts.last_played) < timedelta(seconds=55):
                    continue

            should_trigger = False

            if tts.repeat_type == 'Once':
                if (not tts.schedule_date) or tts.schedule_date == current_date_str:
                    should_trigger = True
            elif tts.repeat_type == 'Daily':
                should_trigger = True
            elif tts.repeat_type == 'Weekly':
                should_trigger = tts.schedule_date == current_weekday
            elif tts.repeat_type == 'Monthly':
                should_trigger = tts.schedule_date == current_day_of_month

            if should_trigger and self._claim_slot(now, f"tts_{tts.id}", tts.title, item_duration(tts)):
                self.execute_tts_announcement(tts, revert_after_play=(tts.repeat_type == 'Once'))

    def execute_tts_announcement(self, tts, revert_after_play=False):
        """Plays a generated text-to-speech announcement on the PA hardware with optional chimes."""
        file_path = resolve_audio_path(tts.audio_filename, self.app.config)

        if not os.path.exists(file_path):
            logger.error(
                f"Generated audio missing for TTS announcement '{tts.title}': {file_path}"
            )
            db.session.add(Log(
                event_type='Error',
                description=(
                    f"Schedule Executed - failed for '{tts.title}': generated audio file "
                    f"'{tts.audio_filename}' is missing from disk."
                )
            ))
            db.session.commit()
            return

        logger.info(f"Triggering scheduled TTS announcement '{tts.title}' (ID: {tts.id})")

        chime_enabled = Setting.get_val('chime_enabled', 'true').lower() == 'true'
        chime_before = Setting.get_val('chime_before', 'true').lower() == 'true'
        chime_after = Setting.get_val('chime_after', 'true').lower() == 'true'
        chime_file = Setting.get_val('chime_file', 'ring_notification.mp3')

        audio_player.trigger_scheduled_popup(tts.title, 'Text-to-Speech', f'tts{tts.id}')
        if chime_enabled and (chime_before or chime_after):
            audio_player.play_with_chimes(
                file_path=file_path,
                title=tts.title,
                announcement_id=tts.linked_announcement_id,
                before=chime_before,
                after=chime_after,
                chime_file=chime_file,
                config=self.app.config
            )
        else:
            audio_player.play(file_path, tts.title, tts.linked_announcement_id)

        # Captured before the one-time schedule is cleared below.
        repeat_label = tts.repeat_type or 'Once'
        time_label = tts.schedule_time or ''

        tts.last_played = datetime.now()

        # A one-time announcement returns to the generated state once it has run.
        if revert_after_play:
            tts.status = TTSAnnouncement.STATUS_GENERATED
            tts.repeat_type = None
            tts.schedule_date = None
            tts.schedule_time = None

        db.session.add(Log(
            event_type='Schedule',
            description=(
                f"Schedule Executed - text-to-speech announcement '{tts.title}' played "
                f"automatically ({repeat_label} at {time_label})."
            )
        ))
        db.session.commit()

    def execute_announcement(self, schedule_obj):
        """Triggers audio playback for given schedule with optional notification chimes."""
        ann = schedule_obj.announcement
        # Searches uploads, recordings, notifications, and TTS-generated audio.
        file_path = resolve_audio_path(ann.audio_file, self.app.config)

        logger.info(f"Triggering scheduled announcement '{ann.title}' (ID: {ann.id})")

        chime_enabled = Setting.get_val('chime_enabled', 'true').lower() == 'true'
        chime_before = Setting.get_val('chime_before', 'true').lower() == 'true'
        chime_after = Setting.get_val('chime_after', 'true').lower() == 'true'
        chime_file = Setting.get_val('chime_file', 'ring_notification.mp3')

        # Play audio immediately as active track (with intro & outro notification chimes)
        audio_player.trigger_scheduled_popup(ann.title, ann.category, schedule_obj.id)
        if chime_enabled and (chime_before or chime_after):
            audio_player.play_with_chimes(
                file_path=file_path,
                title=ann.title,
                announcement_id=ann.id,
                before=chime_before,
                after=chime_after,
                chime_file=chime_file,
                config=self.app.config
            )
        else:
            audio_player.play(file_path, ann.title, ann.id)

        # Update last_played timestamp
        schedule_obj.last_played = datetime.now()

        # Log event
        log_entry = Log(
            event_type='Schedule',
            description=f"Scheduled announcement '{ann.title}' triggered automatically ({schedule_obj.repeat_type} - {nice_time(schedule_obj.schedule_time)})."
        )
        db.session.add(log_entry)
        db.session.commit()

    def recover_missed_schedules(self):
        """Logs system recovery and checks for active playback schedules on restart."""
        try:
            with self.app.app_context():
                active_count = Schedule.query.filter_by(enabled=True).count()
                log_entry = Log(
                    event_type='System',
                    description=f"Scheduler service initialized with {active_count} active schedules."
                )
                db.session.add(log_entry)
                db.session.commit()
        except Exception as e:
            logger.error(f"Error recovering missed schedules: {e}")

scheduler_engine = SchedulerEngine()
