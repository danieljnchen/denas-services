# denas-services

Infrastructure and Lambda code for running
[DENAS](https://github.com/danieljnchen/denas-docs) (Double Entry Accounting
System) in AWS. You fork this repo and deploy it to your own AWS account.

## Resources

Managed with [OpenTofu](https://opentofu.org/):

- A DynamoDB table (`PK`/`SK`, plus `GSI1` and `GSI2`, both projecting all
  attributes) matching the schema
  [`denas-base`](https://github.com/danieljnchen/denas-base) expects, with
  deletion protection and point-in-time recovery (on by default; see
  `denas_table_point_in_time_recovery`)
- The `denas-interface` and `denas-recurring` Lambdas (see below)
- An EventBridge schedule running `denas-recurring` once a day
- CloudWatch alarms on both functions (notify via `alarm_actions`): failed
  invocations, error-level log lines, and a daily run that didn't happen
- A Lambda layer holding the third-party dependencies shared by both
  functions

## Lambda functions

Each function lives under `src/` as a member of one
[uv](https://docs.astral.sh/uv/) workspace, so a single `src/uv.lock` pins
the dependencies of both (and of the [operator scripts](#operator-scripts),
which run the same denas-base). Those dependencies ship once, in the
`<environment>-denas-deps` layer that `src/build-layer.sh` installs for arm64
`python3.14`. Each function's own zip holds only its source package.
OpenTofu builds both zips with `archive_file`; fixed file modes and a build
script that strips machine-specific files keep their hashes identical
across rebuilds and machines, so an unchanged function or layer doesn't
redeploy.

Each function's zip, role, log group and function come from
`infra/modules/lambda_function`.

### denas-interface

The interface [`denas-cli`](https://github.com/danieljnchen/denas-cli)
calls directly through the Lambda `Invoke` API (IAM authenticated, no API
Gateway). It validates each request and dispatches it onto denas-base. See
[`src/denas-interface/README.md`](src/denas-interface/README.md) for the
request/response contract and the list of operations.

The function is tagged `Type=DENASInterface`; invoke permission is granted
against that tag outside this repo. Its role can't delete a Ledger: that
takes `BatchWriteItem`, which it doesn't have.

### denas-recurring

Runs once a day, by default at 00:15 UTC
(`denas_recurring_schedule_expression`), and creates every Recurring Rule
occurrence that has come due, in every Ledger. Its timeout is the Lambda
maximum, 15 minutes, and it stops starting new occurrences
`denas_recurring_stop_margin_seconds` before that; the next run carries on.
See [`src/denas-recurring/README.md`](src/denas-recurring/README.md) and
denas-docs [Recurring](https://github.com/danieljnchen/denas-docs/blob/main/architecture/backend/recurring.md).

The not-run alarm counts invocations per day, so it fires once after a
fresh deploy, until the first scheduled run.

## Operator scripts

Tasks deliberately not offered through denas-interface, run by an operator
with their own AWS credentials. They live in the `src/denas-operator`
workspace member, which is never deployed. See denas-docs
[Backend overview](https://github.com/danieljnchen/denas-docs/blob/main/architecture/backend/overview.md#operator-scripts).

### Deleting a Ledger

`denas-delete-ledger` permanently deletes a Ledger and everything in it with
denas-base's `delete_ledger`, as denas-docs
[Ledger deletion](https://github.com/danieljnchen/denas-docs/blob/main/architecture/backend/ledger-deletion.md)
describes. IAM is the only guard: denas-interface's role can't do this.

**Credentials.** Whatever AWS credentials you already have, from the
standard credential chain (`--profile` or `AWS_PROFILE`, environment
variables, SSO), for the account and region the table is in (`--region` or
your AWS config). This repo provisions no operator role or policy. On the
table (`denas_table_arn`), the credentials need:

- `dynamodb:Query` and `dynamodb:BatchWriteItem`: what `delete_ledger` uses
  (and the count beforehand). Whoever has these can delete a Ledger.
- `dynamodb:DescribeContinuousBackups` (optional): to show whether
  point-in-time recovery is on. Without it the script prints "unknown" and
  carries on.

`sts:GetCallerIdentity`, used to show the account, needs no permission.

**Running it.** Requires `uv`. From `src/`:

```bash
uv run denas-delete-ledger <environment> <ledger_id> --dry-run
uv run denas-delete-ledger <environment> <ledger_id> [--profile <profile>] [--region <region>]
```

The table is `<environment>-denas-table`. It first prints the AWS account,
the table, whether point-in-time recovery is on, and how many Recurring
Rules, Transactions, Account name markers, Accounts and Ledger rows it will
delete. Then:

- `--dry-run` stops there.
- Otherwise it asks you to type the Ledger id back, and deletes only if you
  do. Without a terminal it refuses unless you pass `--yes`, which skips the
  question; use it only in a script that has already checked the counts.

It exits 0 once the Ledger is deleted (or after a dry run), 1 if the Ledger
doesn't exist, you didn't confirm, or the delete failed, and 2 for bad
arguments. It refuses, deleting nothing, if the Ledger's partition holds a
row `delete_ledger` doesn't know how to remove.

Before you run it:

- Nothing stops writes during a delete, so make sure the Ledger isn't in use.
  Recurring Rules go first, so `denas-recurring` can't add to it once the
  delete starts.
- A deleted Ledger can only come back through point-in-time recovery, which
  restores the whole table into a new table, at most 35 days back. Copy the
  Ledger's partition back from there; never point DENAS at the restored
  table.

If it fails or is interrupted, run it again: the Ledger row goes last, so
the Ledger stays listed and its id taken until the job is finished.

## Deployment

Deployment expects a sibling checkout of a shared per-environment config repo
(referred to below as `tfconfig`), which provides, for each environment:

- `<environment>.tfbackend`: OpenTofu S3 backend settings (bucket, region,
  locking)
- `<environment>.tfvars`: shared variables passed to every project in the
  account (`aws_region`, `environment`)

This repo's own `infra/tfvars/<environment>.tfvars` supplies values specific
to `denas-services` (table capacity, function sizing, the schedule).

### Plan and apply

Build the shared layer first; `infra/lambda.tf` zips `src/build/layer` at
plan time. Requires `uv`.

```bash
src/build-layer.sh
cd infra
tofu init -backend-config <path-to-tfconfig>/<environment>.tfbackend
tofu plan \
  -var-file tfvars/<environment>.tfvars \
  -var-file <path-to-tfconfig>/<environment>.tfvars \
  -out plan.tfplan
tofu apply plan.tfplan
```

## Repositories

| Repo | What it is |
| --- | --- |
| [denas-docs](https://github.com/danieljnchen/denas-docs) | User docs and architecture docs |
| [denas-services](https://github.com/danieljnchen/denas-services) | This repo: OpenTofu infrastructure and Lambda code you deploy |
| [denas-cli](https://github.com/danieljnchen/denas-cli) | The `denas` command line |
| [denas-base](https://github.com/danieljnchen/denas-base) | Python data layer and source of truth for the data model |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
