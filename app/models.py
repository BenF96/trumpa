import os
from datetime import datetime, timedelta
from app.dates import nice_date, nice_datetime, nice_time
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(32), default='Admin', nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)

    def __init__(self, username=None, role='Admin', **kwargs):
        super().__init__(**kwargs)
        if username:
            self.username = username
        self.role = role

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f'<User {self.username}>'


class Announcement(db.Model):
    __tablename__ = 'announcements'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, nullable=True)
    audio_file = db.Column(db.String(256), nullable=False)
    duration = db.Column(db.Float, default=0.0)
    category = db.Column(db.String(64), default='General', nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    schedules = db.relationship('Schedule', backref='announcement', cascade='all, delete-orphan', lazy=True)

    def __init__(self, title=None, description=None, audio_file=None, duration=0.0, category='General', **kwargs):
        super().__init__(**kwargs)
        self.title = title
        self.description = description
        self.audio_file = audio_file
        self.duration = duration
        self.category = category

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'audio_file': self.audio_file,
            'duration': round(self.duration, 1),
            'category': self.category,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else ''
        }


class Recording(db.Model):
    __tablename__ = 'recordings'

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(256), nullable=False)
    duration = db.Column(db.Float, default=0.0)
    recorded_at = db.Column(db.DateTime, default=datetime.now)
    notes = db.Column(db.Text, nullable=True)

    def __init__(self, filename=None, duration=0.0, notes=None, **kwargs):
        super().__init__(**kwargs)
        self.filename = filename
        self.duration = duration
        self.notes = notes

    def to_dict(self):
        return {
            'id': self.id,
            'filename': self.filename,
            'duration': round(self.duration, 1) if self.duration is not None else 0.0,
            'recorded_at': self.recorded_at.strftime('%Y-%m-%d %H:%M') if self.recorded_at else '',
            'recorded_at_display': nice_datetime(self.recorded_at),
            'notes': self.notes or ''
        }


def normalize_schedule_slot(repeat_type, schedule_date, schedule_time):
    """
    Reduces a schedule setup to a canonical (repeat_type, date, time) tuple so
    that equivalent setups compare equal, e.g. '8:00' == '08:00:00',
    'Specific Date' == 'Once', Monthly '05' == '5', Daily ignores any date.
    """
    repeat = (repeat_type or 'Once').strip() or 'Once'
    if repeat in ('Specific Date', 'None'):
        repeat = 'Once'

    time_str = (schedule_time or '').strip()
    try:
        hh, mm = time_str.split(':')[:2]
        time_str = f"{int(hh):02d}:{int(mm):02d}"
    except (ValueError, TypeError):
        time_str = time_str[:5]

    date_str = (schedule_date or '').strip()
    if repeat == 'Daily':
        date_str = ''
    elif repeat == 'Weekly':
        date_str = date_str.capitalize()
    elif repeat == 'Monthly':
        try:
            date_str = str(int(date_str))
        except (ValueError, TypeError):
            pass
    elif repeat == 'Once' and not date_str:
        # An undated one-off fires on the current day (see scheduler engine).
        date_str = scheduler_now().strftime('%Y-%m-%d')

    return repeat, date_str, time_str


