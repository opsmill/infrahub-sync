# Open questions: NetBox adapter page

Not in the Notion open-questions page (431228b83025818b8433e058f7561c5f) at the time of writing.

1. Does the worker log hold the text of an unknown read error, such as the `ValueError` "Invalid NetBox mapping path"? The failure record does not (`infrahub_sync/service/flow.py:2190-2198`). Sync maintainers can answer; the troubleshooting row says only what the record holds.
2. `guides/map-netbox-nautobot-data.mdx` says two same-name VRFs make the run fail before a plan exists. The adapter tests and the plan code say the plan lists a `duplicate_source_identity` problem instead. The owner of that page should correct it.
3. `integrations/nautobot.mdx` line 130 quotes the list-attribute message as the run's message; for NetBox the record holds `record_load_failed` instead. The owner of that page should check the same.
