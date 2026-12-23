# IntelliTrack – Analytics API Documentation

## 1. Overview

The IntelliTrack Analytics API provides dashboard statistics,
defect distribution, timeline trends and resolution-time metrics.

Base URL:

/api/v1

Authentication:
Authenticated users only.

Authorization:
Analytics are restricted to projects accessible to the
authenticated user. Administrators can access all projects.

## 2. Dashboard Overview

### GET /analytics/overview

Returns dashboard KPI statistics.

Example:

GET /api/v1/analytics/overview

Optional parameter:

project_id=1

Successful response:

json
{
  "success": true,
  "data": {
    "total_issues": 25,
    "open_issues": 12,
    "critical_issues": 3,
    "awaiting_verification": 2,
    "resolved_issues": 8,
    "closed_issues": 5,
    "active_projects": 1,
    "active_users": 4
  }
}


## 3. Severity Distribution

### GET /analytics/charts/severity

Returns defect counts grouped by severity.

Example:

GET /api/v1/analytics/charts/severity

## 4. Status Distribution

### GET /analytics/charts/status

Returns defect counts grouped by workflow status.

## 5. Category Distribution

### GET /analytics/charts/category

Returns defect counts grouped by category.

## 6. Defect Timeline

### GET /analytics/charts/timeline

Returns defect reporting trends.

Parameters:

- days: Number of days (1–365).
- project_id: Optional project identifier.

Example:

GET /api/v1/analytics/charts/timeline?days=30

## 7. Resolution Time Metrics

### GET /analytics/resolution-times

Returns resolution-time statistics in hours.

Response fields:

- avg_hours
- median_hours
- min_hours
- max_hours
- count

Only resolved and closed issues with a valid
resolution timestamp are considered.

## 8. Error Responses

400 – Invalid request parameters.

401 – Authentication required.

403 – Insufficient project permissions.

404 – Project not found.

429 – API rate limit exceeded.

500 – Internal server error.

## 9. Security

- Authentication is required.
- Project membership is validated.
- Unauthorized project analytics are blocked.
- Analytics aggregation respects project access.
- Timeline query ranges are validated.

## 10. Rate Limiting

The API blueprint is limited to 60 requests per minute.