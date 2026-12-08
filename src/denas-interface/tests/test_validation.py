# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import pytest


def error_type(response):
    assert response["ok"] is False
    assert set(response["error"]) == {"type", "message"}
    return response["error"]["type"]


@pytest.mark.parametrize("event", [
    None,
    "list_ledgers",
    {},
    {"operation": 1},
    {"operation": "list_ledgers", "params": []},
    {"operation": "list_ledgers", "extra": True},
])
def test_malformed_envelope_is_invalid_request(interface, event):
    assert error_type(interface.handle_event(event)) == "InvalidRequest"


def test_params_default_to_empty(interface):
    response = interface.handle_event({"operation": "list_ledgers"})
    assert response == {"ok": True, "data": {"items": [], "cursor": None}}


@pytest.mark.parametrize("operation", [
    "no_such_operation", "delete_ledger", "run_due_rules", "catch_up_rule",
    "resolve_account_id", "_get_rule",
])
def test_unlisted_operation_is_unknown(invoke, operation):
    assert error_type(invoke(operation)) == "UnknownOperation"


@pytest.mark.parametrize("operation, params", [
    ("get_ledger", {}),                                    # missing
    ("get_ledger", {"ledger_id": 1}),                      # wrong type
    ("get_ledger", {"ledger_id": "home", "x": 1}),         # unknown
    ("list_ledgers", {"limit": 0}),                        # below 1
    ("list_ledgers", {"limit": 101}),                      # above 100
    ("create_rule", {"ledger_id": "home", "name": "n", "rrule": "FREQ=DAILY",
                     "start_date": "2026-01-01", "lines": [],
                     "creator": "c", "today": "2030-01-01"}),  # hidden
    ("retry_rule", {"ledger_id": "home", "rule_id": "r", "creator": "c",
                    "catch_up_limit": 1000}),              # hidden
    ("create_transaction", {"ledger_id": "home", "txn_date": "2026-12-01",
                            "lines": [], "creator": "c",
                            "source": "RECURRING"}),       # not a caller's
])
def test_bad_params_are_invalid_params(invoke, operation, params):
    assert error_type(invoke(operation, **params)) == "InvalidParams"


def test_value_rules_are_denas_bases(invoke):
    """Schemas check shape only; a value rule fails in denas-base."""
    response = invoke("get_ledger", ledger_id="not#valid")
    assert error_type(response) == "DDBArgsError"
