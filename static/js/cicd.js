/**
 * IntelliTrack CI/CD Dashboard helper — copy webhook URL cleanly without inline scripts.
 */
(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', () => {
    const btn = document.getElementById('copyWebhookUrlBtn');
    if (!btn) return;
    btn.addEventListener('click', async () => {
      const targetId = btn.dataset.copyTarget;
      const input = targetId ? document.getElementById(targetId) : null;
      if (!input) return;
      try {
        await navigator.clipboard.writeText(input.value);
        if (window.showToast) window.showToast('Webhook URL copied to clipboard.', 'success');
      } catch (e) {
        input.select();
        document.execCommand('copy');
        if (window.showToast) window.showToast('Webhook URL copied.', 'success');
      }
    });
  });
})();
