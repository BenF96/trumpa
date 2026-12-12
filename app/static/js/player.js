/* TRUMPA Global Audio Player Controller */
document.addEventListener('DOMContentLoaded', function() {
    const playBtn = document.getElementById('player-play-btn');
    const stopBtn = document.getElementById('player-stop-btn');
    const restartBtn = document.getElementById('player-restart-btn');
    const titleEl = document.getElementById('player-track-title');
    const statusBadge = document.getElementById('player-status-badge');
    const currentTimeEl = document.getElementById('player-current-time');
    const durationEl = document.getElementById('player-duration');
    const seekBar = document.getElementById('player-seek-bar');
    const volumeBar = document.getElementById('player-volume-bar');
    const disc = document.getElementById('player-disc');

    let isSeeking = false;

    let lastShownTriggerId = null;

    function dismissScheduledModal() {
        const modalEl = document.getElementById('scheduledPlaybackModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            const bsModal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
            if (bsModal) bsModal.hide();
        }
    }
    window.dismissScheduledModal = dismissScheduledModal;

    // Status polling loop
    function updatePlayerState() {
        if (isSeeking) return;

        fetch('/api/player/status')
            .then(res => res.json())
            .then(data => {
                document.dispatchEvent(new CustomEvent('trumpa:player-status', { detail: data }));
                if (titleEl) titleEl.innerText = data.current_title || 'No Track Playing';
                if (currentTimeEl) currentTimeEl.innerText = formatTime(data.current_time || 0);
                if (durationEl) durationEl.innerText = formatTime(data.duration || 0);

                if (seekBar && data.duration > 0) {
                    seekBar.max = Math.floor(data.duration);
                    seekBar.value = Math.floor(data.current_time);
                }

                if (volumeBar && document.activeElement !== volumeBar) {
                    volumeBar.value = data.volume;
                }

                // Scheduled Pop-up Trigger Check
                if (data.is_scheduled_trigger && data.trigger_id && data.trigger_id !== lastShownTriggerId && data.status === 'playing') {
                    lastShownTriggerId = data.trigger_id;
                    const popupTitle = document.getElementById('popup-announcement-title');
                    const popupBadge = document.getElementById('popup-category-badge');
                    if (popupTitle) popupTitle.innerText = data.trigger_title || 'Scheduled Announcement';
                    if (popupBadge) popupBadge.innerText = (data.trigger_category || 'AUTOMATED ANNOUNCEMENT').toUpperCase();

                    if (typeof window.exitStandby === 'function') window.exitStandby();
                    const modalEl = document.getElementById('scheduledPlaybackModal');
                    if (modalEl && typeof bootstrap !== 'undefined') {
                        const bsModal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
                        bsModal.show();
                    }
                } else if (data.status === 'stopped' && lastShownTriggerId) {
                    dismissScheduledModal();
                }

                // Update UI state
                if (data.status === 'playing') {
                    if (playBtn) playBtn.innerHTML = '<i class="fas fa-pause"></i>';
                    if (statusBadge) {
                        statusBadge.className = 'badge-status badge-playing';
                        statusBadge.innerText = 'PLAYING';
                    }
                    if (disc) disc.classList.add('spinning');
                } else if (data.status === 'paused') {
                    if (playBtn) playBtn.innerHTML = '<i class="fas fa-play"></i>';
                    if (statusBadge) {
                        statusBadge.className = 'badge-status badge-paused';
                        statusBadge.innerText = 'PAUSED';
                    }
                    if (disc) disc.classList.remove('spinning');
                } else {
                    if (playBtn) playBtn.innerHTML = '<i class="fas fa-play"></i>';
                    if (statusBadge) {
                        statusBadge.className = 'badge-status badge-stopped';
                        statusBadge.innerText = 'STOPPED';
                    }
                    if (disc) disc.classList.remove('spinning');
                }
            })
            .catch(err => console.log('Player sync error:', err));
    }

    setInterval(updatePlayerState, 1000);
    updatePlayerState();

    // Event Listeners
    if (playBtn) {
        playBtn.addEventListener('click', function() {
            fetch('/api/player/status')
                .then(res => res.json())
                .then(data => {
                    if (data.status === 'playing') {
                        fetch('/api/player/pause', { method: 'POST' });
                    } else if (data.status === 'paused') {
                        fetch('/api/player/resume', { method: 'POST' });
                    } else if (data.current_file) {
                        fetch('/api/player/restart', { method: 'POST' });
                    }
                });
        });
    }

    if (stopBtn) {
        stopBtn.addEventListener('click', function() {
            fetch('/api/player/stop', { method: 'POST' });
        });
    }

    if (restartBtn) {
        restartBtn.addEventListener('click', function() {
            fetch('/api/player/restart', { method: 'POST' });
        });
    }

    if (seekBar) {
        seekBar.addEventListener('mousedown', () => isSeeking = true);
        seekBar.addEventListener('touchstart', () => isSeeking = true);
        seekBar.addEventListener('change', function() {
            isSeeking = false;
            fetch('/api/player/seek', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ position: parseFloat(this.value) })
            });
        });
    }

    if (volumeBar) {
        volumeBar.addEventListener('input', function() {
            fetch('/api/player/volume', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ volume: parseInt(this.value) })
            });
        });
    }

    // Event delegation for Play buttons (Announcement, Sequence, TTS)
    document.addEventListener('click', function(e) {
        const annBtn = e.target.closest('.btn-play-announcement');
        if (annBtn) {
            const annId = annBtn.getAttribute('data-ann-id');
            const annTitle = annBtn.getAttribute('data-ann-title');
            const annFile = annBtn.getAttribute('data-ann-file');
            playAnnouncement(annId, annTitle, annFile);
            return;
        }

        const seqBtn = e.target.closest('.btn-play-sequence');
        if (seqBtn) {
            const seqId = seqBtn.getAttribute('data-seq-id');
            if (seqId) {
                const csrfMeta = document.querySelector('meta[name="csrf-token"]');
                fetch('/api/sequences/play/' + seqId, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfMeta ? csrfMeta.content : ''
                    }
                })
                .then(r => r.json())
                .then(data => {
                    if (!data.success) alert('Sequence error: ' + data.message);
                });
            }
            return;
        }

        const ttsBtn = e.target.closest('.btn-play-tts');
        if (ttsBtn) {
            const ttsId = ttsBtn.getAttribute('data-tts-id');
            if (ttsId) {
                const csrfMeta = document.querySelector('meta[name="csrf-token"]');
                fetch('/api/tts/play/' + ttsId, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfMeta ? csrfMeta.content : ''
                    }
                })
                .then(r => r.json())
                .then(data => {
                    if (!data.success) alert('TTS error: ' + data.message);
                });
            }
            return;
        }
    });

    function formatTime(secs) {
        const m = Math.floor(secs / 60);
        const s = Math.floor(secs % 60);
        return `${m}:${s < 10 ? '0' : ''}${s}`;
    }
});

