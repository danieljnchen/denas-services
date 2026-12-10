# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import importlib
import json
from types import SimpleNamespace

import pytest

CONTEXT = SimpleNamespace(
    function_name="denas-interface",
    memory_limit_in_mb=256,
    invoked_function_arn=("arn:aws:lambda:us-east-1:123456789012:function:"
                          "denas-interface"),
    aws_request_id="request-id",
)


@pytest.fixture
def handler(monkeypatch, dynamodb_client, table_name):
    monkeypatch.setenv("DENAS_TABLE_NAME", table_name)
    import denas_interface.handler
    return importlib.reload(denas_interface.handler)


def test_lambda_handler_dispatches(handler):
    response = handler.lambda_handler({"operation": "list_ledgers"}, CONTEXT)
    assert response == {"ok": True, "data": {"items": [], "cursor": None}}


def test_response_is_json_encodable(handler):
    """The Lambda runtime JSON-encodes the return value, so enums, bytes (a
    dumped Transaction's history) and structs (decoded history entries) must
    already be plain types."""
    def call(operation, **params):
        response = handler.lambda_handler(
            {"operation": operation, "params": params}, CONTEXT)
        assert response["ok"], response
        json.dumps(response)
        return response["data"]

    call("create_ledger", ledger_id="home", name="Home", description="",
         currency="USD", decimals=2, creator="c")
    txn = call("create_transaction", ledger_id="home", txn_date="2026-12-01",
               creator="c", lines=[{"account": "Assets", "amount": 100},
                                   {"account": "Equity", "amount": 100}])
    call("get_transaction", ledger_id="home", txn_id=txn["txn_id"],
         history=True)
    call("dump_ledger", ledger_id="home")


def test_unexpected_error_propagates(handler, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(handler.manager._denas, "list_ledgers", boom)

    with pytest.raises(RuntimeError, match="boom"):
        handler.lambda_handler({"operation": "list_ledgers"}, CONTEXT)
