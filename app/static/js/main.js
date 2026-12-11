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
    const is7InchScreen = window.innerWidth <= 1024 && window.innerHeight <= 700;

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
            const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
            const dateStr = now.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
            clockEl.innerHTML = `<i class="far fa-clock me-1"></i> ${dateStr} - <strong>${timeStr}</strong>`;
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

// Idle session timeout: tell the server the user is active while they work on
// a page that makes no requests of its own, and leave the page once the
// configured idle time has passed so it doesn't sit there logged out.
(function() {
    const minutes = window.TRUMPA_SESSION_TIMEOUT_MINUTES || 0;
    if (!minutes) return;
    const limitMs = minutes * 60 * 1000;
    const PING_EVERY_MS = 60 * 1000;
    let lastActivity = Date.now();
    let lastPing = Date.now();

    function onActivity() {
        lastActivity = Date.now();
        if (lastActivity - lastPing >= PING_EVERY_MS) {
            lastPing = lastActivity;
            fetch('/api/session/ping', { method: 'POST', cache: 'no-store' })
                .then(res => { if (res.status === 401) window.location.reload(); })
                .catch(() => {});
        }
    }
    ['click', 'keydown', 'mousemove', 'scroll', 'touchstart'].forEach(evt =>
        document.addEventListener(evt, onActivity, { passive: true }));

    setInterval(function() {
        if (Date.now() - lastActivity > limitMs) {
            // The server has not seen activity either, so this reload lands on
            // the login page with a "logged out after inactivity" notice.
            window.location.reload();
        }
    }, 15000);
})();
