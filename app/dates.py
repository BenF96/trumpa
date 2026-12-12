"""How dates are shown on screen: "Dec 12, 2026" (and "Dec 12, 2026 1:45 PM"
with a time). Dates are still stored and compared as YYYY-MM-DD; only the
display changes."""
from datetime import date, datetime

_FORMATS = ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d')


def _parse(value):
    if isinstance(value, datetime):
        return value, True
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day), False
    if isinstance(value, str):
        text = value.strip()
        for fmt in _FORMATS:
            try:
                return datetime.strptime(text[:19] if 'T' in fmt else text, fmt), ('%H' in fmt)
            except ValueError:
                continue
    return None, False


def nice_date(value, empty=''):
    """'2026-11-03' or a datetime -> 'Nov 3, 2026'. Anything that is not a
    date (e.g. 'Monday' for weekly schedules) is returned unchanged."""
    if value in (None, ''):
        return empty
    parsed, _ = _parse(value)
    if parsed is None:
        return value
    return f'{parsed:%b} {parsed.day}, {parsed.year}'


def nice_datetime(value, empty='', seconds=False):
    """A datetime -> 'Nov 3, 2026 1:45 PM' (seconds optional)."""
    if value in (None, ''):
        return empty
    parsed, has_time = _parse(value)
    if parsed is None:
        return value
    if not has_time:
        return nice_date(parsed)
    hour = parsed.hour % 12 or 12
    clock = f'{hour}:{parsed:%M}' + (f':{parsed:%S}' if seconds else '') + (' AM' if parsed.hour < 12 else ' PM')
    return f'{nice_date(parsed)} {clock}'


def nice_time(value, empty='', seconds=False):
    """'13:45' / '13:45:00' / a datetime -> '1:45 PM'. Not a time -> unchanged."""
    if value in (None, ''):
        return empty
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = None
        for fmt in ('%H:%M:%S', '%H:%M'):
            try:
                parsed = datetime.strptime(str(value).strip(), fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return value
    hour = parsed.hour % 12 or 12
    return f'{hour}:{parsed:%M}' + (f':{parsed:%S}' if seconds else '') + (' AM' if parsed.hour < 12 else ' PM')


def nice_duration(seconds, empty='0 sec'):
    """Seconds -> '2 min 43 sec', '1 min', '24 sec'."""
    try:
        total = int(round(float(seconds or 0)))
    except (TypeError, ValueError):
        return empty
    if total <= 0:
        return empty
    minutes, secs = divmod(total, 60)
    if not minutes:
        return f'{secs} sec'
    return f'{minutes} min' + (f' {secs} sec' if secs else '')


import re as _re

_LOG_DATE = _re.compile(r'\b(20\d\d-[01]\d-[0-3]\d)\b')
_LOG_DURATION = _re.compile(r'\((\d+(?:\.\d+)?)s(?=[,)])')
_LOG_TIME = _re.compile(r'(\bat |\(\w+ - )([0-2]\d:[0-5]\d)(?::[0-5]\d)?\b')


def nice_log(text):
    """Log entries written before the new formats: show their dates, times and
    durations the new way ("Nov 30, 2026", "7:00 AM", "5 sec") without
    changing the saved text. Only dates, "(5.29s)"-style durations and
    times after "at " / "(Daily - " are touched, so names like
    '12:00 o'clock' stay as typed."""
    if not text:
        return text
    text = _LOG_DATE.sub(lambda m: nice_date(m.group(1)), text)
    text = _LOG_DURATION.sub(lambda m: '(' + nice_duration(m.group(1)), text)
    text = _LOG_TIME.sub(lambda m: m.group(1) + nice_time(m.group(2)), text)
    return text
