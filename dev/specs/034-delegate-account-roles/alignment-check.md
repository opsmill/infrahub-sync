# Spec and ask alignment

**Source** The inline permissions interview and final corrections approved before the prep invocation. In particular, the user withdrew the named-connection proposal and confirmed separate Adapter Manager, Configuration Manager and Credential Manager responsibilities.

**Verdict** ✅ ALIGNED. **Remediation passes** 0.

| Severity | Category | Brief reference | Spec reference | Finding |
| --- | --- | --- | --- | --- |
| None | Checked for missing scope | Instance-wide built-in roles, combined per account, no groups or custom roles | FR-01, assumptions | Direct assignment, empty accounts and scope exclusions match. |
| None | Checked for contradiction | Final correction on configuration, installed software and stored secrets | US1–US2, FR-03–04 | Current package still chooses adapter, address and credential reference. Install/update and secret rotation are separate jobs. |
| None | Checked for changed meaning | Existing non-admin becomes basic read-only; each working role includes needed reads | US1, FR-02, FR-09 | Viewer migration is one-time. New accounts can have zero roles. |
| None | Checked for dropped acceptance | Separate planning, approval, write, self-approval, cross-account handoff, matching cancellation rights | US3, FR-05, SC-02 | The plan provides an operation-specific mapping for verify and withdrawal. |
| None | Checked for missing safeguards | Account managers manage rights, independent decision for unheld roles and self changes, recovery cannot bypass grants | US4, FR-06, SC-05, additional acceptance cases | Handoff implements independent control when a manager supplied sign-in material. Administrators retain all human rights. |
| None | Checked for changed meaning | Next-request enforcement via token/session, current permission at resume, active writes finish | FR-07, SC-04, additional acceptance cases | The worker claim distinguishes a queued stage from one already running. |
| None | Checked for dropped acceptance | Plan-only and write schedules, check enabler at start, pause on loss, allow takeover | US5, FR-08, SC-04, additional acceptance cases | The plan explicitly accounts for today's scheduler supporting write runs only. |
| None | Checked for added product scope | Simplicity, direct roles, existing configuration format | Assumptions, FR-01, FR-03 | No new policy engine, group subsystem or connection registry. |

**Action** Proceed to implementation review with the 32 tasks. No unresolved spec drift. The 031 adapter installation surface is an integration dependency for the software-management tasks. The handoff procedure, verification/withdrawal mapping and queue boundary are recorded design decisions for review.
