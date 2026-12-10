# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

"""Delete a Ledger and everything in it, permanently. OPERATOR ONLY.

Deleting a Ledger is deliberately not a denas-interface operation, and
denas-interface's role has no BatchWriteItem (denas-docs
architecture/backend/ledger-deletion.md). This script runs denas-base's
delete_ledger against a deployed table with the operator's own AWS
credentials, so IAM on those credentials is the only guard.

Before deleting it shows which AWS account and table it is about to touch,
how many rows of each kind the Ledger has, and whether point-in-time recovery
could bring it back, then asks the operator to type the Ledger id back.
--yes skips the question, for non-interactive use; --dry-run stops after the
counts.

delete_ledger is safe to re-run: the Ledger row goes last, so an interrupted
delete leaves the Ledger listed and its id taken, and running this again
finishes the job.
"""

import argparse
import logging
import sys

import boto3
from aws_lambda_powertools import Logger
from botocore.exceptions import BotoCoreError, ClientError
from denas_base.const import (
    ACCOUNT_NAME_SK_PREFIX,
    ACCOUNT_SK_PREFIX,
    LEDGER_SK,
    RULE_SK_PREFIX,
    TXN_SK_PREFIX,
)
from denas_base.errors import DDBError, DDBMissingError
from denas_base.manager import DENASBase
from denas_base.util import validate_ledger_id

# Row kinds in the order delete_ledger removes them, with the sort key group
# each is stored under (denas-docs architecture/backend/table.md) and the
# DeleteLedgerResult field that counts it.
ROW_KINDS = (
    ("rules", "Recurring Rules", RULE_SK_PREFIX),
    ("transactions", "Transactions", TXN_SK_PREFIX),
    ("name_markers", "Account name markers", ACCOUNT_NAME_SK_PREFIX),
    ("accounts", "Accounts", ACCOUNT_SK_PREFIX),
    ("ledger", "Ledger row", LEDGER_SK),
)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2      # argparse's own exit code for bad arguments


def table_name_for(environment):
    """The table infra/dynamodb.tf deploys for an environment."""
    return f"{environment}-denas-table"


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="denas-delete-ledger",
        description=(
            "Permanently delete a DENAS Ledger and everything in it, with "
            "your own AWS credentials. Shows what will be deleted and asks "
            "you to type the Ledger id back before deleting anything."),
    )
    parser.add_argument(
        "environment",
        help="environment the table belongs to; the table is "
             "<environment>-denas-table")
    parser.add_argument("ledger_id", help="id of the Ledger to delete")
    parser.add_argument(
        "--profile",
        help="AWS profile to use (default: the usual AWS credential chain)")
    parser.add_argument(
        "--region", help="AWS region of the table (default: your AWS config)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--yes", action="store_true",
        help="delete without asking, for non-interactive use")
    mode.add_argument(
        "--dry-run", action="store_true",
        help="show what would be deleted and stop")
    return parser.parse_args(argv)


