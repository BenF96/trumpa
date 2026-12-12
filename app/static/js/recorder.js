/* TRUMPA Microphone Voice Studio Engine - Direct Voice Recording & Auto Save */

let visualizerMode = 'waveform'; // 'waveform' or 'spectrum'
let studioState = 'idle'; // 'idle', 'recording', 'paused', 'testing'

// Web Audio API State
let audioCtx = null;
let micStream = null;
let micSource = null;
let micGainNode = null;
let analyser = null;
let scriptProcessor = null;
let recordedChunks = [];
let audioSampleRate = 44100;

// Hardware Polling & Timing State
let hwPollInterval = null;
let recStartTime = 0;
let recPauseDuration = 0;
let recPauseStart = 0;
let timerAnimationId = null;
let visualizerAnimationId = null;

// UI Elements
const btnStart = document.getElementById('btn-start-record');
const btnPause = document.getElementById('btn-pause-record');
const btnSave = document.getElementById('btn-save-record');
const btnStop = document.getElementById('btn-stop-record');
const btnCancel = document.getElementById('btn-cancel-record');
const timerDisplay = document.getElementById('rec-timer-display');
const recDotBeacon = document.getElementById('rec-dot-beacon');
const recSubStatus = document.getElementById('rec-sub-status');
const statusBadge = document.getElementById('studio-status-badge');
const vuMeterBar = document.getElementById('rec-vu-meter-bar');
const peakDbDisplay = document.getElementById('peak-db-display');
const clipIndicator = document.getElementById('clip-indicator');
const gainSlider = document.getElementById('input-gain-slider');
const gainLabel = document.getElementById('gain-label');
const btnMicTest = document.getElementById('btn-mic-test');
const visCanvas = document.getElementById('studio-visualizer-canvas');
const recDeviceSelect = document.getElementById('rec-device-select');
const recTitleInput = document.getElementById('rec-title-input');
const recNotesInput = document.getElementById('rec-notes-input');
const saveAlertContainer = document.getElementById('save-alert-container');

// Init
// ---------------- Phone / PC microphone over https ----------------
// Browsers only allow the microphone on secure pages (https, or localhost on
// the device itself). Opened over plain http from a phone, the browser mic is
// blocked and "Auto" falls back to the device's own microphone.
function secureMicUrl() {
    const port = window.TRUMPA_HTTPS_PORT;
    if (window.isSecureContext || !port) return null;
    return `https://${location.hostname}:${port}${location.pathname}`;
}

function browserMicBlockedReason() {
    if (window.isSecureContext) return null;
    const url = secureMicUrl();
    return url
        ? `This page was opened over http, where browsers block the microphone. Open ${url} to record with this device's microphone.`
        : 'Browsers only allow the microphone on https pages, and secure access is not available on this TRUMPA device.';
}

function showSecureMicNotice() {
    if (window.isSecureContext) return;
    const box = document.getElementById('hw-device-box');
    if (!box || document.getElementById('secure-mic-notice')) return;
    const url = secureMicUrl();
    const div = document.createElement('div');
    div.id = 'secure-mic-notice';
    div.className = 'col-12';
    div.innerHTML = url
        ? `<div class="secure-mic-notice"><i class="fas fa-microphone-slash me-2"></i>
             <span>This phone's or PC's microphone is blocked on this http address, so recordings use the
             TRUMPA device's microphone. To record with this device's microphone, open the secure address.</span>
             <a class="btn btn-primary btn-sm" href="${url}"><i class="fas fa-lock me-1"></i> Use this device's microphone</a></div>`
        : `<div class="secure-mic-notice"><i class="fas fa-microphone-slash me-2"></i>
             <span>This phone's or PC's microphone is blocked on this http address, so recordings use the TRUMPA
             device's microphone.</span></div>`;
    box.parentNode.insertBefore(div, box);
}

document.addEventListener('DOMContentLoaded', () => {
    showSecureMicNotice();
    initVisualizerCanvas();
    initEventListeners();
    startVisualizerLoop();
    loadLibraryRecordings();
});

function getCsrfToken() {
    return document.getElementById('csrf_token_val')?.value ||
           document.querySelector('input[name="csrf_token"]')?.value ||
           '';
}

function setVisualizerMode(mode) {
    visualizerMode = mode;
    const btnWave = document.getElementById('vis-mode-wave');
    const btnBars = document.getElementById('vis-mode-bars');
    if (btnWave) btnWave.classList.toggle('active', mode === 'waveform');
    if (btnBars) btnBars.classList.toggle('active', mode === 'spectrum');
}

