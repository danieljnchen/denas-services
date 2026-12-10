# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

"""The daily job: create every Recurring Rule occurrence that has come due.

EventBridge invokes this once a day (infra/schedule.tf). All the work is
denas-base's run_due_rules; this module only decides when to stop.

Stopping early is always safe: each occurrence is written with the Rule's
advanced next_date in one DynamoDB transaction, so the next run (or a
retry_rule) picks up exactly where this one left off. The function's timeout
is generous so one run normally finishes the backlog, and should_stop trips
DENAS_STOP_MARGIN_SECONDS before it, so the run returns its result instead of
being killed mid-occurrence. Being killed would also be safe, just noisier.

A Rule that fails (FAILED, e.g. a closed Account) is a caller-fixable state,
not a fault, and is only logged. One that errors is logged at error level by
denas-base, which infra/alarms.tf alarms on; one held up by lasting
contention is only warned about, and is left due for the next run. Anything that escapes -- the
RULESDUE query failing -- fails the invocation, which is alarmed on too, and
EventBridge's async retries simply run the job again.
"""

import os

import boto3
from aws_lambda_powertools import Logger
from denas_base.manager import DENASBase

logger = Logger()

denas = DENASBase(
    dynamodb_client=boto3.client("dynamodb"),
    table_name=os.environ["DENAS_TABLE_NAME"],
    logger=logger,
)

STOP_MARGIN_MS = int(os.environ.get("DENAS_STOP_MARGIN_SECONDS", "60")) * 1000


def stop_checker(context, margin_ms=STOP_MARGIN_MS):
    """A should_stop for run_due_rules: True once less than margin_ms of the
    invocation's time is left."""
    def should_stop():
        return context.get_remaining_time_in_millis() < margin_ms
    return should_stop


@logger.inject_lambda_context
def lambda_handler(event, context):
    result = denas.run_due_rules(should_stop=stop_checker(context))
    summary = {
        "rules_seen": result.rules_seen,
        "txns_created": result.txns_created,
        "failed_rule_ids": result.failed_rule_ids,
        "errored_rule_ids": result.errored_rule_ids,
        "stopped_early": result.stopped_early,
    }

    if result.stopped_early:
        # Nothing is lost; the next run carries on. Repeated, it means the
        # backlog outgrows one run.
        logger.warning("Stopped before every due Rule was caught up",
                       **summary)
    else:
        logger.info("Caught up every due Rule", **summary)

    return summary
