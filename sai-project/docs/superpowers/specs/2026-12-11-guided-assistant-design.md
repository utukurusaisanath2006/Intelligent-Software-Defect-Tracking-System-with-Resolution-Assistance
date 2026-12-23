# Guided assistant ("Guide me"): design

Approved by Hanvith on 2026-12-11.

## Why
Reporters and developers need a hand through the app's multi-step tasks, like a game tutorial:
it shows where to click, locks everything else until the step is done, and adds help from past tickets.

## Guides
| Guide | Role | Steps | Help from history |
|---|---|---|---|
| Report a bug | reporter | Report Issue, Project, Title, Description, Steps, Expected, Actual, Attachment (skip), Environment (skip), Create Issue | similar tickets and their fixes |
| Understand a ticket | developer | pick ticket, risk analysis, past fixes, Move to In Progress (skip) | fixed tickets that match |
| Hand a ticket over | developer | pick own ticket, teammate, reason, Request transfer | suggested teammate (workload and past work) |
| Ask for a ticket | developer | pick teammate's ticket, reason, Request this issue | your fit for it |

## Rules
- Only the highlighted item and the guide's own buttons respond.
- "Exit guide" and Esc are always available.
- It drives the real forms; the user presses the final button.
- Project comes before Title, because similar-ticket search needs it.

## Non-goals
No chatbot, no new trained model, no outside tour library, no admin guide.

## Approaches
- Own small script in the app (chosen): fits the strict CSP and spans pages.
- A tour library: another dependency, and locking and multi-page flow still need custom code.

## Also in scope
Fix the top bar overflowing sideways between about 770px and 1,100px.

## Similarity index (added 2026-12-11)
- Developers and admins see solved tickets of the same project that resemble the open one
  (TF-IDF similarity of 15% or more), who solved each, the time taken and the fix.
- Time taken runs from the last assignment to resolution. "Slower than usual" means longer than
  the team's median for that severity, or the SLA target while fewer than 3 are solved.
- Auto-assignment prefers a developer who solved a similar ticket in time, and ranks one who
  was slower behind others. Similarity under 5% no longer counts as experience.
- GitBugs does not record who fixed a bug, so developer speed is learnt from this app's own data.
