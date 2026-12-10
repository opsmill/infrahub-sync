# Questions: Python client reference

- Can the method tables be generated from the client code, as `invoke docs.generate` generates the CLI reference? Not decided; plan open question 17 (`tasks/docs.py` lines 13 to 44).
- `AGENTS.md` says every `accounts` command needs an administrator, but the service lets an Account Manager call most account routes (`service/account_routes.py` 113-243, `account_actions.py` 525-546). The page follows the code. Who updates `AGENTS.md`? Not known.
- `tests/client/test_public_surface.py` line 48 asserts a sentence that the page lacked; the page now contains it. No other open question.
