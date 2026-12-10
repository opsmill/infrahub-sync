# Open questions: Manage schedules

No new open question. Answered from the code in this pass:
- Owner model: PR #463 merged on 9 December 2026 and PR #466 on 8 December 2026; the code grants every account the schedule permissions.
- Adapter warning: described, with a link to the adapters page.
- HTTP routes: confirmed in `schedule_routes.py`.
Not asked: screenshots (the page uses prose, per the skill's screenshot rule).

For the coordinator (not questions): `docs/docs/reference/python-api.mdx` line 101 and the docstring of `take_over_schedule` in `infrahub_sync/client/client.py` 951-958 say the caller must be an administrator; the service accepts every account.