class Schedule(db.Model):
    __tablename__ = 'schedules'

    id = db.Column(db.Integer, primary_key=True)
    announcement_id = db.Column(db.Integer, db.ForeignKey('announcements.id'), nullable=False)
    schedule_date = db.Column(db.String(10), nullable=True)
    schedule_time = db.Column(db.String(8), nullable=False)
    repeat_type = db.Column(db.String(32), default='Once', nullable=False)
    enabled = db.Column(db.Boolean, default=True, nullable=False, index=True)
    last_played = db.Column(db.DateTime, nullable=True)

    def __init__(self, announcement_id=None, schedule_date=None, schedule_time=None, repeat_type='Once', enabled=True, last_played=None, **kwargs):
        super().__init__(**kwargs)
        self.announcement_id = announcement_id
        self.schedule_date = schedule_date
        self.schedule_time = schedule_time
        self.repeat_type = repeat_type
        self.enabled = enabled
        self.last_played = last_played

    @property
    def slot(self):
        return normalize_schedule_slot(self.repeat_type, self.schedule_date, self.schedule_time)

    @classmethod
    def find_duplicate(cls, announcement_id, repeat_type, schedule_date, schedule_time, exclude_id=None):
        """Returns an existing schedule for this announcement with the same setup, or None."""
        target = normalize_schedule_slot(repeat_type, schedule_date, schedule_time)
        query = cls.query.filter_by(announcement_id=announcement_id)
        if exclude_id is not None:
            query = query.filter(cls.id != exclude_id)
        for existing in query.all():
            if existing.slot == target:
                return existing
        return None

    def to_dict(self):
        return {
            'id': self.id,
            'announcement_id': self.announcement_id,
            'announcement_title': self.announcement.title if self.announcement else 'Unknown',
            'announcement_category': self.announcement.category if self.announcement else 'General',
            'audio_file': self.announcement.audio_file if self.announcement else '',
            'schedule_date': self.schedule_date or '',
            'schedule_time': self.schedule_time,
            'repeat_type': self.repeat_type,
            'enabled': self.enabled,
            'last_played': self.last_played.strftime('%Y-%m-%d %H:%M:%S') if self.last_played else 'Never'
        }


class TTSAnnouncement(db.Model):
    """
    An announcement authored as text and rendered to a WAV file by the offline
    TTS engine. Schedule fields live on the row itself so a generated
    announcement can be scheduled without first being added to the playlist.
    """
    __tablename__ = 'tts_announcements'

    STATUS_DRAFT = 'Draft'
    STATUS_GENERATED = 'Generated'
    STATUS_SCHEDULED = 'Scheduled'
    STATUS_ARCHIVED = 'Archived'

    REPEAT_TYPES = ('Once', 'Daily', 'Weekly', 'Monthly')

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(128), nullable=False, index=True)
    announcement_text = db.Column(db.Text, nullable=False)
    voice_model = db.Column(db.String(128), nullable=True)
    gender = db.Column(db.String(16), default='Neutral')
    speech_rate = db.Column(db.Float, default=1.0)
    volume = db.Column(db.Integer, default=100)
    audio_filename = db.Column(db.String(256), nullable=True)
    audio_path = db.Column(db.String(512), nullable=True)
    duration = db.Column(db.Float, default=0.0)
    schedule_date = db.Column(db.String(10), nullable=True)
    schedule_time = db.Column(db.String(8), nullable=True)
    repeat_type = db.Column(db.String(32), nullable=True)
    status = db.Column(db.String(32), default=STATUS_DRAFT, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    # Links the generated audio into the existing announcement playlist.
    linked_announcement_id = db.Column(db.Integer, db.ForeignKey('announcements.id'), nullable=True)
    # Guards the scheduler against re-triggering within the same minute.
    last_played = db.Column(db.DateTime, nullable=True)

    linked_announcement = db.relationship('Announcement', foreign_keys=[linked_announcement_id])

    def __init__(self, title=None, announcement_text=None, voice_model=None, gender='Neutral',
                 speech_rate=1.0, volume=100, audio_filename=None, audio_path=None, duration=0.0,
                 schedule_date=None, schedule_time=None, repeat_type=None, status=STATUS_DRAFT,
                 linked_announcement_id=None, **kwargs):
        super().__init__(**kwargs)
        self.title = title
        self.announcement_text = announcement_text
        self.voice_model = voice_model
        self.gender = gender
        self.speech_rate = speech_rate
        self.volume = volume
        self.audio_filename = audio_filename
        self.audio_path = audio_path
        self.duration = duration
        self.schedule_date = schedule_date
        self.schedule_time = schedule_time
        self.repeat_type = repeat_type
        self.status = status
        self.linked_announcement_id = linked_announcement_id

    @property
    def has_audio(self):
        return bool(self.audio_filename)

    @property
    def is_scheduled(self):
        return bool(self.schedule_time) and self.status == self.STATUS_SCHEDULED

    @property
    def schedule_summary(self):
        if not self.is_scheduled:
            return 'Not scheduled'
        if self.repeat_type == 'Daily':
            return f'Daily at {nice_time(self.schedule_time)}'
        if self.repeat_type == 'Weekly':
            return f'Every {self.schedule_date or "Monday"} at {nice_time(self.schedule_time)}'
        if self.repeat_type == 'Monthly':
            return f'Day {self.schedule_date or "1"} monthly at {nice_time(self.schedule_time)}'
        return f'Once on {nice_date(self.schedule_date, "today")} at {nice_time(self.schedule_time)}'

    @property
    def text_preview(self):
        text = self.announcement_text or ''
        return text if len(text) <= 120 else text[:117].rstrip() + '...'

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'announcement_text': self.announcement_text,
            'voice_model': self.voice_model,
            'gender': self.gender,
            'speech_rate': round(self.speech_rate or 1.0, 2),
            'volume': self.volume,
            'audio_filename': self.audio_filename,
            'audio_path': self.audio_path,
            'duration': round(self.duration or 0.0, 1),
            'schedule_date': self.schedule_date or '',
            'schedule_time': self.schedule_time or '',
            'repeat_type': self.repeat_type or '',
            'schedule_summary': self.schedule_summary,
            'status': self.status,
            'linked_announcement_id': self.linked_announcement_id,
            'last_played': self.last_played.strftime('%Y-%m-%d %H:%M:%S') if self.last_played else 'Never',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else ''
        }


