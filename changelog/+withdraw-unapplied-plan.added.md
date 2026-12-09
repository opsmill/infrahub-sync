`runs cancel` now withdraws a finished plan that was not applied: the run moves to phase `cancelled`, and `apply` then refuses it with `run-cancelled`.
