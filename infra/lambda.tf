# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

locals {
  denas_interface_name = "${var.environment}-denas-interface"
  denas_recurring_name = "${var.environment}-denas-recurring"
  lambda_build_dir     = "${path.module}/../src/build"
  lambda_src_dir       = "${path.module}/../src"

  # The table and both its GSIs, as IAM resources.
  denas_table_resources = [
    aws_dynamodb_table.denas_table.arn,
    "${aws_dynamodb_table.denas_table.arn}/index/GSI1",
    "${aws_dynamodb_table.denas_table.arn}/index/GSI2",
  ]
}

# Third-party dependencies shared by every denas-services Lambda, installed
# by src/build-layer.sh (must run before plan). Function zips hold only their
# own code. Fixed file modes keep the hash identical across machines
# regardless of umask; archive_file already ignores mtimes.
data "archive_file" "denas_deps_layer" {
  type             = "zip"
  source_dir       = "${local.lambda_build_dir}/layer"
  output_path      = "${local.lambda_build_dir}/denas-deps-layer.zip"
  output_file_mode = "0644"
}

resource "aws_lambda_layer_version" "denas_deps" {
  layer_name               = "${var.environment}-denas-deps"
  filename                 = data.archive_file.denas_deps_layer.output_path
  source_code_hash         = data.archive_file.denas_deps_layer.output_base64sha256
  compatible_runtimes      = ["python3.14"]
  compatible_architectures = ["arm64"]
}

module "denas_interface" {
  source = "./modules/lambda_function"

  name            = local.denas_interface_name
  source_dir      = "${local.lambda_src_dir}/denas-interface/src"
  zip_output_path = "${local.lambda_build_dir}/denas-interface.zip"
  handler         = "denas_interface.handler.lambda_handler"
  layers          = [aws_lambda_layer_version.denas_deps.arn]

  memory_mb          = var.denas_interface_memory_mb
  timeout_seconds    = var.denas_interface_timeout_seconds
  log_retention_days = var.denas_interface_log_retention_days

  environment_variables = {
    DENAS_TABLE_NAME        = aws_dynamodb_table.denas_table.name
    POWERTOOLS_SERVICE_NAME = "denas-interface"
  }

  # Exactly the calls denas-base's interface operations make. PutItem,
  # DeleteItem and ConditionCheckItem cover the Put, Delete and
  # ConditionCheck entries inside TransactWriteItems, which IAM authorizes
  # one by one.
  #
  # No BatchWriteItem: only delete_ledger uses it, and deleting a Ledger is
  # deliberately not an interface operation. Leaving it out keeps "permission
  # to invoke this function" short of "permission to delete a Ledger"
  # (denas-docs architecture/backend/ledger-deletion.md).
  policy_statements = [
    {
      sid = "DENASTableAccess"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:BatchGetItem",
        "dynamodb:Query",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:TransactWriteItems",
        "dynamodb:ConditionCheckItem",
      ]
      resources = local.denas_table_resources
    },
  ]

  # Callers are granted invoke on functions carrying this tag, outside this
  # repo.
  tags = {
    Type = "DENASInterface"
  }
}

module "denas_recurring" {
  source = "./modules/lambda_function"

  name            = local.denas_recurring_name
  source_dir      = "${local.lambda_src_dir}/denas-recurring/src"
  zip_output_path = "${local.lambda_build_dir}/denas-recurring.zip"
  handler         = "denas_recurring.handler.lambda_handler"
  layers          = [aws_lambda_layer_version.denas_deps.arn]

  memory_mb          = var.denas_recurring_memory_mb
  timeout_seconds    = var.denas_recurring_timeout_seconds
  log_retention_days = var.denas_recurring_log_retention_days

  environment_variables = {
    DENAS_TABLE_NAME          = aws_dynamodb_table.denas_table.name
    DENAS_STOP_MARGIN_SECONDS = tostring(var.denas_recurring_stop_margin_seconds)
    POWERTOOLS_SERVICE_NAME   = "denas-recurring"
  }

  # Exactly the calls run_due_rules makes: the RULESDUE query on GSI1, reads
  # of a Rule and the Accounts its template names, each occurrence's
  # transaction (Put the Transaction, Update the Rule and the balances), and
  # the UpdateItem that marks a Rule FAILED. It never deletes, and its
  # transactions hold no ConditionCheck.
  policy_statements = [
    {
      sid = "DENASTableAccess"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:BatchGetItem",
        "dynamodb:Query",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:TransactWriteItems",
      ]
      resources = local.denas_table_resources
    },
  ]
}