class Log(db.Model):
    __tablename__ = 'logs'

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(32), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    def __init__(self, event_type=None, description=None, **kwargs):
        super().__init__(**kwargs)
        self.event_type = event_type
        self.description = description

    def to_dict(self):
        return {
            'id': self.id,
            'event_type': self.event_type,
            'description': self.description,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S')
        }


class Setting(db.Model):
    __tablename__ = 'settings'

    id = db.Column(db.Integer, primary_key=True)
    setting_name = db.Column(db.String(64), unique=True, nullable=False)
    setting_value = db.Column(db.Text, nullable=True)

    def __init__(self, setting_name=None, setting_value=None, **kwargs):
        super().__init__(**kwargs)
        self.setting_name = setting_name
        self.setting_value = setting_value

    @classmethod
    def get_val(cls, key, default=None):
        setting = cls.query.filter_by(setting_name=key).first()
        return setting.setting_value if setting else default

    @classmethod
    def set_val(cls, key, value):
        setting = cls.query.filter_by(setting_name=key).first()
        if setting:
            setting.setting_value = str(value)
        else:
            setting = cls(setting_name=key, setting_value=str(value))
            db.session.add(setting)


class AnnouncementSequence(db.Model):
    """
    Combines multiple Text-to-Speech messages and audio files into a continuous ordered announcement.
    """
    __tablename__ = 'announcement_sequences'

    STATUS_DRAFT = 'Draft'
    STATUS_SCHEDULED = 'Scheduled'
    STATUS_ARCHIVED = 'Archived'

    REPEAT_TYPES = ('None', 'Once', 'Daily', 'Weekly', 'Monthly')

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False, index=True)
    schedule_date = db.Column(db.String(10), nullable=True)
    schedule_time = db.Column(db.String(8), nullable=True)
    repeat_type = db.Column(db.String(32), default='None', nullable=False)
    status = db.Column(db.String(32), default=STATUS_DRAFT, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    last_played = db.Column(db.DateTime, nullable=True)

    items = db.relationship('AnnouncementSequenceItem', backref='sequence', cascade='all, delete-orphan', lazy=True, order_by='AnnouncementSequenceItem.item_order')

    def __init__(self, name=None, schedule_date=None, schedule_time=None, repeat_type='None', status=STATUS_DRAFT, **kwargs):
        super().__init__(**kwargs)
        self.name = name
        self.schedule_date = schedule_date
        self.schedule_time = schedule_time
        self.repeat_type = repeat_type
        self.status = status

    @property
    def total_duration(self):
        total = 0.0
        for item in self.items:
            total += (item.duration or 0.0) + (item.delay_after or 0)
        return round(total, 1)

    @property
    def item_count(self):
        return len(self.items)

    @property
    def is_scheduled(self):
        return bool(self.schedule_time) and self.status == self.STATUS_SCHEDULED

    @property
    def schedule_summary(self):
        if not self.is_scheduled:
            return 'Not scheduled'
        if self.repeat_type == 'Daily':
            return f'Daily at {nice_time(self.schedule_time)}'
        if self.repeat_type == 'Weekly':
            return f'Every {self.schedule_date or "Monday"} at {nice_time(self.schedule_time)}'
        if self.repeat_type == 'Monthly':
            return f'Day {self.schedule_date or "1"} monthly at {nice_time(self.schedule_time)}'
        return f'Once on {nice_date(self.schedule_date, "today")} at {nice_time(self.schedule_time)}'

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'schedule_date': self.schedule_date or '',
            'schedule_time': self.schedule_time or '',
            'repeat_type': self.repeat_type or 'None',
            'status': self.status,
            'item_count': self.item_count,
            'total_duration': self.total_duration,
            'schedule_summary': self.schedule_summary,
            'last_played': self.last_played.strftime('%Y-%m-%d %H:%M:%S') if self.last_played else 'Never',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else '',
            'items': [item.to_dict() for item in self.items]
        }


