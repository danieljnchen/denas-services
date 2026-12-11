# denas-operator

DENAS operator scripts: tasks deliberately not offered through
denas-interface, run by an operator with their own AWS credentials. Not
deployed; nothing here is a Lambda.

| Script | What it does |
| --- | --- |
| `denas-delete-ledger` | Deletes a Ledger and everything in it with denas-base's `delete_ledger` ([`delete_ledger.py`](src/denas_operator/delete_ledger.py)) |

How to run them, and the credentials they need, are in the
[services README](../../README.md#operator-scripts).

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

Tests run against moto, never real AWS. Dependencies are locked in the
workspace's `../uv.lock`, alongside the Lambdas', so the scripts run the
same denas-base the deployed functions do.
