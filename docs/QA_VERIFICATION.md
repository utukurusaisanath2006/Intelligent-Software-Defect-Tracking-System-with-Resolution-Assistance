# IntelliTrack - QA Verification Documentation

## 1. QA Verification Panel

The QA Verification panel is displayed on the issue details page when the issue status is qa_verification.

*Template:* templates/issues/detail.html

### Display Condition

jinja2
{% if issue.status == 'qa_verification' %}


### Panel Elements

| Element | Description |
|---|---|
| QA Verification | Panel heading |
| Awaiting Verification | Current status badge |
| Fix submitted for testing | Verification summary |
| Developer Resolution Notes | Displays issue.resolution_notes |
| Approve Fix | Submits successful verification |
| Request Changes | Returns issue to development |

### Resolution Notes Condition

jinja2
{% if issue.resolution_notes %}
    {{ issue.resolution_notes }}
{% else %}
    The developer has not added resolution notes yet.
{% endif %}


---

## 2. QA Verification Actions

Both actions submit POST requests to the existing issue transition endpoint.

*Endpoint:*

http
POST /issues/<key>/transition


### 2.1 Approve Fix

*Request Parameters:*

| Parameter | Value |
|---|---|
| target_status | resolved |
| notes | QA verification passed |

*Form implementation:*

html
<input type="hidden" name="target_status" value="resolved">
<input type="hidden" name="notes" value="QA verification passed">


*Expected transition:*

text
qa_verification -> resolved


### 2.2 Request Changes

*Request Parameters:*

| Parameter | Value |
|---|---|
| target_status | in_progress |
| notes | QA verification failed. Changes requested. |

*Form implementation:*

html
<input type="hidden" name="target_status" value="in_progress">
<input type="hidden" name="notes"
       value="QA verification failed. Changes requested.">


*Expected transition:*

text
qa_verification -> in_progress


---

## 3. Role-Based Action Visibility

QA action buttons are displayed based on the existing user permissions.

*Template condition:*

jinja2
{% if current_user.is_reporter or current_user.is_admin %}


| Role | QA Decision Buttons |
|---|---|
| Reporter | Visible |
| Administrator | Visible |
| Developer | Not visible |

Unauthorized users see the following message:

text
Waiting for the reporter or administrator
to complete QA verification.


Backend authorization is enforced by the existing workflow service.

---

## 4. Workflow Integration

*Service:* services/workflow_service.py

### Supported QA Transitions

| Source Status | Target Status |
|---|---|
| code_review | qa_verification |
| qa_verification | resolved |
| qa_verification | in_progress |

### Existing Workflow Validations

The workflow service handles:

- Allowed transition validation
- Role-based authorization
- Issue status updates
- Resolution timestamp updates
- Activity creation
- Notification generation

The QA panel reuses the existing transition functionality.

---

## 5. CSS Implementation

*Stylesheet:* static/css/components.css

### QA Component Classes

| CSS Class | Function |
|---|---|
| .qa-verification-card | Main verification card |
| .badge-qa-verification | Verification status badge |
| .qa-verification-summary | Summary container |
| .qa-verification-icon | Summary icon |
| .qa-resolution-notes | Resolution notes container |
| .qa-verification-actions | Decision section |
| .qa-action-buttons | Action button layout |

### Responsive Styling

css
@media (max-width: 600px) {
    .qa-verification-card .card-header {
        flex-direction: column;
    }

    .qa-action-buttons {
        flex-direction: column;
    }

    .qa-action-buttons form,
    .qa-action-buttons button {
        width: 100%;
    }
}


---

## 6. Testing

### Workflow Test

*Command:*

powershell
python -m pytest tests/test_workflow.py -v


*Result:*

text
8 passed


### Complete Test Suite

*Command:*

powershell
python -m pytest -v


*Result:*

| Result | Count |
|---|---:|
| Passed | 171 |
| Skipped | 1 |
| Warnings | 91 |

*Execution Time:* 90.85 seconds

### Browser Verification

Application startup:

powershell
python app.py


Application URL:

text
http://127.0.0.1:5000


Verified scenarios:

1. QA panel displayed for ECOM-6 in qa_verification status.
2. Awaiting Verification badge displayed.
3. Resolution notes fallback displayed.
4. Developer view checked using Hanvith Varma.
5. Reporter view checked using Lahari Bhairi.
6. Reporter workflow actions displayed.

---

## 7. Related Components

| Component | Location |
|---|---|
| Issue Details | templates/issues/detail.html |
| QA Styling | static/css/components.css |
| Workflow Service | services/workflow_service.py |
| Workflow Routes | routes/issues/workflow.py |
| Issue Timeline | templates/components/issue_timeline.html |

---

## 8. Verification Workflow Summary

text
Code Review
    |
    v
QA Verification
    |
    +---- Approve Fix ----> Resolved
    |
    +---- Request Changes -> In Progress