class AnnouncementSequenceItem(db.Model):
    """
    Individual step in an announcement sequence (Text-to-Speech or Audio File).
    """
    __tablename__ = 'announcement_sequence_items'

    TYPE_TTS = 'Text-to-Speech'
    TYPE_AUDIO = 'Audio File'

    id = db.Column(db.Integer, primary_key=True)
    sequence_id = db.Column(db.Integer, db.ForeignKey('announcement_sequences.id'), nullable=False)
    item_order = db.Column(db.Integer, nullable=False, default=1)
    item_type = db.Column(db.String(32), nullable=False)  # 'Text-to-Speech' or 'Audio File'
    
    # Text-to-Speech fields
    tts_text = db.Column(db.Text, nullable=True)
    tts_voice_model = db.Column(db.String(128), nullable=True)
    tts_gender = db.Column(db.String(16), default='Neutral')
    tts_speech_rate = db.Column(db.Float, default=1.0)
    tts_volume = db.Column(db.Integer, default=100)
    
    # Audio file fields
    audio_file = db.Column(db.String(256), nullable=True)
    
    # Delay after this item finishes (in seconds)
    delay_after = db.Column(db.Integer, default=0)
    duration = db.Column(db.Float, default=0.0)

    def __init__(self, sequence_id=None, item_order=1, item_type=TYPE_TTS, tts_text=None,
                 tts_voice_model=None, tts_gender='Neutral', tts_speech_rate=1.0, tts_volume=100,
                 audio_file=None, delay_after=0, duration=0.0, **kwargs):
        super().__init__(**kwargs)
        self.sequence_id = sequence_id
        self.item_order = item_order
        self.item_type = item_type
        self.tts_text = tts_text
        self.tts_voice_model = tts_voice_model
        self.tts_gender = tts_gender
        self.tts_speech_rate = tts_speech_rate
        self.tts_volume = tts_volume
        self.audio_file = audio_file
        self.delay_after = delay_after
        self.duration = duration

    def to_dict(self):
        return {
            'id': self.id,
            'sequence_id': self.sequence_id,
            'item_order': self.item_order,
            'item_type': self.item_type,
            'tts_text': self.tts_text or '',
            'tts_voice_model': self.tts_voice_model or '',
            'tts_gender': self.tts_gender or 'Neutral',
            'tts_speech_rate': round(self.tts_speech_rate or 1.0, 2),
            'tts_volume': self.tts_volume or 100,
            'audio_file': self.audio_file or '',
            'delay_after': self.delay_after or 0,
            'duration': round(self.duration or 0.0, 1)
        }