// Event Listeners
function initEventListeners() {
    if (btnStart) btnStart.addEventListener('click', startRecording);
    if (btnPause) btnPause.addEventListener('click', togglePauseRecording);
    if (btnSave) btnSave.addEventListener('click', saveRecording);
    if (btnStop) btnStop.addEventListener('click', saveRecording);
    if (btnCancel) btnCancel.addEventListener('click', discardRecording);

    if (gainSlider) {
        gainSlider.addEventListener('input', (e) => {
            const val = parseFloat(e.target.value);
            const db = Math.round(20 * Math.log10(val));
            if (gainLabel) gainLabel.innerText = `${Math.round(val * 100)}% (${db >= 0 ? '+' : ''}${db}dB)`;
            if (micGainNode && audioCtx) {
                try { micGainNode.gain.setValueAtTime(val, audioCtx.currentTime); } catch (err) {}
            }
            fetch('/api/recorder/gain', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
                body: JSON.stringify({ gain: val })
            }).catch(() => {});
        });
    }

    if (btnMicTest) {
        btnMicTest.addEventListener('click', () => {
            if (studioState === 'testing') {
                stopMicTest();
            } else if (studioState === 'idle') {
                startMicTest();
            }
        });
    }

    if (recDeviceSelect) {
        recDeviceSelect.addEventListener('change', () => {
            if (studioState === 'testing') {
                startMicTest();
            }
        });
    }

    // Global Keyboard Shortcuts
    window.addEventListener('keydown', (e) => {
        if (['input', 'textarea', 'select'].includes(document.activeElement.tagName.toLowerCase())) return;
        if (e.code === 'Space') {
            e.preventDefault();
            if (studioState === 'idle' || studioState === 'testing') startRecording();
            else if (studioState === 'recording' || studioState === 'paused') saveRecording();
        } else if (e.code === 'KeyP') {
            e.preventDefault();
            if (studioState === 'recording' || studioState === 'paused') togglePauseRecording();
        } else if (e.code === 'Escape') {
            if (studioState === 'recording' || studioState === 'paused') discardRecording();
        }
    });
}

// ---------------- Visualizer Setup ----------------
let canvasCtx = null;
function initVisualizerCanvas() {
    if (!visCanvas) return;
    visCanvas.width = (visCanvas.parentElement ? visCanvas.parentElement.clientWidth : 800) * (window.devicePixelRatio || 1);
    visCanvas.height = (visCanvas.parentElement ? visCanvas.parentElement.clientHeight : 180) * (window.devicePixelRatio || 1);
    canvasCtx = visCanvas.getContext('2d');
}

window.addEventListener('resize', () => {
    initVisualizerCanvas();
});

function startVisualizerLoop() {
    function render() {
        if (canvasCtx && visCanvas) {
            const w = visCanvas.width;
            const h = visCanvas.height;

            // Clear with dark subtle background
            canvasCtx.fillStyle = '#0b0f19';
            canvasCtx.fillRect(0, 0, w, h);

            if (studioState === 'recording' || studioState === 'testing') {
                if (analyser) {
                    // Real Live Web Audio Stream Rendering
                    if (visualizerMode === 'waveform') {
                        const bufferLength = analyser.fftSize;
                        const dataArray = new Uint8Array(bufferLength);
                        analyser.getByteTimeDomainData(dataArray);

                        // Center grid line
                        canvasCtx.lineWidth = 1;
                        canvasCtx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
                        canvasCtx.beginPath();
                        canvasCtx.moveTo(0, h / 2);
                        canvasCtx.lineTo(w, h / 2);
                        canvasCtx.stroke();

                        // Waveform Line
                        canvasCtx.lineWidth = 2.5;
                        const strokeColor = studioState === 'recording' ? '#ef4444' : '#38bdf8';
                        canvasCtx.strokeStyle = strokeColor;
                        canvasCtx.shadowBlur = 10;
                        canvasCtx.shadowColor = strokeColor;
                        canvasCtx.beginPath();

                        const sliceWidth = w / bufferLength;
                        let x = 0;
                        for (let i = 0; i < bufferLength; i++) {
                            const v = dataArray[i] / 128.0;
                            const y = (v * h) / 2;
                            if (i === 0) canvasCtx.moveTo(x, y);
                            else canvasCtx.lineTo(x, y);
                            x += sliceWidth;
                        }
                        canvasCtx.stroke();
                        canvasCtx.shadowBlur = 0;

                    } else {
                        // Frequency Spectrum Bars
                        const bufferLength = analyser.frequencyBinCount;
                        const dataArray = new Uint8Array(bufferLength);
                        analyser.getByteFrequencyData(dataArray);

                        const barCount = 48;
                        const step = Math.floor(bufferLength / barCount) || 1;
                        const barWidth = (w / barCount) - 3;

                        for (let i = 0; i < barCount; i++) {
                            const val = dataArray[i * step] / 255.0;
                            const barHeight = Math.min(h - 15, Math.max(6, val * (h - 20)));
                            const x = i * (barWidth + 3) + 2;
                            const y = h - barHeight;

                            const grad = canvasCtx.createLinearGradient(0, h, 0, 0);
                            grad.addColorStop(0, '#10b981');
                            grad.addColorStop(0.65, '#38bdf8');
                            grad.addColorStop(1, '#ef4444');

                            canvasCtx.fillStyle = grad;
                            canvasCtx.fillRect(x, y, barWidth, barHeight);
                        }
                    }

                } else {
                    // Simulated Hardware Harmonic Scope fallback
                    const rms = window._lastHwRms || 0;
                    const time = Date.now() * 0.005;

                    if (visualizerMode === 'waveform') {
                        canvasCtx.lineWidth = 2.5;
                        const strokeColor = studioState === 'recording' ? '#ef4444' : '#38bdf8';
                        canvasCtx.strokeStyle = strokeColor;
                        canvasCtx.shadowBlur = 10;
                        canvasCtx.shadowColor = strokeColor;
                        canvasCtx.beginPath();

                        const activeAmp = Math.max(0.04, rms) * (h * 0.45);
                        for (let x = 0; x <= w; x += 4) {
                            const wave1 = Math.sin(x * 0.025 + time) * activeAmp;
                            const wave2 = Math.cos(x * 0.06 - time * 1.2) * (activeAmp * 0.5);
                            const y = (h / 2) + wave1 + wave2;
                            if (x === 0) canvasCtx.moveTo(x, y);
                            else canvasCtx.lineTo(x, y);
                        }
                        canvasCtx.stroke();
                        canvasCtx.shadowBlur = 0;
                    } else {
                        const barCount = 48;
                        const barWidth = (w / barCount) - 3;
                        const activeAmp = Math.max(0.05, rms * 2.5);

                        for (let i = 0; i < barCount; i++) {
                            const harmonic = Math.sin(i * 0.22 + time * 2.0) * 0.3 + 0.7;
                            const barHeight = Math.min(h - 15, Math.max(6, activeAmp * harmonic * (h - 25)));
                            const x = i * (barWidth + 3) + 2;
                            const y = h - barHeight;

                            const grad = canvasCtx.createLinearGradient(0, h, 0, 0);
                            grad.addColorStop(0, '#10b981');
                            grad.addColorStop(0.65, '#38bdf8');
                            grad.addColorStop(1, '#ef4444');

                            canvasCtx.fillStyle = grad;
                            canvasCtx.fillRect(x, y, barWidth, barHeight);
                        }
                    }
                }

            } else {
                // Idle Flatline
                canvasCtx.lineWidth = 1.5;
                canvasCtx.strokeStyle = 'rgba(56, 189, 248, 0.25)';
                canvasCtx.beginPath();
                canvasCtx.moveTo(0, h / 2);
                canvasCtx.lineTo(w, h / 2);
                canvasCtx.stroke();
                updateVUMeter(0);
            }
        }
        visualizerAnimationId = requestAnimationFrame(render);
    }
    render();
}

