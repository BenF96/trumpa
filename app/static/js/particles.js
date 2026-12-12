/* TRUMPA live particle background.
 *
 * Slowly drifting dots joined by faint lines, drawn on one canvas behind the
 * page. Kept light for the device: few particles (scaled to screen size),
 * at most 30 frames a second, and it stops completely while the page is
 * hidden or the screen is off. It is off for people who ask their system
 * for reduced motion, and can be switched off per screen in Settings
 * (localStorage "trumpa_particles" = "off").
 */
(function () {
    'use strict';

    const KEY = 'trumpa_particles';
    const FRAME_MS = 1000 / 30;
    const LINK_DIST = 120;

    let canvas = null, ctx = null, particles = [], raf = 0, last = 0;
    let width = 0, height = 0, dpr = 1, color = '214, 28, 78';

    function enabled() {
        if (localStorage.getItem(KEY) === 'off') return false;
        return !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    }

    function readColor() {
        // Theme accent as "r, g, b"; light theme uses slightly stronger dots.
        const v = getComputedStyle(document.documentElement).getPropertyValue('--accent-blue').trim();
        const m = v.match(/^#([0-9a-f]{6})$/i);
        if (m) {
            const n = parseInt(m[1], 16);
            color = `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
        }
    }

    function isLight() {
        return document.documentElement.getAttribute('data-theme') === 'light';
    }

    function makeParticle() {
        const speed = 0.12 + Math.random() * 0.25;
        const angle = Math.random() * Math.PI * 2;
        return {
            x: Math.random() * width,
            y: Math.random() * height,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed,
            r: 1 + Math.random() * 1.8,
        };
    }

    function resize() {
        dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        canvas.style.width = width + 'px';
        canvas.style.height = height + 'px';
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        // About one particle per 14,000 px², between 18 and 60.
        const target = Math.max(18, Math.min(60, Math.round((width * height) / 14000)));
        while (particles.length < target) particles.push(makeParticle());
        particles.length = target;
    }

    function draw() {
        ctx.clearRect(0, 0, width, height);
        const light = isLight();
        const dotAlpha = light ? 0.45 : 0.55;
        const lineAlpha = light ? 0.22 : 0.28;

        for (const p of particles) {
            p.x += p.vx; p.y += p.vy;
            if (p.x < -10) p.x = width + 10; else if (p.x > width + 10) p.x = -10;
            if (p.y < -10) p.y = height + 10; else if (p.y > height + 10) p.y = -10;
        }

        ctx.lineWidth = 1;
        for (let i = 0; i < particles.length; i++) {
            const a = particles[i];
            for (let j = i + 1; j < particles.length; j++) {
                const b = particles[j];
                const dx = a.x - b.x, dy = a.y - b.y;
                const d2 = dx * dx + dy * dy;
                if (d2 < LINK_DIST * LINK_DIST) {
                    const alpha = lineAlpha * (1 - Math.sqrt(d2) / LINK_DIST);
                    ctx.strokeStyle = `rgba(${color}, ${alpha.toFixed(3)})`;
                    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
                }
            }
        }

        ctx.fillStyle = `rgba(${color}, ${dotAlpha})`;
        for (const p of particles) {
            ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill();
        }
    }

    function loop(t) {
        raf = requestAnimationFrame(loop);
        if (t - last < FRAME_MS) return;
        last = t;
        draw();
    }

    function inStandby() {
        const o = document.getElementById('standby-overlay');
        return !!(o && o.classList.contains('active'));
    }

    function start() {
        if (raf || !enabled() || document.hidden || inStandby()) return;
        if (!canvas) {
            canvas = document.createElement('canvas');
            canvas.id = 'trumpa-particles';
            canvas.setAttribute('aria-hidden', 'true');
            document.body.prepend(canvas);
            ctx = canvas.getContext('2d');
            window.addEventListener('resize', resize);
        }
        canvas.hidden = false;
        readColor();
        resize();
        raf = requestAnimationFrame(loop);
    }

    function stop(hide) {
        if (raf) cancelAnimationFrame(raf);
        raf = 0;
        if (hide && canvas) { canvas.hidden = true; ctx.clearRect(0, 0, width, height); }
    }

    // Settings switch and other scripts use this.
    window.trumpaParticles = {
        isOn: () => localStorage.getItem(KEY) !== 'off',
        set(on) {
            localStorage.setItem(KEY, on ? 'on' : 'off');
            if (on) start(); else stop(true);
        },
    };

    document.addEventListener('visibilitychange', () => (document.hidden ? stop(false) : start()));
    // Theme switch changes the accent colour.
    new MutationObserver(readColor).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

    function init() {
        // Standby (screen off after the idle time): stop drawing until a tap.
        const o = document.getElementById('standby-overlay');
        if (o) new MutationObserver(() => (inStandby() ? stop(false) : start()))
            .observe(o, { attributes: true, attributeFilter: ['class'] });
        start();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
