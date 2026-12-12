/* TRUMPA Live Dashboard Stats & Charts */
document.addEventListener('DOMContentLoaded', function() {
    const cpuVal = document.getElementById('cpu-usage-val');
    const cpuBar = document.getElementById('cpu-usage-bar');
    const tempVal = document.getElementById('cpu-temp-val');
    const tempBar = document.getElementById('cpu-temp-bar');
    const tempStatus = document.getElementById('cpu-temp-status');
    const fanVal = document.getElementById('fan-val');
    const fanBar = document.getElementById('fan-bar');
    const fanLevel = document.getElementById('fan-level');
    const ramVal = document.getElementById('ram-usage-val');
    const ramBar = document.getElementById('ram-usage-bar');
    const diskVal = document.getElementById('disk-usage-val');
    const diskBar = document.getElementById('disk-usage-bar');
    const uptimeTag = document.getElementById('system-uptime-tag');

    // ---- Announcement Distribution by Category: SVG pie ------------------
    // Colours follow the category (fixed order), validated for colour-blind
    // separation between neighbouring slices in both themes. Every slice is
    // named in the legend with its count and share, so colour is never the
    // only cue; slices are separated by a thin gap in the card colour.
    const PIE_COLORS = {
        light: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
        dark:  ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'],
    };
    const pieBox = document.getElementById('category-pie');
    let pieKey = '';

    function esc(t) {
        return String(t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    function slicePath(cx, cy, r, a0, a1) {
        const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
        const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
        const large = (a1 - a0) > Math.PI ? 1 : 0;
        return `M${cx},${cy} L${x0.toFixed(2)},${y0.toFixed(2)} A${r},${r} 0 ${large} 1 ${x1.toFixed(2)},${y1.toFixed(2)} Z`;
    }

    function renderCategoryPie(labels, values, force) {
        if (!pieBox) return;
        const theme = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
        const key = theme + JSON.stringify([labels, values]);
        if (!force && key === pieKey) return;   // polled every 3 s: redraw only on change
        pieKey = key;

        const colors = PIE_COLORS[theme];
        const total = values.reduce((a, b) => a + (+b || 0), 0);
        const items = labels.map((label, i) => ({ label, value: +values[i] || 0, color: colors[i % colors.length] }));

        if (!total) {
            pieBox.innerHTML = '<div class="category-pie-empty"><i class="fas fa-chart-pie"></i>' +
                '<span>No announcements yet. The chart fills in as you create them.</span></div>';
            pieBox.setAttribute('aria-label', 'No announcements yet');
            return;
        }

        const size = 200, c = size / 2, r = c - 4;
        let svg = `<svg viewBox="0 0 ${size} ${size}" class="category-pie-svg" aria-hidden="true">`;
        const shown = items.filter(it => it.value > 0);
        if (shown.length === 1) {
            const it = shown[0];
            svg += `<circle cx="${c}" cy="${c}" r="${r}" fill="${it.color}" data-label="${esc(it.label)}"></circle>`;
        } else {
            let a = -Math.PI / 2;
            shown.forEach(it => {
                const a1 = a + (it.value / total) * Math.PI * 2;
                svg += `<path d="${slicePath(c, c, r, a, a1)}" fill="${it.color}" data-label="${esc(it.label)}"></path>`;
                a = a1;
            });
        }
        svg += '</svg>';

        let legend = '<ul class="category-pie-legend">';
        items.forEach(it => {
            const pct = Math.round((it.value / total) * 100);
            legend += `<li data-label="${esc(it.label)}" class="${it.value ? '' : 'is-zero'}">` +
                `<span class="swatch" style="background:${it.color}"></span>` +
                `<span class="name">${esc(it.label)}</span>` +
                `<span class="count">${it.value}</span>` +
                `<span class="pct">${it.value ? pct + '%' : '–'}</span></li>`;
        });
        legend += '</ul>';

        pieBox.innerHTML = `<div class="category-pie-chart">${svg}<div class="category-pie-tip" hidden></div></div>${legend}`;
        pieBox.setAttribute('aria-label', 'Announcements by category: ' +
            shown.map(it => `${it.label} ${it.value}`).join(', ') + `, ${total} in total`);
    }

    // Hover / tap: highlight the slice and its legend row, show a tooltip.
    if (pieBox) {
        function highlight(label, evt) {
            pieBox.querySelectorAll('[data-label]').forEach(el => {
                el.classList.toggle('is-dim', !!label && el.getAttribute('data-label') !== label);
                el.classList.toggle('is-active', !!label && el.getAttribute('data-label') === label);
            });
            const tip = pieBox.querySelector('.category-pie-tip');
            if (!tip) return;
            if (!label) { tip.hidden = true; return; }
            const row = pieBox.querySelector(`li[data-label="${CSS.escape(label)}"]`);
            if (!row) return;
            tip.innerHTML = `<strong>${esc(label)}</strong><br>${row.querySelector('.count').textContent} announcement` +
                (row.querySelector('.count').textContent === '1' ? '' : 's') + ` · ${row.querySelector('.pct').textContent}`;
            tip.hidden = false;
            if (evt && evt.target.closest('svg')) {
                const box = pieBox.querySelector('.category-pie-chart').getBoundingClientRect();
                tip.style.left = (evt.clientX - box.left + 12) + 'px';
                tip.style.top = (evt.clientY - box.top + 12) + 'px';
            } else {
                tip.style.left = '50%'; tip.style.top = '50%';
            }
        }
        pieBox.addEventListener('pointermove', e => {
            const el = e.target.closest('[data-label]');
            highlight(el ? el.getAttribute('data-label') : null, e);
        });
        pieBox.addEventListener('pointerleave', () => highlight(null));

        // First draw straight from the page, before the first stats poll.
        try {
            renderCategoryPie(JSON.parse(pieBox.dataset.labels || '[]'), JSON.parse(pieBox.dataset.values || '[]'));
        } catch (e) { /* the poll below draws it */ }
    }

    // Theme switch: redraw with that theme's colours.
    new MutationObserver(() => {
        if (!pieBox) return;
        try {
            const d = JSON.parse(pieKey.replace(/^(light|dark)/, ''));
            renderCategoryPie(d[0], d[1], true);
        } catch (e) { /* nothing drawn yet */ }
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

    function fetchSystemStats() {
        fetch('/stats/system')
            .then(res => res.json())
            .then(data => {
                if (cpuVal) cpuVal.innerText = `${data.cpu_percent}%`;
                if (cpuBar) cpuBar.style.width = `${data.cpu_percent}%`;

                if (tempVal) {
                    if (data.cpu_temp === null || data.cpu_temp === undefined) {
                        tempVal.innerText = 'Not available';
                        if (tempBar) tempBar.style.width = '0%';
                        if (tempStatus) tempStatus.hidden = true;
                    } else {
                        const t = Number(data.cpu_temp);
                        const max = Number(data.cpu_temp_max) || 85;
                        const level = (data.cpu_temp_status || 'Normal').toLowerCase();
                        tempVal.innerText = `${t.toFixed(1)} °C`;
                        if (tempBar) {
                            tempBar.style.width = `${Math.max(0, Math.min(100, (t / max) * 100))}%`;
                            tempBar.className = `progress-bar temp-${level}`;
                        }
                        if (tempStatus) {
                            tempStatus.hidden = false;
                            tempStatus.className = `temp-status temp-${level}`;
                            const icon = level === 'hot' ? 'fa-fire' : level === 'warm' ? 'fa-temperature-half' : 'fa-check';
                            tempStatus.innerHTML = `<i class="fas ${icon}"></i> ${data.cpu_temp_status}`;
                            tempStatus.title = level === 'hot'
                                ? `Hot: the device slows itself down at about ${max} °C. Check its cooling.`
                                : level === 'warm' ? 'Warm: fine, but keep an eye on it.' : 'Normal temperature.';
                        }
                    }
                }

                const specsFan = document.getElementById('system-fan-tag');
                if (specsFan) {
                    specsFan.innerText = data.fan
                        ? `${Number(data.fan.rpm).toLocaleString('en-US')} RPM (${data.fan.level})`
                        : 'Not available';
                }

                if (fanVal) {
                    const fan = data.fan;
                    if (!fan) {
                        fanVal.innerText = 'Not available';
                        if (fanBar) fanBar.style.width = '0%';
                        if (fanLevel) fanLevel.hidden = true;
                    } else {
                        fanVal.innerText = `${Number(fan.rpm).toLocaleString('en-US')} RPM`;
                        if (fanBar) fanBar.style.width = `${Math.max(0, Math.min(100, fan.percent))}%`;
                        if (fanLevel) {
                            fanLevel.hidden = false;
                            const off = fan.level === 'Off';
                            fanLevel.className = 'fan-level' + (off ? ' is-off' : '');
                            fanLevel.innerHTML = `<i class="fas fa-fan${off ? '' : ' fa-spin-slow'}"></i> ${fan.level}`;
                            fanLevel.title = `Fan power ${fan.percent}%`;
                        }
                    }
                }

                if (ramVal) ramVal.innerText = `${data.mem_percent}%`;
                if (ramBar) ramBar.style.width = `${data.mem_percent}%`;

                if (diskVal) {
                    const pct = data.disk_percent !== undefined ? data.disk_percent : Math.round((data.disk_used / data.disk_total) * 100);
                    diskVal.innerText = `${data.disk_used} GB / ${data.disk_total} GB (${pct}%)`;
                    if (diskBar) diskBar.style.width = `${pct}%`;
                }

                if (uptimeTag && data.uptime) {
                    uptimeTag.innerText = data.uptime;
                }

                if (data.category_labels && data.category_values) {
                    renderCategoryPie(data.category_labels, data.category_values);
                }
            })
            .catch(err => console.log('Stats sync error:', err));
    }

    setInterval(fetchSystemStats, 3000);
    fetchSystemStats();
});