function updateVUMeter(linearLevel) {
    const clamped = Math.max(0.0001, Math.min(1.0, linearLevel * (gainSlider ? parseFloat(gainSlider.value) : 1.0)));
    const db = Math.max(-60, Math.round(20 * Math.log10(clamped)));
    // Map logarithmic dB scale (-60 dB to 0 dB) to percentage (0% to 100%) matching UI ticks
    const pct = Math.max(0, Math.min(100, Math.round(((db + 60) / 60) * 100)));

    if (vuMeterBar) vuMeterBar.style.width = pct + '%';
    if (peakDbDisplay) peakDbDisplay.innerText = `${db >= 0 ? '0' : db} dB`;

    if (clipIndicator) {
        clipIndicator.classList.toggle('active', clamped >= 0.95 || db >= -1);
    }
}

// ---------------- Web Audio Stream Management ----------------
async function setupWebAudioStream() {
    try {
        let stream = null;
        try {
            stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    // Browser voice processing ducks and gates speech; take the raw mic signal.
                    echoCancellation: false,
                    noiseSuppression: false,
                    autoGainControl: false,
                    channelCount: 1
                }
            });
        } catch (mediaErr) {
            // Fallback to basic audio constraint if explicit options fail on device
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        }
        micStream = stream;

        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioContextClass();
        // The click's user activation may have expired while awaiting the mic prompt;
        // a suspended context never fires onaudioprocess and records nothing.
        if (audioCtx.state === 'suspended') {
            try { await audioCtx.resume(); } catch (e) {}
        }
        audioSampleRate = audioCtx.sampleRate;

        micSource = audioCtx.createMediaStreamSource(stream);

        // Web Audio Gain Node for live input gain amplification
        micGainNode = audioCtx.createGain();
        const initialGain = gainSlider ? parseFloat(gainSlider.value) : 1.0;
        micGainNode.gain.setValueAtTime(initialGain, audioCtx.currentTime);

        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 2048;
        analyser.smoothingTimeConstant = 0.8;

        // ScriptProcessor for raw PCM chunk buffering
        scriptProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
        recordedChunks = [];

        scriptProcessor.onaudioprocess = (e) => {
            if (studioState !== 'recording' && studioState !== 'testing') return;

            // inputData is already post-gain: this node sits downstream of
            // micGainNode, so multiplying by the slider again would square the
            // gain and clip the take into distortion at any setting above 1.0.
            const inputData = e.inputBuffer.getChannelData(0);

            // Calculate live level
            let sumSq = 0;
            let peak = 0;
            const chunk = new Float32Array(inputData.length);
            for (let i = 0; i < inputData.length; i++) {
                const s = inputData[i];
                chunk[i] = s;
                sumSq += s * s;
                const absVal = Math.abs(s);
                if (absVal > peak) peak = absVal;
            }

            const rms = Math.sqrt(sumSq / inputData.length);
            updateVUMeter(rms);

            if (studioState === 'recording') {
                recordedChunks.push(chunk);
            }
        };

        micSource.connect(micGainNode);
        micGainNode.connect(analyser);
        analyser.connect(scriptProcessor);
        // Silent connection to destination to keep audio process alive without feedback
        const nullGain = audioCtx.createGain();
        nullGain.gain.value = 0;
        scriptProcessor.connect(nullGain);
        nullGain.connect(audioCtx.destination);

        return true;
    } catch (err) {
        console.warn('Web Audio mic access notice:', err);
        return false;
    }
}

function stopWebAudioStream() {
    if (scriptProcessor) {
        try { scriptProcessor.disconnect(); } catch (e) {}
        scriptProcessor = null;
    }
    if (micGainNode) {
        try { micGainNode.disconnect(); } catch (e) {}
        micGainNode = null;
    }
    if (micSource) {
        try { micSource.disconnect(); } catch (e) {}
        micSource = null;
    }
    if (analyser) {
        try { analyser.disconnect(); } catch (e) {}
        analyser = null;
    }
    if (micStream) {
        try {
            micStream.getTracks().forEach(t => t.stop());
        } catch (e) {}
        micStream = null;
    }
    if (audioCtx) {
        try { audioCtx.close(); } catch (e) {}
        audioCtx = null;
    }
}

