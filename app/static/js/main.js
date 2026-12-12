// Seconds -> "2 min 43 sec" / "24 sec" (same as the server's nice_duration)
window.niceDuration = function(seconds) {
    const total = Math.round(parseFloat(seconds) || 0);
    if (total <= 0) return '0 sec';
    const m = Math.floor(total / 60), s = total % 60;
    if (!m) return s + ' sec';
    return m + ' min' + (s ? ' ' + s + ' sec' : '');
};

/* TRUMPA Main UI Script */
document.addEventListener('DOMContentLoaded', function() {
    // Theme Toggle Handler
    const themeToggleBtn = document.getElementById('theme-toggle-btn');
    const sidebarThemeToggleBtn = document.getElementById('sidebar-theme-toggle-btn');
    const storedTheme = localStorage.getItem('trumpa_theme') || 'dark';
    applyTheme(storedTheme);

    function applyTheme(theme) {
        document.documentElement.setAttribute('data-theme', theme);
        document.documentElement.setAttribute('data-bs-theme', theme);
        localStorage.setItem('trumpa_theme', theme);
        updateThemeIcon(theme);
        window.dispatchEvent(new CustomEvent('themeChanged', { detail: { theme: theme } }));
    }

    function toggleTheme() {
        const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
        const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
        applyTheme(newTheme);
    }

    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', toggleTheme);
    }
    if (sidebarThemeToggleBtn) {
        sidebarThemeToggleBtn.addEventListener('click', toggleTheme);
    }

    function updateThemeIcon(theme) {
        if (themeToggleBtn) {
            const icon = themeToggleBtn.querySelector('i');
            if (icon) {
                icon.className = theme === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
                themeToggleBtn.title = theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode';
            }
        }
        if (sidebarThemeToggleBtn) {
            const sidebarIcon = document.getElementById('sidebar-theme-icon');
            const sidebarText = document.getElementById('sidebar-theme-text');
            if (sidebarIcon) {
                sidebarIcon.className = theme === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
            }
            if (sidebarText) {
                sidebarText.innerText = theme === 'dark' ? 'Light Mode' : 'Dark Mode';
            }
            sidebarThemeToggleBtn.title = theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode';
        }
    }

    // Mobile Off-Canvas Sidebar & Compact Mode Handler
    const wrapperEl = document.getElementById('wrapper');
    const sidebarToggleBtn = document.getElementById('sidebar-toggle-btn');
    const sidebarCompactBtn = document.getElementById('sidebar-compact-btn');
    const sidebarBackdrop = document.getElementById('sidebar-backdrop');

    // Restore stored sidebar mode preference (or default to compact on 7-inch displays)
    const storedSidebarMode = localStorage.getItem('trumpa_sidebar_mode');
    // Default to the icon strip on small screens (7-inch panels and tablets);
    // below 768px the sidebar is an off-canvas drawer instead.
    const is7InchScreen = window.innerWidth <= 1024;

    if (wrapperEl) {
        if (storedSidebarMode === 'compact' || (!storedSidebarMode && is7InchScreen)) {
            wrapperEl.classList.add('sidebar-compact');
        }
    }

    if (sidebarCompactBtn && wrapperEl) {
        sidebarCompactBtn.addEventListener('click', function() {
            wrapperEl.classList.toggle('sidebar-compact');
            const isCompact = wrapperEl.classList.contains('sidebar-compact');
            localStorage.setItem('trumpa_sidebar_mode', isCompact ? 'compact' : 'full');
        });
    }

    function closeSidebar() {
        if (wrapperEl) wrapperEl.classList.remove('sidebar-open');
    }

    if (sidebarToggleBtn && wrapperEl) {
        sidebarToggleBtn.addEventListener('click', function() {
            wrapperEl.classList.toggle('sidebar-open');
        });
    }

    if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener('click', closeSidebar);
    }

    document.querySelectorAll('#sidebar ul.components a').forEach(function(link) {
        link.addEventListener('click', closeSidebar);
    });

    // Player Bar Collapse / Expand Handler
    const playerBar = document.getElementById('global-player-bar');
    const playerBarToggleBtn = document.getElementById('player-bar-toggle-btn');
    const playerToggleIcon = document.getElementById('player-toggle-icon');

    const storedPlayerState = localStorage.getItem('trumpa_player_collapsed');
    if (playerBar && storedPlayerState === 'true') {
        playerBar.classList.add('collapsed');
        if (wrapperEl) wrapperEl.classList.add('player-collapsed');
        if (playerToggleIcon) playerToggleIcon.className = 'fas fa-chevron-up';
    }

    if (playerBarToggleBtn && playerBar) {
        playerBarToggleBtn.addEventListener('click', function() {
            playerBar.classList.toggle('collapsed');
            const isCollapsed = playerBar.classList.contains('collapsed');
            if (wrapperEl) wrapperEl.classList.toggle('player-collapsed', isCollapsed);
            if (playerToggleIcon) {
                playerToggleIcon.className = isCollapsed ? 'fas fa-chevron-up' : 'fas fa-chevron-down';
            }
            localStorage.setItem('trumpa_player_collapsed', isCollapsed ? 'true' : 'false');
        });
    }

    // Fullscreen Kiosk Mode Toggle Handler
    const fullscreenToggleBtn = document.getElementById('fullscreen-toggle-btn');
    if (fullscreenToggleBtn) {
        fullscreenToggleBtn.addEventListener('click', function() {
            if (!document.fullscreenElement) {
                document.documentElement.requestFullscreen().catch(err => {
                    console.warn(`Error attempting to enable fullscreen: ${err.message}`);
                });
                fullscreenToggleBtn.querySelector('i').className = 'fas fa-compress';
                fullscreenToggleBtn.title = 'Exit Fullscreen Mode';
            } else {
                if (document.exitFullscreen) {
                    document.exitFullscreen();
                    fullscreenToggleBtn.querySelector('i').className = 'fas fa-expand';
                    fullscreenToggleBtn.title = 'Enter Kiosk Fullscreen Mode';
                }
            }
        });
    }

    // Account Menu Dropdown (Top Navbar)
    const userMenuToggle = document.getElementById('userMenuToggle');
    if (userMenuToggle) {
        const userMenuWrapper = userMenuToggle.closest('.dropdown');
        const userMenu = userMenuWrapper ? userMenuWrapper.querySelector('.dropdown-menu') : null;

        function closeUserMenu() {
            if (userMenu) userMenu.classList.remove('show');
            userMenuToggle.setAttribute('aria-expanded', 'false');
        }

        userMenuToggle.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            const isOpen = userMenu && userMenu.classList.contains('show');
            if (isOpen) {
                closeUserMenu();
            } else if (userMenu) {
                userMenu.classList.add('show');
                userMenuToggle.setAttribute('aria-expanded', 'true');
            }
        });

        document.addEventListener('click', function(e) {
            if (userMenuWrapper && !userMenuWrapper.contains(e.target)) {
                closeUserMenu();
            }
        });

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') closeUserMenu();
        });
    }

    // System Live Clock
    function updateClock() {
        const clockEl = document.getElementById('system-clock');
        if (clockEl) {
            const now = new Date();
            const timeStr = now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true });
            const dateStr = now.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
            clockEl.innerHTML = `<i class="far fa-clock me-1"></i><span class="clock-date">${dateStr} - </span><strong>${timeStr}</strong>`;
        }
    }
    setInterval(updateClock, 1000);
    updateClock();

    // Auto-dismiss alerts after 5s
    setTimeout(function() {
        document.querySelectorAll('.alert-dismissible').forEach(alert => {
            alert.style.opacity = '0';
            setTimeout(() => alert.remove(), 300);
        });
    }, 5000);
});

