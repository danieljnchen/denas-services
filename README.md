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
the dependencies of both. Those dependencies ship once, in the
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