// ---------------- Start Recording ----------------
async function startRecording() {
    stopMicTest();

    const devId = recDeviceSelect ? recDeviceSelect.value : 'auto';
    const gainVal = gainSlider ? parseFloat(gainSlider.value) : 1.0;

    // 1. Start browser microphone audio context (if auto or browser)
    let browserMicActive = false;
    if (devId === 'auto' || devId === 'browser') {
        browserMicActive = await setupWebAudioStream();
    }

    // 2. Also start server hardware recording (if auto or specific hardware device)
    let hwStartError = null;
    if (devId === 'auto' || devId !== 'browser') {
        try {
            const hwDev = devId === 'auto' ? null : devId;
            const hwRes = await fetch('/api/recorder/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
                body: JSON.stringify({ device_id: hwDev, gain: gainVal, sample_rate: 44100 })
            });
            const hwData = await hwRes.json();
            if (!hwData.success) hwStartError = hwData.message || 'Hardware input could not be started.';
        } catch (e) {
            hwStartError = 'Could not reach the recorder service.';
        }
    }

    // Refuse to "record" when no input source actually started - otherwise the
    // user gets a timer running over silence and a misleading "saved" message.
    if (!browserMicActive && (devId === 'browser' || hwStartError)) {
        stopWebAudioStream();
        const reason = devId === 'browser'
            ? (browserMicBlockedReason() || 'Browser microphone unavailable (permission denied or no microphone found).')
            : hwStartError;
        if (recSubStatus) recSubStatus.innerText = 'Recording not started: ' + reason;
        alert('Recording not started.\n\n' + reason);
        studioState = 'idle';
        updateUIState();
        return;
    }

    studioState = 'recording';
    recStartTime = Date.now();
    recPauseDuration = 0;
    updateUIState();
    startTimer();
    startHwPolling();

    if (recSubStatus) {
        recSubStatus.innerText = browserMicActive ?
            "Recording live from this phone's / PC's microphone..." :
            (window.isSecureContext ? 'Recording live from hardware input...'
                                    : "Recording from the TRUMPA device's microphone (this phone's microphone needs the secure https address)...");
    }
}

function togglePauseRecording() {
    if (studioState === 'recording') {
        studioState = 'paused';
        recPauseStart = Date.now();
        fetch('/api/recorder/pause', { method: 'POST', headers: { 'X-CSRFToken': getCsrfToken() } }).catch(() => {});
        updateUIState();
    } else if (studioState === 'paused') {
        studioState = 'recording';
        recPauseDuration += (Date.now() - recPauseStart);
        fetch('/api/recorder/resume', { method: 'POST', headers: { 'X-CSRFToken': getCsrfToken() } }).catch(() => {});
        updateUIState();
    }
}

// ---------------- Save Recording to Library Flow ----------------
async function saveRecording() {
    if (studioState !== 'recording' && studioState !== 'paused') {
        alert('Please click "Start Record" first to record audio before saving.');
        return;
    }

    let customTitle = (recTitleInput ? recTitleInput.value : '').trim();
    const notes = (recNotesInput ? recNotesInput.value : '').trim();

    let filename = '';
    if (customTitle) {
        if (!customTitle.toLowerCase().endsWith('.wav')) {
            customTitle += '.wav';
        }
        filename = customTitle;
    } else {
        const timestamp = new Date().toISOString().replace(/[-:T.]/g, '').slice(0, 14);
        filename = `rec_${timestamp}.wav`;
    }

    if (btnSave) {
        btnSave.disabled = true;
        btnSave.innerHTML = '<i class="fas fa-spinner fa-spin me-2"></i> Saving...';
    }
    if (btnStop) btnStop.disabled = true;
    if (recSubStatus) recSubStatus.innerText = 'Saving audio recording to library...';

    const hasBrowserChunks = recordedChunks && recordedChunks.length > 0;

    try {
        let saveSuccess = false;
        let savedData = null;

        if (hasBrowserChunks) {
            // Encode client browser audio to 16-bit PCM WAV
            const wavBlob = encodeWAV(recordedChunks, audioSampleRate || 44100);
            const formData = new FormData();
            formData.append('audio_data', wavBlob, filename);
            formData.append('filename', filename);
            formData.append('notes', notes);
            formData.append('csrf_token', getCsrfToken());

            // Cancel server hardware recorder in parallel so it doesn't race or overwrite
            fetch('/api/recorder/cancel', {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken() }
            }).catch(() => {});

            let res = await fetch('/api/recorder/upload', {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken() },
                body: formData
            });
            if (res.status === 404) {
                res = await fetch('/audio/studio/upload', {
                    method: 'POST',
                    headers: { 'X-CSRFToken': getCsrfToken() },
                    body: formData
                });
            }
            savedData = await res.json();
            saveSuccess = savedData && savedData.success;

        } else {
            // Fallback: stop & save server hardware audio
            const res = await fetch('/api/recorder/stop', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
                body: JSON.stringify({ filename, notes })
            });
            savedData = await res.json();
            saveSuccess = savedData && savedData.success;
        }

        if (saveSuccess) {
            stopTimer();
            stopHwPolling();
            stopWebAudioStream();
            studioState = 'idle';
            updateUIState();

            // Refresh library table from server to guarantee sync
            await loadLibraryRecordings();

            if (timerDisplay) timerDisplay.innerText = '00:00.00';
            if (recSubStatus) {
                recSubStatus.innerText = savedData.warning
                    ? `Saved ${savedData.filename} (${savedData.duration}s) - ${savedData.warning}`
                    : `Saved to Library: ${savedData.filename} (${savedData.duration}s)`;
            }

            // Clear inputs for next take
            if (recTitleInput) recTitleInput.value = '';
            if (recNotesInput) recNotesInput.value = '';

            // Show celebratory alert banner
            showSaveSuccessAlert(savedData.recording || { filename: savedData.filename, duration: savedData.duration });
        } else {
            alert('Save error: ' + (savedData?.message || 'Could not save recording'));
            if (recSubStatus) recSubStatus.innerText = 'Error saving recording';
            studioState = 'idle';
            stopWebAudioStream();
            updateUIState();
        }

    } catch (e) {
        alert('Error saving recording: ' + e.message);
        if (recSubStatus) recSubStatus.innerText = 'Connection error while saving';
        studioState = 'idle';
        stopWebAudioStream();
        updateUIState();
    }
}