def count_rows(dynamodb_client, table_name, ledger_id):
    """Count the Ledger's rows by kind, from one ConsistentRead pass over its
    partition (keys only).

    Returns:
        dict: ROW_KINDS field -> count, plus "other" for rows in no group
            delete_ledger knows, which it would never remove
    """
    params = {
        "TableName": table_name,
        "KeyConditionExpression": "#pk = :pk",
        "ExpressionAttributeNames": {"#pk": "PK", "#sk": "SK"},
        "ExpressionAttributeValues": {":pk": {"S": f"LEDGER#{ledger_id}"}},
        "ProjectionExpression": "#sk",
        "ConsistentRead": True,
    }
    counts = dict.fromkeys([field for field, _, _ in ROW_KINDS], 0)
    counts["other"] = 0
    while True:
        resp = dynamodb_client.query(**params)
        for item in resp.get("Items", []):
            counts[_kind(item["SK"]["S"])] += 1
        if not resp.get("LastEvaluatedKey"):
            return counts
        params["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def _kind(sk):
    for field, _, prefix in ROW_KINDS:
        if sk == prefix or (prefix.endswith("#") and sk.startswith(prefix)):
            return field
    return "other"


def recovery_status(dynamodb_client, table_name):
    """Whether point-in-time recovery could bring the Ledger back, as a line
    for the operator. Best effort: a missing permission only says so."""
    try:
        resp = dynamodb_client.describe_continuous_backups(
            TableName=table_name)
    except (ClientError, BotoCoreError) as exc:
        return f"unknown ({exc})"
    pitr = resp["ContinuousBackupsDescription"].get(
        "PointInTimeRecoveryDescription", {})
    if pitr.get("PointInTimeRecoveryStatus") != "ENABLED":
        return "OFF: a deleted Ledger can't be recovered"
    days = pitr.get("RecoveryPeriodInDays", 35)
    return (f"on, {days} days (restores the whole table into a new one; "
            "see denas-docs ledger-deletion.md)")


def caller_identity(session):
    """The AWS account and principal the credentials belong to, so the
    operator can see which account they are about to delete from."""
    try:
        resp = session.client("sts").get_caller_identity()
    except (ClientError, BotoCoreError) as exc:
        return f"unknown ({exc})"
    return f"{resp['Account']} as {resp['Arn']}"


def confirm(ledger_id):
    """Ask the operator to type the Ledger id back. Refuses without a
    terminal, so a pipe or a job can't confirm by accident."""
    if not sys.stdin.isatty():
        print("Not a terminal, so can't ask for confirmation; pass --yes to "
              "delete without asking.", file=sys.stderr)
        return False
    try:
        answer = input(f"Type the Ledger id ({ledger_id}) to delete it: ")
    except EOFError:
        return False
    return answer.strip() == ledger_id


def make_logger():
    """denas-base logs through a Powertools Logger. Send its JSON to stderr,
    so stdout holds only what this script prints."""
    return Logger(service="denas-delete-ledger",
                  logger_handler=logging.StreamHandler(sys.stderr))


def main(argv=None, *, session=None):
    args = parse_args(argv)
    try:
        validate_ledger_id(args.ledger_id)
    except DDBError as exc:
        print(f"Invalid ledger id: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if session is None:
        session = boto3.Session(profile_name=args.profile,
                                region_name=args.region)
    client = session.client("dynamodb")
    table_name = table_name_for(args.environment)

    try:
        counts = count_rows(client, table_name, args.ledger_id)
    except (ClientError, BotoCoreError) as exc:
        print(f"Couldn't read Ledger {args.ledger_id} from {table_name}: "
              f"{exc}", file=sys.stderr)
        return EXIT_FAILED

    print(f"AWS account:   {caller_identity(session)}")
    print(f"Table:         {table_name} ({client.meta.region_name})")
    print(f"Ledger:        {args.ledger_id}")
    print(f"Recovery:      {recovery_status(client, table_name)}")
    print("Rows to delete, in this order:")
    for field, label, _ in ROW_KINDS:
        print(f"  {label + ':':<22} {counts[field]}")

    if not any(counts.values()):
        print(f"Ledger not found: {args.ledger_id}", file=sys.stderr)
        return EXIT_FAILED
    if counts["other"]:
        # delete_ledger would remove everything else, then give up with the
        # Ledger row still in place: refuse before touching anything.
        print(f"The Ledger also has {counts['other']} row(s) in no group "
              "delete_ledger knows, which it can't remove. Nothing deleted.",
              file=sys.stderr)
        return EXIT_FAILED
    if not counts["ledger"]:
        print("The Ledger row is already gone: an earlier delete got this "
              "far; this finishes it.")

    if args.dry_run:
        print("Dry run: nothing deleted.")
        return EXIT_OK

    print("The Ledger should not be in use while it is deleted; nothing "
          "stops writes meanwhile.")
    if not args.yes and not confirm(args.ledger_id):
        print("Not confirmed. Nothing deleted.", file=sys.stderr)
        return EXIT_FAILED

    denas = DENASBase(dynamodb_client=client, table_name=table_name,
                      logger=make_logger())
    try:
        result = denas.delete_ledger(ledger_id=args.ledger_id)
    except DDBMissingError:
        # Gone between the count and the delete: someone else deleted it.
        print(f"Ledger not found: {args.ledger_id}", file=sys.stderr)
        return EXIT_FAILED
    except DDBError as exc:
        print(f"Delete failed: {exc}\nThe Ledger row is deleted last, so "
              "the Ledger is still listed; running this again is safe and "
              "finishes the job.", file=sys.stderr)
        return EXIT_FAILED

    print(f"Deleted Ledger {args.ledger_id} in {result.passes} pass(es):")
    for field, label, _ in ROW_KINDS:
        print(f"  {label + ':':<22} {getattr(result, field)}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
