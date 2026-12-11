# Guided Assistant Implementation Plan

> **For agentic workers:** use superpowers:executing-plans. Built natively in one session.

**Goal:** A "Guide me" walkthrough for reporters and developers.
**Architecture:** Two read-only JSON endpoints supply ticket choices and history hints; one browser script runs the steps, keeping progress in `sessionStorage` across pages.
**Tech Stack:** Flask, plain JavaScript and CSS, pytest.
**Spec:** `docs/superpowers/specs/2026-12-11-guided-assistant-design.md`

## Global Constraints
- Strict CSP: no inline scripts or `style=` attributes; no new dependency.
- Text from tickets is inserted with `textContent` only.

## Review Focus
- A ticket in a project the user cannot see: 403, no hints.
- A locked or already-pending ticket: not offered for transfer or request.
- A developer with no eligible ticket: the guide says so instead of locking the screen.
- A step whose element is missing or off-screen: Exit still works.
- A reporter asking for ticket hints: no developer ranking is returned.

### Task 1: Guide data
**Files:** create `services/guide_service.py`, `tests/test_guide.py`; modify `routes/api.py`.
**Produces:** `GET /api/v1/guide/tickets` -> `{understand, handover, ask}` lists of `{key, title}`;
`GET /api/v1/guide/tickets/<key>` -> `{past_fixes: [{key, title, notes}], teammate: {id, name, reason} | null, my_fit: {position, of, reason} | null}`.
- [ ] Failing tests, implement, pass.

### Task 2: Overlay, steps, top bar
**Files:** create `static/js/guide.js`, `static/css/guide.css`; modify `templates/base.html`, `static/css/layout.css`.
- [ ] Walk all four guides in the browser against a copy of the database.
