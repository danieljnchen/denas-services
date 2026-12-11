# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import datetime as dt

import boto3
import pytest
from aws_lambda_powertools import Logger
from denas_base.manager import DENASBase
from moto import mock_aws

ENVIRONMENT = "test"
TABLE_NAME = "test-denas-table"     # delete_ledger.table_name_for(ENVIRONMENT)
REGION = "us-east-1"
LEDGER_ID = "home"
OTHER_LEDGER_ID = "office"
CREATOR = "tester"

RENT = [{"account": "Expenses:Rent", "amount": 100},
        {"account": "Assets:Checking", "amount": -100}]


@pytest.fixture
def aws_environment(monkeypatch):
    """Fake credentials so a misconfigured test cannot reach real AWS."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture
def mocked_aws(aws_environment):
    with mock_aws():
        yield


def _gsi(name):
    return {
        "IndexName": name,
        "KeySchema": [
            {"AttributeName": f"{name}PK", "KeyType": "HASH"},
            {"AttributeName": f"{name}SK", "KeyType": "RANGE"},
        ],
        "Projection": {"ProjectionType": "ALL"},
    }


@pytest.fixture
def session(mocked_aws):
    """What main() would build from the operator's credentials."""
    return boto3.Session(region_name=REGION)


@pytest.fixture
def dynamodb_client(session):
    """The table as infra/dynamodb.tf deploys it: PK/SK and two GSIs that
    project ALL attributes."""
    client = session.client("dynamodb")
    client.create_table(
        TableName=TABLE_NAME,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": attr, "AttributeType": "S"}
            for attr in ("PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[_gsi("GSI1"), _gsi("GSI2")],
    )
    return client


@pytest.fixture
def mgr(dynamodb_client):
    return DENASBase(dynamodb_client=dynamodb_client, table_name=TABLE_NAME,
                     logger=Logger(service="denas-operator-test",
                                   level="DEBUG"))


def make_ledger(mgr, ledger_id, txns):
    """A Ledger with Assets:Checking, Expenses:Rent, a Recurring Rule with
    no occurrences yet, and txns Transactions.

    Rows: 1 Ledger, 7 Accounts, 7 name markers, 1 Rule, txns Transactions.
    """
    mgr.create_ledger(ledger_id=ledger_id, name=ledger_id.title(),
                      description="", currency="USD", decimals=2,
                      creator=CREATOR)
    for parent, name in [("Assets", "Checking"), ("Expenses", "Rent")]:
        mgr.create_account(ledger_id=ledger_id, parent=parent, name=name,
                           creator=CREATOR)
    today = dt.datetime.now(dt.UTC).date()
    mgr.create_rule(ledger_id=ledger_id, name="Rent", rrule="FREQ=MONTHLY",
                    start_date=today + dt.timedelta(days=30), lines=RENT,
                    creator=CREATOR)
    for _ in range(txns):
        mgr.create_transaction(ledger_id=ledger_id, txn_date=today,
                               lines=RENT, creator=CREATOR)


@pytest.fixture
def ledger(mgr):
    """The Ledger to delete, with enough Transactions to need more than one
    25-row BatchWriteItem, and a second Ledger that must survive."""
    make_ledger(mgr, LEDGER_ID, txns=30)
    make_ledger(mgr, OTHER_LEDGER_ID, txns=2)
