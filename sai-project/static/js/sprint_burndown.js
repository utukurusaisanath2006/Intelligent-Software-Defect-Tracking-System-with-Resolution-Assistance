const canvas = document.getElementById('sprintBurndownChart');

if (canvas && typeof Chart !== 'undefined') {
    const rows = JSON.parse(canvas.dataset.rows || '[]');
    new Chart(canvas, {
        type: 'line',
        data: {
            labels: rows.map((row) => row.date),
            datasets: [
                {
                    label: 'Open issues',
                    data: rows.map((row) => row.open),
                    borderColor: '#4F46E5',
                    backgroundColor: 'rgba(79, 70, 229, 0.12)',
                    tension: 0.25,
                },
                {
                    label: 'Ideal remaining',
                    data: rows.map((row) => row.ideal),
                    borderColor: '#9CA3AF',
                    borderDash: [6, 4],
                    tension: 0,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: 'bottom' } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
        },
    });
}
