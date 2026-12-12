import os
import platform
import shutil
import time
import psutil
from datetime import datetime
from flask import Blueprint, render_template, jsonify, current_app
from sqlalchemy import func
from app.models import db, Announcement, Schedule, Log, Recording, AnnouncementSequence, TTSAnnouncement
from app.audio.player import audio_player

dashboard_bp = Blueprint('dashboard', __name__)

def get_disk_usage():
    try:
        base_dir = current_app.config['BASE_DIR'] if current_app else "."
        total, used, free = shutil.disk_usage(base_dir)
        return {
            'total_gb': round(total / (1024 ** 3), 1),
            'used_gb': round(used / (1024 ** 3), 1),
            'free_gb': round(free / (1024 ** 3), 1),
            'percent': round((used / total) * 100, 1)
        }
    except Exception:
        return {'total_gb': 0.0, 'used_gb': 0.0, 'free_gb': 0.0, 'percent': 0.0}

def get_system_info():
    """Real OS / kernel / CPU / memory details for the System Specs card.
    The kernel build suffix (everything after "+" or "-") is dropped, so
    no hardware brand name is shown."""
    info = {'os': 'Linux', 'kernel': 'N/A', 'cpu': 'N/A', 'memory': 'N/A'}
    try:
        try:
            info['os'] = platform.freedesktop_os_release().get('PRETTY_NAME') or platform.system()
        except (OSError, AttributeError):
            info['os'] = f"{platform.system()} {platform.release()}".strip()
        info['kernel'] = f"{platform.release().split('+')[0].split('-')[0]} ({platform.machine()})"
        info['cpu'] = f"{psutil.cpu_count() or '?'}-core {platform.machine()}"
        info['memory'] = f"{round(psutil.virtual_memory().total / (1024 ** 3), 1)} GB"
    except Exception:
        pass
    return info

def get_system_uptime():
    try:
        boot_time = psutil.boot_time()
        uptime_seconds = int(time.time() - boot_time)
        days = uptime_seconds // 86400
        hours = (uptime_seconds % 86400) // 3600
        minutes = (uptime_seconds % 3600) // 60
        if days > 0:
            return f"{days}d, {hours}h {minutes}m"
        elif hours > 0:
            return f"{hours}h {minutes}m"
        else:
            return f"{minutes}m"
    except Exception:
        return "N/A"

THERMAL_ZONE = '/sys/class/thermal/thermal_zone0/temp'
# The Pi 5 slows itself down (throttles) to cool off at about 85 °C.
TEMP_THROTTLE_C = 85.0


def get_cpu_temperature():
    """CPU temperature in °C (one decimal), or None when the machine has no
    readable sensor (e.g. Windows)."""
    try:
        temps = psutil.sensors_temperatures() if hasattr(psutil, 'sensors_temperatures') else {}
        for name in ('cpu_thermal', 'coretemp', 'k10temp', 'cpu-thermal', 'soc_thermal'):
            if temps.get(name):
                return round(float(temps[name][0].current), 1)
    except Exception:
        pass
    try:
        with open(THERMAL_ZONE) as f:
            return round(int(f.read().strip()) / 1000.0, 1)
    except (OSError, ValueError):
        return None


def temperature_status(celsius):
    """'Normal' / 'Warm' / 'Hot' for the dashboard label (None -> None)."""
    if celsius is None:
        return None
    if celsius >= 75:
        return 'Hot'
    if celsius >= 60:
        return 'Warm'
    return 'Normal'


HWMON_ROOT = '/sys/class/hwmon'
FAN_LEVELS = ('Off', 'Low', 'Medium', 'High', 'Full')


