# TRUMPA - Offline Public Announcement Management System (v1.0.0)

**TRUMPA** is a completely offline, autonomous Public Announcement Management System specifically engineered for the **Raspberry Pi 5** (Raspberry Pi OS Bookworm 64-bit).

---

## 🌟 Key Features

1. **100% Offline Web Dashboard**
   - Zero internet connectivity required. All assets (Bootstrap 5, custom CSS, Chart.js, FontAwesome) are embedded locally.
   - Dynamic dark & light mode switcher.
   - System resource monitor (CPU, RAM, Disk Space via `psutil`).

2. **Announcement Management**
   - Categorized announcements (General, Emergency, Daily Routine, Event, Safety, Custom).
   - Audio file assignment (MP3, WAV, OGG) with automatic duration calculation using `mutagen`.

3. **Hardware Microphone Recording**
   - Direct audio recording from USB microphones or external sound cards using `sounddevice` and `numpy`.
   - Real-time recording controls (Start, Pause, Resume, Stop) with soundwave animation.
   - Clean 44.1kHz 16-bit PCM WAV export directly to local Pi storage (`/audio/recordings/`).

4. **Offline Text-to-Speech (TTS)**
   - Type an announcement and render it to a `.wav` entirely on-device — no internet, no cloud API.
   - Engine auto-detection in preference order: **Piper TTS** (neural) → **eSpeak NG** → **Pico TTS** → Windows SAPI (dev hosts only).
   - Male/female voice selection, speech speed (0.5×–2.0×), and volume control, with **Preview before saving**.
   - Output normalised to mono 16-bit PCM at 22,050 Hz into `/audio/generated/`; filenames are never overwritten.
   - Generated audio is mirrored into the announcement playlist and can be played now, queued, or scheduled (Once/Daily/Weekly/Monthly).
   - Draft → Generated → Scheduled → Archived lifecycle, plus duplicate, search, filter, and WAV export.

5. **Hardware Audio Playback Engine**
   - Pygame Mixer integration for direct hardware audio output (3.5mm jack, HDMI, USB DAC).
   - Interactive player bar: Play, Pause, Resume, Stop, Seek slider, Volume control (0-100%), and Playback Queue.

6. **Automated Scheduler Engine**
   - Powered by `APScheduler`.
   - Schedules repeat logic: Daily, Weekly (select day of week), Specific Date, or One-time playback.
   - Text-to-speech announcements carry their own schedule (Once/Daily/Weekly/Monthly) and play automatically.
   - Background thread auto-executes announcements at precise scheduled times without user interaction.
   - Missed schedule auto-recovery and event logging into SQLite.

7. **System Audit Logs & Backup/Restore**
   - Categorized logs (Playback, Recording, TTS, Schedule, System, Error).
   - Database snapshot backup (`.db` download) and single-click database restore.

8. **Boot Automation**
   - Includes `install.sh` and `trumpa.service` systemd unit file for auto-starting server and scheduler on Raspberry Pi boot.

---

## 🛠️ Technology Stack

- **Backend**: Python 3.12, Flask, Flask-SQLAlchemy, Flask-Login, Waitress WSGI
- **Database**: SQLite3
- **Scheduler**: APScheduler
- **Audio Stack**: `sounddevice`, `scipy`, `numpy`, `pygame.mixer`, `mutagen`
- **Frontend**: HTML5, Vanilla CSS3 (Custom Glassmorphic Design System), Bootstrap 5, Chart.js

---

## 🚀 Quick Setup Guide on Raspberry Pi 5

### 1. Transfer Code to Raspberry Pi
Clone or copy the TRUMPA project files into `/home/pi/Trumpa`.

### 2. Run Automated Installer & Service Setup
```bash
cd /home/pi/Trumpa
chmod +x install.sh
sudo ./install.sh
```

### 3. Setup or Remove Kiosk Mode (Fullscreen Dashboard on Boot)

**To enable fullscreen kiosk auto-start on boot:**
```bash
chmod +x setup_kiosk.sh
./setup_kiosk.sh
```

**To remove / disable fullscreen kiosk mode (revert to normal desktop):**
```bash
chmod +x remove_kiosk.sh
./remove_kiosk.sh
```

### 4. Enable Desktop Auto-Login on Raspberry Pi 5
1. Open Raspberry Pi Configuration tool:
   ```bash
   sudo raspi-config
   ```
2. Select **System Options** → **Boot / Auto Login** → **Desktop Autologin** (`B1` or `B4`).
3. Select **Finish** and reboot your Pi:
   ```bash
   sudo reboot
   ```

Upon rebooting, the Raspberry Pi 5 will automatically start the background server service (and launch the TRUMPA Dashboard in fullscreen kiosk mode if kiosk mode is enabled).

---

### 5. Access Dashboard Remotely
Once installation completes, open any web browser on your local network:
```
http://<raspberry-pi-ip>:5000
```
Default Credentials:
- **Username**: `admin`
- **Password**: `admin123`

---

## 📁 Directory Architecture

```
c:\Users\benf\Trumpa/
├── app/
│   ├── __init__.py          # Flask app factory & DB seeder
│   ├── config.py            # Directory & app configurations
│   ├── models.py            # SQLAlchemy models (User, Announcement, Recording, Schedule, TTSAnnouncement, Log, Setting)
│   ├── audio/
│   │   ├── player.py        # Hardware Audio Player & Queue Manager
│   │   ├── paths.py         # Resolves audio across uploads/recordings/generated
│   │   └── recorder.py      # USB Microphone Audio Recorder
│   ├── tts/
│   │   ├── engine.py        # Offline synthesis (Piper, eSpeak NG, Pico) & WAV normalisation
│   │   └── voices.py        # Offline voice model discovery & manifest overrides
│   ├── scheduler/
│   │   └── engine.py        # APScheduler background runner
│   ├── routes/              # Auth, Dashboard, Announcements, Audio, TTS, Schedules, Queue, Logs, Settings, API
│   ├── static/              # CSS, JS, Fonts & Chart renderers (Offline)
│   └── templates/           # Jinja2 HTML templates
├── database/                # SQLite database (trumpa.db)
├── audio/                   # Audio uploads, recordings & TTS-generated WAVs
│   └── generated/           # Text-to-speech output (+ previews/)
├── voices/                  # Piper .onnx voice models + voices.json overrides
├── logs/                    # System logs
├── backups/                 # Database backups
├── requirements.txt         # Dependencies
├── run.py                   # Production server entry point
├── install.sh               # RPi 5 auto-installer
└── trumpa.service           # Systemd boot service
```
