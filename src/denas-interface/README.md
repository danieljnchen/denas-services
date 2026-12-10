# denas-interface

DENAS's interface Lambda. [`denas-cli`](https://github.com/danieljnchen/denas-cli)
invokes it directly (Lambda `Invoke` API, IAM auth). Each request is
validated against a JSON Schema, then dispatched onto a
[`denas-base`](https://github.com/danieljnchen/denas-base) `DENASBase`
method.

## Contract

Request:

```json
{"operation": "get_account", "params": {"ledger_id": "home", "account": "Expenses:Groceries"}}
```

`params` is optional and defaults to `{}`. Operation names are `DENASBase`
method names, and params are that method's keyword arguments, 1:1.

Success:

```json
{"ok": true, "data": { ... }}
```

`data` is the method's result as plain JSON, without DynamoDB key attributes
(`PK`, `SK`, `GSI1PK`, ...). Enums are strings. A Transaction's `history`
is `null`, except from `get_transaction` with `history: true`, where it is
the decoded list of entries, and in `dump_ledger`, where it is the gzipped
JSON denas-base stores, base64-encoded. Transaction lines and Rule template
lines carry the Account's current `path` beside `account_id` (`null` if it
was deleted), except in `dump_ledger`, which returns rows as stored. Each
row carries `type`, its denas-base class name
(`LedgerInfo`, `Account`, `Transaction`, `RecurringRule`), which tells the
kinds in a dump apart.

Failure:

```json
{"ok": false, "error": {"type": "DDBAccountStatusError", "message": "..."}}
```

`type` is always an exception class name:

| `type` | Meaning |
| --- | --- |
| `InvalidRequest` | The event isn't `{"operation": str, "params": object}` |
| `UnknownOperation` | `operation` isn't listed in `operations.yaml` |
| `InvalidParams` | `params` fail that operation's schema: a missing, unknown or wrongly typed param, or `limit` outside 1-100 |
| `DDB*` | A [`denas_base.errors`](https://github.com/danieljnchen/denas-base/blob/main/src/denas_base/errors.py) error, e.g. `DDBArgsError`, `DDBMissingError`, `DDBVersionConflictError` |

The first three are this Lambda's own
([`errors.py`](src/denas_interface/errors.py)); nothing reached DENAS.
Schemas check only the shape of params. Every rule on their values (lengths,
dates, amounts, the accounting equation) is denas-base's and fails as
`DDBArgsError`.

`DDBTransactionConflictError` means contention outlasted denas-base's
retries, or the entity kept changing under a write that named no `version`,
and nothing was applied, so the same request can be retried.
`DDBInternalError` and its subclass `DDBCorruptedError` are server-side
faults: they come back as a normal `ok: false` response with the message
`"Internal error"`, and the detail is logged at error level. Any other
exception is not caught, so the invocation itself fails (`FunctionError`):
treat that as a server-side bug.

## Operations

[`src/denas_interface/operations.yaml`](src/denas_interface/operations.yaml)
is the allow-list and the source of truth, and denas-cli keeps a verbatim
copy as its contract, so its header restates this contract. This table
summarises it. Params
in brackets are optional. `limit` is 1-100 (default 50) and `cursor` comes
from the previous page; `version` makes the write fail with
`DDBVersionConflictError` unless the entity is still at that version.

| Operation | Params | `data` |
| --- | --- | --- |
| `create_ledger` | `ledger_id`, `name`, `description`, `currency`, `decimals`, `creator` | `{"ledger", "accounts"}`: the Ledger and its five top-level Accounts |
| `get_ledger` | `ledger_id` | Ledger |
| `list_ledgers` | [`limit`], [`cursor`] | page of Ledgers |
| `update_ledger` | `ledger_id`, [`name`], [`description`], [`version`] | Ledger |
| `dump_ledger` | `ledger_id`, [`since`], [`limit`], [`cursor`] | page of rows of every kind but Account name markers, tombstones included |
| `create_account` | `ledger_id`, `parent`, `name`, `creator`, [`description`] | Account |
| `get_account` | `ledger_id`, `account` | Account, with `path` and `total` |
| `list_accounts` | `ledger_id`, [`account`], [`status`], [`include_deleted`] | every Account, or `account`'s subtree, by path; `cursor` always `null` |
| `update_account` | `ledger_id`, `account`, `creator`, [`name`], [`description`] (`null` clears), [`version`]; at least one of `name` and `description` | Account |
| `move_account` | `ledger_id`, `account`, `new_parent`, `creator`, [`version`] | Account |
| `close_account` | `ledger_id`, `account`, [`version`] | Account |
| `reopen_account` | `ledger_id`, `account`, [`version`] | Account |
| `delete_account` | `ledger_id`, `account`, [`version`] | the tombstone |
| `create_transaction` | `ledger_id`, `txn_date`, `lines`, `creator`, [`source`], [`payee`], [`memo`], [`tags`], [`needs_review`], [`cleared_accounts`] | Transaction |
| `get_transaction` | `ledger_id`, `txn_id`, [`history`] | Transaction; with `history: true`, its history entries, oldest first, each holding the whole Transaction after that write (a delete's, the tombstone) |
| `list_transactions` | `ledger_id`, [`start_date`], [`end_date`], [`newest_first`], [`limit`], [`cursor`] | page of ACTIVE Transactions by date |
| `list_review_queue` | as `list_transactions` | page of Transactions needing review |
| `edit_transaction` | `ledger_id`, `txn_id`, `creator`, [`version`], [`txn_date`], [`lines`], [`payee`], [`memo`], [`tags`], [`needs_review`], [`cleared_accounts`] (only with `lines`) | Transaction |
| `clear_transaction` | `ledger_id`, `txn_id`, `creator`, [`account`], [`cleared`], [`version`] | Transaction |
| `delete_transaction` | `ledger_id`, `txn_id`, `creator`, [`version`] | the tombstone |
| `create_rule` | `ledger_id`, `name`, `rrule`, `start_date`, `lines`, `creator`, [`end_date`], [`count`], [`payee`], [`memo`], [`tags`] | catch-up result |
| `get_rule` | `ledger_id`, `rule_id` | Rule |
| `list_rules` | `ledger_id`, [`status`], [`limit`], [`cursor`] | page of Rules, by id |
| `rename_rule` | `ledger_id`, `rule_id`, `name`, [`version`] | Rule |
| `retry_rule` | `ledger_id`, `rule_id`, `creator`, [`version`] | catch-up result |
| `end_rule` | `ledger_id`, `rule_id`, [`version`] | Rule |

* **Lists** are `{"items": [...], "cursor": "..." | null}`. A `dump_ledger`
  or filtered `list_rules` page can be short, or empty, with a non-null
  cursor; keep paging until it is `null`. `list_accounts` returns every
  Account at once, with `cursor` `null`.
* **Status filters**: `list_accounts` takes `OPEN`, `CLOSED` or `DELETED`
  (`DELETED` only with `include_deleted`); `list_rules` takes `ACTIVE`,
  `FAILED` or `ENDED`.
* **Accounts** (`account`, `parent`, `new_parent`, a line's `account`) are a
  path or an id; denas-base resolves paths. Responses name Accounts by id
  (`account_id`, `parent_id`), and give `path` too: on Accounts, and on
  every Transaction line and Rule template line outside a dump.
* **Lines** are `[{"account": ..., "amount": int, "cleared": bool}]`, with
  `account_id` in place of `account` if preferred. `cleared` defaults to
  `false`. One line may leave out `amount`, and gets the amount that
  balances the lines. `cleared_accounts` lists Accounts (paths or ids) whose
  lines are written cleared. A Rule's template lines can't be cleared. A
  request line can't carry `path`.
* **`edit_transaction`** changes only the params passed. `payee` and `memo`
  may be `null` to clear them; `tags: []` removes every tag. `lines`
  replace every line.
* **`clear_transaction`** marks the lines on `account`, or every line, as
  cleared, or uncleared with `cleared: false`. It works on lines of CLOSED
  Accounts. If nothing changes it writes nothing and returns the Transaction
  as it is.
* **`update_account`** renames, sets the description, or both, in one
  write.
* **`source`** is `MANUAL` (the default) or `PLAID`. `RECURRING` is only
  ever set by a Rule.
* **Catch-up result** (`create_rule`, `retry_rule`) is
  `{"rule", "txn_ids", "error", "more_due", "contended"}`: the Rule after the
  catch-up, the Transactions created (at most 100 per call), the error that
  made the Rule FAILED if one did, whether occurrences are still due for the
  daily job, and whether contention cut it short.

`creator` is a label the caller supplies. It is not authenticated:
denas-base records it as given and never compares it with the invoking IAM
principal.

Deliberately not operations: `delete_ledger` (operator only; see
[ledger deletion](https://github.com/danieljnchen/denas-docs/blob/main/architecture/backend/ledger-deletion.md)),
and `run_due_rules` and `catch_up_rule` (denas-recurring's). The manager
refuses to load an `operations.yaml` that lists them, and this function's
IAM role has no `BatchWriteItem`, which `delete_ledger` needs.

To add an operation, add an entry to `operations.yaml`.
`tests/test_operations_yaml.py` fails unless the schema's properties and
`required` list match the method's signature (and `paginated` is set exactly
when the method takes a `cursor`), and its expected-operations set must be
updated too.

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

Dependencies are locked in the workspace's `../uv.lock`. Runtime dependencies
are deployed in the shared layer (`../build-layer.sh`), not in this
function's zip.
