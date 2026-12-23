/**
 * IntelliTrack Analytics & Dashboard Charts
 * Zero-dependency, offline-first enterprise charting engine with Deep Midnight Teal (#0B3048),
 * Soft Pearl (#F2F0E9), and Neon Lime (#B9F12F) palette.
 * Automatically polyfills window.Chart if external CDN is blocked or unavailable.
 */

(function () {
  'use strict';

  function readCssVar(styles, name, fallback) {
    const val = styles ? styles.getPropertyValue(name).trim() : '';
    return val || fallback;
  }

  function getThemePalette() {
    const styles = typeof getComputedStyle === 'function' ? getComputedStyle(document.documentElement) : null;
    const accent = readCssVar(styles, '--accent-primary', '#0F6A4A');
    const accentHover = readCssVar(styles, '--accent-hover', '#0B5239');
    const textPrimary = readCssVar(styles, '--text-primary', '#10201A');
    const textSecondary = readCssVar(styles, '--text-secondary', '#485A52');
    const borderColor = readCssVar(styles, '--border-color', '#D7E1DC');
    const bgSurface = readCssVar(styles, '--bg-surface', '#FFFFFF');
    const bgSubtle = readCssVar(styles, '--bg-subtle', '#EDF2EF');

    return {
      teal: accent,
      tealDark: accentHover,
      tealLight: textPrimary,
      paper: bgSubtle,
      lime: accentHover,
      ink: textPrimary,
      muted: textSecondary,
      line: borderColor,
      lineSoft: bgSubtle,
      surface: bgSurface,
      accentSoft: readCssVar(styles, '--accent-soft', '#E3F3EC'),
      // Status colors aligned with KPI hue family
      statusOpen: readCssVar(styles, '--kpi-blue-accent', '#1D4ED8'),
      statusProgress: readCssVar(styles, '--kpi-amber-accent', '#D97706'),
      statusResolved: readCssVar(styles, '--kpi-green-accent', '#0F766E'),
      statusClosed: readCssVar(styles, '--text-muted', '#6C7D75'),
      statusCritical: readCssVar(styles, '--kpi-red-accent', '#DC2626'),
      statusMajor: readCssVar(styles, '--kpi-amber-accent', '#D97706'),
      statusMinor: readCssVar(styles, '--kpi-blue-accent', '#1D4ED8'),
    };
  }

  let PALETTE = getThemePalette();

  /**
   * Helper to draw rounded rectangles on HTML5 canvas with cross-browser compatibility
   */
  function drawRoundRect(ctx, x, y, w, h, r) {
    if (w <= 0 || h <= 0) return;
    if (typeof ctx.roundRect === 'function') {
      ctx.roundRect(x, y, w, h, r);
    } else {
      const radius = typeof r === 'number' ? r : (Array.isArray(r) ? r[0] : 0);
      ctx.moveTo(x + radius, y);
      ctx.lineTo(x + w - radius, y);
      ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
      ctx.lineTo(x + w, y + h - radius);
      ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
      ctx.lineTo(x + radius, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
      ctx.lineTo(x, y + radius);
      ctx.quadraticCurveTo(x, y, x + radius, y);
    }
  }

  /**
   * Built-in native high-definition Canvas Chart Engine
   */
  class IntelliChart {
    constructor(canvas, config) {
      if (typeof canvas === 'string') {
        canvas = document.getElementById(canvas);
      }
      if (!canvas) return;

      this.canvas = canvas;
      this.config = config || {};
      this.type = this.config.type || 'bar';
      this.data = this.config.data || { labels: [], datasets: [] };
      this.options = this.config.options || {};
      this.ctx = canvas.getContext('2d');

      this._resizeHandler = this._handleResize.bind(this);
      window.addEventListener('resize', this._resizeHandler);

      // One-time doughnut chart reveal animation
      this._animationProgress = 1;

      if (
        this.type === 'doughnut' &&
        Number(this.options.animationDuration) > 0
      ) {
        this._animationProgress = 0;

        const startTime = performance.now();
        const duration = Number(this.options.animationDuration);

        const animate = (currentTime) => {
          const elapsed = currentTime - startTime;
          const progress = Math.min(elapsed / duration, 1);

          // Smooth ease-out animation
          this._animationProgress = 1 - Math.pow(1 - progress, 3);

          this.render();

          if (progress < 1) {
            requestAnimationFrame(animate);
          } else {
            this._animationProgress = 1;
          }
      };

      requestAnimationFrame(animate);
    } else {
        this.render();
    } 
    }

    _handleResize() {
      clearTimeout(this._resizeTimer);
      this._resizeTimer = setTimeout(() => {
        this.render();
      }, 150);
    }

    destroy() {
      window.removeEventListener('resize', this._resizeHandler);
      if (this.ctx && this.canvas) {
        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      }
    }

    render() {
      if (!this.canvas || !this.ctx) return;

      const parent = this.canvas.parentElement;
      const width = parent ? parent.clientWidth : (this.canvas.width || 400);
      const height = parent ? (parent.clientHeight || 260) : 260;

      if (width <= 0 || height <= 0) return;

      const dpr = window.devicePixelRatio || 1;
      this.canvas.width = Math.floor(width * dpr);
      this.canvas.height = Math.floor(height * dpr);
      this.canvas.style.width = width + 'px';
      this.canvas.style.height = height + 'px';

      this.ctx.save();
      this.ctx.scale(dpr, dpr);
      this.ctx.clearRect(0, 0, width, height);

      const dataset = (this.data.datasets && this.data.datasets[0]) || { data: [] };
      const labels = this.data.labels || [];
      const values = dataset.data || [];

      if (!labels.length || !values.length) {
        this._renderEmpty(width, height, 'No chart data available');
        this.ctx.restore();
        return;
      }

      if (this.type === 'doughnut') {
        this._renderDoughnut(width,height,labels,values,dataset.backgroundColor,this._animationProgress);
      } else if (this.type === 'line') {
        this._renderLine(width,height,labels,this.data.datasets || []);
      } else if (this.type === 'bar') {
        if (this.options && this.options.indexAxis === 'y') {
          this._renderHorizontalBar(width, height, labels, values, dataset.backgroundColor);
        } else {
          this._renderVerticalBar(width, height, labels, values, dataset.backgroundColor);
        }
      }

      this.ctx.restore();
    }

    _renderEmpty(width, height, message) {
      const ctx = this.ctx;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.font = '500 13px "Inter", "Helvetica Neue", sans-serif';
      ctx.fillStyle = PALETTE.muted;
      ctx.fillText(message, width / 2, height / 2);
    }

    _renderDoughnut(w, h, labels, values, colors, progress= 1) {
      const ctx = this.ctx;
      const total = values.reduce((sum, v) => sum + (Number(v) || 0), 0);
      if (total <= 0) {
        this._renderEmpty(w, h, 'No recorded issues');
        return;
      }

      const defaultColors = [
        PALETTE.teal,
        PALETTE.statusProgress,
        PALETTE.lime,
        PALETTE.statusResolved,
        PALETTE.statusClosed,
        PALETTE.statusCritical,
        PALETTE.tealLight,
        PALETTE.statusMajor,
      ];
      const paletteList = Array.isArray(colors) && colors.length ? colors : defaultColors;

      const isNarrow = w < 440;
      const cx = isNarrow ? w / 2 : Math.max(75, Math.min(w * 0.32, 130));
      const cy = isNarrow ? h * 0.42 : h / 2;
      const outerR = Math.max(30, Math.min(cx - 15, cy - 15, 95));
      const innerR = outerR * 0.62;

      let currentAngle = -0.5 * Math.PI;

      // Draw Arcs
      for (let i = 0; i < values.length; i++) {
        const val = Number(values[i]) || 0;
        if (val <= 0) continue;
        const sliceAngle = (val / total) * (2 * Math.PI) * progress;
        const endAngle = currentAngle + sliceAngle;

        ctx.beginPath();
        ctx.arc(cx, cy, outerR, currentAngle, endAngle);
        ctx.arc(cx, cy, innerR, endAngle, currentAngle, true);
        ctx.closePath();

        ctx.fillStyle = paletteList[i % paletteList.length];
        ctx.fill();

        ctx.strokeStyle = PALETTE.surface;
        ctx.lineWidth = 2;
        ctx.stroke();

        currentAngle = endAngle;
      }

      // Center Stat
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.font = '700 24px "Plus Jakarta Sans", "Inter", sans-serif';
      ctx.fillStyle = PALETTE.ink;
      ctx.fillText(total, cx, cy - 9);

      ctx.font = '600 10px "Inter", "Helvetica Neue", sans-serif';
      ctx.fillStyle = PALETTE.muted;
      ctx.fillText('TOTAL', cx, cy + 12);

      // Legend on the Right
      if (!isNarrow) {
        const legendX = cx + outerR + 24;
        const itemH = Math.min(22, (h - 20) / labels.length);
        const startY = (h - labels.length * itemH) / 2;

        ctx.textBaseline = 'middle';
        for (let i = 0; i < labels.length; i++) {
          const y = startY + i * itemH + itemH / 2;
          const val = Number(values[i]) || 0;
          const pct = Math.round((val / total) * 100);

          // Swatch
          ctx.beginPath();
          ctx.fillStyle = paletteList[i % paletteList.length];
          drawRoundRect(ctx, legendX, y - 5, 10, 10, 2);
          ctx.fill();

          // Label
          ctx.font = '500 11px "Plus Jakarta Sans", "Inter", sans-serif';
          ctx.fillStyle = PALETTE.ink;
          ctx.textAlign = 'left';
          ctx.fillText(labels[i], legendX + 16, y);

          // Value & %
          ctx.font = '600 11px "Inter", "Helvetica Neue", sans-serif';
          ctx.fillStyle = PALETTE.muted;
          ctx.textAlign = 'right';
          ctx.fillText(`${val} (${pct}%)`, w - 10, y);
        }
      }
    }

    _renderVerticalBar(w, h, labels, values, colors) {
      const ctx = this.ctx;
      const padTop = 26;
      const padBottom = 34;
      const padLeft = 36;
      const padRight = 16;
      const cw = w - padLeft - padRight;
      const ch = h - padTop - padBottom;

      const numValues = values.map((v) => Number(v) || 0);
      const maxVal = Math.max(...numValues, 1);
      const niceMax = Math.ceil(maxVal * 1.25) || 5;

      // Grid Lines
      const steps = 4;
      ctx.strokeStyle = PALETTE.lineSoft;
      ctx.lineWidth = 1;
      for (let s = 0; s <= steps; s++) {
        const gy = padTop + ch - (s / steps) * ch;
        ctx.beginPath();
        ctx.moveTo(padLeft, gy);
        ctx.lineTo(padLeft + cw, gy);
        ctx.stroke();

        ctx.font = '10px "Inter", "Helvetica Neue", sans-serif';
        ctx.fillStyle = PALETTE.muted;
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(Math.round((s / steps) * niceMax), padLeft - 6, gy);
      }

      // Vertical Bars
      const slotW = cw / labels.length;
      const barW = Math.min(48, Math.max(20, slotW * 0.52));

      for (let i = 0; i < labels.length; i++) {
        const val = numValues[i];
        const barH = (val / niceMax) * ch;
        const bx = padLeft + i * slotW + (slotW - barW) / 2;
        const by = padTop + ch - barH;

        let barColor = PALETTE.teal;
        if (Array.isArray(colors) && colors[i]) {
          barColor = colors[i];
        }

        ctx.beginPath();
        ctx.fillStyle = barColor;
        drawRoundRect(ctx, bx, by, barW, barH, [4, 4, 0, 0]);
        ctx.fill();

        // Count Value on Top
        ctx.font = '600 11px "Inter", "Helvetica Neue", sans-serif';
        ctx.fillStyle = PALETTE.teal;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'bottom';
        ctx.fillText(val, bx + barW / 2, by - 4);

        // Label on Bottom
        ctx.font = '500 11px "Inter", "Helvetica Neue", sans-serif';
        ctx.fillStyle = PALETTE.muted;
        ctx.textBaseline = 'top';
        ctx.fillText(labels[i], bx + barW / 2, padTop + ch + 8);
      }
    }

    _renderLine(w, h, labels, datasets) {
      const ctx = this.ctx;
  
      const padTop = 48;
      const padBottom = 35;
      const padLeft = 42;
      const padRight = 18;
  
      const cw = w - padLeft - padRight;
      const ch = h - padTop - padBottom;
  
      const allValues = datasets.flatMap(ds =>
          (ds.data || []).map(v => Number(v) || 0)
      );
  
      const maxValue = Math.max(...allValues, 1);
      const niceMax = Math.ceil(maxValue * 1.2) || 5;
      const steps = 4;
  
      // Draw dataset legend
      let legendX = padLeft;
  
      ctx.font = '600 11px Inter, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
  
      datasets.forEach(dataset => {
          const color = dataset.borderColor ||
              dataset.backgroundColor || PALETTE.teal;
  
          const legendLabel = dataset.label || '';
  
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(legendX + 5, 15, 5, 0, Math.PI * 2);
          ctx.fill();
  
          ctx.fillStyle = PALETTE.ink;
          ctx.fillText(legendLabel, legendX + 16, 15);
  
          legendX += ctx.measureText(legendLabel).width + 38;
      });
  
      // Y-axis grid and numbers
      ctx.strokeStyle = PALETTE.lineSoft;
      ctx.lineWidth = 1;
      ctx.font = '10px Inter, sans-serif';
      ctx.fillStyle = PALETTE.muted;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
  
      for (let i = 0; i <= steps; i++) {
          const y = padTop + ch - (i / steps) * ch;
  
          ctx.beginPath();
          ctx.moveTo(padLeft, y);
          ctx.lineTo(padLeft + cw, y);
          ctx.stroke();
  
          ctx.fillText(
              Math.round((i / steps) * niceMax),
              padLeft - 8,
              y
          );
      }
  
      // X-axis dates
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
  
      labels.forEach((label, i) => {
          const x = padLeft +
              (labels.length > 1
                  ? (i / (labels.length - 1)) * cw
                  : cw / 2);
  
          ctx.fillText(label, x, padTop + ch + 10);
      });
  
      // Draw smooth lines
      datasets.forEach(dataset => {
          const values = dataset.data || [];
  
          const color = dataset.borderColor ||
              dataset.backgroundColor || PALETTE.teal;
  
          const points = values.map((value, i) => ({
              x: padLeft +
                  (values.length > 1
                      ? (i / (values.length - 1)) * cw
                      : cw / 2),
              y: padTop + ch -
                  ((Number(value) || 0) / niceMax) * ch
          }));
  
          ctx.strokeStyle = color;
          ctx.fillStyle = color;
          ctx.lineWidth = 3;
          ctx.lineJoin = 'round';
          ctx.lineCap = 'round';

          ctx.shadowColor = color;
          ctx.shadowBlur = 14;
          ctx.shadowOffsetX = 0;
          ctx.shadowOffsetY = 0;
  
          if (points.length > 0) {
              ctx.beginPath();
              ctx.moveTo(points[0].x, points[0].y);
  
              // Smooth curve using quadratic control points
              for (let i = 1; i < points.length; i++) {
                  const previous = points[i - 1];
                  const current = points[i];
  
                  const midX = (previous.x + current.x) / 2;
                  const midY = (previous.y + current.y) / 2;
  
                  ctx.quadraticCurveTo(
                      previous.x,
                      previous.y,
                      midX,
                      midY
                  );
  
                  if (i === points.length - 1) {
                      ctx.lineTo(current.x, current.y);
                  }
              }
  
              ctx.stroke();
              ctx.shadowBlur = 0;
              ctx.shadowColor = 'transparent';
  
              // Draw data point markers
              points.forEach(point => {
                ctx.shadowColor = color;
                ctx.shadowBlur = 10;
                
                ctx.beginPath();
                ctx.arc(point.x, point.y, 3.5, 0, Math.PI * 2);
                ctx.fill();
                
                ctx.shadowBlur = 0;
                ctx.shadowColor = 'transparent';
              });
          }
      });
  }

    _renderHorizontalBar(w, h, labels, values, colors) {
      const ctx = this.ctx;
  
      const padTop = 20;
      const padBottom = 35;
      const padLeft = 115;
      const padRight = 35;
  
      const cw = w - padLeft - padRight;
      const ch = h - padTop - padBottom;
  
      const numValues = values.map(v => Number(v) || 0);
      const maxVal = Math.max(...numValues, 1);
      const niceMax = Math.max(4, Math.ceil(maxVal * 1.2));
  
      const steps = 4;
      const rowH = ch / labels.length;
      const barH = Math.min(22, rowH * 0.48);
  
      // X-axis grid lines and numerical labels
      ctx.strokeStyle = PALETTE.lineSoft;
      ctx.lineWidth = 1;
  
      for (let s = 0; s <= steps; s++) {
          const x = padLeft + (s / steps) * cw;
  
          ctx.beginPath();
          ctx.moveTo(x, padTop);
          ctx.lineTo(x, padTop + ch);
          ctx.stroke();
  
          ctx.font = '600 11px "Inter", sans-serif';
          ctx.fillStyle = PALETTE.muted;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'top';
  
          ctx.fillText(
              Math.round((s / steps) * niceMax),
              x,
              padTop + ch + 10
          );
      }
  
      // Priority bars
      for (let i = 0; i < labels.length; i++) {
          const cy = padTop + i * rowH + rowH / 2;
          const by = cy - barH / 2;
          const val = numValues[i];
  
          // Priority label
          ctx.font = '700 13px "Plus Jakarta Sans", "Inter", sans-serif';
          ctx.fillStyle = Array.isArray(colors)
            ? colors[i]
            :colors ;
          ctx.textAlign = 'right';
          ctx.textBaseline = 'middle';
          ctx.fillText(labels[i], padLeft - 12, cy);
  
          // Background track
          ctx.beginPath();
          ctx.fillStyle = PALETTE.lineSoft;
          drawRoundRect(ctx, padLeft, by, cw, barH, 5);
          ctx.fill();
  
          // Individual priority colour
          const barColor =
              Array.isArray(colors) && colors[i]
                  ? colors[i]
                  : PALETTE.teal;
  
          // Actual bar
          const barW = val > 0
              ? (val / niceMax) * cw
              : 0;
  
          if (barW > 0) {
              ctx.beginPath();
              ctx.fillStyle = barColor;
              drawRoundRect(ctx, padLeft, by, barW, barH, 5);
              ctx.fill();
          }
  
          // Count beside each bar
          ctx.font = '700 12px "Inter", sans-serif';
          ctx.fillStyle = PALETTE.ink;
          ctx.textAlign = 'left';
          ctx.fillText(
              String(val),
              padLeft + Math.max(barW, 0) + 8,
              cy
          );
      }
    }
  }

  // Register IntelliChart globally as a seamless offline polyfill
  window.IntelliChart = IntelliChart;
  if (typeof window.Chart === 'undefined') {
    window.Chart = IntelliChart;
  }

  function getProjectQuery() {
    const grid = document.querySelector('.charts-grid');
    const pid = grid ? grid.getAttribute('data-project-id') : '';
    return pid ? `?project_id=${encodeURIComponent(pid)}` : '';
  }

  async function fetchChartData(type) {
    try {
      const res = await fetch(`/api/v1/analytics/charts/${type}${getProjectQuery()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      return json.success ? json.data : { labels: [], values: [] };
    } catch (err) {
      console.warn(`Analytics fetch failed for ${type}:`, err);
      return { labels: [], values: [] };
    }
  }

  function renderEmptyChart(canvas, message) {
    const parent = canvas ? canvas.parentElement : null;
    if (parent) {
      parent.innerHTML = `<div class="empty-state-sm border-none pt-90">${message}</div>`;
    }
  }

  const activeCharts = [];

  function destroyActiveCharts() {
    while (activeCharts.length) {
      const ch = activeCharts.pop();
      if (ch && typeof ch.destroy === 'function') {
        try { ch.destroy(); } catch (e) {}
      }
    }
  }

  function instantiateChart(canvas, config) {
    let instance = null;
    try {
      if (typeof window.Chart !== 'undefined') {
        instance = new window.Chart(canvas, config);
      }
    } catch (e) {
      console.warn('Primary chart instantiation failed, falling back to IntelliChart:', e);
    }
    if (!instance) {
      instance = new IntelliChart(canvas, config);
    }
    activeCharts.push(instance);
    return instance;
  }

  async function initAnalyticsCharts() {
    PALETTE = getThemePalette();
    destroyActiveCharts();
    // 1. Status Doughnut Chart
    const statusCanvas = document.getElementById('statusChart');
    if (statusCanvas) {
      const data = await fetchChartData('status');
      if (!data.labels || !data.labels.length) {
        renderEmptyChart(statusCanvas, 'No status data recorded.');
      } else {
        instantiateChart(statusCanvas, {
          type: 'doughnut',
          data: {
            labels: data.labels,
            datasets: [
              {
                data: data.values,
                backgroundColor: [
                  PALETTE.statusOpen,
                  PALETTE.statusProgress,
                  PALETTE.lime,
                  PALETTE.statusResolved,
                  PALETTE.statusClosed,
                  PALETTE.statusCritical,
                  PALETTE.tealLight,
                  PALETTE.statusMajor,
                ],
                borderColor: PALETTE.surface,
                borderWidth: 2,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: 'right', labels: { boxWidth: 12, color: PALETTE.muted } } },
          },
        });
      }
    }

    // 2. Severity Bar Chart
    const severityCanvas = document.getElementById('severityChart');
    if (severityCanvas) {
      const data = await fetchChartData('severity');
      if (!data.labels || !data.labels.length) {
        renderEmptyChart(severityCanvas, 'No severity data recorded.');
      } else {
        const colors = data.labels.map((lbl) => {
          const l = lbl.toLowerCase();
          if (l === 'critical') return PALETTE.statusCritical;
          if (l === 'major') return PALETTE.statusMajor;
          if (l === 'minor') return PALETTE.teal;
          return PALETTE.statusClosed;
        });

        instantiateChart(severityCanvas, {
          type: 'bar',
          data: {
            labels: data.labels,
            datasets: [{ label: 'Issues', data: data.values, backgroundColor: colors, borderRadius: 3 }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              y: { beginAtZero: true, ticks: { precision: 0, color: PALETTE.muted }, grid: { color: PALETTE.line } },
              x: { ticks: { color: PALETTE.muted }, grid: { display: false } },
            },
          },
        });
      }
    }

    // 3. Category Horizontal Bar Chart
    const categoryCanvas = document.getElementById('categoryChart');
    if (categoryCanvas) {
      const data = await fetchChartData('category');
      if (!data.labels || !data.labels.length) {
        renderEmptyChart(categoryCanvas, 'No category data recorded.');
      } else {
        instantiateChart(categoryCanvas, {
          type: 'bar',
          data: {
            labels: data.labels,
            datasets: [{ label: 'Defects', data: data.values, backgroundColor: PALETTE.teal, borderRadius: 3 }],
          },
          options: {
            indexAxis: 'y',
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              x: { beginAtZero: true, ticks: { precision: 0, color: PALETTE.muted }, grid: { color: PALETTE.line } },
              y: { ticks: { color: PALETTE.muted }, grid: { display: false } },
            },
          },
        });
      }
    }

    // 4. Defects Over Time Line Chart
    const timelineCanvas = document.getElementById('timelineChart');
    if (timelineCanvas) {
      const data = await fetchChartData('timeline');
      if (!data.labels || !data.labels.length) {
        renderEmptyChart(timelineCanvas, 'No timeline data recorded.');
      } else {
        instantiateChart(timelineCanvas, {
          type: 'line',
          data: {
            labels: data.labels.map((d) => d.slice(5)),
            datasets: [
              {
                label: 'Reported Issues',
                data: data.values,
                borderColor: PALETTE.teal,
                backgroundColor: PALETTE.accentSoft,
                pointBackgroundColor: PALETTE.lime,
                pointBorderColor: PALETTE.teal,
                fill: true,
                tension: 0.2,
                pointRadius: 3,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              y: { beginAtZero: true, ticks: { precision: 0, color: PALETTE.muted }, grid: { color: PALETTE.line } },
              x: { grid: { display: false }, ticks: { maxTicksLimit: 10, color: PALETTE.muted } },
            },
          },
        });
      }
    }

    // 5. Issue Lifecycle - Reported vs Resolved
    const lifecycleCanvas = document.getElementById('lifecycleChart');

    if (lifecycleCanvas) {
      const data = await fetchChartData('lifecycle');

      if (
        !data.labels ||
        !data.labels.length ||
        !data.reported_values ||
        !data.resolved_values
      ) {
        renderEmptyChart(
          lifecycleCanvas,
          'No issue lifecycle data recorded.'
        );
      } else {
        instantiateChart(lifecycleCanvas, {
          type: 'line',
          data: {
            labels: data.labels.map(date => date.slice(5)),
            datasets: [
              {
                label: 'Reported Issues',
                data: data.reported_values,
                borderColor: PALETTE.teal,
                pointBackgroundColor: PALETTE.teal,
                fill: false,
                tension: 0.2,
                pointRadius: 3,
              },
              {
                label: 'Resolved Issues',
                data: data.resolved_values,
                borderColor: PALETTE.statusResolved,
                pointBackgroundColor: PALETTE.statusResolved,
                fill: false,
                tension: 0.2,
                pointRadius: 3,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: {
                display: true,
                position: 'bottom',
              },
            },
            scales: {
              y: {
                beginAtZero: true,
                ticks: {
                  precision: 0,
                  color: PALETTE.muted,
                },
                grid: {
                  color: PALETTE.line,
                },
              },
              x: {
                grid: {
                  display: false,
                },
                ticks: {
                  maxTicksLimit: 10,
                  color: PALETTE.muted,
                },
              },
            },
          },
        });
      }
    }
  }

  // Ensure execution regardless of script load timing
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAnalyticsCharts);
  } else {
    initAnalyticsCharts();
  }

  window.addEventListener('themechange', () => {
    initAnalyticsCharts();
  });
})();

