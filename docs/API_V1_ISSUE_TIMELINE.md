# IntelliTrack – Issue Activity Timeline API Documentation

## 1. Overview

The IntelliTrack Issue Activity Timeline API provides a unified chronological history of an issue by combining activity records and comments.

It helps users track issue creation, assignments, status updates, comments and other recorded changes.

Base URL:

/api/v1

Authentication:
Authenticated users only.

Authorization:
Users can access timeline information only for issues belonging to projects they are authorized to access.

## 2. Issue Activity Timeline

### GET /issues/{key}/timeline

Returns a unified chronological timeline containing issue activities and comments.

Example:

GET /api/v1/issues/ECOM-8/timeline

Path Parameter:

- key: Unique issue key (e.g., ECOM-8).

Optional Parameters:

- limit: Maximum number of timeline records to retrieve, subject to API validation.

## 3. Timeline Response

Successful response:

{
  "success": true,
  "issue_key": "ECOM-8",
  "count": 2,
  "data": [
    {
      "actor_id": 5,
      "actor_name": "Lahari Bhairi",
      "created_at": "2026-12-09T20:58:03.931356",
      "event_display": "Assigned",
      "event_type": "assigned",
      "item_type": "activity",
      "field_name": "assignee",
      "old_value": "Unassigned",
      "new_value": "Hanvith Varma"
    },
    {
      "actor_id": 5,
      "actor_name": "Lahari Bhairi",
      "event_display": "Created",
      "event_type": "created",
      "item_type": "activity",
      "details": "Issue ECOM-8 created"
    }
  ]
}

Note: This is a representative example based on the observed application response. Actual records, timestamps and counts depend on the database.

## 4. Timeline Entry Details

The unified timeline supports the following information:

- item_type: Identifies whether the entry is an activity or comment.
- event_type: Identifies the type of event.
- event_display: Human-readable event name.
- actor_id: ID of the user who performed the action.
- actor_name: Name of the user.
- created_at: Date and time of the event.
- details: Additional event or comment information.
- field_name: Field associated with an activity, when applicable.
- old_value: Previous value, when applicable.
- new_value: Updated value, when applicable.

## 5. Chronological Ordering

Timeline entries are combined and arranged chronologically.

This allows the frontend to display issue activities and comments in a single history view.

## 6. Error Responses

400 – Invalid request parameters or limit.

401 – Authentication required.

403 – Insufficient project permissions.

404 – Issue not found.

500 – Internal server error.

## 7. Security

- Authentication is required.
- Project-level authorization is enforced.
- Unauthorized project access is blocked.
- Issue lookup is performed using the issue key.
- Timeline limit validation is supported.

## 8. Browser Testing

Local application URL:

http://127.0.0.1:5000

API endpoint:

/api/v1/issues/ECOM-8/timeline

Chrome:

http://127.0.0.1:5000/api/v1/issues/ECOM-8/timeline

Microsoft Edge:

http://127.0.0.1:5000/api/v1/issues/ECOM-8/timeline

Firefox:

http://127.0.0.1:5000/api/v1/issues/ECOM-8/timeline

Brave:

http://127.0.0.1:5000/api/v1/issues/ECOM-8/timeline

Note: The application must be running locally, and each browser must have an authenticated session. Browser-specific verification must be performed before marking it as tested.

## 9. Automated Testing

Test file:

### tests/test_api.py

Command:

python -m pytest tests/test_api.py -v

Result:

16 tests passed.

Complete test suite:

python -m pytest -q

Result:

171 passed, 1 skipped.

Git validation:

git diff --check

Result:

No whitespace errors reported.

## 10. API Rate Limiting

The API uses the existing API blueprint rate-limiting configuration.