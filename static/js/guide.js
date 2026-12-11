/**
 * "Guide me": a game-style walkthrough. It dims the page, leaves only the current step's
 * element usable, and keeps its place in sessionStorage so it survives page changes.
 */
(function () {
  'use strict';

  const script = document.currentScript;
  const ROLE = script.dataset.role;
  const USER_ID = script.dataset.user;
  const STORE = 'intellitrack-guide';

  const $ = (selector) => document.querySelector(selector);
  const group = (selector) => $(selector)?.closest('.form-group') || $(selector);
  const filled = (selector, min = 1) => () => ($(selector)?.value || '').trim().length >= min;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  /* ------------------------------------------------------------------ guides */

  const onNewIssue = (path) => path === '/issues/new';
  const onTicket = (path, state) => path === `/issues/${state.ticket}`;

  const field = (id, title, text, extra = {}) => ({
    page: onNewIssue, url: () => '/issues/new', target: () => group(`#${id}`),
    focus: `#${id}`, title, text, valid: filled(`#${id}`), ...extra,
  });

  const onChosenTicket = (step) => ({ page: onTicket, url: (state) => `/issues/${state.ticket}`, ...step });

  const pickTicket = (list, title, text) => ({ pick: list, title, text });

  const GUIDES = {
    report: {
      role: 'reporter',
      label: 'Report a bug',
      steps: [
        {
          page: (path) => !onNewIssue(path), skipIf: () => onNewIssue(location.pathname),
          url: () => '/issues/new', target: () => $('.sidebar a[href="/issues/new"]'),
          click: true, title: 'Open the report form', text: 'Click "Report Issue".',
        },
        field('project_id', 'Choose the project', 'Pick the app where you saw the problem. This lets me search its past tickets.'),
        field('title', 'Name the problem', 'One short line: what is broken, and where.',
          { valid: filled('#title', 5), live: similarTickets }),
        field('description', 'Describe it', 'What happened, and what were you trying to do?', { live: similarTickets }),
        field('steps_to_reproduce', 'Steps to reproduce', 'Number them. A developer who can repeat it can fix it.'),
        field('expected_result', 'Expected result', 'What should have happened?'),
        field('actual_result', 'Actual result', 'What happened instead? Include any error message.'),
        field('attachment', 'Attach a screenshot or log', 'Optional, but it often saves a round of questions.', { optional: true }),
        field('environment', 'Environment', 'Browser, device or operating system.', { optional: true }),
        {
          page: onNewIssue, url: () => '/issues/new', submit: true,
          target: () => $('.issue-form button[type="submit"]'),
          title: 'Send it', text: 'Click "Create Issue". Severity and the developer are chosen automatically.',
        },
      ],
    },
    understand: {
      role: 'developer',
      label: 'Understand a ticket',
      steps: [
        pickTicket('understand', 'Which ticket?', 'Pick one of your open tickets.'),
        onChosenTicket({
          target: () => $('#risk-card'), title: 'Read the risk analysis', live: riskSummary,
          text: 'The score combines the severity model, warning words, duplicates and team workload.',
        }),
        onChosenTicket({
          target: () => $('.ai-panel'), title: 'Check how similar ones were fixed', live: pastFixes,
          text: 'The panel lists debugging steps and related tickets.',
        }),
        onChosenTicket({
          target: () => buttonByText('Move to In Progress'), submit: true, optional: true,
          title: 'Start work', text: 'Click "Move to In Progress" when you are ready, or skip.',
        }),
      ],
    },
    handover: {
      role: 'developer',
      label: 'Hand a ticket to a teammate',
      steps: [
        pickTicket('handover', 'Which ticket?', 'Pick the ticket you want to hand over.'),
        onChosenTicket({
          target: () => $('#to_user_id'), focus: '#to_user_id', valid: filled('#to_user_id'),
          title: 'Choose a teammate', text: 'Who should take it over?', live: suggestedTeammate,
        }),
        onChosenTicket({
          target: () => $('#assignment-card input[name="reason"]'), focus: '#assignment-card input[name="reason"]',
          valid: filled('#assignment-card input[name="reason"]'),
          title: 'Say why', text: 'Your teammate sees this reason before accepting.',
        }),
        onChosenTicket({
          target: () => buttonByText('Request transfer'), submit: true,
          title: 'Send the request', text: 'Click "Request transfer". The ticket stays yours until they accept.',
        }),
      ],
    },
    ask: {
      role: 'developer',
      label: "Ask for a teammate's ticket",
      steps: [
        pickTicket('ask', 'Which ticket?', 'Pick the ticket you want to take on.'),
        onChosenTicket({
          target: () => $('#handover_reason'), focus: '#handover_reason', valid: filled('#handover_reason'),
          title: 'Say why you should have it', text: 'The current owner sees this before deciding.', live: myFit,
        }),
        onChosenTicket({
          target: () => buttonByText('Request this issue'), submit: true,
          title: 'Send the request', text: 'Click "Request this issue".',
        }),
      ],
    },
  };

  function buttonByText(text) {
    return [...document.querySelectorAll('.content button[type="submit"]')]
      .find((button) => button.textContent.trim() === text) || null;
  }

  /* ------------------------------------------------------- hints from history */

  async function hintsFor(state) {
    const response = await fetch(`/api/v1/guide/tickets/${encodeURIComponent(state.ticket)}`);
    return response.ok ? response.json() : null;
  }

  function similarTickets(box) {
    const panel = $('#similarIssuesPanel');
    if (!panel) return null;
    const render = () => {
      const items = [...panel.querySelectorAll('.similar-issue-item')].slice(0, 2);
      box.replaceChildren();
      if (!items.length) return;
      box.append(el('strong', '', 'Seen before? Check these first:'));
      items.forEach((item) => {
        box.append(el('p', '', item.querySelector('.similar-issue-link')?.textContent.replace(/\s+/g, ' ').trim()));
        const fix = item.querySelector('.similar-issue-resolution');
        if (fix) box.append(el('p', 'guide-muted', fix.textContent.replace(/\s+/g, ' ').trim()));
      });
    };
    const observer = new MutationObserver(render);
    observer.observe(panel, { childList: true, subtree: true });
    render();
    return () => observer.disconnect();
  }

  function riskSummary(box) {
    const label = $('#risk-card .risk-label')?.textContent.trim();
    if (!label) return null;
    box.append(el('strong', '', `This one: ${label}`));
    [...document.querySelectorAll('#risk-card .risk-factors li')].slice(0, 3)
      .forEach((factor) => box.append(el('p', '', factor.textContent.trim())));
    return null;
  }

  function pastFixes(box, state) {
    hintsFor(state).then((data) => {
      if (!data) return;
      if (!data.past_fixes.length) {
        box.append(el('p', 'guide-muted', 'No similar ticket has recorded a fix yet.'));
        return;
      }
      box.append(el('strong', '', 'Fixed before:'));
      data.past_fixes.forEach((fix) => {
        box.append(el('p', '', `${fix.key}: ${fix.title}`));
        box.append(el('p', 'guide-muted', fix.notes));
      });
    });
  }

  function suggestedTeammate(box, state) {
    hintsFor(state).then((data) => {
      const mate = data?.teammate;
      const select = $('#to_user_id');
      if (!mate || !select || ![...select.options].some((o) => o.value === String(mate.id))) return;
      select.value = String(mate.id);
      box.append(el('strong', '', `Suggested: ${mate.name}`));
      box.append(el('p', 'guide-muted', mate.reason));
    });
  }

  function myFit(box, state) {
    hintsFor(state).then((data) => {
      const fit = data?.my_fit;
      if (!fit) return;
      box.append(el('strong', '', `Your fit: ${fit.position} of ${fit.of}`));
      box.append(el('p', 'guide-muted', fit.reason));
    });
  }

  /* ------------------------------------------------------------------- state */

  function load() {
    try {
      const state = JSON.parse(sessionStorage.getItem(STORE));
      return state && state.user === USER_ID && GUIDES[state.guide]?.role === ROLE ? state : null;
    } catch (err) {
      return null;
    }
  }

  const save = (state) => sessionStorage.setItem(STORE, JSON.stringify(state));

  /* ----------------------------------------------------------------- overlay */

  let active = null; // { state, step, target, bubble, shades, cleanups }

  function teardown() {
    if (!active) return;
    active.cleanups.forEach((fn) => fn());
    active.shades.forEach((shade) => shade.remove());
    active.target?.classList.remove('guide-target');
    active.bubble.remove();
    active = null;
  }

  function showLauncher() {
    launcher.hidden = false;
    window.dispatchEvent(new Event('resize')); // puts it back on its saved spot
  }

  function exit() {
    teardown();
    sessionStorage.removeItem(STORE);
    showLauncher();
  }

  function goTo(index) {
    const state = active.state;
    teardown();
    if (index >= GUIDES[state.guide].steps.length) {
      sessionStorage.removeItem(STORE);
      showLauncher();
      toast('Guide finished.');
      return;
    }
    save({ ...state, step: Math.max(index, 0) });
    run();
  }

  function toast(text) {
    const note = el('div', 'guide-toast', text);
    note.setAttribute('role', 'status');
    document.body.append(note);
    setTimeout(() => note.remove(), 5000);
  }

  const isVisible = (node) => {
    if (!node) return false;
    const box = node.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && box.right > 0 && box.left < window.innerWidth;
  };

  /** Four shades around the target leave a hole that is the only clickable part of the page. */
  function position() {
    if (!active) return;
    const [top, bottom, left, right] = active.shades;
    const box = active.target?.getBoundingClientRect();
    const width = window.innerWidth;
    const height = window.innerHeight;
    const place = (node, x, y, w, h) => {
      node.style.left = `${x}px`;
      node.style.top = `${y}px`;
      node.style.width = `${Math.max(w, 0)}px`;
      node.style.height = `${Math.max(h, 0)}px`;
    };
    if (!box) {
      place(top, 0, 0, width, height);
      [bottom, left, right].forEach((node) => place(node, 0, 0, 0, 0));
      return;
    }
    const pad = 6;
    const x1 = Math.max(box.left - pad, 0);
    const y1 = Math.max(box.top - pad, 0);
    const x2 = Math.min(box.right + pad, width);
    const y2 = Math.max(Math.min(box.bottom + pad, height), y1);
    place(top, 0, 0, width, y1);
    place(bottom, 0, y2, width, height - y2);
    place(left, 0, y1, x1, y2 - y1);
    place(right, x2, y1, width - x2, y2 - y1);
    // Keep the bubble on the side of the screen the target is not using.
    const above = (box.top + box.bottom) / 2 > height / 2;
    active.bubble.classList.toggle('guide-bubble-top', above);
  }

  function show(state, step, target) {
    const total = GUIDES[state.guide].steps.length;
    const shades = [0, 1, 2, 3].map(() => el('div', 'guide-shade'));
    const bubble = el('div', 'guide-bubble');
    bubble.setAttribute('role', 'dialog');
    bubble.setAttribute('aria-label', 'Guide');

    bubble.append(
      el('span', 'guide-count', `${GUIDES[state.guide].label} · step ${state.step + 1} of ${total}`),
      el('h4', '', step.title),
      el('p', '', step.text),
    );
    const hint = el('div', 'guide-hint');
    const actions = el('div', 'guide-actions');
    bubble.append(hint, actions);

    const button = (label, className, onClick) => {
      const node = el('button', `btn btn-sm ${className}`, label);
      node.type = 'button';
      node.addEventListener('click', onClick);
      actions.append(node);
      return node;
    };

    launcher.hidden = true;
    document.body.append(...shades, bubble);
    active = { state, step, target, bubble, shades, cleanups: [] };

    button('Exit guide', 'btn-secondary guide-exit', exit);
    if (step.optional) button('Skip', 'btn-secondary', () => goTo(state.step + 1));

    if (target && step.valid) {
      const next = button('Next', 'btn-primary', () => goTo(state.step + 1));
      const refresh = () => { next.disabled = !step.optional && !step.valid(); };
      target.addEventListener('input', refresh);
      target.addEventListener('change', refresh);
      active.cleanups.push(() => {
        target.removeEventListener('input', refresh);
        target.removeEventListener('change', refresh);
      });
      refresh();
    } else if (target && !step.click && !step.submit) {
      button('Next', 'btn-primary', () => goTo(state.step + 1));
    }

    if (target && step.click) {
      const advance = () => save({ ...state, step: state.step + 1 });
      target.addEventListener('click', advance);
      active.cleanups.push(() => target.removeEventListener('click', advance));
    }
    if (target && step.submit) {
      // Fires only once the browser accepts the form, so a missing field keeps the guide open.
      const form = target.closest('form');
      const advance = () => save({ ...state, step: state.step + 1 });
      form.addEventListener('submit', advance);
      active.cleanups.push(() => form.removeEventListener('submit', advance));
    }

    if (target) {
      target.classList.add('guide-target');
      const tall = target.getBoundingClientRect().height > window.innerHeight * 0.6;
      target.scrollIntoView({ block: tall ? 'start' : 'center', inline: 'nearest' });
      if (step.focus) $(step.focus)?.focus({ preventScroll: true });
      const sizes = new ResizeObserver(position);
      sizes.observe(document.body);
      sizes.observe(target);
      active.cleanups.push(() => sizes.disconnect());
      if (step.live) {
        const stop = step.live(hint, state);
        if (stop) active.cleanups.push(stop);
      }
    }
    position();
    return { hint, actions, button };
  }

  async function showTicketList(state, step) {
    const { hint } = show(state, step, null);
    const mine = active;
    const response = await fetch('/api/v1/guide/tickets');
    const data = response.ok ? await response.json() : null;
    if (active !== mine) return;
    const tickets = data?.[step.pick] || [];
    if (!tickets.length) {
      hint.append(el('p', '', 'No ticket fits this guide right now.'));
      return;
    }
    tickets.forEach((ticket) => {
      const choice = el('button', 'guide-ticket');
      choice.type = 'button';
      choice.append(el('span', 'mono', ticket.key), el('span', '', ticket.title));
      choice.addEventListener('click', () => {
        save({ ...state, step: state.step + 1, ticket: ticket.key });
        window.location.assign(`/issues/${encodeURIComponent(ticket.key)}`);
      });
      hint.append(choice);
    });
  }

  function run() {
    teardown();
    const state = load();
    if (!state) {
      sessionStorage.removeItem(STORE);
      return;
    }
    const steps = GUIDES[state.guide].steps;
    const step = steps[state.step];
    if (!step) {
      sessionStorage.removeItem(STORE);
      toast('Guide finished. Check the message at the top of the page.');
      return;
    }
    if (step.skipIf?.()) {
      save({ ...state, step: state.step + 1 });
      run();
      return;
    }
    if (step.pick) {
      showTicketList(state, step);
      return;
    }

    const onPage = step.page(location.pathname, state);
    const target = onPage ? step.target() : null;
    if (onPage && isVisible(target)) {
      show(state, step, target);
      return;
    }
    if (onPage && !target && step.optional) {
      save({ ...state, step: state.step + 1 });
      run();
      return;
    }
    // Wrong page, or the element is hidden (menu closed on a phone) or not offered here.
    const text = onPage && !target ? 'This page does not offer that step right now.' : 'Continue on the page for this step.';
    const { button } = show(state, { ...step, text, valid: null, click: false, submit: false, live: null }, null);
    if (!(onPage && !target)) {
      button('Take me there', 'btn-primary', () => window.location.assign(step.url(state)));
    }
  }

  /* ------------------------------------------------------- locking the page */

  const allowed = (node) => active && node instanceof Node
    && (active.bubble.contains(node) || Boolean(active.target?.contains(node)));

  ['click', 'mousedown', 'dblclick', 'contextmenu'].forEach((type) => {
    window.addEventListener(type, (event) => {
      if (active && !allowed(event.target)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
  });

  window.addEventListener('keydown', (event) => {
    if (!active) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopImmediatePropagation();
      exit();
      return;
    }
    if (event.key === 'Tab') return;
    const shortcut = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k';
    if (shortcut || !allowed(event.target)) {
      if (shortcut || event.key === 'Enter' || event.key === '/') event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  // Keyboard users cannot tab out of the step either.
  window.addEventListener('focusin', (event) => {
    if (active && !allowed(event.target)) {
      active.bubble.querySelector('button')?.focus({ preventScroll: true });
    }
  }, true);

  window.addEventListener('scroll', position, true);
  window.addEventListener('resize', position);

  /* ---------------------------------------------------------------- launcher */

  const launcher = el('div', 'guide-launcher');
  const toggle = el('button', 'btn btn-primary guide-toggle', 'Guide me');
  toggle.type = 'button';
  toggle.setAttribute('aria-expanded', 'false');
  const menu = el('div', 'guide-menu');
  menu.hidden = true;
  const setMenu = (open) => {
    menu.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
  };
  Object.entries(GUIDES).filter(([, guide]) => guide.role === ROLE).forEach(([id, guide]) => {
    const item = el('button', 'guide-menu-item', guide.label);
    item.type = 'button';
    item.addEventListener('click', () => {
      setMenu(false);
      save({ guide: id, step: 0, user: USER_ID, ticket: null });
      run();
    });
    menu.append(item);
  });
  toggle.title = 'Hold and drag to move';
  toggle.addEventListener('click', () => {
    if (dragged) {
      dragged = false; // the click that ends a drag must not open the menu
      return;
    }
    setMenu(menu.hidden);
  });
  document.addEventListener('click', (event) => {
    if (!launcher.contains(event.target)) setMenu(false);
  });
  launcher.append(menu, toggle);
  document.body.append(launcher);

  /* Hold the button and drag it anywhere; the spot is remembered in this browser. */
  const SPOT = 'intellitrack-guide-spot';
  const MARGIN = 8;
  let dragged = false;
  let grip = null; // pointer offset inside the button while it is held
  let spot = null; // { x, y } of the button's top-left corner; null = default corner

  function placeLauncher() {
    if (!spot) return;
    const { offsetWidth: w, offsetHeight: h } = toggle;
    const viewW = document.documentElement.clientWidth;
    const viewH = window.innerHeight;
    if (!w) return; // hidden while a guide is running
    const x = Math.min(Math.max(spot.x, MARGIN), viewW - w - MARGIN);
    const y = Math.min(Math.max(spot.y, MARGIN), viewH - h - MARGIN);
    // Anchor to the nearest edges so the menu always opens towards the free side.
    const left = x + w / 2 < viewW / 2;
    const top = y + h / 2 < viewH / 2;
    launcher.style.left = left ? `${x}px` : 'auto';
    launcher.style.right = left ? 'auto' : `${viewW - x - w}px`;
    launcher.style.top = top ? `${y}px` : 'auto';
    launcher.style.bottom = top ? 'auto' : `${viewH - y - h}px`;
    launcher.classList.toggle('guide-launcher-left', left);
    launcher.classList.toggle('guide-launcher-top', top);
  }

  toggle.addEventListener('pointerdown', (event) => {
    if (event.button !== 0) return;
    const box = toggle.getBoundingClientRect();
    grip = { dx: event.clientX - box.left, dy: event.clientY - box.top, x: event.clientX, y: event.clientY };
    dragged = false;
    toggle.setPointerCapture(event.pointerId);
  });
  toggle.addEventListener('pointermove', (event) => {
    if (!grip) return;
    // A few pixels of wobble is still a click.
    if (!dragged && Math.hypot(event.clientX - grip.x, event.clientY - grip.y) < 5) return;
    dragged = true;
    setMenu(false);
    spot = { x: event.clientX - grip.dx, y: event.clientY - grip.dy };
    placeLauncher();
  });
  const drop = () => {
    if (grip && dragged) {
      const box = toggle.getBoundingClientRect();
      spot = { x: box.left, y: box.top };
      localStorage.setItem(SPOT, JSON.stringify(spot));
    }
    grip = null;
  };
  toggle.addEventListener('pointerup', drop);
  toggle.addEventListener('pointercancel', drop);
  window.addEventListener('resize', placeLauncher);

  try {
    const saved = JSON.parse(localStorage.getItem(SPOT));
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y)) spot = saved;
  } catch (err) {
    spot = null;
  }
  placeLauncher();

  run();
})();
