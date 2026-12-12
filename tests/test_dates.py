"""Dates show as "Dec 12, 2026" and times in 12-hour format."""
from datetime import datetime
from app.dates import nice_date, nice_datetime, nice_time


def test_nice_date():
    assert nice_date('2026-11-03') == 'Nov 3, 2026'
    assert nice_date(datetime(2026, 12, 12, 14, 5)) == 'Dec 12, 2026'
    assert nice_date('Monday') == 'Monday'          # weekly schedules keep the day name
    assert nice_date('', '-') == '-'


def test_nice_time_is_12_hour():
    assert nice_time('13:05') == '1:05 PM'
    assert nice_time('00:30') == '12:30 AM'
    assert nice_time('12:00:00') == '12:00 PM'
    assert nice_time('08:00') == '8:00 AM'


def test_nice_datetime():
    assert nice_datetime(datetime(2026, 12, 12, 9, 7, 33)) == 'Dec 12, 2026 9:07 AM'
    assert nice_datetime(datetime(2026, 12, 12, 21, 7, 33), seconds=True) == 'Dec 12, 2026 9:07:33 PM'
    assert nice_datetime(None, 'Never') == 'Never'


def test_schedule_summary_uses_readable_date_and_time():
    from app.models import TTSAnnouncement
    t = TTSAnnouncement(title='x', announcement_text='y', schedule_date='2026-11-03',
                        schedule_time='13:30', repeat_type='Once',
                        status=TTSAnnouncement.STATUS_SCHEDULED)
    assert t.schedule_summary == 'Once on Nov 3, 2026 at 1:30 PM'
    t.repeat_type = 'Daily'
    assert t.schedule_summary == 'Daily at 1:30 PM'


def test_nice_duration_in_minutes():
    from app.dates import nice_duration
    assert nice_duration(24.0) == '24 sec'
    assert nice_duration(163.7) == '2 min 44 sec'
    assert nice_duration(180) == '3 min'
    assert nice_duration(0) == '0 sec'
    assert nice_duration(None) == '0 sec'


def test_old_log_entries_shown_in_new_formats():
    from app.dates import nice_log
    assert nice_log("Captured microphone recording 'rec_20261212030657.wav' (5.29s).") == \
        "Captured microphone recording 'rec_20261212030657.wav' (5 sec)."
    assert nice_log("Created schedule for sequence 'Flag' (Once on 2026-11-30 at 10:16).") == \
        "Created schedule for sequence 'Flag' (Once on Nov 30, 2026 at 10:16 AM)."
    assert nice_log("Scheduled announcement 'Prayer' triggered automatically (Daily - 08:00).") == \
        "Scheduled announcement 'Prayer' triggered automatically (Daily - 8:00 AM)."
    assert nice_log("rendered by Piper TTS (Neural, Offline) (14.2s, 213 characters).") == \
        "rendered by Piper TTS (Neural, Offline) (14 sec, 213 characters)."
    assert nice_log("Captured microphone recording 'x.wav' (722.09s).").endswith("(12 min 2 sec).")
    # names are left as typed
    assert nice_log("Deleted announcement '12:00 o'clock'.") == "Deleted announcement '12:00 o'clock'."
    # already-new entries are unchanged
    new = "Created schedule for 'A' (Daily at 8:00 AM)."
    assert nice_log(new) == new


def test_dashboard_pie_includes_every_category(app, auth_client):
    from app import db
    from app.models import Announcement
    with app.app_context():
        for t, c in [('a', 'General'), ('b', 'Text-to-Speech'), ('c', 'Text-to-Speech')]:
            db.session.add(Announcement(title=t, category=c, audio_file='x.mp3', duration=1))
        db.session.commit()
    html = auth_client.get('/').get_data(as_text=True)
    assert 'id="category-pie"' in html and 'chart.min.js' not in html
    data = auth_client.get('/stats/system').get_json()
    labels, values = data['category_labels'], data['category_values']
    assert labels[:6] == ['General', 'Emergency', 'Daily Routine', 'Event', 'Safety', 'Custom']
    assert dict(zip(labels, values))['Text-to-Speech'] == 2