function showSaveSuccessAlert(rec) {
    if (!saveAlertContainer || !rec) return;
    saveAlertContainer.innerHTML = `
        <div class="alert alert-success alert-dismissible fade show d-flex flex-wrap align-items-center justify-content-between gap-2 shadow-sm border border-success border-opacity-25" role="alert">
            <div class="d-flex align-items-center gap-2">
                <i class="fas fa-check-circle fs-5 text-success"></i>
                <div>
                    <strong>Voice Recording Saved!</strong>
                    <span class="ms-1 font-monospace">${rec.filename}</span>
                    <span class="badge bg-success bg-opacity-25 text-success ms-2 font-monospace">${rec.duration}s</span>
                </div>
            </div>
            <div class="d-flex align-items-center gap-2">
                <button type="button" class="btn btn-sm btn-success" onclick="playOnSpeakers('${rec.filename}')">
                    <i class="fas fa-volume-high me-1"></i> Play
                </button>
                <button type="button" class="btn btn-sm btn-danger" onclick="broadcastRecording('${rec.filename}')">
                    <i class="fas fa-tower-broadcast me-1"></i> Broadcast
                </button>
                <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
            </div>
        </div>
    `;
    setTimeout(() => {
        const bsAlert = saveAlertContainer.querySelector('.alert');
        if (bsAlert && window.bootstrap && bootstrap.Alert) {
            const a = bootstrap.Alert.getInstance(bsAlert) || new bootstrap.Alert(bsAlert);
            a.close();
        }
    }, 8000);
}

function discardRecording() {
    stopTimer();
    stopHwPolling();
    stopWebAudioStream();
    fetch('/api/recorder/cancel', {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() }
    }).catch(() => {});
    studioState = 'idle';
    updateUIState();
    if (timerDisplay) timerDisplay.innerText = '00:00.00';
    if (recSubStatus) recSubStatus.innerText = 'Recording discarded';
}

// ---------------- Live Mic Test Mode ----------------
async function startMicTest() {
    studioState = 'testing';
    updateUIState();
    if (recSubStatus) recSubStatus.innerText = 'Microphone live monitor active (Speak to test input level)';

    const devId = recDeviceSelect ? recDeviceSelect.value : 'auto';
    const gainVal = gainSlider ? parseFloat(gainSlider.value) : 1.0;

    if (devId === 'auto' || devId === 'browser') {
        await setupWebAudioStream();
    } else {
        try {
            await fetch('/api/recorder/test-input', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
                body: JSON.stringify({ active: true, device_id: devId, gain: gainVal })
            });
            startHwPolling();
        } catch (e) {}
    }
}

function stopMicTest() {
    if (studioState === 'testing') {
        studioState = 'idle';
        stopHwPolling();
        stopWebAudioStream();
        fetch('/api/recorder/test-input', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({ active: false })
        }).catch(() => {});
        updateUIState();
        if (recSubStatus) recSubStatus.innerText = 'Ready to capture and save directly to library';
    }
}

// ---------------- UI State Handler ----------------
function updateUIState() {
    const isRecordingOrPaused = (studioState === 'recording' || studioState === 'paused');

    if (btnStart) btnStart.disabled = isRecordingOrPaused;
    if (btnPause) {
        btnPause.disabled = !isRecordingOrPaused;
        btnPause.innerHTML = studioState === 'paused' ? '<i class="fas fa-play me-2"></i> Resume' : '<i class="fas fa-pause me-2"></i> Pause';
    }
    if (btnSave) {
        btnSave.disabled = !isRecordingOrPaused;
        btnSave.innerHTML = '<i class="fas fa-save me-2"></i> Save Recording';
    }
    if (btnStop) {
        btnStop.disabled = !isRecordingOrPaused;
    }
    if (btnCancel) btnCancel.disabled = !isRecordingOrPaused;

    if (recDotBeacon) recDotBeacon.classList.toggle('d-none', studioState !== 'recording');

    if (statusBadge) {
        if (studioState === 'recording') {
            statusBadge.className = 'badge-status badge-playing';
            statusBadge.innerText = 'RECORDING LIVE';
            if (recSubStatus) recSubStatus.innerText = 'Recording live to library buffer...';
        } else if (studioState === 'paused') {
            statusBadge.className = 'badge-status badge-warning';
            statusBadge.innerText = 'PAUSED';
            if (recSubStatus) recSubStatus.innerText = 'Recording paused';
        } else if (studioState === 'testing') {
            statusBadge.className = 'badge-status badge-info';
            statusBadge.innerText = 'TEST MONITOR';
        } else {
            statusBadge.className = 'badge-status badge-stopped';
            statusBadge.innerText = 'READY';
        }
    }

    if (btnMicTest) {
        btnMicTest.classList.toggle('btn-info', studioState === 'testing');
        btnMicTest.classList.toggle('btn-outline-secondary', studioState !== 'testing');
    }
}

