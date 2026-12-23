/**
 * IntelliTrack Sprint Kanban Board
 * Drag-and-drop workflow transitions backed by /api/v1/issues/<key>/transition.
 */
(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', () => {
    const board = document.getElementById('sprintKanbanBoard');
    if (!board) return;

    const getToken = () =>
      (window.getCsrfToken ? window.getCsrfToken() : '') ||
      (document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '');

    let draggedCard = null;

    board.querySelectorAll('.kanban-card').forEach((card) => {
      card.addEventListener('dragstart', (e) => {
        draggedCard = card;
        card.classList.add('is-dragging');
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', card.dataset.issueKey || '');
        }
      });

      card.addEventListener('dragend', () => {
        card.classList.remove('is-dragging');
        draggedCard = null;
        board.querySelectorAll('.kanban-column').forEach((col) => col.classList.remove('drag-over'));
      });
    });

    board.querySelectorAll('.kanban-column').forEach((col) => {
      col.addEventListener('dragover', (e) => {
        e.preventDefault();
        col.classList.add('drag-over');
      });

      col.addEventListener('dragleave', () => {
        col.classList.remove('drag-over');
      });

      col.addEventListener('drop', async (e) => {
        e.preventDefault();
        col.classList.remove('drag-over');
        if (!draggedCard) return;

        // dragend fires right after drop and clears draggedCard, so keep our own reference
        const card = draggedCard;
        const targetStatus = col.dataset.status;
        const issueKey = card.dataset.issueKey;
        const currentStatus = card.dataset.status;
        if (!targetStatus || !issueKey || targetStatus === currentStatus) return;

        try {
          const res = await fetch(`/api/v1/issues/${encodeURIComponent(issueKey)}/transition`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getToken(),
            },
            body: JSON.stringify({ target_status: targetStatus }),
          });
          const json = await res.json();
          if (!res.ok || !json.success) {
            if (window.showToast) window.showToast(json.error || 'Transition not allowed.', 'error');
            return;
          }

          const list = col.querySelector('.kanban-cards');
          if (list) {
            list.appendChild(card);
            card.dataset.status = targetStatus;
          }
          if (window.showToast) window.showToast(`${issueKey} moved to ${targetStatus.replace(/_/g, ' ')}.`, 'success');
        } catch (err) {
          if (window.showToast) window.showToast('Failed to update issue status.', 'error');
        }
      });
    });
  });
})();
