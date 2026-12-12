document.addEventListener('DOMContentLoaded', function () {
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