def _read_int(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def get_fan_status():
    """The cooling fan (the Pi 5's pwm-fan): {'rpm', 'percent', 'level'}, or
    None when there is no fan to read (e.g. Windows, or no fan fitted)."""
    import glob
    for hw in sorted(glob.glob(os.path.join(HWMON_ROOT, 'hwmon*'))):
        try:
            with open(os.path.join(hw, 'name')) as f:
                if f.read().strip() != 'pwmfan':
                    continue
        except OSError:
            continue
        rpm = _read_int(os.path.join(hw, 'fan1_input'))
        pwm = _read_int(os.path.join(hw, 'pwm1'))
        if rpm is None and pwm is None:
            return None
        percent = round((pwm or 0) * 100 / 255) if pwm is not None else (100 if rpm else 0)
        if not rpm and not pwm:
            level = 'Off'
        else:
            # Pi 5 fan steps: 75 / 125 / 175 / 250 of 255 -> Low / Medium / High / Full
            level = FAN_LEVELS[1 if percent < 40 else 2 if percent < 60 else 3 if percent < 90 else 4]
        return {'rpm': rpm or 0, 'percent': percent, 'level': level}
    return None


def get_category_distribution():
    categories = ['General', 'Emergency', 'Daily Routine', 'Event', 'Safety', 'Custom']
    counts_query = db.session.query(
        Announcement.category, func.count(Announcement.id)
    ).group_by(Announcement.category).all()
    counts_dict = {(cat or 'General'): n for cat, n in counts_query}

    # The six standard categories keep their order (and so their colours);
    # any other category in use (e.g. "Text-to-Speech") follows, largest
    # first. Past 8 slices the smallest extras fold into "Other".
    extras = sorted((c for c in counts_dict if c not in categories),
                    key=lambda c: (-counts_dict[c], c))
    labels = categories + extras
    values = [counts_dict.get(cat, 0) for cat in labels]
    if len(labels) > 8:
        labels, values = labels[:7] + ['Other'], values[:7] + [sum(values[7:])]
    return labels, values

@dashboard_bp.route('/')
def index():
    total_announcements = Announcement.query.count()
    active_schedules_count = (
        Schedule.query.filter_by(enabled=True).count() +
        AnnouncementSequence.query.filter_by(status=AnnouncementSequence.STATUS_SCHEDULED).count() +
        TTSAnnouncement.query.filter_by(status=TTSAnnouncement.STATUS_SCHEDULED).count()
    )
    total_recordings = Recording.query.count()
    disk = get_disk_usage()

    # Combine upcoming active schedules from standard, sequence, and TTS schedules
    standard_schedules = Schedule.query.filter_by(enabled=True).all()
    sequence_schedules = AnnouncementSequence.query.filter_by(status=AnnouncementSequence.STATUS_SCHEDULED).all()
    tts_schedules = TTSAnnouncement.query.filter_by(status=TTSAnnouncement.STATUS_SCHEDULED).all()

    upcoming_schedules = []

    for s in standard_schedules:
        ann_title = s.announcement.title if s.announcement else 'Unknown Audio'
        audio_file = s.announcement.audio_file if s.announcement else ''
        upcoming_schedules.append({
            'item_type': 'Audio',
            'title': ann_title,
            'category': s.announcement.category if s.announcement else 'General',
            'repeat_type': s.repeat_type,
            'schedule_time': s.schedule_time[:5] if s.schedule_time else '00:00',
            'schedule_date': s.schedule_date or 'Everyday',
            'announcement': s.announcement,
            'ann_id': s.announcement_id if s.announcement else None,
            'ann_file': audio_file,
        })

    for seq in sequence_schedules:
        upcoming_schedules.append({
            'item_type': 'Sequence',
            'title': seq.name,
            'category': 'Sequence',
            'repeat_type': seq.repeat_type or 'Daily',
            'schedule_time': seq.schedule_time[:5] if seq.schedule_time else '00:00',
            'schedule_date': seq.schedule_date or 'Everyday',
            'seq_id': seq.id,
            'item_count': seq.item_count,
            'total_duration': seq.total_duration,
        })

    for tts in tts_schedules:
        upcoming_schedules.append({
            'item_type': 'TTS',
            'title': tts.title,
            'category': 'TTS',
            'repeat_type': tts.repeat_type or 'Daily',
            'schedule_time': tts.schedule_time[:5] if tts.schedule_time else '00:00',
            'schedule_date': tts.schedule_date or 'Everyday',
            'tts_id': tts.id,
        })

    upcoming_schedules.sort(key=lambda x: x['schedule_time'])
    upcoming_schedules = upcoming_schedules[:5]

    recent_logs = Log.query.order_by(Log.created_at.desc()).limit(8).all()
    player_status = audio_player.get_status()
    uptime = get_system_uptime()
    cat_labels, cat_values = get_category_distribution()

    return render_template(
        'dashboard.html',
        total_announcements=total_announcements,
        active_schedules_count=active_schedules_count,
        total_recordings=total_recordings,
        disk=disk,
        upcoming_schedules=upcoming_schedules,
        recent_logs=recent_logs,
        player_status=player_status,
        uptime=uptime,
        system_info=get_system_info(),
        fan=get_fan_status(),
        category_labels=cat_labels,
        category_values=cat_values,
        now=datetime.now()
    )

@dashboard_bp.route('/stats/system')
def system_stats():
    disk = get_disk_usage()
    cpu_percent = psutil.cpu_percent(interval=None) if hasattr(psutil, 'cpu_percent') else 0.0
    memory = psutil.virtual_memory() if hasattr(psutil, 'virtual_memory') else None
    mem_percent = memory.percent if memory else 0.0

    player_status = audio_player.get_status()
    cat_labels, cat_values = get_category_distribution()

    cpu_temp = get_cpu_temperature()

    return jsonify({
        'cpu_percent': cpu_percent,
        'cpu_temp': cpu_temp,
        'cpu_temp_status': temperature_status(cpu_temp),
        'cpu_temp_max': TEMP_THROTTLE_C,
        'fan': get_fan_status(),
        'mem_percent': mem_percent,
        'disk_used': disk['used_gb'],
        'disk_total': disk['total_gb'],
        'disk_free': disk['free_gb'],
        'disk_percent': disk['percent'],
        'player': player_status,
        'category_labels': cat_labels,
        'category_values': cat_values,
        'uptime': get_system_uptime()
    })
