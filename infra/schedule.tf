# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

# Runs denas-recurring once a day (denas-docs architecture/backend/recurring.md).
# Occurrences are due on UTC dates, so the default fires just after midnight
# UTC. EventBridge invokes asynchronously, and Lambda retries a failed
# invocation; a rerun is harmless, since each occurrence is created exactly
# once whichever run gets to it.
resource "aws_cloudwatch_event_rule" "denas_recurring" {
  name                = local.denas_recurring_name
  description         = "Daily run of ${local.denas_recurring_name}: creates the Transactions Recurring Rules have come due for"
  schedule_expression = var.denas_recurring_schedule_expression
}

resource "aws_cloudwatch_event_target" "denas_recurring" {
  rule = aws_cloudwatch_event_rule.denas_recurring.name
  arn  = module.denas_recurring.function_arn
}

resource "aws_lambda_permission" "denas_recurring_schedule" {
  statement_id  = "AllowDailySchedule"
  action        = "lambda:InvokeFunction"
  function_name = module.denas_recurring.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.denas_recurring.arn
}
