# denas-recurring

DENAS's daily job. An EventBridge schedule invokes it once a day, and it
creates every [Recurring Rule](https://github.com/danieljnchen/denas-docs/blob/main/architecture/backend/recurring.md)
occurrence that has come due, in every Ledger, with
[`denas-base`](https://github.com/danieljnchen/denas-base)'s
`run_due_rules`. Occurrences it creates record the creator
`denas-recurring`.

The event is ignored. The function returns, and logs, a summary:

```json
{"rules_seen": 2, "txns_created": 5, "failed_rule_ids": [], "errored_rule_ids": [], "stopped_early": false}
```

* `failed_rule_ids`: Rules that went FAILED, e.g. because an Account in the
  template is closed. A person retries or ends them; nothing alarms.
* `errored_rule_ids`: Rules the job couldn't catch up because of a database
  error (logged at error level, which alarms) or lasting contention (a
  warning). Both are left due, and the next run tries again.
* `stopped_early`: the run stopped `DENAS_STOP_MARGIN_SECONDS` before its
  timeout with Rules still due. Nothing is lost: the next run carries on.

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

Dependencies are locked in the workspace's `../uv.lock`. Runtime dependencies
are deployed in the shared layer (`../build-layer.sh`), not in this
function's zip.
