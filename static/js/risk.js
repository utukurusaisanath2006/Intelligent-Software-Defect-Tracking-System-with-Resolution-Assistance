/**
 * ML Risk Analysis panel: reveals the server-computed analysis step by step.
 * Everything is already in the HTML; this only animates it. Plays once per issue per
 * browser session, and again on "Replay analysis".
 */
(function () {
  'use strict';

  const STEP_MS = 950;

  function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

  async function play(card) {
    const steps = Array.from(card.querySelectorAll('.risk-step'));
    const gauge = card.querySelector('.risk-gauge');
    const scoreEl = card.querySelector('.risk-score');
    const target = parseInt(card.dataset.score || '0', 10);

    steps.forEach(s => {
      s.classList.remove('is-running', 'is-done');
      const st = s.querySelector('.risk-step-status');
      if (st && st.dataset.final === undefined) st.dataset.final = st.textContent;
    });
    card.classList.remove('risk-verdict-shown');
    card.classList.add('risk-animating');
    gauge.style.setProperty('--p', 0);
    scoreEl.textContent = '0';

    for (const s of steps) {
      const st = s.querySelector('.risk-step-status');
      s.classList.add('is-running');
      if (st) st.textContent = s.dataset.running || 'Analyzing…';
      await sleep(STEP_MS);
      s.classList.remove('is-running');
      s.classList.add('is-done');
      if (st) st.textContent = st.dataset.final;
      await sleep(STEP_MS * 0.45);
    }

    card.classList.add('risk-verdict-shown');
    const start = performance.now();
    const dur = 1300;
    await new Promise(resolve => {
      function frame(now) {
        const t = Math.min(1, (now - start) / dur);
        const eased = 1 - Math.pow(1 - t, 3);
        const v = Math.round(target * eased);
        gauge.style.setProperty('--p', v);
        scoreEl.textContent = String(v);
        if (t < 1) requestAnimationFrame(frame); else resolve();
      }
      requestAnimationFrame(frame);
    });
    card.classList.remove('risk-animating');
  }

  document.addEventListener('DOMContentLoaded', () => {
    const card = document.getElementById('risk-card');
    if (!card) return;
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const key = 'risk-played:' + location.pathname;
    let running = false;

    const run = async () => {
      if (running) return;
      running = true;
      try { await play(card); } finally { running = false; }
    };

    if (!reduced && !sessionStorage.getItem(key)) {
      sessionStorage.setItem(key, '1');
      run();
    }

    const replay = document.getElementById('riskReplay');
    if (replay) replay.addEventListener('click', () => {
      card.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
      run();
    });
  });
})();
