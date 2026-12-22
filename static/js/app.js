/**
 * IntelliTrack Core Application Script
 * Handles navigation drawer, global search, notifications, dropdowns, and toasts.
 */

(function () {
  'use strict';

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }
  window.getCsrfToken = getCsrfToken;

  function debounce(fn, delay) {
    let timer;
    return function (...args) {
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(this, args), delay);
    };
  }

  window.showToast = function (message, type = 'info', duration = 4000) {
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.innerHTML = `<span>${escapeHtml(message)}</span><button class="toast-close" aria-label="Dismiss">&times;</button>`;
    toast.querySelector('.toast-close').addEventListener('click', () => toast.remove());
    container.appendChild(toast);
    if (duration > 0) {
      setTimeout(() => toast.remove(), duration);
    }
  };

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  document.addEventListener('DOMContentLoaded', () => {
    // 1. Mobile Sidebar Drawer
    const sidebar = document.getElementById('sidebar');
    const sidebarToggle = document.getElementById('sidebarToggle');
    const sidebarOverlay = document.getElementById('sidebarOverlay');

    function closeSidebar() {
      if (sidebar) sidebar.classList.remove('open');
      if (sidebarOverlay) sidebarOverlay.classList.remove('open');
    }

    if (sidebarToggle && sidebar) {
      sidebarToggle.addEventListener('click', () => {
        sidebar.classList.toggle('open');
        if (sidebarOverlay) sidebarOverlay.classList.toggle('open');
      });
    }
    if (sidebarOverlay) {
      sidebarOverlay.addEventListener('click', closeSidebar);
    }

    // 2. Dismissible Flash Toasts
    document.querySelectorAll('.toast-close').forEach((btn) => {
      btn.addEventListener('click', () => {
        const toast = btn.closest('.toast');
        if (toast) toast.remove();
      });
    });

    // 3. User Dropdown Menu
    const userMenuToggle = document.getElementById('userMenuToggle');
    const userDropdown = document.getElementById('userDropdown');
    if (userMenuToggle && userDropdown) {
      userMenuToggle.addEventListener('click', (e) => {
        e.stopPropagation();
        userDropdown.classList.toggle('open');
        const notifPanel = document.getElementById('notificationPanel');
        if (notifPanel) notifPanel.classList.remove('open');
      });
    }

    // 4. Notifications Panel
    const notificationsToggle = document.getElementById('notificationsToggle');
    const notificationsNavLink = document.getElementById('notifications-nav-link');
    const notificationPanel = document.getElementById('notificationPanel');
    const notificationList = document.getElementById('notificationList');
    const markAllReadBtn = document.getElementById('markAllRead');

    async function loadNotifications() {
      if (!notificationList) return;
      try {
        const res = await fetch('/api/v1/notifications');
        const json = await res.json();
        if (!json.success || !json.data.length) {
          notificationList.innerHTML = '<div class="empty-state-sm border-none">No notifications yet.</div>';
          return;
        }
        notificationList.innerHTML = json.data
          .map((n) => {
            const href = n.issue_key ? `/issues/${encodeURIComponent(n.issue_key)}` : '#';
            const cls = n.is_read ? 'notification-item' : 'notification-item unread';
            const dateStr = n.created_at ? new Date(n.created_at).toLocaleString() : '';
            return `<a href="${href}" class="${cls}" data-notif-id="${n.id}">
              <div>${escapeHtml(n.message)}</div>
              <small class="text-muted mono">${escapeHtml(dateStr)}</small>
            </a>`;
          })
          .join('');

        notificationList.querySelectorAll('.notification-item.unread').forEach((el) => {
          el.addEventListener('click', () => {
            const id = el.getAttribute('data-notif-id');
            fetch(`/api/v1/notifications/${id}/read`, {
              method: 'POST',
              headers: { 'X-CSRFToken': getCsrfToken() },
            });
          });
        });
      } catch (err) {
        notificationList.innerHTML = '<div class="empty-state-sm border-none">Failed to load notifications.</div>';
      }
    }

    function toggleNotifications(e) {
      e.preventDefault();
      e.stopPropagation();
      if (!notificationPanel) return;
      const isOpen = notificationPanel.classList.toggle('open');
      if (userDropdown) userDropdown.classList.remove('open');
      if (isOpen) loadNotifications();
    }

    if (notificationsToggle) notificationsToggle.addEventListener('click', toggleNotifications);
    if (notificationsNavLink) notificationsNavLink.addEventListener('click', toggleNotifications);

    if (markAllReadBtn) {
      markAllReadBtn.addEventListener('click', async () => {
        await fetch('/api/v1/notifications/read-all', {
          method: 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
        });
        document.querySelectorAll('.notification-badge, .nav-badge').forEach((b) => b.remove());
        loadNotifications();
        window.showToast('All notifications marked as read.', 'success');
      });
    }

    // 5. Global Search
    const searchInput = document.getElementById('globalSearch');
    const searchResults = document.getElementById('searchResults');

    if (searchInput && searchResults) {
      const performSearch = debounce(async (query) => {
        if (query.length < 2) {
          searchResults.classList.remove('open');
          searchResults.innerHTML = '';
          return;
        }
        try {
          const res = await fetch(`/api/v1/search?q=${encodeURIComponent(query)}`);
          const json = await res.json();
          if (!json.success || !json.data.length) {
            searchResults.innerHTML = '<div class="search-result-item text-muted">No matching issues found.</div>';
          } else {
            searchResults.innerHTML = json.data
              .map(
                (i) => `<a href="/issues/${encodeURIComponent(i.issue_key)}" class="search-result-item">
                  <div class="flex-between">
                    <span class="mono text-accent fw-600">${escapeHtml(i.issue_key)}</span>
                    <span class="badge badge-status badge-${escapeHtml(i.status.replace(/_/g, '-'))}">${escapeHtml(i.status.replace(/_/g, ' '))}</span>
                  </div>
                  <div class="text-13">${escapeHtml(i.title)}</div>
                </a>`
              )
              .join('');
          }
          searchResults.classList.add('open');
        } catch (err) {
          searchResults.classList.remove('open');
        }
      }, 220);

      searchInput.addEventListener('input', (e) => performSearch(e.target.value.trim()));
    }

    // 6. Close popovers on outside click / Escape
    document.addEventListener('click', (e) => {
      if (userDropdown && !e.target.closest('.topbar-user-menu')) userDropdown.classList.remove('open');
      if (notificationPanel && !e.target.closest('#notificationsContainer') && !e.target.closest('#notifications-nav-link')) {
        notificationPanel.classList.remove('open');
      }
      if (searchResults && !e.target.closest('.search-wrapper')) searchResults.classList.remove('open');
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA' && document.activeElement.tagName !== 'SELECT') {
        if (searchInput) {
          e.preventDefault();
          searchInput.focus();
        }
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (typeof window.openCommandPalette === 'function') {
          window.openCommandPalette();
        }
      }
      if (e.key === 'Escape') {
        if (userDropdown) userDropdown.classList.remove('open');
        if (notificationPanel) notificationPanel.classList.remove('open');
        if (searchResults) searchResults.classList.remove('open');
        if (typeof window.closeCommandPalette === 'function') window.closeCommandPalette();
        if (typeof window.closeIssueDrawer === 'function') window.closeIssueDrawer();
        document.querySelectorAll('.modal').forEach((m) => (m.style.display = 'none'));
        closeSidebar();
      }
    });

    // 7. CSP-safe delegated UI actions (no inline onclick/onchange handlers required)
    document.querySelectorAll('[data-href]').forEach((row) => {
      row.addEventListener('click', (e) => {
        if (e.target.closest('a, button, input, select, textarea, form')) return;
        const previewKey = row.getAttribute('data-issue-preview');
        if (previewKey && typeof window.openIssueDrawer === 'function') {
          window.openIssueDrawer(previewKey);
          return;
        }
        const href = row.getAttribute('data-href');
        if (href) window.location = href;
      });
    });

    document.querySelectorAll('[data-auto-submit]').forEach((el) => {
      el.addEventListener('change', () => {
        if (el.form) el.form.submit();
      });
    });

    document.querySelectorAll('button[data-confirm], a[data-confirm]').forEach((el) => {
      el.addEventListener('click', (e) => {
        const msg = el.getAttribute('data-confirm');
        if (msg && !window.confirm(msg)) {
          e.preventDefault();
        }
      });
    });

    document.querySelectorAll('form[data-confirm]').forEach((form) => {
      form.addEventListener('submit', (e) => {
        const msg = form.getAttribute('data-confirm');
        if (msg && !window.confirm(msg)) {
          e.preventDefault();
        }
      });
    });

    // The browser refuses an end date earlier than the start date (the server checks too).
    document.querySelectorAll('[data-date-start]').forEach((start) => {
      const end = start.form && start.form.querySelector('[data-date-end]');
      if (!end) return;
      const limit = () => {
        end.min = start.value;
      };
      start.addEventListener('input', limit);
      limit();
    });

    document.querySelectorAll('[data-modal-open]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetId = btn.getAttribute('data-modal-open');
        const modal = targetId ? document.getElementById(targetId) : null;
        if (modal) modal.style.display = 'flex';
      });
    });

    document.querySelectorAll('[data-modal-close]').forEach((el) => {
      el.addEventListener('click', () => {
        const modal = el.closest('.modal');
        if (modal) modal.style.display = 'none';
      });
    });

    // Hydrate dynamic CSS values via JS instead of inline style attributes (strict CSP)
    document.querySelectorAll('[data-progress]').forEach((el) => {
      el.style.width = `${el.getAttribute('data-progress')}%`;
    });
    document.querySelectorAll('[data-bar-width]').forEach((el) => {
      el.style.setProperty('--w', `${el.getAttribute('data-bar-width')}%`);
    });
    document.querySelectorAll('[data-risk-score]').forEach((el) => {
      el.style.setProperty('--p', el.getAttribute('data-risk-score'));
    });

    // 8. Dual-Theme Switcher (Alabaster Sage Light <-> Pine Obsidian Dark)
    const themeToggleBtn = document.getElementById('theme-toggle');
    const themeToggleLabel = document.getElementById('themeToggleLabel');

    function getCurrentTheme() {
      return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    }

    function updateThemeLabel(theme) {
      if (themeToggleLabel) {
        themeToggleLabel.textContent = theme === 'dark' ? 'Pine Dark' : 'Sage Light';
      }
    }

    function applyTheme(theme) {
      const next = theme === 'dark' ? 'dark' : 'light';
      document.documentElement.dataset.theme = next;
      try {
        localStorage.setItem('intellitrack-theme', next);
      } catch (err) {}
      updateThemeLabel(next);
      window.dispatchEvent(new CustomEvent('themechange', { detail: { theme: next } }));
    }

    window.toggleIntelliTheme = function () {
      applyTheme(getCurrentTheme() === 'dark' ? 'light' : 'dark');
    };

    updateThemeLabel(getCurrentTheme());
    if (themeToggleBtn) {
      themeToggleBtn.addEventListener('click', window.toggleIntelliTheme);
    }

    // 9. GPU-Accelerated 3D Tilt Cards with Specular Rim Glare
    const prefersReducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!prefersReducedMotion) {
      const MAX_TILT = 3.5;
      document.querySelectorAll('[data-tilt], .tilt-card').forEach((card) => {
        let rafId = null;
        card.addEventListener('mousemove', (e) => {
          if (card.matches(':focus-within')) {
            card.classList.remove('is-tilting');
            card.style.setProperty('--tilt-rx', '0deg');
            card.style.setProperty('--tilt-ry', '0deg');
            return;
          }
          const rect = card.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          const x = e.clientX - rect.left;
          const y = e.clientY - rect.top;
          const px = x / rect.width;
          const py = y / rect.height;
          const rx = ((0.5 - py) * 2 * MAX_TILT).toFixed(2);
          const ry = ((px - 0.5) * 2 * MAX_TILT).toFixed(2);

          if (rafId) cancelAnimationFrame(rafId);
          rafId = requestAnimationFrame(() => {
            card.classList.add('is-tilting');
            card.style.setProperty('--mouse-x', `${x.toFixed(1)}px`);
            card.style.setProperty('--mouse-y', `${y.toFixed(1)}px`);
            card.style.setProperty('--tilt-rx', `${rx}deg`);
            card.style.setProperty('--tilt-ry', `${ry}deg`);
          });
        });

        card.addEventListener('mouseleave', () => {
          if (rafId) cancelAnimationFrame(rafId);
          card.classList.remove('is-tilting');
          card.style.setProperty('--tilt-rx', '0deg');
          card.style.setProperty('--tilt-ry', '0deg');
        });
      });
    }

    // 10. Command Palette (Cmd/Ctrl + K)
    const cmdBackdrop = document.getElementById('cmdPaletteBackdrop');
    const cmdInput = document.getElementById('cmdPaletteInput');
    const cmdList = document.getElementById('cmdPaletteList');
    const cmdTrigger = document.getElementById('cmdPaletteTrigger');
    let cmdActiveIdx = 0;

    const staticCommands = [
      { group: 'Theme', label: 'Switch Light / Dark Theme', hint: 'Alabaster Sage / Pine Obsidian', action: () => window.toggleIntelliTheme() },
      { group: 'Queues', label: 'All Issues', hint: '/issues', href: '/issues' },
      { group: 'Queues', label: 'Critical Severity Queue', hint: 'severity=critical', href: '/issues?severity=critical' },
      { group: 'Queues', label: 'In Progress Queue', hint: 'status=in_progress', href: '/issues?status=in_progress' },
      { group: 'Queues', label: 'Awaiting QA Verification', hint: 'status=qa_verification', href: '/issues?status=qa_verification' },
      { group: 'Workspace', label: 'Projects', hint: '/projects', href: '/projects' },
      { group: 'Workspace', label: 'Sprints & Kanban', hint: '/sprints', href: '/sprints' },
      { group: 'Actions', label: 'Report New Defect', hint: '/issues/create', href: '/issues/create' },
    ];

    function renderCmdItems(items) {
      if (!cmdList) return;
      if (!items.length) {
        cmdList.innerHTML = '<div class="empty-state-sm border-none">No matching commands or defects.</div>';
        return;
      }
      let currentGroup = '';
      let html = '';
      items.forEach((item, idx) => {
        if (item.group !== currentGroup) {
          currentGroup = item.group;
          html += `<div class="cmd-palette-group">${escapeHtml(currentGroup)}</div>`;
        }
        const activeCls = idx === cmdActiveIdx ? ' active' : '';
        if (item.href) {
          html += `<a href="${escapeHtml(item.href)}" class="cmd-palette-item${activeCls}" data-cmd-idx="${idx}">
            <span>${escapeHtml(item.label)}</span>
            <span class="mono text-xs text-muted">${escapeHtml(item.hint || '')}</span>
          </a>`;
        } else {
          html += `<button type="button" class="cmd-palette-item${activeCls}" data-cmd-idx="${idx}">
            <span>${escapeHtml(item.label)}</span>
            <span class="mono text-xs text-muted">${escapeHtml(item.hint || '')}</span>
          </button>`;
        }
      });
      cmdList.innerHTML = html;
      cmdList.querySelectorAll('.cmd-palette-item').forEach((el) => {
        el.addEventListener('click', (e) => {
          const i = parseInt(el.getAttribute('data-cmd-idx'), 10);
          const item = items[i];
          if (item && item.action) {
            e.preventDefault();
            item.action();
            window.closeCommandPalette();
          }
        });
      });
    }

    let currentCmdItems = staticCommands.slice();

    const filterAndSearchCommands = debounce(async (q) => {
      const term = q.toLowerCase();
      const filteredStatic = staticCommands.filter(
        (c) => !term || c.label.toLowerCase().includes(term) || (c.hint && c.hint.toLowerCase().includes(term))
      );
      let issueResults = [];
      if (term.length >= 2) {
        try {
          const res = await fetch(`/api/v1/search?q=${encodeURIComponent(q)}`);
          const json = await res.json();
          if (json.success && Array.isArray(json.data)) {
            issueResults = json.data.slice(0, 6).map((issue) => ({
              group: 'Defects',
              label: `${issue.issue_key}: ${issue.title}`,
              hint: issue.status.replace(/_/g, ' '),
              href: `/issues/${encodeURIComponent(issue.issue_key)}`,
            }));
          }
        } catch (err) {}
      }
      currentCmdItems = issueResults.concat(filteredStatic);
      cmdActiveIdx = 0;
      renderCmdItems(currentCmdItems);
    }, 150);

    window.openCommandPalette = function () {
      if (!cmdBackdrop || !cmdInput) return;
      cmdBackdrop.classList.add('open');
      cmdInput.value = '';
      currentCmdItems = staticCommands.slice();
      cmdActiveIdx = 0;
      renderCmdItems(currentCmdItems);
      setTimeout(() => cmdInput.focus(), 20);
    };

    window.closeCommandPalette = function () {
      if (cmdBackdrop) cmdBackdrop.classList.remove('open');
    };

    if (cmdTrigger) cmdTrigger.addEventListener('click', window.openCommandPalette);
    if (cmdBackdrop) {
      cmdBackdrop.addEventListener('click', (e) => {
        if (e.target === cmdBackdrop) window.closeCommandPalette();
      });
    }
    if (cmdInput) {
      cmdInput.addEventListener('input', (e) => filterAndSearchCommands(e.target.value.trim()));
      cmdInput.addEventListener('keydown', (e) => {
        const items = cmdList ? cmdList.querySelectorAll('.cmd-palette-item') : [];
        if (!items.length) return;
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          cmdActiveIdx = (cmdActiveIdx + 1) % items.length;
          renderCmdItems(currentCmdItems);
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          cmdActiveIdx = (cmdActiveIdx - 1 + items.length) % items.length;
          renderCmdItems(currentCmdItems);
        } else if (e.key === 'Enter') {
          e.preventDefault();
          const activeEl = cmdList.querySelector('.cmd-palette-item.active');
          if (activeEl) activeEl.click();
        }
      });
    }

    // 11. 480px Slide-Over Issue Quick-Preview Drawer
    const drawer = document.getElementById('issueDrawer');
    const drawerBackdrop = document.getElementById('issueDrawerBackdrop');
    const drawerKey = document.getElementById('issueDrawerKey');
    const drawerStatus = document.getElementById('issueDrawerStatus');
    const drawerBody = document.getElementById('issueDrawerBody');
    const drawerFullLink = document.getElementById('issueDrawerFullLink');
    const drawerClose = document.getElementById('issueDrawerClose');

    window.closeIssueDrawer = function () {
      if (drawer) {
        drawer.classList.remove('open');
        drawer.setAttribute('aria-hidden', 'true');
      }
      if (drawerBackdrop) drawerBackdrop.classList.remove('open');
    };

    window.openIssueDrawer = async function (issueKey) {
      if (!drawer || !drawerBody) return;
      if (drawerKey) drawerKey.textContent = issueKey;
      if (drawerStatus) {
        drawerStatus.className = 'badge badge-muted';
        drawerStatus.textContent = 'Loading';
      }
      if (drawerFullLink) drawerFullLink.href = `/issues/${encodeURIComponent(issueKey)}`;
      drawerBody.innerHTML = '<div class="skeleton-line w-85"></div><div class="skeleton-line w-60"></div><div class="skeleton-line w-40"></div>';
      drawer.classList.add('open');
      drawer.setAttribute('aria-hidden', 'false');
      if (drawerBackdrop) drawerBackdrop.classList.add('open');

      try {
        const res = await fetch(`/api/v1/issues/${encodeURIComponent(issueKey)}`);
        const json = await res.json();
        if (!json.success || !json.data) {
          drawerBody.innerHTML = '<p class="text-muted">Unable to load issue preview.</p>';
          return;
        }
        const d = json.data;
        const stSlug = (d.status || 'reported').replace(/_/g, '-');
        if (drawerStatus) {
          drawerStatus.className = `badge badge-status badge-${escapeHtml(stSlug)}`;
          drawerStatus.textContent = (d.status || '').replace(/_/g, ' ');
        }
        drawerBody.innerHTML = `
          <div>
            <h3 class="m-0">${escapeHtml(d.title || '')}</h3>
            <div class="flex-wrap gap-8 mt-8">
              <span class="badge badge-severity badge-${escapeHtml(d.severity || 'minor')}">${escapeHtml(d.severity || '')}</span>
              <span class="badge badge-priority badge-${escapeHtml(d.priority || 'medium')}">${escapeHtml(d.priority || '')}</span>
              <span class="badge badge-type">${escapeHtml((d.issue_type || 'bug').replace(/_/g, ' '))}</span>
            </div>
          </div>
          <div class="card">
            <div class="card-body">
              <div class="detail-row pb-6 row-divider"><span class="text-muted text-sm">Assignee</span><strong>${escapeHtml(d.assignee_name || 'Unassigned')}</strong></div>
              <div class="detail-row pb-6 row-divider"><span class="text-muted text-sm">Reporter</span><span>${escapeHtml(d.reporter_name || '—')}</span></div>
              <div class="detail-row"><span class="text-muted text-sm">Environment</span><span class="mono">${escapeHtml(d.environment || '—')}</span></div>
            </div>
          </div>
          <div>
            <h4 class="suggestion-heading">Description</h4>
            <p class="text-sm">${escapeHtml(d.description || 'No description provided.')}</p>
          </div>
          ${d.stack_trace ? `<div><h4 class="suggestion-heading">Stack Trace</h4><div class="code-block-wrap"><pre class="code-block">${escapeHtml(d.stack_trace)}</pre></div></div>` : ''}
        `;
      } catch (err) {
        drawerBody.innerHTML = '<p class="text-muted">Network error while loading issue preview.</p>';
      }
    };

    if (drawerClose) drawerClose.addEventListener('click', window.closeIssueDrawer);
    if (drawerBackdrop) drawerBackdrop.addEventListener('click', window.closeIssueDrawer);

    // 12. Copyable Code / Diff / Stack-Trace Blocks
    document.querySelectorAll('.code-copy-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const wrap = btn.closest('.code-block-wrap');
        const code = wrap ? wrap.querySelector('.code-block') : null;
        if (!code) return;
        try {
          await navigator.clipboard.writeText(code.textContent);
          const prev = btn.textContent;
          btn.textContent = 'Copied';
          setTimeout(() => { btn.textContent = prev; }, 1600);
        } catch (err) {}
      });
    });

    // 13. Submit-Button Loading State (prevents double-submits on POST forms)
    document.querySelectorAll('form').forEach((form) => {
      form.addEventListener('submit', (e) => {
        if (e.defaultPrevented) return;
        const method = (form.getAttribute('method') || 'GET').toUpperCase();
        if (method !== 'POST') return;
        const submitter = e.submitter || form.querySelector('button[type="submit"]');
        if (submitter && !submitter.classList.contains('dropdown-item-btn')) {
          submitter.classList.add('is-loading');
          submitter.setAttribute('aria-busy', 'true');
        }
      });
    });

    window.addEventListener('pageshow', () => {
      document.querySelectorAll('.btn.is-loading').forEach((btn) => {
        btn.classList.remove('is-loading');
        btn.removeAttribute('aria-busy');
      });
    });
  });
})();