// Automatic CSRF Token header for all fetch API POST requests
(function() {
    const originalFetch = window.fetch;
    window.fetch = function(url, options) {
        options = options || {};
        const method = (options.method || 'GET').toUpperCase();
        if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
            const tokenMeta = document.querySelector('meta[name="csrf-token"]');
            if (tokenMeta && tokenMeta.content) {
                options.headers = options.headers || {};
                if (options.headers instanceof Headers) {
                    if (!options.headers.has('X-CSRFToken')) {
                        options.headers.append('X-CSRFToken', tokenMeta.content);
                    }
                } else if (Array.isArray(options.headers)) {
                    options.headers.push(['X-CSRFToken', tokenMeta.content]);
                } else {
                    if (!options.headers['X-CSRFToken']) {
                        options.headers['X-CSRFToken'] = tokenMeta.content;
                    }
                }
            }
        }
        return originalFetch.call(this, url, options);
    };
})();

// Standby mode (Settings > Session Timeout): after the idle time with no touch,
// mouse or keyboard input, the page goes black and the device's screen is powered
// off. This is NOT a logout: a tap turns the screen back on where it left off.
document.addEventListener('DOMContentLoaded', function() {
    const minutes = window.TRUMPA_SESSION_TIMEOUT_MINUTES || 0;
    const standby = document.getElementById('standby-overlay');
    if (!standby) return;

    function setScreen(state) {
        // The server ignores this unless the request comes from the device itself.
        return fetch('/api/display/' + state, { method: 'POST', cache: 'no-store' }).catch(function() {});
    }

    // A page (re)loaded while the screen was off must not leave it dark.
    setScreen('on');
    if (!minutes) return;

    const limitMs = minutes * 60 * 1000;
    let idleTimer = null;

    function isActive() { return standby.classList.contains('active'); }

    function enterStandby() {
        if (isActive()) return;
        standby.classList.add('active');
        standby.setAttribute('aria-hidden', 'false');
        setScreen('off');
    }

    function exitStandby() {
        const wasActive = isActive();
        standby.classList.remove('active');
        standby.setAttribute('aria-hidden', 'true');
        if (wasActive) setScreen('on');
        resetIdle();
    }

    function resetIdle() {
        clearTimeout(idleTimer);
        idleTimer = setTimeout(enterStandby, limitMs);
    }

    // The waking tap is swallowed so it doesn't also press what is underneath.
    standby.addEventListener('pointerdown', function(e) {
        e.preventDefault();
        e.stopPropagation();
        exitStandby();
    });
    standby.addEventListener('click', function(e) { e.preventDefault(); e.stopPropagation(); });

    ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'scroll'].forEach(function(evt) {
        document.addEventListener(evt, function() {
            if (isActive()) {
                if (evt === 'keydown') exitStandby();
                return;
            }
            resetIdle();
        }, { passive: true, capture: true });
    });

    // Called by player.js so a scheduled announcement pop-up is visible.
    window.exitStandby = exitStandby;

    resetIdle();
});

