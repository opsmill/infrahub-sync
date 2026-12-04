# Acceptance walkthrough

Use a disposable service and local destinations. Sign in with the protected administrator, create named test accounts, then use each person's own session or personal token. Record outcomes by account name. Keep the existing approval policy enabled for the saved-plan handoff.

1. Upgrade a copy of a pre-role store. Check an existing ordinary account has Viewer and a new account has zero roles. Remove Viewer, restart twice, and confirm the removal persists. Check admin recovery and worker-only access.
2. Give Alice Configuration Manager. Validate and publish two packages that name different installed adapters, addresses and stored credentials. Read each registrant. Attempt planning, applying, installation and rotation with Alice and expect 403.
3. Give Ravi Adapter Manager on a deployment with feature 031, and Jo Credential Manager. Use an approved test adapter fixture to exercise install/update. Rotate an unused fixture credential, assign it in a package as Alice, then verify the in-use deletion refusal. Neither role alone can perform the other's job.
4. Sign in separately as Planner, Approver and Applier. Plan, approve and apply the same saved checksum against the disposable destination. Repeat with combined Planner and Approver to check self-approval. Exercise cross-account cancellation during a plan and write stage using the matching and a mismatched account.
5. Sign in as an Account Manager who holds Planner. Grant Planner to another account. Request Applier for a new teammate and confirm the teammate still cannot write. Have a different administrator approve the request and verify exactly one effective grant. Repeat with a self request, a decline, a retried decision and a stale target.
6. Use an already-open browser session and an existing token after revoking Applier. Both next apply attempts must be refused. Let a previously running write finish. Interrupt a separate write and verify both manual and automatic resume enforce current rights.
7. Schedule a plan as Planner and confirm it creates only a saved plan. Schedule a write as Applier, revoke Applier and trigger the next scheduled start. Expect a paused schedule, a reason naming the missing right and no destination write. Have a different Applier review and re-enable it. Check the responsible account and next admitted start.

Use unit and service fixtures for races or interruptions that would be unsafe to reproduce manually. Retain the denied API response, the matching audit event and observed destination write count as the acceptance evidence.
