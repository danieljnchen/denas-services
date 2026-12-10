# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

# DENAS has no queues to back up, so these watch the two functions directly.
# Every alarm notifies var.alarm_actions.
locals {
  denas_functions = {
    interface = module.denas_interface
    recurring = module.denas_recurring
  }
}

# An invocation that failed outright. For denas-interface that is a bug: every
# error DENAS expects comes back as an ok: false response. For
# denas-recurring it means the run itself failed, e.g. the RULESDUE query.
resource "aws_cloudwatch_metric_alarm" "function_errors" {
  for_each = local.denas_functions

  alarm_name          = "${each.value.function_name}-errors"
  alarm_description   = "${each.value.function_name} invocations failed. Check its logs."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = each.value.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions
  ok_actions    = var.alarm_actions
}

# Error-level log lines, which the invocation survives: a DDBInternalError
# behind an "Internal error" response from denas-interface, or a Rule
# denas-recurring couldn't catch up and left for the next run. Powertools
# logs JSON with a "level" field.
resource "aws_cloudwatch_log_metric_filter" "logged_errors" {
  for_each = local.denas_functions

  name           = "${each.value.function_name}-logged-errors"
  log_group_name = each.value.log_group_name
  pattern        = "{ $.level = \"ERROR\" }"

  metric_transformation {
    name          = "${each.value.function_name}-logged-errors"
    namespace     = "DENAS"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "logged_errors" {
  for_each = local.denas_functions

  alarm_name          = "${each.value.function_name}-logged-errors"
  alarm_description   = "${each.value.function_name} logged errors. Check its logs."
  namespace           = "DENAS"
  metric_name         = aws_cloudwatch_log_metric_filter.logged_errors[each.key].metric_transformation[0].name
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions
  ok_actions    = var.alarm_actions
}

# The daily run didn't happen at all, e.g. the schedule was disabled. No
# occurrence is lost (the next run catches up), but nothing else would say
# so. Missing data counts as missing a run.
resource "aws_cloudwatch_metric_alarm" "recurring_not_run" {
  alarm_name          = "${module.denas_recurring.function_name}-not-run"
  alarm_description   = "${module.denas_recurring.function_name} was not invoked in the last day. Check its schedule."
  namespace           = "AWS/Lambda"
  metric_name         = "Invocations"
  dimensions          = { FunctionName = module.denas_recurring.function_name }
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching"

  alarm_actions = var.alarm_actions
  ok_actions    = var.alarm_actions
}