# ---------------------------------------------------------------------------
# Cross-item time-slot conflicts
# ---------------------------------------------------------------------------

_WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def _slot_fires_on(slot, day):
    """True if a normalized slot would fire on the given date."""
    repeat, date_str, _ = slot
    if repeat == 'Daily':
        return True
    if repeat == 'Weekly':
        return _WEEKDAYS[day.weekday()] == date_str
    if repeat == 'Monthly':
        return str(day.day) == date_str
    return day.strftime('%Y-%m-%d') == date_str  # Once


# The scheduler polls every 10 seconds, so playback can start up to 10 s late.
SCHEDULER_TICK_SLACK = 10
# Every schedule holds at least its own start minute, even with unknown length.
MIN_SLOT_SECONDS = 60
# How far ahead two repeating patterns are compared (covers every weekday/month-day mix).
_PATTERN_SEARCH_DAYS = 4 * 366


def _slot_seconds(slot):
    """Start of a normalized slot as seconds after midnight, or None if unreadable."""
    try:
        hh, mm = slot[2].split(':')[:2]
        return int(hh) * 3600 + int(mm) * 60
    except (ValueError, AttributeError):
        return None


def _slots_share_day(a, b, offset):
    """True if there is a day on which `a` fires while `b` fires `offset` days later."""
    shift = timedelta(days=offset)
    for one, other, step in ((a, b, shift), (b, a, -shift)):
        if one[0] == 'Once':
            try:
                day = datetime.strptime(one[1], '%Y-%m-%d').date()
            except ValueError:
                return True
            return _slot_fires_on(other, day + step)
    if 'Daily' in (a[0], b[0]):
        return True
    first = scheduler_now().date()
    return any(_slot_fires_on(a, first + timedelta(days=i)) and
               _slot_fires_on(b, first + timedelta(days=i) + shift)
               for i in range(_PATTERN_SEARCH_DAYS))


def slots_overlap(a, b, a_seconds=MIN_SLOT_SECONDS, b_seconds=MIN_SLOT_SECONDS):
    """
    True if two normalized slots can ever be playing at the same moment, given
    how many seconds each one occupies from its start time. With the default
    lengths this is "same start minute". Playback that runs past midnight is
    compared against the next day's schedules.
    """
    start_a, start_b = _slot_seconds(a), _slot_seconds(b)
    if start_a is None or start_b is None:
        return a[2] == b[2]
    for offset in (-1, 0, 1):  # b starts on a's day + offset
        b_from = start_b + offset * 86400
        if start_a < b_from + b_seconds and b_from < start_a + a_seconds:
            if _slots_share_day(a, b, offset):
                return True
    return False


def _slot_is_live(slot):
    """A one-off dated in the past will never fire again, so it can't clash."""
    if slot[0] != 'Once':
        return True
    return slot[1] >= scheduler_now().strftime('%Y-%m-%d')


def chime_seconds():
    """Seconds the notification chimes add around every scheduled playback."""
    try:
        if Setting.get_val('chime_enabled', 'true').lower() != 'true':
            return 0.0
        count = sum(Setting.get_val(key, 'true').lower() == 'true' for key in ('chime_before', 'chime_after'))
        if not count:
            return 0.0
        from app.audio.paths import resolve_audio_path
        from app.audio.player import AudioPlayerManager
        path = resolve_audio_path(Setting.get_val('chime_file', 'ring_notification.mp3'))
        if not path or not os.path.exists(path):
            return 0.0
        return count * (AudioPlayerManager.get_audio_duration(path) or 0.0)
    except Exception:
        return 0.0


