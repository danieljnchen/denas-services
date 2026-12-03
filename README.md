# denas-services

Infrastructure and Lambda code for running
[DENAS](https://github.com/danieljnchen/denas-docs) (Double Entry Accounting
System) in AWS. You fork this repo and deploy it to your own AWS account.

## Status

Scaffolding only: an OpenTofu root module with the AWS provider and the
shared `aws_region` and `environment` variables, and an empty
[uv](https://docs.astral.sh/uv/) workspace under `src/` for the Lambdas.
Nothing is provisioned yet.

## Planned resources

Managed with [OpenTofu](https://opentofu.org/):

- A DynamoDB table (`PK`/`SK`, `GSI1` and `GSI2`) matching the schema
  [`denas-base`](https://github.com/danieljnchen/denas-base) expects
- `denas-interface`, the Lambda that
  [`denas-cli`](https://github.com/danieljnchen/denas-cli) invokes through the
  Lambda `Invoke` API (IAM authenticated, no API Gateway)
- A daily scheduled Lambda that creates the transactions recurring rules have
  come due for

See the [architecture docs](https://github.com/danieljnchen/denas-docs/tree/main/architecture)
for the design.

## Lambda functions

Each function will live under `src/` as a member of one uv workspace
(`src/denas-*`), so a single `src/uv.lock` pins the dependencies of all of
them.

## Deployment

Deployment expects a sibling checkout of a shared per-environment config repo
(referred to below as `tfconfig`), which provides, for each environment:

- `<environment>.tfbackend`: OpenTofu S3 backend settings (bucket, region,
  locking)
- `<environment>.tfvars`: shared variables passed to every project in the
  account (`aws_region`, `environment`)

This repo's own `infra/tfvars/<environment>.tfvars` supplies values specific
to `denas-services`.

```bash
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