// ---------------- Timer Logic ----------------
function startTimer() {
    function tick() {
        if (studioState === 'recording') {
            const elapsed = Date.now() - recStartTime - recPauseDuration;
            const ms = Math.floor((elapsed % 1000) / 10);
            const secs = Math.floor(elapsed / 1000) % 60;
            const mins = Math.floor(elapsed / 60000);
            if (timerDisplay) {
                timerDisplay.innerText = `${mins < 10 ? '0' : ''}${mins}:${secs < 10 ? '0' : ''}${secs}.${ms < 10 ? '0' : ''}${ms}`;
            }
        }
        timerAnimationId = requestAnimationFrame(tick);
    }
    tick();
}

function stopTimer() {
    if (timerAnimationId) cancelAnimationFrame(timerAnimationId);
}

// ---------------- Hardware Poller ----------------
function startHwPolling() {
    stopHwPolling();
    hwPollInterval = setInterval(async () => {
        try {
            const res = await fetch('/api/recorder/status');
            const data = await res.json();
            window._lastHwRms = data.rms_level || 0;
            if (!analyser) {
                updateVUMeter(data.rms_level || 0);
            }
            if (data.is_clipping && clipIndicator) {
                clipIndicator.classList.add('active');
            }
        } catch (e) {
            console.warn('Hardware poll error:', e);
        }
    }, 120);
}

function stopHwPolling() {
    if (hwPollInterval) {
        clearInterval(hwPollInterval);
        hwPollInterval = null;
    }
}

// ---------------- Voice Recordings Library Actions ----------------
async function playOnSpeakers(filename) {
    if (!filename) return;
    try {
        const res = await fetch('/api/player/play', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({ audio_file: filename, title: filename })
        });
        const data = await res.json();
        if (!data.status && !data.success) {
            alert('Playback notice: ' + (data.message || 'Could not play'));
        }
    } catch (e) {
        console.error('Play error:', e);
    }
}

async function broadcastRecording(filename) {
    if (!filename) return;
    try {
        const res = await fetch('/audio/studio/broadcast', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({ filename: filename, title: filename })
        });
        const data = await res.json();
        alert(data.success ? `Broadcast started for '${filename}'!` : 'Broadcast Error: ' + data.message);
    } catch (e) {
        alert('Broadcast failed: ' + e.message);
    }
}

async function queueRecording(filename) {
    if (!filename) return;
    try {
        const res = await fetch('/audio/studio/queue', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({ filename: filename, title: filename })
        });
        const data = await res.json();
        alert(data.success ? `'${filename}' added to Playback Queue.` : 'Queue Error: ' + data.message);
    } catch (e) {
        alert('Queue failed: ' + e.message);
    }
}

function openEditRecordingModal(filename, notes = '') {
    const srcInput = document.getElementById('save-rec-source-filename');
    const nameInput = document.getElementById('save-rec-filename');
    const notesInput = document.getElementById('save-rec-notes');

    if (srcInput) srcInput.value = filename;
    if (nameInput) nameInput.value = filename;
    if (notesInput) notesInput.value = notes || '';

    const modalEl = document.getElementById('saveRecordingModal');
    if (modalEl && window.bootstrap && bootstrap.Modal) {
        let modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
        modal.show();
    }
}

function openPromoteAnnouncementModal(filename) {
    const srcInput = document.getElementById('promote-source-filename');
    const titleInput = document.getElementById('promote-title');
    if (srcInput) srcInput.value = filename;
    if (titleInput) titleInput.value = filename.replace(/\.wav$/i, '').replace(/_/g, ' ');

    const modalEl = document.getElementById('promoteAnnouncementModal');
    if (modalEl && window.bootstrap && bootstrap.Modal) {
        let modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
        modal.show();
    }
}

function openScheduleBroadcastModal(filename) {
    const srcInput = document.getElementById('sched-source-filename');
    const titleInput = document.getElementById('sched-custom-title');
    if (srcInput) srcInput.value = filename;
    if (titleInput) titleInput.value = filename.replace(/\.wav$/i, '').replace(/_/g, ' ');

    const modalEl = document.getElementById('scheduleBroadcastModal');
    if (modalEl && window.bootstrap && bootstrap.Modal) {
        let modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
        modal.show();
    }
}

async function submitSaveRecording() {
    const srcFilename = document.getElementById('save-rec-source-filename')?.value;
    let newFilename = (document.getElementById('save-rec-filename')?.value || '').trim();
    const notes = (document.getElementById('save-rec-notes')?.value || '').trim();

    if (!srcFilename) {
        alert('No voice recording selected.');
        return;
    }
    if (!newFilename) {
        alert('Please specify a filename.');
        return;
    }

    if (!newFilename.toLowerCase().endsWith('.wav')) {
        newFilename += '.wav';
    }

    const btnSubmit = document.getElementById('btn-save-rec-submit');
    const origBtnHtml = btnSubmit ? btnSubmit.innerHTML : '';
    if (btnSubmit) {
        btnSubmit.disabled = true;
        btnSubmit.innerHTML = '<i class="fas fa-spinner fa-spin me-1"></i> Saving...';
    }

    try {
        const res = await fetch('/audio/studio/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({
                filename: srcFilename,
                new_filename: newFilename,
                notes: notes
            })
        });
        const data = await res.json();

        if (data.success) {
            const modalEl = document.getElementById('saveRecordingModal');
            if (modalEl && window.bootstrap && bootstrap.Modal) {
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
            }

            // Reload library table from server
            await loadLibraryRecordings();

            alert(`${data.message}`);
        } else {
            alert('Save error: ' + data.message);
        }
    } catch (e) {
        alert('Failed to update recording: ' + e.message);
    } finally {
        if (btnSubmit) {
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = origBtnHtml;
        }
    }
}

