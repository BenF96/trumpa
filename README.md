# TRUMPA - Offline Public Announcement Management System (v1.57)

Version format: `MAJOR.DEPLOYS.COMMIT` (1 · number of deployed updates · GitHub commit ID of the running code), e.g. `1.34.ee44210`. `MAJOR.DEPLOYS` is set in `app/version.py`; the commit ID is read from git when the app starts and is shown in the sidebar, the dashboard's System Specs card and `/api/health`.

**TRUMPA** is a completely offline, autonomous Public Announcement Management System for a dedicated 64-bit ARM Linux device (Debian 13 "trixie", labwc desktop) with a touchscreen and speakers.

---

## 🌟 Key Features

1. **100% Offline Web Dashboard**
   - Zero internet connectivity required. All assets (Bootstrap 5, custom CSS, Chart.js, FontAwesome icons and fonts) are bundled locally.
   - Dynamic dark & light mode switcher.
   - System resource monitor (CPU, RAM, Disk Space via `psutil`) and live system specs (OS, kernel, CPU, memory).
   - Screen standby: after the idle time set in **Settings → Session Timeout** (default 5 minutes) the screen powers off; a tap turns it back on without signing out.
   - Remote access: **Settings → Open TRUMPA on a PC or Phone** shows the device's current address (e.g. `http://10.195.68.185:5000`) with a QR code to scan from a phone on the same network. The QR code is generated offline by the bundled [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) library (MIT, `app/static/vendor/qrcode-generator`).
   - Phone/PC microphone: TRUMPA also listens on **https://<device-ip>:5443** (self-signed certificate made on the device, stored in `database/tls/`; set `HTTPS_PORT=0` to turn it off). Browsers only allow the microphone on https pages, so open this address (the Settings QR code does) to record with a phone's or PC's own microphone in Voice Studio. Phones warn once about the certificate: Advanced, then Proceed.
   - Closing the TRUMPA window (or the browser) signs out; the next visit starts at the login page.

2. **Announcement Management**
   - Categorized announcements (General, Emergency, Daily Routine, Event, Safety, Custom).
   - Audio file assignment (MP3, WAV, OGG) with automatic duration calculation using `mutagen`.

3. **Hardware Microphone Recording**
   - Direct audio recording from USB microphones or external sound cards using `sounddevice` and `numpy`.
   - Real-time recording controls (Start, Pause, Resume, Stop) with soundwave animation.
   - Clean 44.1kHz 16-bit PCM WAV export directly to local device storage (`/audio/recordings/`).

4. **Offline Text-to-Speech (TTS)**
   - Type an announcement and render it to a `.wav` entirely on-device — no internet, no cloud API.
   - Engine auto-detection in preference order: **Piper TTS** (neural) → **eSpeak NG** → **Pico TTS** → Windows SAPI (dev hosts only).
   - Male/female voice selection, speech speed (0.5×–2.0×), and volume control, with **Preview before saving**.
   - Output normalised to mono 16-bit PCM at 22,050 Hz into `/audio/generated/`; filenames are never overwritten.
   - Generated audio is mirrored into the announcement playlist and can be played now, queued, or scheduled (Once/Daily/Weekly/Monthly).
   - Draft → Generated → Scheduled → Archived lifecycle, plus duplicate, search, filter, and WAV export.

5. **Hardware Audio Playback Engine**
   - Direct hardware audio output through PipeWire / PulseAudio (3.5mm jack, HDMI, USB DAC, Bluetooth speakers).
   - Interactive player bar: Play, Pause, Resume, Stop, Seek slider, Volume control (0-100%), and Playback Queue.

6. **Automated Scheduler Engine**
   - Powered by `APScheduler`.
   - Schedules repeat logic: Daily, Weekly (select day of week), Specific Date, or One-time playback.
   - Text-to-speech announcements carry their own schedule (Once/Daily/Weekly/Monthly) and play automatically.
   - Background thread auto-executes announcements at precise scheduled times without user interaction.
   - Missed schedule auto-recovery and event logging into SQLite.

