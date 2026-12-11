# Open questions: the Webex adapter page

1. Which kind of Webex access token should a team store, how long does it last, and how does a scheduled sync keep running when it expires? The adapter never renews it. The product owner and the adapter maintainers can answer. (TODO on the page; raised in the earlier round.)
2. What does a sync do with a record whose `locationId` or `workspaceId` names a record that was not read? The adapter passes the text value through (`genericrestapi` `record_to_data`); the effect at plan or apply time is not documented. The adapter maintainers can answer.
3. What does a plan list for a kind with `read_only: true`? The adapter sets the diffsync flag `IGNORE`, and this repository has no test or page that shows the plan. Anyone who runs a plan can confirm.
4. When the release is made, is the tag `webex/v1.1.1`? No tag exists yet in `opsmill/infrahub-sync-adapters`.
5. Does a Webex 401 or 429 appear as the failure type `internal_error`? Read from `failure_cause.py:273-279` and `526`, not from a run. Someone with a Webex token can confirm with a failing sync.