// Show the weekday / day-of-month / date picker that matches the repeat type.
function updateStudioDayFields(prefix) {
    const repeat = document.getElementById(`${prefix}-repeat-type`)?.value || 'Daily';
    const show = { Weekly: 'weekly', Monthly: 'monthly', Once: 'once' }[repeat];
    ['weekly', 'monthly', 'once'].forEach(kind => {
        document.getElementById(`${prefix}-day-${kind}`)?.classList.toggle('d-none', kind !== show);
    });
}

function studioScheduleDate(prefix) {
    const repeat = document.getElementById(`${prefix}-repeat-type`)?.value || 'Daily';
    if (repeat === 'Weekly') return document.getElementById(`${prefix}-weekly-day`)?.value || '';
    if (repeat === 'Monthly') return document.getElementById(`${prefix}-monthly-day`)?.value || '';
    if (repeat === 'Once') return document.getElementById(`${prefix}-once-date`)?.value || '';
    return '';
}

function togglePromoteScheduleFields() {
    const checkEl = document.getElementById('promote-schedule-check');
    const fieldsEl = document.getElementById('promote-schedule-fields');
    if (checkEl && fieldsEl) {
        fieldsEl.classList.toggle('d-none', !checkEl.checked);
    }
}

async function submitPromoteAnnouncement() {
    const filename = document.getElementById('promote-source-filename')?.value;
    if (!filename) return;

    const title = (document.getElementById('promote-title')?.value || '').trim();
    const category = document.getElementById('promote-category')?.value || 'General';
    const desc = (document.getElementById('promote-desc')?.value || '').trim();
    const scheduleNow = document.getElementById('promote-schedule-check')?.checked || false;
    const repeatType = document.getElementById('promote-repeat-type')?.value || 'Daily';
    const schedTime = document.getElementById('promote-sched-time')?.value || '08:00';

    try {
        const res = await fetch('/audio/studio/promote', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({
                filename: filename,
                title,
                category,
                description: desc,
                schedule_now: scheduleNow,
                repeat_type: repeatType,
                schedule_date: studioScheduleDate('promote'),
                schedule_time: schedTime
            })
        });
        const data = await res.json();

        if (data.success) {
            const modalEl = document.getElementById('promoteAnnouncementModal');
            if (modalEl && window.bootstrap && bootstrap.Modal) {
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
            }
            alert(`${data.message}`);
        } else {
            alert('Error: ' + data.message);
        }
    } catch (e) {
        alert('Save failed: ' + e.message);
    }
}

async function submitDirectSchedule() {
    const filename = document.getElementById('sched-source-filename')?.value;
    if (!filename) return;

    const title = (document.getElementById('sched-custom-title')?.value || '').trim() || filename;
    const repeatType = document.getElementById('sched-repeat-type')?.value || 'Daily';
    const schedTime = document.getElementById('sched-play-time')?.value || '08:30';

    try {
        const res = await fetch('/audio/studio/schedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({
                filename: filename,
                title,
                repeat_type: repeatType,
                schedule_date: studioScheduleDate('sched'),
                schedule_time: schedTime
            })
        });
        const data = await res.json();

        if (data.success) {
            const modalEl = document.getElementById('scheduleBroadcastModal');
            if (modalEl && window.bootstrap && bootstrap.Modal) {
                const modal = bootstrap.Modal.getInstance(modalEl);
                if (modal) modal.hide();
            }
            alert(`⏰ ${data.message}`);
        } else {
            alert('Schedule Error: ' + data.message);
        }
    } catch (e) {
        alert('Schedule failed: ' + e.message);
    }
}