7. **System Audit Logs**
   - Categorized logs (Playback, Recording, TTS, Schedule, System, Error).

8. **Boot Automation**
   - Includes `install.sh` and `trumpa.service` systemd unit file for auto-starting the server and scheduler when the device boots.
   - `setup_desktop_app.sh` adds the TRUMPA desktop shortcut, menu entry, taskbar icon and opens the app at startup.

---

## 🛠️ Technology Stack

- **Backend**: Python 3, Flask, Flask-SQLAlchemy, Flask-Login, Waitress WSGI
- **Database**: SQLite3
- **Scheduler**: APScheduler
- **Audio Stack**: `sounddevice`, `scipy`, `numpy`, `pygame.mixer`, `mutagen`, PipeWire / PulseAudio
- **Frontend**: HTML5, Vanilla CSS3 (Custom Glassmorphic Design System), Bootstrap 5, Chart.js, FontAwesome (bundled)

---

## 🚀 Quick Setup Guide

### 1. Transfer Code to the Device
Clone or copy the TRUMPA project files into `/home/trumpa/Trumpa`.

### 2. Run Automated Installer & Service Setup
```bash
cd /home/trumpa/Trumpa
chmod +x install.sh
sudo ./install.sh
```

### 3. Desktop App, or Kiosk Mode

**To add the TRUMPA desktop app (shortcut, menu entry, taskbar icon, opens at startup):**
```bash
./setup_desktop_app.sh
```

**To enable fullscreen kiosk auto-start on boot instead:**
```bash
chmod +x setup_kiosk.sh
./setup_kiosk.sh
```

**To remove / disable fullscreen kiosk mode (revert to normal desktop):**
```bash
chmod +x remove_kiosk.sh
./remove_kiosk.sh
```

### 4. Enable Desktop Auto-Login
1. Open the system configuration tool:
   ```bash
   sudo raspi-config
   ```
2. Select **System Options** → **Boot / Auto Login** → **Desktop Autologin**.
3. Select **Finish** and reboot:
   ```bash
   sudo reboot
   ```

After rebooting, the device automatically starts the background server service and opens the TRUMPA app (or the fullscreen kiosk dashboard, if kiosk mode is enabled).

---

### 5. Access Dashboard Remotely
Once installation completes, open any web browser on your local network:
```
http://<device-ip>:5000
```
Default Credentials (change the password on first sign-in under **Profile**):
- **Username**: `admin`
- **Password**: `admin123`

---

## 📁 Directory Architecture

```
Trumpa/
├── app/
│   ├── __init__.py          # Flask app factory & DB seeder
│   ├── config.py            # Directory & app configurations
│   ├── models.py            # SQLAlchemy models (User, Announcement, Recording, Schedule, TTSAnnouncement, Log, Setting)
│   ├── session_timeout.py   # Idle standby timeout setting
│   ├── display_power.py     # Turns the device's screen off/on for standby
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
│   ├── static/              # CSS, JS, logo, bundled FontAwesome & Chart renderers (Offline)
│   └── templates/           # Jinja2 HTML templates
├── branding/                # TRUMPA icon and wordmark (dark / light)
├── database/                # SQLite database (trumpa.db)
├── audio/                   # Audio uploads, recordings & TTS-generated WAVs
│   └── generated/           # Text-to-speech output (+ previews/)
├── voices/                  # Piper .onnx voice models + voices.json overrides
├── logs/                    # System logs
├── backups/                 # Database backup folder
├── requirements.txt         # Dependencies
├── run.py                   # Production server entry point
├── install.sh               # Device auto-installer
├── setup_desktop_app.sh     # Desktop shortcut, menu entry, taskbar icon & autostart
└── trumpa.service           # Systemd boot service
```
