document.addEventListener('DOMContentLoaded', function () {

    function getReporterChartColors() {
        const s = getComputedStyle(document.documentElement);
        const pick = (name, fb) => (s.getPropertyValue(name).trim() || fb);
        return {
            blue: pick('--kpi-blue-accent', '#1D4ED8'),
            red: pick('--kpi-red-accent', '#DC2626'),
            amber: pick('--kpi-amber-accent', '#D97706'),
            green: pick('--kpi-green-accent', '#0F766E'),
            accent: pick('--accent-primary', '#0F6A4A'),
        };
    }

    const activeReporterCharts = [];
    let cachedTrendData = null;

    function destroyReporterCharts() {
        while (activeReporterCharts.length) {
            const ch = activeReporterCharts.pop();
            if (ch && typeof ch.destroy === 'function') {
                try { ch.destroy(); } catch (e) {}
            }
        }
    }

    function renderReporterStatusChart() {
        const chartCanvas = document.getElementById('reporterStatusChart');
        if (!chartCanvas || !window.IntelliChart) return;
        const c = getReporterChartColors();
        const open = Number(chartCanvas.dataset.open) || 0;
        const progress = Number(chartCanvas.dataset.progress) || 0;
        const verification = Number(chartCanvas.dataset.verification) || 0;
        const resolved = Number(chartCanvas.dataset.resolved) || 0;
        const ch = new window.IntelliChart(chartCanvas, {
            type: 'doughnut',
            data: {
                labels: ['Open', 'In Progress', 'Awaiting Verification', 'Resolved'],
                datasets: [{
                    data: [open, progress, verification, resolved],
                    backgroundColor: [c.red, c.amber, c.accent, c.green]
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animationDuration: 1400
            }
        });
        activeReporterCharts.push(ch);
    }

    function renderReporterTrendsChart(data) {
        const trendsCanvas = document.getElementById('reporterIssueTrends');
        if (!trendsCanvas || !window.IntelliChart || !data) return;
        const c = getReporterChartColors();
        const ch = new window.IntelliChart(trendsCanvas, {
            type: 'line',
            data: {
                labels: data.labels,
                datasets: [
                    {
                        label: 'Reported Issues',
                        data: data.reported,
                        borderColor: c.blue
                    },
                    {
                        label: 'Resolved Issues',
                        data: data.resolved,
                        borderColor: c.green
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false
            }
        });
        activeReporterCharts.push(ch);
    }

    renderReporterStatusChart();

    const trendsCanvas = document.getElementById('reporterIssueTrends');
    if (trendsCanvas && window.IntelliChart) {
        async function loadReporterTrends() {
            try {
                const response = await fetch('/api/reporter/issue-trends');
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const data = await response.json();
                if (!data.success || !data.labels) return;
                cachedTrendData = data;
                renderReporterTrendsChart(data);
            } catch (error) {
                console.error('Reporter trends loading failed:', error);
            }
        }
        loadReporterTrends();
    }

    window.addEventListener('themechange', () => {
        destroyReporterCharts();
        renderReporterStatusChart();
        if (cachedTrendData) renderReporterTrendsChart(cachedTrendData);
        if (typeof initReporterPriorityChart === 'function') initReporterPriorityChart();
    });

    // ==========================================
    // 3. REPORTER ISSUE SEARCH AND FILTER
    // ==========================================

    const searchInput = document.getElementById('reporterIssuesSearch');
    const statusFilter = document.getElementById('reporterStatusFilter');
    const emptyMessage = document.getElementById('reporterFilterEmpty');

    const recentIssuesSection = document.querySelector('.reporter-issue-filters');

    if (!searchInput || !statusFilter || !recentIssuesSection) {
        return;
    }

    const recentIssuesContainer = recentIssuesSection.parentElement;

    const rows = recentIssuesContainer.querySelectorAll(
        'tr.reporter-issue-row'
    );

    function filterIssues() {
        const searchTerm = searchInput.value.toLowerCase().trim();
        const selectedStatus = statusFilter.value.toLowerCase();

        let visibleCount = 0;

        rows.forEach(function (row) {
            const issueText = (row.dataset.search || '').toLowerCase();
            const issueStatus = (row.dataset.status || '').toLowerCase();

            const matchesSearch = issueText.includes(searchTerm);
            const matchesStatus =
                !selectedStatus || issueStatus === selectedStatus;

            const shouldShow = matchesSearch && matchesStatus;

            row.style.display = shouldShow ? '' : 'none';

            if (shouldShow) {
                visibleCount++;
            }
        });

        if (emptyMessage) {
            emptyMessage.hidden = visibleCount > 0;
        }
    }

    searchInput.addEventListener('input', filterIssues);
    statusFilter.addEventListener('change', filterIssues);
});

// Interactive Reporter KPI Cards
document.querySelectorAll(
    '.reporter-metrics-grid .stat-card'
).forEach(card => {
    card.addEventListener('click', () => {
        document.querySelectorAll(
            '.reporter-metrics-grid .stat-card'
        ).forEach(item => {
            item.classList.remove('is-active');
        });

        card.classList.add('is-active');
    });
});

// ==========================================
// ISSUE PRIORITY DISTRIBUTION CHART
// ==========================================

function initReporterPriorityChart() {
    const canvas = document.getElementById('reporterPriorityChart');

    if (!canvas || !window.IntelliChart) {
        return;
    }

    const critical = Number(canvas.dataset.critical) || 0;
    const major = Number(canvas.dataset.major) || 0;
    const minor = Number(canvas.dataset.minor) || 0;
    const trivial = Number(canvas.dataset.trivial) || 0;

    const labels = [
        'Critical',
        'Major',
        'Minor',
        'Trivial'
    ];

    const values = [
        critical,
        major,
        minor,
        trivial
    ];

    const s = getComputedStyle(document.documentElement);
    const pick = (name, fb) => (s.getPropertyValue(name).trim() || fb);
    const colors = [
        pick('--kpi-red-accent', '#DC2626'),
        pick('--kpi-amber-accent', '#D97706'),
        pick('--kpi-blue-accent', '#1D4ED8'),
        pick('--kpi-green-accent', '#0F766E')
    ];

    new window.IntelliChart(canvas, {
        type: 'bar',

        data: {
            labels: labels,
            datasets: [{
                label: 'Issues',
                data: values,
                backgroundColor: colors
            }]
        },

        options: {
            responsive: true,
            maintainAspectRatio: false,
            indexAxis: 'y'
        }
    });
}

if (document.readyState === 'loading') {
    document.addEventListener(
        'DOMContentLoaded',
        initReporterPriorityChart
    );
} else {
    initReporterPriorityChart();
}