// ---------------------------------------------------------------------------
// One sound at a time in the browser: starting any preview player (or other
// <audio>/<video>, including ones made with new Audio()) pauses the one that
// was playing. Pressing a "play on the PA" button also pauses browser previews,
// so they don't play over the PA speakers.
// ---------------------------------------------------------------------------
(function () {
    let current = null;
    function claim(media) {
        if (current && current !== media && !current.paused) {
            try { current.pause(); } catch (e) {}
        }
        current = media;
    }
    const nativePlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
        claim(this);
        return nativePlay.apply(this, arguments);
    };
    // Native controls start playback without calling play(); catch the event too
    document.addEventListener('play', function (e) {
        if (!(e.target instanceof HTMLMediaElement)) return;
        claim(e.target);
        stopPaIfSameSpeaker();
    }, true);

    // On the device's own screen, browser sound comes out of the same speaker as
    // the PA, so a preview started there stops the PA sound (newest sound wins).
    function stopPaIfSameSpeaker() {
        const h = location.hostname;
        if (h !== '127.0.0.1' && h !== 'localhost' && h !== '::1' && h !== '[::1]') return;
        fetch('/api/player/status').then(function (r) { return r.json(); }).then(function (st) {
            if (st && (st.status === 'playing' || st.status === 'paused')) {
                return fetch('/api/player/stop', { method: 'POST' });
            }
        }).catch(function () {});
    }

    document.addEventListener('click', function (e) {
        if (e.target.closest('.btn-play-announcement, .btn-play-sequence, .btn-tts-play, .pa-mini-btn, #player-play-btn')) {
            if (current && !current.paused) {
                try { current.pause(); } catch (err) {}
            }
        }
    }, true);
})();

// ---------------------------------------------------------------------------
// Voice model <-> gender stay in step ([data-voice-pair] containing a
// [data-voice-select] whose options carry data-gender, and a [data-gender-select]).
// The engine swaps to a different voice when the two disagree, so they must match:
//  - choosing a voice sets the gender to that voice's gender;
//  - choosing Male/Female switches to the first voice of that gender
//    (or Automatic if none is installed); "Any" keeps the chosen voice.
// ---------------------------------------------------------------------------
(function () {
    function parts(el) {
        const pair = el.closest('[data-voice-pair]');
        if (!pair) return null;
        const voice = pair.querySelector('[data-voice-select]');
        const gender = pair.querySelector('[data-gender-select]');
        return voice && gender ? { voice: voice, gender: gender } : null;
    }
    function voiceGender(voice) {
        const opt = voice.options[voice.selectedIndex];
        return opt ? (opt.dataset.gender || '') : '';
    }
    function fromVoice(p) {
        const g = voiceGender(p.voice);
        if (g && Array.prototype.some.call(p.gender.options, function (o) { return o.value === g; })) {
            p.gender.value = g;
        }
    }
    function fromGender(p) {
        const wanted = p.gender.value;
        if (!wanted || wanted === 'Neutral') return;          // "Any": keep the chosen voice
        if (voiceGender(p.voice) === wanted) return;
        const match = Array.prototype.find.call(p.voice.options, function (o) { return o.dataset.gender === wanted; });
        p.voice.value = match ? match.value : '';
    }

    document.addEventListener('change', function (e) {
        const p = parts(e.target);
        if (!p) return;
        if (e.target === p.voice) fromVoice(p);
        else if (e.target === p.gender) fromGender(p);
    });

    // Saved items may disagree from before; show the gender of the voice that is selected
    function syncAll() {
        document.querySelectorAll('[data-voice-pair]').forEach(function (pair) {
            const p = parts(pair.querySelector('[data-voice-select]') || pair);
            if (p) fromVoice(p);
        });
    }
    document.addEventListener('DOMContentLoaded', syncAll);
    // Dialogs filled in by scripts (e.g. editing a sequence item) are synced when opened
    document.addEventListener('shown.bs.modal', function (e) {
        e.target.querySelectorAll('[data-voice-pair]').forEach(function (pair) {
            const p = parts(pair.querySelector('[data-voice-select]'));
            if (p) fromVoice(p);
        });
    });
})();
