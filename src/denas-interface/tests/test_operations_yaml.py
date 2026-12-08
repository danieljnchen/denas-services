# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import inspect

import pytest
import yaml
from denas_base.manager import DENASBase
from denas_base.types import AccountStatus, RuleStatus, TxnSource

from denas_interface.manager import (
    DEFAULT_OPERATIONS,
    FORBIDDEN_METHODS,
    InterfaceManager,
)

EXPECTED_OPERATIONS = {
    "create_ledger", "get_ledger", "list_ledgers", "update_ledger",
    "dump_ledger",
    "create_account", "get_account", "list_accounts", "update_account",
    "rename_account", "move_account", "close_account", "reopen_account",
    "delete_account",
    "create_transaction", "get_transaction", "get_transaction_history",
    "list_transactions", "list_review_queue", "edit_transaction",
    "delete_transaction",
    "create_rule", "get_rule", "list_rules", "rename_rule", "retry_rule",
    "end_rule",
}

# Keyword arguments deliberately not exposed: a test override of "today",
# and the per-call catch-up cap the docs promise callers.
HIDDEN_PARAMS = {
    "create_rule": {"today", "catch_up_limit"},
    "retry_rule": {"today", "catch_up_limit"},
}

ENTRIES = yaml.safe_load(DEFAULT_OPERATIONS.read_text())["operations"]


def test_lists_exactly_the_expected_operations():
    methods = [entry["method"] for entry in ENTRIES]
    assert len(methods) == len(set(methods))
    assert set(methods) == EXPECTED_OPERATIONS


def test_forbidden_methods_are_not_listed():
    assert not FORBIDDEN_METHODS & EXPECTED_OPERATIONS


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: e["method"])
def test_schema_matches_signature(entry):
    method = entry["method"]
    params = inspect.signature(getattr(DENASBase, method)).parameters.values()
    kwonly = [p for p in params if p.kind is inspect.Parameter.KEYWORD_ONLY]
    assert len(kwonly) == len(params) - 1, \
        "all params besides self must be keyword-only"

    hidden = HIDDEN_PARAMS.get(method, set())
    exposed = [p for p in kwonly if p.name not in hidden]
    # A hidden param must have a default, or the method couldn't be called.
    assert all(p.default is not p.empty for p in kwonly if p.name in hidden)

    schema = entry["schema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {p.name for p in exposed}
    assert set(schema["required"]) == {p.name for p in exposed
                                       if p.default is p.empty}

    # Paginated methods, and only those, take a cursor.
    assert entry.get("paginated", False) == ("cursor" in schema["properties"])


# Enums in the schemas, checked against denas-base's so a new value can't be
# refused at the door. source leaves out RECURRING, which only a Rule sets.
ENUM_PARAMS = {
    ("list_accounts", "status"): set(AccountStatus),
    ("list_rules", "status"): set(RuleStatus),
    ("create_transaction", "source"): set(TxnSource) - {TxnSource.RECURRING},
}


@pytest.mark.parametrize("method, param", sorted(ENUM_PARAMS))
def test_enums_match_denas_base(method, param):
    entry = next(e for e in ENTRIES if e["method"] == method)
    assert set(entry["schema"]["properties"][param]["enum"]) == \
        ENUM_PARAMS[(method, param)]


def test_every_list_result_is_marked():
    """Methods returning a whole list are marked listing, so every list
    reaches the caller as {"items", "cursor"}."""
    listing = {e["method"] for e in ENTRIES if e.get("listing")}
    assert listing == {"list_accounts", "get_transaction_history"}


@pytest.mark.parametrize("markers", [
    {"paginated": True, "listing": True},
    {"paginated": True, "returns": ["a", "b"]},
    {"listing": True, "returns": ["a", "b"]},
])
def test_rejects_combined_shape_markers(tmp_path, mgr, logger, markers):
    path = tmp_path / "operations.yaml"
    path.write_text(yaml.safe_dump({"operations": [
        {"method": "list_ledgers", **markers, "schema": {"type": "object"}}]}))

    with pytest.raises(ValueError, match="list_ledgers"):
        InterfaceManager(mgr, logger, operations=path)


@pytest.mark.parametrize("entry", [
    {"returns": "dict"},
    {"returns": []},
    {"returns": ["ledger", ""]},
    {"returns": ["ledger", "ledger"]},
    {"paginated": "yes"},
    {"listing": 1},
])
def test_rejects_malformed_shape_markers(tmp_path, mgr, logger, entry):
    path = tmp_path / "operations.yaml"
    path.write_text(yaml.safe_dump({"operations": [
        {"method": "create_ledger", **entry, "schema": {"type": "object"}}]}))

    with pytest.raises(ValueError, match="create_ledger"):
        InterfaceManager(mgr, logger, operations=path)


@pytest.mark.parametrize("method", [
    *sorted(FORBIDDEN_METHODS), "_get_rule", "resolve_account_id_typo",
])
def test_rejects_non_invokable_methods(tmp_path, mgr, logger, method):
    path = tmp_path / "operations.yaml"
    path.write_text(yaml.safe_dump(
        {"operations": [{"method": method, "schema": {"type": "object"}}]}))

    with pytest.raises(ValueError, match=method):
        InterfaceManager(mgr, logger, operations=path)