async function loadLibraryRecordings() {
    try {
        const res = await fetch('/api/recorder/library', {
            headers: { 'Accept': 'application/json' }
        });
        if (!res.ok) return;
        const data = await res.json();
        if (!data || !data.success) return;

        const tbody = document.getElementById('library-table-tbody');
        const emptyPlaceholder = document.getElementById('library-empty-placeholder');
        const countBadge = document.getElementById('library-recordings-count');

        const recordings = data.recordings || [];
        if (countBadge) {
            countBadge.innerText = recordings.length;
        }

        if (!tbody) return;

        if (recordings.length === 0) {
            tbody.innerHTML = '';
            if (emptyPlaceholder) emptyPlaceholder.classList.remove('d-none');
            return;
        }

        if (emptyPlaceholder) emptyPlaceholder.classList.add('d-none');

        tbody.innerHTML = recordings.map(rec => {
            const escapedFilename = (rec.filename || '').replace(/"/g, '&quot;');
            const escapedNotes = (rec.notes || '').replace(/"/g, '&quot;');
            const audioSrc = rec.audio_url || `/audio/file/recordings/${encodeURIComponent(rec.filename)}`;
            return `
                <tr id="rec-row-${rec.id}" data-filename="${escapedFilename}">
                    <td>
                        <div class="d-flex align-items-center gap-2">
                            <i class="fas fa-file-audio text-info fs-5"></i>
                            <span class="fw-semibold rec-filename-text text-truncate" style="max-width: 220px;" title="${escapedFilename}">${escapedFilename}</span>
                        </div>
                    </td>
                    <td><span class="badge bg-secondary font-monospace rec-duration-badge">${rec.duration}s</span></td>
                    <td><small class="text-secondary rec-date-text">${rec.recorded_at || 'Just now'}</small></td>
                    <td><small class="text-secondary rec-notes-text">${rec.notes || '-'}</small></td>
                    <td>
                        <audio controls class="table-audio-preview" style="height: 32px; width: 100%; min-width: 130px; max-width: 160px;">
                            <source src="${audioSrc}">
                        </audio>
                    </td>
                    <td class="text-end">
                        <div class="btn-group btn-group-sm">
                            <button type="button" class="btn btn-secondary" onclick="playOnSpeakers('${escapedFilename}')" title="Play on Speakers">
                                <i class="fas fa-volume-high text-success"></i>
                            </button>
                            <button type="button" class="btn btn-secondary" onclick="broadcastRecording('${escapedFilename}')" title="Broadcast Live">
                                <i class="fas fa-tower-broadcast text-danger"></i>
                            </button>
                            <button type="button" class="btn btn-secondary" onclick="queueRecording('${escapedFilename}')" title="Add to Queue">
                                <i class="fas fa-list-ol text-info"></i>
                            </button>
                            <button type="button" class="btn btn-secondary" onclick="openPromoteAnnouncementModal('${escapedFilename}')" title="Save as Announcement">
                                <i class="fas fa-bullhorn text-warning"></i>
                            </button>
                            <button type="button" class="btn btn-secondary" onclick="openScheduleBroadcastModal('${escapedFilename}')" title="Schedule Playback">
                                <i class="far fa-calendar-alt text-primary"></i>
                            </button>
                            <button type="button" class="btn btn-secondary" data-filename="${escapedFilename}" data-notes="${escapedNotes}" onclick="openEditRecordingModal(this.getAttribute('data-filename'), this.getAttribute('data-notes'))" title="Rename / Edit Notes">
                                <i class="fas fa-edit"></i>
                            </button>
                            <a href="${audioSrc}" download class="btn btn-secondary" title="Download WAV">
                                <i class="fas fa-download"></i>
                            </a>
                            <button type="button" class="btn btn-outline-danger" onclick="deleteSavedRecording('${escapedFilename}', this)" title="Delete Recording">
                                <i class="fas fa-trash"></i>
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');

    } catch (e) {
        console.warn('loadLibraryRecordings error:', e);
    }
}

function updateLibraryTable(rec) {
    if (!rec) return;
    loadLibraryRecordings();
}

async function deleteSavedRecording(filename, btnEl) {
    if (!confirm(`Delete voice recording '${filename}' permanently?`)) return;
    try {
        const formData = new FormData();
        formData.append('csrf_token', getCsrfToken());
        let res = await fetch(`/api/recorder/delete/${encodeURIComponent(filename)}`, {
            method: 'POST',
            headers: { 'X-CSRFToken': getCsrfToken() },
            body: formData
        });
        if (!res.ok) {
            res = await fetch(`/audio/delete/recordings/${encodeURIComponent(filename)}`, {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken() },
                body: formData
            });
        }
        await loadLibraryRecordings();
    } catch (e) {
        await loadLibraryRecordings();
    }
}

// ---------------- 16-Bit Linear PCM WAV Encoder ----------------
function encodeWAV(samplesArrays, sampleRate) {
    let totalLength = 0;
    for (let i = 0; i < samplesArrays.length; i++) {
        totalLength += samplesArrays[i].length;
    }

    const merged = new Float32Array(totalLength);
    let offset = 0;
    for (let i = 0; i < samplesArrays.length; i++) {
        merged.set(samplesArrays[i], offset);
        offset += samplesArrays[i].length;
    }

    const buffer = new ArrayBuffer(44 + merged.length * 2);
    const view = new DataView(buffer);

    // RIFF identifier
    writeString(view, 0, 'RIFF');
    // file length minus RIFF identifier & length
    view.setUint32(4, 36 + merged.length * 2, true);
    // RIFF type
    writeString(view, 8, 'WAVE');
    // format chunk identifier
    writeString(view, 12, 'fmt ');
    // format chunk length
    view.setUint32(16, 16, true);
    // sample format (raw 1 = PCM)
    view.setUint16(20, 1, true);
    // channel count (1 = mono)
    view.setUint16(22, 1, true);
    // sample rate
    view.setUint32(24, sampleRate, true);
    // byte rate (sample rate * block align)
    view.setUint32(28, sampleRate * 2, true);
    // block align (channel count * bytes per sample)
    view.setUint16(32, 2, true);
    // bits per sample (16-bit)
    view.setUint16(34, 16, true);
    // data chunk identifier
    writeString(view, 36, 'data');
    // data chunk length
    view.setUint32(40, merged.length * 2, true);

    // Write PCM 16-bit audio samples
    let index = 44;
    for (let i = 0; i < merged.length; i++) {
        const s = Math.max(-1, Math.min(1, merged[i]));
        view.setInt16(index, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
        index += 2;
    }

    return new Blob([view], { type: 'audio/wav' });
}

function writeString(view, offset, string) {
    for (let i = 0; i < string.length; i++) {
        view.setUint8(offset + i, string.charCodeAt(i));
    }
}
