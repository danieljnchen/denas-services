# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

output "denas_table_name" {
  value       = aws_dynamodb_table.denas_table.name
  description = "Name of the denas DynamoDB table"
}

output "denas_table_arn" {
  value       = aws_dynamodb_table.denas_table.arn
  description = "ARN of the denas DynamoDB table, for operator access such as ledger deletion"
}

output "denas_interface_function_name" {
  value       = module.denas_interface.function_name
  description = "Name of the denas-interface Lambda, for denas-cli invoke configuration"
}

output "denas_interface_function_arn" {
  value       = module.denas_interface.function_arn
  description = "ARN of the denas-interface Lambda"
}

output "denas_recurring_function_name" {
  value       = module.denas_recurring.function_name
  description = "Name of the daily denas-recurring Lambda"
}

output "denas_ledger_deletion_policy_arn" {
  value       = aws_iam_policy.denas_ledger_deletion.arn
  description = "ARN of the IAM policy denas-delete-ledger needs, to attach to an operator outside this repo"
}
