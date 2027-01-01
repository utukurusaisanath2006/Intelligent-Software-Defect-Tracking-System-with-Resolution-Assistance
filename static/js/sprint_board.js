/**
 * IntelliTrack Sprint Burn-Down Chart & Collapsible Grouped List View
 * - Chart.js 4 burn-down chart synced live with Light / Pine Dark theme CSS vars
 * - Client-side search, Severity, Assignee filters and Group By (Status / Assignee / Severity)
 * - Inline workflow status transitions via POST /api/v1/issues/<key>/transition with CSRF + rollback
 */
(function () {
  'use strict';

  const DONE_STATUSES = new Set(['resolved', 'closed']);

  const STATUS_ORDER = [
    'reported',
    'triaging',
    'assigned',
    'in_progress',
    'code_review',
    'qa_verification',
    'reopened',
    'resolved',
    'closed',
  ];

  const SEVERITY_ORDER = ['critical', 'major', 'minor', 'trivial'];

  function readCssVar(styles, name, fallback) {
    const val = styles ? styles.getPropertyValue(name).trim() : '';
    return val || fallback;
  }

  function getChartColors() {
    const styles = typeof getComputedStyle === 'function'
      ? getComputedStyle(document.documentElement)
      : null;
    return {
      accent: readCssVar(styles, '--accent-primary', '#0F6A4A'),
      accentSoft: readCssVar(styles, '--accent-soft', 'rgba(15, 106, 74, 0.14)'),
      ideal: readCssVar(styles, '--text-muted', '#6C7D75'),
      textPrimary: readCssVar(styles, '--text-primary', '#10201A'),
      textSecondary: readCssVar(styles, '--text-secondary', '#485A52'),
      grid: readCssVar(styles, '--border-color', '#D7E1DC'),
      surface: readCssVar(styles, '--bg-surface', '#FFFFFF'),
    };
  }

  function formatStatusLabel(status) {
    return (status || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function formatSeverityLabel(sev) {
    return (sev || '').replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function getCsrfToken() {
    return (
      (window.getCsrfToken ? window.getCsrfToken() : '') ||
      (document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '')
    );
  }

  function notify(message, type) {
    if (window.showToast) {
      window.showToast(message, type || 'info');
    }
  }

  function createChevronSvg() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'sprint-group-chevron');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2.2');
    svg.setAttribute('aria-hidden', 'true');
    const poly = document.createElementNS(ns, 'polyline');
    poly.setAttribute('points', '6 9 12 15 18 9');
    svg.appendChild(poly);
    return svg;
  }

  /**
   * Minimal offline fallback canvas renderer if Chart.js CDN is blocked.
   */
  function drawFallbackBurndown(canvas, data, colors) {
    const parent = canvas.parentElement;
    const width = Math.max(240, (parent ? parent.clientWidth : 400) || 400);
    const height = Math.max(160, (parent ? parent.clientHeight : 220) || 220);
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const labels = data.labels || [];
    const ideal = data.ideal || [];
    const actual = data.actual || [];
    const padTop = 16;
    const padRight = 14;
    const padBottom = 28;
    const padLeft = 36;
    const cw = Math.max(10, width - padLeft - padRight);
    const ch = Math.max(10, height - padTop - padBottom);

    const numericVals = [...ideal, ...actual].filter((v) => typeof v === 'number' && !Number.isNaN(v));
    const maxVal = Math.max(1, ...numericVals);
    const xFor = (i) => padLeft + (labels.length > 1 ? (i / (labels.length - 1)) * cw : cw / 2);
    const yFor = (v) => padTop + ch - (v / maxVal) * ch;

    // Horizontal grid + Y labels
    ctx.strokeStyle = colors.grid;
    ctx.lineWidth = 1;
    ctx.font = '11px Inter, sans-serif';
    ctx.fillStyle = colors.textSecondary;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    const steps = 4;
    for (let s = 0; s <= steps; s += 1) {
      const val = (maxVal * s) / steps;
      const y = yFor(val);
      ctx.beginPath();
      ctx.moveTo(padLeft, y);
      ctx.lineTo(padLeft + cw, y);
      ctx.stroke();
      ctx.fillText(String(Math.round(val)), padLeft - 8, y);
    }

    // X labels (throttled)
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const stride = Math.max(1, Math.ceil(labels.length / 6));
    labels.forEach((lbl, i) => {
      if (i === 0 || i === labels.length - 1 || i % stride === 0) {
        ctx.fillText(lbl, xFor(i), padTop + ch + 8);
      }
    });

    // Ideal dashed line
    ctx.save();
    ctx.strokeStyle = colors.ideal;
    ctx.lineWidth = 1.75;
    ctx.setLineDash([6, 5]);
    ctx.beginPath();
    let started = false;
    ideal.forEach((v, i) => {
      if (typeof v !== 'number') return;
      if (!started) {
        ctx.moveTo(xFor(i), yFor(v));
        started = true;
      } else {
        ctx.lineTo(xFor(i), yFor(v));
      }
    });
    ctx.stroke();
    ctx.restore();

    // Actual solid line
    ctx.save();
    ctx.strokeStyle = colors.accent;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    started = false;
    actual.forEach((v, i) => {
      if (typeof v !== 'number') {
        started = false;
        return;
      }
      if (!started) {
        ctx.moveTo(xFor(i), yFor(v));
        started = true;
      } else {
        ctx.lineTo(xFor(i), yFor(v));
      }
    });
    ctx.stroke();
    ctx.restore();
  }

  document.addEventListener('DOMContentLoaded', () => {
    const dataEl = document.getElementById('sprintBurndownData');
    let burndownData = null;
    if (dataEl) {
      try {
        burndownData = JSON.parse(dataEl.textContent || '{}');
      } catch (e) {
        burndownData = null;
      }
    }

    const canvas = document.getElementById('sprintBurndownChart');
    let chartInstance = null;

    function buildOrUpdateChart() {
      if (!canvas || !burndownData || !Array.isArray(burndownData.labels)) return;
      const colors = getChartColors();

      if (typeof window.Chart !== 'function') {
        drawFallbackBurndown(canvas, burndownData, colors);
        return;
      }

      const maxVal = Math.max(
        1,
        ...(burndownData.ideal || []).filter((v) => typeof v === 'number'),
        ...(burndownData.actual || []).filter((v) => typeof v === 'number')
      );

      if (chartInstance) {
        chartInstance.data.labels = burndownData.labels;
        chartInstance.data.datasets[0].data = burndownData.ideal;
        chartInstance.data.datasets[0].borderColor = colors.ideal;
        chartInstance.data.datasets[1].data = burndownData.actual;
        chartInstance.data.datasets[1].borderColor = colors.accent;
        chartInstance.data.datasets[1].backgroundColor = colors.accentSoft;
        chartInstance.data.datasets[1].pointBackgroundColor = colors.accent;
        chartInstance.data.datasets[1].pointBorderColor = colors.surface;
        chartInstance.options.scales.x.ticks.color = colors.textSecondary;
        chartInstance.options.scales.y.ticks.color = colors.textSecondary;
        chartInstance.options.scales.y.grid.color = colors.grid;
        chartInstance.options.scales.y.suggestedMax = Math.ceil(maxVal * 1.1);
        chartInstance.options.plugins.tooltip.backgroundColor = colors.surface;
        chartInstance.options.plugins.tooltip.titleColor = colors.textPrimary;
        chartInstance.options.plugins.tooltip.bodyColor = colors.textSecondary;
        chartInstance.options.plugins.tooltip.borderColor = colors.grid;
        chartInstance.update();
        return;
      }

      chartInstance = new window.Chart(canvas, {
        type: 'line',
        data: {
          labels: burndownData.labels,
          datasets: [
            {
              label: 'Ideal Remaining',
              data: burndownData.ideal,
              borderColor: colors.ideal,
              borderWidth: 1.75,
              borderDash: [6, 5],
              fill: false,
              tension: 0,
              pointRadius: 0,
              pointHoverRadius: 4,
            },
            {
              label: 'Actual Remaining',
              data: burndownData.actual,
              borderColor: colors.accent,
              backgroundColor: colors.accentSoft,
              borderWidth: 2.5,
              fill: true,
              tension: 0.2,
              spanGaps: false,
              pointRadius: 3,
              pointHoverRadius: 5,
              pointBackgroundColor: colors.accent,
              pointBorderColor: colors.surface,
              pointBorderWidth: 1.5,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: {
            mode: 'index',
            intersect: false,
          },
          plugins: {
            legend: {
              display: false,
            },
            tooltip: {
              backgroundColor: colors.surface,
              titleColor: colors.textPrimary,
              bodyColor: colors.textSecondary,
              borderColor: colors.grid,
              borderWidth: 1,
              padding: 10,
              cornerRadius: 8,
            },
          },
          scales: {
            x: {
              grid: {
                display: false,
              },
              ticks: {
                color: colors.textSecondary,
                maxRotation: 0,
                autoSkip: true,
                maxTicksLimit: 8,
                font: { size: 11 },
              },
            },
            y: {
              beginAtZero: true,
              suggestedMax: Math.ceil(maxVal * 1.1),
              grid: {
                color: colors.grid,
              },
              ticks: {
                color: colors.textSecondary,
                precision: 0,
                font: { size: 11 },
              },
            },
          },
        },
      });
    }

    buildOrUpdateChart();
    window.addEventListener('themechange', () => buildOrUpdateChart());
    if (typeof window.Chart !== 'function') {
      window.addEventListener('resize', () => buildOrUpdateChart());
    }

    // ==================== Collapsible Grouped List View ====================
    const groupsContainer = document.getElementById('sprintGroupsContainer');
    const rowsPool = document.getElementById('sprintRowsPool');
    const emptyFilteredEl = document.getElementById('sprintEmptyFiltered');
    const visibleCountEl = document.getElementById('sprintVisibleCount');
    const searchInput = document.getElementById('sprintSearchInput');
    const severityFilter = document.getElementById('sprintSeverityFilter');
    const assigneeFilter = document.getElementById('sprintAssigneeFilter');
    const groupBySelect = document.getElementById('sprintGroupBy');
    const toggleAllBtn = document.getElementById('sprintToggleAllBtn');
    const resetFiltersBtn = document.getElementById('sprintResetFiltersBtn');

    const statTotalEl = document.getElementById('sprintStatTotal');
    const statRemainingEl = document.getElementById('sprintStatRemaining');
    const statResolvedEl = document.getElementById('sprintStatResolved');

    if (!groupsContainer || !rowsPool) return;

    const allRows = Array.from(rowsPool.querySelectorAll('.sprint-issue-row'));
    const collapsedByMode = {
      status: new Set(),
      assignee: new Set(),
      severity: new Set(),
    };

    function getGroupDescriptor(row, mode) {
      if (mode === 'assignee') {
        const id = row.dataset.assigneeId || 'unassigned';
        const label = row.dataset.assigneeName || 'Unassigned';
        return { key: id, label, order: id === 'unassigned' ? 'zzzz' : label.toLowerCase() };
      }
      if (mode === 'severity') {
        const sev = row.dataset.severity || 'minor';
        const idx = SEVERITY_ORDER.indexOf(sev);
        return { key: sev, label: formatSeverityLabel(sev), order: idx >= 0 ? idx : 99 };
      }
      const status = row.dataset.status || 'reported';
      const idx = STATUS_ORDER.indexOf(status);
      return { key: status, label: formatStatusLabel(status), order: idx >= 0 ? idx : 99 };
    }

    function matchesFilters(row) {
      const q = (searchInput ? searchInput.value : '').trim().toLowerCase();
      const sev = severityFilter ? severityFilter.value : '';
      const assignee = assigneeFilter ? assigneeFilter.value : '';

      if (sev && row.dataset.severity !== sev) return false;
      if (assignee && row.dataset.assigneeId !== assignee) return false;
      if (q) {
        const key = (row.dataset.issueKey || '').toLowerCase();
        const title = (row.dataset.title || '').toLowerCase();
        if (!key.includes(q) && !title.includes(q)) return false;
      }
      return true;
    }

    function updateSummaryAndChart() {
      const total = allRows.length;
      const resolved = allRows.filter((r) => DONE_STATUSES.has(r.dataset.status || '')).length;
      const remaining = total - resolved;

      if (statTotalEl) statTotalEl.textContent = String(total);
      if (statRemainingEl) statRemainingEl.textContent = String(remaining);
      if (statResolvedEl) statResolvedEl.textContent = String(resolved);

      if (burndownData && Array.isArray(burndownData.actual) && burndownData.actual.length > 0) {
        let targetIdx = null;
        if (typeof burndownData.today_index === 'number') {
          targetIdx = burndownData.today_index;
        } else {
          for (let i = burndownData.actual.length - 1; i >= 0; i -= 1) {
            if (typeof burndownData.actual[i] === 'number') {
              targetIdx = i;
              break;
            }
          }
        }
        if (targetIdx !== null && targetIdx >= 0 && targetIdx < burndownData.actual.length) {
          burndownData.actual[targetIdx] = remaining;
          if (burndownData.summary) {
            burndownData.summary.total = total;
            burndownData.summary.remaining = remaining;
            burndownData.summary.resolved = resolved;
          }
          buildOrUpdateChart();
        }
      }
    }

    function syncToggleAllLabel(mode) {
      if (!toggleAllBtn) return;
      const groups = Array.from(groupsContainer.querySelectorAll('.sprint-group'));
      if (groups.length === 0) {
        toggleAllBtn.disabled = true;
        toggleAllBtn.textContent = 'Collapse All';
        return;
      }
      toggleAllBtn.disabled = false;
      const allCollapsed = groups.every((g) => g.classList.contains('is-collapsed'));
      toggleAllBtn.textContent = allCollapsed ? 'Expand All' : 'Collapse All';
    }

    function renderGroups() {
      const mode = groupBySelect ? groupBySelect.value : 'status';
      const collapsedSet = collapsedByMode[mode] || (collapsedByMode[mode] = new Set());

      // Park rows safely in pool before re-grouping (preserves event listeners & focus state)
      allRows.forEach((row) => rowsPool.appendChild(row));
      groupsContainer.textContent = '';

      const grouped = new Map();
      let visibleCount = 0;

      allRows.forEach((row) => {
        if (!matchesFilters(row)) return;
        visibleCount += 1;
        const desc = getGroupDescriptor(row, mode);
        if (!grouped.has(desc.key)) {
          grouped.set(desc.key, { label: desc.label, order: desc.order, rows: [] });
        }
        grouped.get(desc.key).rows.push(row);
      });

      if (visibleCountEl) {
        visibleCountEl.textContent = `${visibleCount} / ${allRows.length}`;
      }

      if (emptyFilteredEl) {
        emptyFilteredEl.hidden = visibleCount > 0;
      }

      const entries = Array.from(grouped.entries()).sort((a, b) => {
        const oa = a[1].order;
        const ob = b[1].order;
        if (typeof oa === 'number' && typeof ob === 'number') return oa - ob;
        return String(oa).localeCompare(String(ob));
      });

      entries.forEach(([groupKey, group]) => {
        const section = document.createElement('section');
        section.className = 'sprint-group';
        section.dataset.groupKey = groupKey;
        const isCollapsed = collapsedSet.has(groupKey);
        if (isCollapsed) section.classList.add('is-collapsed');

        const header = document.createElement('button');
        header.type = 'button';
        header.className = 'sprint-group-header';
        header.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');

        const headerLeft = document.createElement('span');
        headerLeft.className = 'sprint-group-header-left';
        headerLeft.appendChild(createChevronSvg());

        const labelEl = document.createElement('span');
        labelEl.textContent = group.label;
        headerLeft.appendChild(labelEl);

        const countBadge = document.createElement('span');
        countBadge.className = 'sprint-group-count mono';
        countBadge.textContent = String(group.rows.length);

        header.appendChild(headerLeft);
        header.appendChild(countBadge);

        const body = document.createElement('div');
        body.className = 'sprint-group-body';
        group.rows.forEach((row) => body.appendChild(row));

        header.addEventListener('click', () => {
          const nextCollapsed = !section.classList.contains('is-collapsed');
          section.classList.toggle('is-collapsed', nextCollapsed);
          header.setAttribute('aria-expanded', nextCollapsed ? 'false' : 'true');
          if (nextCollapsed) {
            collapsedSet.add(groupKey);
          } else {
            collapsedSet.delete(groupKey);
          }
          syncToggleAllLabel(mode);
        });

        section.appendChild(header);
        section.appendChild(body);
        groupsContainer.appendChild(section);
      });

      syncToggleAllLabel(mode);
    }

    // Inline status transition handler with CSRF & rollback
    allRows.forEach((row) => {
      const select = row.querySelector('.sprint-status-select');
      if (!select) return;

      select.addEventListener('change', async () => {
        const issueKey = select.dataset.issueKey || row.dataset.issueKey;
        const prevStatus = select.dataset.prevStatus || row.dataset.status;
        const targetStatus = select.value;
        if (!issueKey || !targetStatus || targetStatus === prevStatus) return;

        select.classList.add('is-saving');
        select.disabled = true;

        try {
          const res = await fetch(`/api/v1/issues/${encodeURIComponent(issueKey)}/transition`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({ target_status: targetStatus }),
          });

          let json = {};
          try {
            json = await res.json();
          } catch (e) {
            json = {};
          }

          if (!res.ok || !json.success) {
            select.value = prevStatus;
            notify(json.error || `Cannot move ${issueKey} to ${formatStatusLabel(targetStatus)}.`, 'error');
            return;
          }

          const newStatus = json.new_status || targetStatus;
          row.dataset.status = newStatus;
          select.dataset.prevStatus = newStatus;
          select.value = newStatus;

          renderGroups();
          updateSummaryAndChart();
          notify(`${issueKey} moved to ${json.status_display || formatStatusLabel(newStatus)}.`, 'success');
        } catch (err) {
          select.value = prevStatus;
          notify(`Network error updating ${issueKey}.`, 'error');
        } finally {
          select.classList.remove('is-saving');
          select.disabled = false;
        }
      });
    });

    if (searchInput) searchInput.addEventListener('input', renderGroups);
    if (severityFilter) severityFilter.addEventListener('change', renderGroups);
    if (assigneeFilter) assigneeFilter.addEventListener('change', renderGroups);
    if (groupBySelect) groupBySelect.addEventListener('change', renderGroups);

    if (toggleAllBtn) {
      toggleAllBtn.addEventListener('click', () => {
        const mode = groupBySelect ? groupBySelect.value : 'status';
        const collapsedSet = collapsedByMode[mode] || (collapsedByMode[mode] = new Set());
        const groups = Array.from(groupsContainer.querySelectorAll('.sprint-group'));
        const collapseAll = groups.some((g) => !g.classList.contains('is-collapsed'));

        groups.forEach((section) => {
          const key = section.dataset.groupKey;
          const header = section.querySelector('.sprint-group-header');
          section.classList.toggle('is-collapsed', collapseAll);
          if (header) header.setAttribute('aria-expanded', collapseAll ? 'false' : 'true');
          if (collapseAll) {
            collapsedSet.add(key);
          } else {
            collapsedSet.delete(key);
          }
        });
        syncToggleAllLabel(mode);
      });
    }

    if (resetFiltersBtn) {
      resetFiltersBtn.addEventListener('click', () => {
        if (searchInput) searchInput.value = '';
        if (severityFilter) severityFilter.value = '';
        if (assigneeFilter) assigneeFilter.value = '';
        renderGroups();
      });
    }

    renderGroups();

    // ==================== Backlog Drag-and-Drop Reordering ====================
    const backlogBody = document.getElementById('sprintBacklogBody');
    if (backlogBody) {
      const reorderUrl = backlogBody.dataset.reorderUrl || '/sprints/backlog/reorder';
      let draggedRow = null;

      async function saveBacklogOrder() {
        const ids = Array.from(backlogBody.querySelectorAll('tr[data-backlog-id]')).map((tr) =>
          Number(tr.dataset.backlogId)
        );
        try {
          const res = await fetch(reorderUrl, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({ issue_ids: ids }),
          });
          const json = await res.json();
          if (res.ok && json.success) {
            notify('Backlog order saved.', 'success');
          } else {
            notify(json.error || 'Could not save backlog order.', 'error');
          }
        } catch (e) {
          notify('Network error saving backlog order.', 'error');
        }
      }

      backlogBody.addEventListener('dragstart', (e) => {
        const row = e.target.closest('tr[data-backlog-id]');
        if (!row) return;
        draggedRow = row;
        row.classList.add('is-dragging');
        if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move';
      });

      backlogBody.addEventListener('dragend', () => {
        if (draggedRow) draggedRow.classList.remove('is-dragging');
        draggedRow = null;
      });

      backlogBody.addEventListener('dragover', (e) => {
        e.preventDefault();
        const target = e.target.closest('tr[data-backlog-id]');
        if (!draggedRow || !target || target === draggedRow) return;
        const rect = target.getBoundingClientRect();
        const after = e.clientY > rect.top + rect.height / 2;
        backlogBody.insertBefore(draggedRow, after ? target.nextSibling : target);
      });

      backlogBody.addEventListener('drop', (e) => {
        e.preventDefault();
        if (draggedRow) saveBacklogOrder();
      });

      backlogBody.addEventListener('click', (e) => {
        const up = e.target.closest('.backlog-move-up');
        const down = e.target.closest('.backlog-move-down');
        if (!up && !down) return;
        const row = e.target.closest('tr[data-backlog-id]');
        if (!row) return;
        if (up && row.previousElementSibling) {
          backlogBody.insertBefore(row, row.previousElementSibling);
          saveBacklogOrder();
        } else if (down && row.nextElementSibling) {
          backlogBody.insertBefore(row.nextElementSibling, row);
          saveBacklogOrder();
        }
      });
    }
  });
})();