def item_duration(item):
    """Audio length in seconds of what a schedule plays (0.0 when unknown)."""
    if item is None:
        return 0.0
    if isinstance(item, Schedule):
        return item_duration(item.announcement)
    if isinstance(item, AnnouncementSequence):
        return float(item.total_duration or 0.0)
    return float(getattr(item, 'duration', 0.0) or 0.0)


def play_seconds(duration, chimes=None, slack=0):
    """How long a playback occupies the speakers: audio plus chimes (plus slack), at least the start minute."""
    if chimes is None:
        chimes = chime_seconds()
    return max(float(MIN_SLOT_SECONDS), (duration or 0.0) + chimes + slack)


def find_time_conflict(repeat_type, schedule_date, schedule_time, exclude=None, duration=None):
    """
    Looks for any saved schedule (audio, sequence or TTS) that would play at
    the same date and time as the given setup. Disabled schedules count too:
    they still hold their slot, so re-enabling one can never cause a clash.
    `exclude` is a (kind, id) tuple with kind in 'ann' / 'seq' / 'tts' naming
    the item being edited.

    `duration` is the audio length in seconds of what this schedule plays;
    when left out it is read from the `exclude` item. A schedule occupies its
    start time plus that length plus the chimes, so a clash is any overlap in
    playing time, not just the same start minute.

    Returns a dict describing the clashing schedule, or None.
    """
    target = normalize_schedule_slot(repeat_type, schedule_date, schedule_time)
    if not _slot_is_live(target):
        return None
    if duration is None and exclude:
        model = {'ann': Schedule, 'seq': AnnouncementSequence, 'tts': TTSAnnouncement}.get(exclude[0])
        duration = item_duration(db.session.get(model, exclude[1])) if model else 0.0
    chimes = chime_seconds()
    target_seconds = play_seconds(duration, chimes)

    candidates = []
    for s in Schedule.query.all():
        title = s.announcement.title if s.announcement else f"Announcement #{s.announcement_id}"
        candidates.append(('ann', s.id, 'Audio', title, s.slot, bool(s.enabled), item_duration(s)))
    for seq in AnnouncementSequence.query.filter(
            AnnouncementSequence.status != AnnouncementSequence.STATUS_ARCHIVED,
            AnnouncementSequence.schedule_time.isnot(None)).all():
        candidates.append(('seq', seq.id, 'Sequence', seq.name,
                           normalize_schedule_slot(seq.repeat_type, seq.schedule_date, seq.schedule_time),
                           seq.status == AnnouncementSequence.STATUS_SCHEDULED, item_duration(seq)))
    for tts in TTSAnnouncement.query.filter(
            TTSAnnouncement.status != TTSAnnouncement.STATUS_ARCHIVED,
            TTSAnnouncement.schedule_time.isnot(None)).all():
        candidates.append(('tts', tts.id, 'TTS', tts.title,
                           normalize_schedule_slot(tts.repeat_type, tts.schedule_date, tts.schedule_time),
                           tts.status == TTSAnnouncement.STATUS_SCHEDULED, item_duration(tts)))

    # Report an enabled clash ahead of a disabled one
    candidates.sort(key=lambda c: not c[5])
    for kind, item_id, label, title, slot, enabled, length in candidates:
        if exclude and (kind, item_id) == tuple(exclude):
            continue
        # Pad both by the poll interval: either one may start up to 10 s late.
        if _slot_is_live(slot) and slots_overlap(
                target, slot,
                play_seconds(duration, chimes, SCHEDULER_TICK_SLACK),
                play_seconds(length, chimes, SCHEDULER_TICK_SLACK)):
            return {'kind': kind, 'id': item_id, 'label': label, 'title': title, 'slot': slot,
                    'enabled': enabled, 'seconds': play_seconds(length, chimes),
                    'target': target, 'target_seconds': target_seconds}
    return None


def _until(slot, seconds):
    """Clock time (HH:MM, rounded up) at which a playback starting at `slot` ends."""
    start = _slot_seconds(slot) or 0
    end = start + int(seconds + 59) // 60 * 60
    return f"{end // 3600 % 24:02d}:{end // 60 % 60:02d}"


