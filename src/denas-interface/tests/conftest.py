# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import boto3
import pytest
from aws_lambda_powertools import Logger
from denas_base.manager import DENASBase
from moto import mock_aws

from denas_interface.manager import InterfaceManager

TABLE_NAME = "test-denas-table"
REGION = "us-east-1"
LEDGER_ID = "home"
CREATOR = "tester"


@pytest.fixture
def aws_environment(monkeypatch):
    """Fake credentials so a misconfigured test cannot reach real AWS."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)


@pytest.fixture
def mocked_aws(aws_environment):
    with mock_aws():
        yield


@pytest.fixture
def table_name():
    return TABLE_NAME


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
def dynamodb_client(mocked_aws, table_name):
    """The table as infra/dynamodb.tf deploys it: PK/SK and two GSIs that
    project ALL attributes."""
    client = boto3.client("dynamodb", region_name=REGION)
    client.create_table(
        TableName=table_name,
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
def logger():
    return Logger(service="denas-interface-test", level="DEBUG")


@pytest.fixture
def mgr(dynamodb_client, table_name, logger):
    return DENASBase(dynamodb_client=dynamodb_client, table_name=table_name,
                     logger=logger)


@pytest.fixture
def interface(mgr, logger):
    return InterfaceManager(mgr, logger)


@pytest.fixture
def invoke(interface):
    def _invoke(operation, **params):
        return interface.handle_event({"operation": operation,
                                       "params": params})
    return _invoke


@pytest.fixture
def ok(invoke):
    """Invoke and return data, failing the test on an error envelope."""
    def _ok(operation, **params):
        response = invoke(operation, **params)
        assert response["ok"], response
        return response["data"]
    return _ok


@pytest.fixture
def ledger(ok):
    """A USD Ledger with a few Accounts, created through the interface."""
    data = ok("create_ledger", ledger_id=LEDGER_ID, name="Home",
              description="household", currency="USD", decimals=2,
              creator=CREATOR)
    for parent, name in [("Assets", "Checking"), ("Liabilities", "Visa"),
                         ("Expenses", "Groceries")]:
        ok("create_account", ledger_id=LEDGER_ID, parent=parent, name=name,
           creator=CREATOR)
    return data
