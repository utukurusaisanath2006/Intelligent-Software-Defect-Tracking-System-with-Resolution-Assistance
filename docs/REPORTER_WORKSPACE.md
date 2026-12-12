# IntelliTrack – Reporter Workspace

## 1. Overview

The Reporter Workspace is the dashboard provided to users who report software defects in the IntelliTrack application.

Its primary purpose is to help reporters monitor the issues they have submitted, understand their current status, track issues awaiting verification, and quickly locate specific reported issues.

The workspace provides a centralized view of reported issues and their progress throughout the defect management lifecycle.

### It includes:

- Dashboard statistics for reported issues.
- A recent issues section.
- Issue search functionality.
- Status-based filtering.
- An awaiting verification section.
- Recent activity information.

The Reporter Workspace is designed primarily for issue visibility and tracking rather than development or administrative operations.

## 2. Dashboard Architecture

The Reporter Workspace uses a combination of backend data processing, HTML templating, and client-side JavaScript.

Main components

Component| Responsibility
"routes/dashboard.py"| Retrieves reporter-specific dashboard information and calculates statistics.
"templates/dashboards/reporter.html"| Displays dashboard statistics, issue tables, filters, and other dashboard sections.
"static/js/reporter_dashboard.js"| Handles issue search and status filtering dynamically.
Database models| Provide issue, user, project, and activity information used by the dashboard.

### Execution flow

1. The reporter logs into IntelliTrack.
2. The application identifies the authenticated user and their role.
3. The dashboard route retrieves issues associated with the logged-in reporter.
4. Backend queries calculate the dashboard statistics.
5. The latest reported issues are retrieved.
6. The backend passes the required data to the Reporter Workspace template.
7. Jinja renders the dashboard with the available information.
8. The external JavaScript file initializes the search and filtering functionality.
9. The reporter can interact with the issue list without refreshing the page for each search or filter operation.

## 3. Dashboard Statistics

The dashboard provides five important statistical indicators.

### 3.1 Total Reported

Displays the total number of issues submitted by the currently logged-in reporter.

This helps the reporter understand how many defects they have registered in the system.

### 3.2 Open Issues

Displays the number of reported issues that are still in open workflow states.

The calculation uses the application's "Issue.OPEN_STATUSES" definition.

This provides visibility into issues that have not yet reached a resolved or closed state.

### 3.3 In Progress

Displays the reporter's issues currently being worked on.

The calculation includes:

- In Progress
- Code Review

This helps reporters identify issues that have moved into active development or review.

### 3.4 Awaiting Verification

Displays the number of issues currently in the QA Verification status.

These issues require verification before their resolution can be considered complete.

### 3.5 Resolved Issues

Displays the number of issues that have reached either:

- Resolved
- Closed

This gives reporters an overview of completed issue outcomes.

### Statistics calculation

The backend calculates these values using the reporter's own issue records and passes them to the template through the following statistics structure:

- "total_reported"
- "open_reported"
- "in_progress"
- "awaiting_verification"
- "resolved_issues"

The template displays these values in the dashboard cards.

The statistics are calculated from backend data; they are not hardcoded in the HTML or calculated by the dashboard JavaScript.

## 4. Recent Reported Issues

The Recent Issues section displays the reporter's latest 10 reported issues.

It provides a quick overview of the reporter's recently submitted defects.

Each issue row includes the issue information rendered by the dashboard template, including its issue key, title, and current status.

### Purpose

- Quickly identify recently submitted defects.
- Review the current status of each issue.
- Open an issue to view its detailed information.
- Avoid navigating through the entire issue list to locate recent submissions.

Selecting an issue opens its corresponding issue details page through the application's issue-view route.

## 5. Issue Search Functionality

The Reporter Workspace includes a search field that allows users to locate issues quickly.

The search functionality is implemented in:

"static/js/reporter_dashboard.js"

### Search behaviour

The JavaScript retrieves the search input value and compares it with the searchable information stored on each issue row.

The current implementation supports searching using:

- Issue key.
- Issue title.

### Execution

1. The reporter enters a search term.
2. JavaScript captures the input event.
3. The entered text is converted to lowercase.
4. The search term is compared with the issue row's searchable data.
5. Matching issues remain visible.
6. Non-matching issues are hidden.
7. The displayed issue list updates immediately.

The search is performed on the currently rendered issue rows and does not require a new backend request for every keystroke.

## 6. Status-Based Filtering

The dashboard also provides a status dropdown.

This allows reporters to narrow the recent issues list based on an issue's current workflow status.

### Supported status options

- All Statuses
- Reported
- Triaging
- Assigned
- In Progress
- Code Review
- QA Verification
- Resolved
- Closed
- Reopened

### Filtering execution

1. The reporter selects a status.
2. JavaScript captures the dropdown change event.
3. The selected status is compared with the status stored in each issue row.
4. Matching issues remain visible.
5. Other issues are hidden.
6. The issue list updates immediately.

Selecting All Statuses removes the status restriction.

### Combined search and filtering

Search and status filtering work together.

For example, a reporter can search for a specific issue key while selecting Assigned from the status dropdown.

An issue is displayed only when it satisfies both conditions:

- Its issue key or title matches the search term.
- Its current status matches the selected status.

## 7. Empty Search Results

The dashboard provides an empty-result message for situations where no issues match the selected search and filter conditions.

The message is controlled through the "reporterFilterEmpty" element.

When the number of visible issue rows becomes zero, JavaScript displays the empty-result message.

When matching issues are available again, the message is hidden.

This provides clear feedback instead of leaving the issue table appearing blank without explanation.

## 8. Awaiting Verification Section

The Reporter Workspace includes a separate section for issues awaiting verification.

This section provides visibility into the reporter's issues that have reached QA Verification.

Its purpose is to help reporters identify defects that are waiting for verification and follow their progress.

The backend retrieves the reporter's issues with the QA Verification status and passes them to the template.

This section is separate from the recent issues search and filtering functionality.

## 9. Recent Activities

The dashboard also receives recent activity information from the backend.

This provides additional visibility into activity associated with the reporter's workspace.

Activity information helps users understand relevant updates recorded by the application.

The activity information is supplied to the template by the dashboard route.

## 10. JavaScript Implementation

The external JavaScript file is:

"static/js/reporter_dashboard.js"

The script executes after the page's DOM has loaded.

### Main responsibilities

- Identify the search input.
- Identify the status dropdown.
- Identify the empty-result message.
- Locate the recent issues section.
- Retrieve the issue rows.
- Read searchable issue information from HTML data attributes.
- Apply search conditions.
- Apply status conditions.
- Update row visibility.
- Display or hide the empty-result message.

### HTML and JavaScript integration

The issue rows expose searchable information through data attributes:

- "data-status" – stores the issue's current status.
- "data-search" – stores the searchable issue key and title.
- "data-href" – stores the issue details URL.
- "data-issue-preview" – stores the issue key used by the interface.

The JavaScript reads these attributes to perform client-side filtering.

The external JavaScript file is included through the template's "extra_scripts" block.

### Content Security Policy compatibility

The filtering functionality is implemented in an external JavaScript file instead of relying on inline JavaScript.

This keeps the implementation compatible with the application's Content Security Policy restrictions.

## 11. Files Involved

File| Purpose
"routes/dashboard.py"| Backend dashboard data retrieval and statistics calculation.
"templates/dashboards/reporter.html"| Reporter dashboard structure and presentation.
"static/js/reporter_dashboard.js"| Search and status filtering functionality.

### Recent enhancement contribution

The recent Reporter Workspace improvement focused on making the existing dashboard easier to understand and use.

The enhancements include:

- Improved dashboard information and labels.
- Clearer descriptions for dashboard statistics.
- Better explanation of the Recent Issues section.
- Search functionality using issue keys and titles.
- Status-based filtering.
- Combined search and status filtering.
- An empty-result message when no issues match the selected conditions.
- External JavaScript implementation to maintain CSP compatibility.

The backend dashboard calculations and data retrieval remain responsible for supplying the information displayed by the interface.

## 12. Testing and Verification

The Reporter Workspace was verified through local application testing.

The following scenarios were checked:

1. Open the Reporter Workspace after logging in.
2. Verify that the dashboard statistics are displayed.
3. Verify that recent reported issues appear.
4. Search using an issue key.
5. Search using an issue title.
6. Enter a search term that does not match any issue.
7. Verify that the empty-result message appears.
8. Select an individual status from the dropdown.
9. Verify that only matching issues remain visible.
10. Select All Statuses and verify that the full recent issue list is restored.
11. Combine search and status filtering.
12. Open an issue from the recent issues section.

The search and status filtering behaviour was successfully verified in the browser.

## 13. Current Scope and Limitations

The Reporter Workspace is primarily intended for monitoring and tracking reported defects.

Its current functionality should be distinguished from the capabilities provided to other application roles.

- Developer-specific sprint management is not part of the reporter dashboard.
- Administrative two-factor authentication management is not part of the reporter dashboard.
- The current dashboard search and status filters operate on the issue rows already rendered in the page.
- The reporter dashboard does not currently provide a dedicated status-changing control.
- The recent issues section displays the latest 10 issues rather than a complete searchable history of all reported issues.

These areas can be considered for future improvements based on the application's role permissions and workflow requirements.

## 14. Future Enhancement Opportunities

Potential improvements to the Reporter Workspace include:

- A complete My Reported Issues page with pagination.
- Better issue progress tracking.
- Clearer explanations of each workflow status.
- Notifications when an issue is assigned, updated, resolved, or returned for further work.
- A detailed issue activity timeline.
- Improved verification feedback.
- Reporter-specific profile and notification preferences.
- More detailed reporting and trend visualizations.

Any future actions that modify issue status or workflow information should follow the application's existing role-based authorization and workflow rules.

## 15. Conclusion

The Reporter Workspace provides a centralized interface for users to monitor the software defects they have submitted.

It combines backend-generated statistics, recent issue information, verification visibility, and client-side search and filtering functionality.

The recent improvements make the dashboard easier to understand and allow reporters to locate relevant issues more efficiently.

Together, these capabilities provide reporters with a clearer view of their submitted defects and their progress throughout the IntelliTrack issue management lifecycle.