// Global API play trigger from list views
function playAnnouncement(id, title, audioFile) {
    fetch('/api/player/play', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ announcement_id: id, audio_file: audioFile, title: title })
    })
    .then(res => res.json())
    .then(data => {
        if (!data.success) {
            alert('Playback error: ' + data.message);
        }
    });
}

// ---------------------------------------------------------------------------
// Grey row players (Audio Library): play the file on the PA speakers and follow
// the device player's progress. Status comes from the player bar's 1 s poll.
// ---------------------------------------------------------------------------
(function () {
    function fmt(secs) {
        secs = Math.max(0, Math.floor(secs || 0));
        return Math.floor(secs / 60) + ':' + String(secs % 60).padStart(2, '0');
    }
    function baseName(path) { return (path || '').split(/[\\/]/).pop(); }

    let lastStatus = null;

    function esc(v) {
        return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    // Same markup as templates/_pa_player.html, for players added by scripts
    window.paMiniPlayerHtml = function (file, duration) {
        const f = esc(file);
        return `<div class="pa-mini" data-file="${f}" data-duration="${parseFloat(duration) || 0}">` +
            `<button type="button" class="pa-mini-btn" title="Play on the PA speakers" aria-label="Play ${f} on the PA speakers"><i class="fas fa-play"></i></button>` +
            `<div class="pa-mini-track"><div class="pa-mini-fill"></div></div><span class="pa-mini-time"></span></div>`;
    };

    function render(st) {
        if (st) lastStatus = st;
        st = lastStatus;
        const playingFile = st && (st.status === 'playing' || st.status === 'paused') ? baseName(st.current_file) : null;
        document.querySelectorAll('.pa-mini').forEach(function (box) {
            const isCurrent = playingFile && box.dataset.file === playingFile;
            const total = isCurrent && st.duration > 0 ? st.duration : parseFloat(box.dataset.duration || '0');
            const pos = isCurrent ? (st.current_time || 0) : 0;
            box.classList.toggle('is-playing', !!isCurrent);
            const icon = box.querySelector('.pa-mini-btn i');
            if (icon) icon.className = isCurrent ? 'fas fa-stop' : 'fas fa-play';
            const btn = box.querySelector('.pa-mini-btn');
            if (btn) btn.title = isCurrent ? 'Stop the PA speakers' : 'Play on the PA speakers';
            const fill = box.querySelector('.pa-mini-fill');
            if (fill) fill.style.width = (total > 0 ? Math.min(100, pos / total * 100) : 0) + '%';
            const time = box.querySelector('.pa-mini-time');
            if (time) time.textContent = isCurrent ? fmt(pos) + ' / ' + fmt(total) : fmt(total);
        });
    }

    document.addEventListener('trumpa:player-status', function (e) { render(e.detail); });

    function send(box, stop) {
        const btn = box.querySelector('.pa-mini-btn');
        btn.disabled = true;
        fetch(stop ? '/api/player/stop' : '/api/player/play', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: stop ? '{}' : JSON.stringify({ audio_file: box.dataset.file, title: box.dataset.file })
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (!data.success) alert('Playback error: ' + data.message);
            if (data.status) render(data.status);
        })
        .catch(function () {})
        .finally(function () { btn.disabled = false; });
    }

    // Start a grey player's file on the PA speakers (used by Preview buttons)
    window.paMiniPlay = function (box) {
        if (!box) return;
        render(null);
        send(box, false);
    };

    document.addEventListener('click', function (e) {
        const btn = e.target.closest('.pa-mini-btn');
        if (!btn) return;
        const box = btn.closest('.pa-mini');
        send(box, box.classList.contains('is-playing'));
    });

    document.addEventListener('DOMContentLoaded', function () { render(null); });
    // Players added later (tables rebuilt by scripts) get their time filled in
    new MutationObserver(function (mutations) {
        const added = mutations.some(function (m) {
            return Array.prototype.some.call(m.addedNodes, function (n) {
                return n.nodeType === 1 && (n.matches('.pa-mini') || n.querySelector('.pa-mini'));
            });
        });
        if (added) render(null);
    }).observe(document.documentElement, { childList: true, subtree: true });
})();
