# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

variable "aws_region" {
  type        = string
  description = "AWS Region"
}

variable "environment" {
  type        = string
  description = "Environment"
}

variable "denas_table_on_demand_read_request_units" {
  type        = number
  description = "Max read request units for the denas table (assumes on-demand mode)"
}

variable "denas_table_on_demand_write_request_units" {
  type        = number
  description = "Max write request units for the denas table (assumes on-demand mode)"
}

variable "denas_table_point_in_time_recovery" {
  type        = bool
  description = "Whether point-in-time recovery is on for the denas table. Without it a Ledger deleted by mistake can't be recovered"
  default     = true
}

variable "denas_table_point_in_time_recovery_days" {
  type        = number
  description = "How far back point-in-time recovery reaches, 1 to 35 days"
  default     = 35

  validation {
    condition     = var.denas_table_point_in_time_recovery_days >= 1 && var.denas_table_point_in_time_recovery_days <= 35
    error_message = "denas_table_point_in_time_recovery_days must be between 1 and 35."
  }
}

variable "denas_interface_memory_mb" {
  type        = number
  description = "Memory (MB) allocated to the denas-interface Lambda"
}

variable "denas_interface_timeout_seconds" {
  type        = number
  description = "Invocation timeout (seconds) for the denas-interface Lambda. create_rule and retry_rule write up to 100 occurrences in one call"
}

variable "denas_interface_log_retention_days" {
  type        = number
  description = "CloudWatch Logs retention period for the denas-interface Lambda"
}

variable "denas_recurring_memory_mb" {
  type        = number
  description = "Memory (MB) allocated to the denas-recurring Lambda"
}

variable "denas_recurring_timeout_seconds" {
  type        = number
  description = "Invocation timeout (seconds) for the denas-recurring Lambda, at most 900. Generous, so one daily run normally clears every due Rule"

  validation {
    condition     = var.denas_recurring_timeout_seconds <= 900
    error_message = "Lambda's timeout is at most 900 seconds."
  }
}

variable "denas_recurring_stop_margin_seconds" {
  type        = number
  description = "denas-recurring stops starting new occurrences this many seconds before its timeout, so it returns its summary rather than being killed. Must be well under denas_recurring_timeout_seconds"
}

variable "denas_recurring_log_retention_days" {
  type        = number
  description = "CloudWatch Logs retention period for the denas-recurring Lambda"
}

variable "denas_recurring_schedule_expression" {
  type        = string
  description = "EventBridge schedule expression for the daily denas-recurring run, in UTC"
}

variable "alarm_actions" {
  type        = list(string)
  description = "ARNs (e.g. SNS topics) notified when an alarm changes state"
  default     = []
}
