/**
 * IntelliTrack Issue Form & Detail Interactions
 * Handles explainable classification suggestions and real-time semantic duplicate detection.
 */

(function () {
  'use strict';

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
  }

  function debounce(fn, delay) {
    let timer;
    return function (...args) {
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(this, args), delay);
    };
  }

  function getToken() {
    return (window.getCsrfToken ? window.getCsrfToken() : '') ||
      (document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '');
  }

  document.addEventListener('DOMContentLoaded', () => {
    const titleInput = document.getElementById('title');
    const descriptionInput = document.getElementById('description');
    const projectSelect = document.getElementById('project_id');
    const similarPanel = document.getElementById('similarIssuesPanel');

    // Real-time Semantic Duplicate & Related-Issue Detection
    if (titleInput && projectSelect && similarPanel) {
      let activeController = null;

      const renderSimilarIssues = (items) => {
        if (!items || !items.length) {
          similarPanel.style.display = 'none';
          similarPanel.innerHTML = '';
          return;
        }

        const listHtml = items
          .map((item) => {
            const key = item.key || item.issue_key || '';
            const statusText = (item.status || '').replace(/_/g, ' ');
            const statusCls = (item.status || '').replace(/_/g, '-');
            const notes = (item.resolution_notes || '').trim();
            const snippet = notes.length > 120 ? notes.slice(0, 117) + '...' : notes;
            const resolutionHtml = snippet
              ? `<div class="similar-issue-resolution"><strong>Resolution:</strong> ${escapeHtml(snippet)}</div>`
              : '';

            return `
              <div class="similar-issue-item">
                <div class="similar-issue-top">
                  <a href="/issues/${encodeURIComponent(key)}" target="_blank" rel="noopener noreferrer" class="similar-issue-link">
                    <span class="mono">${escapeHtml(key)}</span>
                    <span>${escapeHtml(item.title)}</span>
                  </a>
                  <div class="similar-issue-badges">
                    <span class="badge badge-status badge-${escapeHtml(statusCls)}">${escapeHtml(statusText)}</span>
                    <span class="badge badge-match">${escapeHtml(item.similarity_score)}% match</span>
                  </div>
                </div>
                ${resolutionHtml}
              </div>
            `;
          })
          .join('');

        similarPanel.innerHTML = `
          <div class="similar-issues-header">
            <span>Possible Duplicate / Related Issues</span>
            <span>${items.length} ${items.length === 1 ? 'match' : 'matches'}</span>
          </div>
          <div class="similar-issues-list">${listHtml}</div>
        `;
        similarPanel.style.display = 'block';
      };

      const checkSimilarIssues = async () => {
        const title = (titleInput.value || '').trim();
        const description = (descriptionInput?.value || '').trim();
        const projectId = projectSelect.value;

        if (!projectId || title.length < 5) {
          renderSimilarIssues([]);
          return;
        }

        if (activeController) {
          activeController.abort();
        }
        activeController = new AbortController();

        try {
          const res = await fetch('/api/v1/issues/similar', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getToken(),
            },
            body: JSON.stringify({
              project_id: Number(projectId),
              title,
              description,
            }),
            signal: activeController.signal,
          });
          if (!res.ok) {
            renderSimilarIssues([]);
            return;
          }
          const json = await res.json();
          renderSimilarIssues(json.similar_issues || []);
        } catch (err) {
          if (err.name !== 'AbortError') {
            renderSimilarIssues([]);
          }
        }
      };

      const debouncedCheck = debounce(checkSimilarIssues, 400);
      titleInput.addEventListener('input', debouncedCheck);
      if (descriptionInput) {
        descriptionInput.addEventListener('input', debouncedCheck);
      }
      projectSelect.addEventListener('change', debouncedCheck);
    }

    const suggestBtn = document.getElementById('getSuggestionsBtn');
    const panel = document.getElementById('suggestionsPanel');

    if (suggestBtn && panel) {
      suggestBtn.addEventListener('click', async () => {
        const title = (document.getElementById('title')?.value || '').trim();
        const description = (document.getElementById('description')?.value || '').trim();
        const component = (document.getElementById('component')?.value || '').trim();
        const issueType = document.getElementById('issue_type')?.value || 'bug';

        if (!title && !description) {
          if (window.showToast) window.showToast('Enter a title or description first for classification suggestions.', 'info');
          return;
        }

        suggestBtn.disabled = true;
        suggestBtn.textContent = 'Analyzing...';

        try {
          const csrfToken = (window.getCsrfToken ? window.getCsrfToken() : '') ||
            (document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '');
          const res = await fetch('/api/v1/classify', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': csrfToken,
            },
            body: JSON.stringify({
              title,
              description,
              component,
              issue_type: issueType,
            }),
          });
          const json = await res.json();
          if (!json.success) {
            throw new Error(json.error || 'Classification failed');
          }

          const d = json.data;
          panel.innerHTML = `
            <div style="font-weight:600;margin-bottom:6px;text-transform:uppercase;color:var(--ink-muted)">Suggested Classification</div>
            <div style="margin-bottom:6px">
              <strong>Category:</strong> ${escapeHtml(d.suggested_category.replace(/_/g, ' '))} (${Math.round(d.category_confidence)}%)<br>
              <span class="text-muted">${escapeHtml(d.category_reason)}</span>
            </div>
            <div style="margin-bottom:6px">
              <strong>Severity:</strong> ${escapeHtml(d.suggested_severity)}<br>
              <span class="text-muted">${escapeHtml(d.severity_reason)}</span>
            </div>
            <div style="margin-bottom:10px">
              <strong>Priority:</strong> ${escapeHtml(d.suggested_priority)}<br>
              <span class="text-muted">${escapeHtml(d.priority_reason)}</span>
            </div>
            <div style="display:flex;gap:6px">
              <button type="button" class="btn btn-primary btn-sm" id="acceptSuggestionsBtn">Apply Suggestions</button>
              <button type="button" class="btn btn-secondary btn-sm" id="dismissSuggestionsBtn">Dismiss</button>
            </div>
          `;
          panel.style.display = 'block';

          document.getElementById('acceptSuggestionsBtn').addEventListener('click', () => {
            const catSelect = document.getElementById('category');
            const sevSelect = document.getElementById('severity');
            const priSelect = document.getElementById('priority');
            if (catSelect) catSelect.value = d.suggested_category;
            if (sevSelect) sevSelect.value = d.suggested_severity;
            if (priSelect) priSelect.value = d.suggested_priority;
            panel.style.display = 'none';
            if (window.showToast) window.showToast('Classification suggestions applied.', 'success');
          });

          document.getElementById('dismissSuggestionsBtn').addEventListener('click', () => {
            panel.style.display = 'none';
          });
        } catch (err) {
          if (window.showToast) window.showToast('Unable to fetch classification suggestions.', 'error');
        } finally {
          suggestBtn.disabled = false;
          suggestBtn.textContent = 'Suggest Classification';
        }
      });
    }
  });
})();
