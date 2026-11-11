/* TRUMPA Live Dashboard Stats & Charts */
document.addEventListener('DOMContentLoaded', function() {
    const cpuVal = document.getElementById('cpu-usage-val');
    const cpuBar = document.getElementById('cpu-usage-bar');
    const ramVal = document.getElementById('ram-usage-val');
    const ramBar = document.getElementById('ram-usage-bar');
    const diskVal = document.getElementById('disk-usage-val');
    const diskBar = document.getElementById('disk-usage-bar');
    const uptimeTag = document.getElementById('system-uptime-tag');

    let catChart = null;

    function getChartThemeColors() {
        const isLight = document.documentElement.getAttribute('data-theme') === 'light';
        return {
            tickColor: isLight ? '#475569' : '#94a3b8',
            gridColor: isLight ? 'rgba(0, 0, 0, 0.08)' : 'rgba(255, 255, 255, 0.05)'
        };
    }

    function renderCategoryChart(labels, values) {
        const chartCanvas = document.getElementById('announcementStatsChart');
        if (!chartCanvas || typeof Chart === 'undefined') return;

        const colors = getChartThemeColors();

        if (catChart) {
            catChart.data.labels = labels;
            catChart.data.datasets[0].data = values;
            catChart.options.scales.y.ticks.color = colors.tickColor;
            catChart.options.scales.y.grid.color = colors.gridColor;
            catChart.options.scales.x.ticks.color = colors.tickColor;
            catChart.update();
        } else {
            catChart = new Chart(chartCanvas, {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'Announcements',
                        data: values,
                        backgroundColor: ['#3b82f6', '#ef4444', '#10b981', '#f59e0b', '#8b5cf6', '#64748b'],
                        borderRadius: 6
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            ticks: {
                                precision: 0,
                                color: colors.tickColor
                            },
                            grid: {
                                color: colors.gridColor
                            }
                        },
                        x: {
                            ticks: {
                                color: colors.tickColor
                            },
                            grid: {
                                display: false
                            }
                        }
                    }
                }
            });
        }
    }

    window.addEventListener('themeChanged', function() {
        if (catChart) {
            const colors = getChartThemeColors();
            catChart.options.scales.y.ticks.color = colors.tickColor;
            catChart.options.scales.y.grid.color = colors.gridColor;
            catChart.options.scales.x.ticks.color = colors.tickColor;
            catChart.update();
        }
    });

    function fetchSystemStats() {
        fetch('/stats/system')
            .then(res => res.json())
            .then(data => {
                if (cpuVal) cpuVal.innerText = `${data.cpu_percent}%`;
                if (cpuBar) cpuBar.style.width = `${data.cpu_percent}%`;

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
                    renderCategoryChart(data.category_labels, data.category_values);
                }
            })
            .catch(err => console.log('Stats sync error:', err));
    }

    setInterval(fetchSystemStats, 3000);
    fetchSystemStats();
});