def time_conflict_message(conflict):
    repeat, date_str, time_str = conflict['slot']
    when = f"{repeat} {nice_date(date_str)} at {nice_time(time_str)}" if date_str else f"{repeat} at {nice_time(time_str)}"
    target = conflict.get('target')
    if target and target[2] != time_str:
        # Different start minutes, so the overlap comes from playing time.
        off = '' if conflict.get('enabled', True) else ', currently disabled'
        return (f"Schedule overlap: {conflict['label']} '{conflict['title']}' ({when}{off}) plays "
                f"until about {_until(conflict['slot'], conflict['seconds'])}, and this schedule would "
                f"play from {target[2]} until about {_until(target, conflict['target_seconds'])}. "
                f"Choose a time when nothing else is playing.")
    if conflict.get('enabled', True):
        return (f"Time slot taken: {conflict['label']} '{conflict['title']}' is already scheduled "
                f"({when}). Choose a different time.")
    return (f"Time slot taken: {conflict['label']} '{conflict['title']}' is already set for this "
            f"date and time ({when}, currently disabled). Choose a different time, or delete "
            f"that schedule first.")


# ---------------------------------------------------------------------------
# Schedule input validation
# ---------------------------------------------------------------------------

SCHEDULE_REPEAT_TYPES = ('Once', 'Daily', 'Weekly', 'Monthly', 'Specific Date')


def scheduler_now():
    """Current time in the scheduler's configured timezone (naive), as the engine sees it."""
    try:
        import pytz
        tz = pytz.timezone(Setting.get_val('timezone', 'Asia/Manila'))
        return datetime.now(tz).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def validate_schedule_input(repeat_type, schedule_date, schedule_time, allow_past=False):
    """
    Checks a schedule setup before it is saved, so a bad value can't be stored
    and then silently never fire (or crash the scheduler loop).

    Returns (error, (repeat_type, schedule_date, schedule_time)). On success
    `error` is None and the tuple holds clean values ready to store:
    'Specific Date' becomes 'Once', time is zero-padded HH:MM, a one-off
    without a date gets today's date, Daily drops its date.
    """
    repeat = (repeat_type or '').strip() or 'Once'
    if repeat not in SCHEDULE_REPEAT_TYPES:
        return f"Unsupported repeat type '{repeat}'.", None
    if repeat == 'Specific Date':
        repeat = 'Once'

    time_raw = (schedule_time or '').strip()
    if not time_raw:
        return 'A schedule time is required.', None
    parts = time_raw.split(':')
    try:
        if len(parts) not in (2, 3):
            raise ValueError
        parsed_time = datetime.strptime(f"{parts[0]}:{parts[1]}", '%H:%M')
    except ValueError:
        return 'Schedule time must use the HH:MM 24-hour format.', None
    time_str = parsed_time.strftime('%H:%M')

    date_raw = (schedule_date or '').strip()
    now = scheduler_now()
    if repeat == 'Once':
        date_str = date_raw or now.strftime('%Y-%m-%d')
        try:
            when = datetime.strptime(f"{date_str} {time_str}", '%Y-%m-%d %H:%M')
        except ValueError:
            return 'Schedule date must use the YYYY-MM-DD format.', None
        if not allow_past and when < now.replace(second=0, microsecond=0):
            return (f"The date and time {nice_date(date_str)} {nice_time(time_str)} has already passed. "
                    f"Choose a future date or time."), None
    elif repeat == 'Weekly':
        date_str = date_raw.capitalize()
        if date_str not in _WEEKDAYS:
            return 'Select a weekday for a weekly schedule.', None
    elif repeat == 'Monthly':
        try:
            day = int(date_raw)
        except (TypeError, ValueError):
            return 'Select a day of the month (1-31) for a monthly schedule.', None
        if not 1 <= day <= 31:
            return 'Day of month must be between 1 and 31.', None
        date_str = str(day)
    else:  # Daily
        date_str = None

    return None, (repeat, date_str, time_str)
