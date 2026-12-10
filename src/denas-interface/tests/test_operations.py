# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

"""Each operation end to end against moto, through handle_event.

These check the wiring and the response shapes, not denas-base's rules,
which denas-base's own suite covers; a few refusals are here to show how
each kind of error reaches the caller.
"""

import base64
import datetime as dt
import gzip
import json

import pytest
from botocore.exceptions import ClientError
from denas_base.errors import DDBCorruptedError, DDBInternalError

LEDGER_ID = "home"      # conftest.LEDGER_ID, the ledger fixture's
CREATOR = "tester"

KEY_ATTRS = {"PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK"}


def assert_no_keys(item):
    assert not KEY_ATTRS & set(item), item


def lines(*pairs, key="account"):
    return [{key: account, "amount": amount} for account, amount in pairs]


@pytest.fixture
def txn(ok, ledger):
    return ok("create_transaction", ledger_id=LEDGER_ID,
              txn_date="2026-12-03", creator=CREATOR, payee="Costco",
              lines=lines(("Expenses:Groceries", 8000),
                          ("Liabilities:Visa", 8000)))


# --- Ledgers -----------------------------------------------------------------

def test_create_ledger_returns_ledger_and_top_level_accounts(ledger):
    assert set(ledger) == {"ledger", "accounts"}
    assert ledger["ledger"]["ledger_id"] == LEDGER_ID
    assert ledger["ledger"]["type"] == "LedgerInfo"
    assert [a["name"] for a in ledger["accounts"]] == [
        "Assets", "Liabilities", "Equity", "Income", "Expenses"]
    assert_no_keys(ledger["ledger"])
    for account in ledger["accounts"]:
        assert_no_keys(account)


def test_get_list_and_update_ledger(ok, ledger):
    assert ok("get_ledger", ledger_id=LEDGER_ID)["name"] == "Home"

    page = ok("list_ledgers", limit=1)
    assert [i["ledger_id"] for i in page["items"]] == [LEDGER_ID]
    assert "cursor" in page

    updated = ok("update_ledger", ledger_id=LEDGER_ID, name="House",
                 version=1)
    assert (updated["name"], updated["version"]) == ("House", 2)


def test_stale_version_is_a_version_conflict(invoke, ledger):
    response = invoke("update_ledger", ledger_id=LEDGER_ID, name="x",
                      version=7)
    assert response["error"]["type"] == "DDBVersionConflictError"


def test_existing_ledger_is_exists_error(invoke, ledger):
    response = invoke("create_ledger", ledger_id=LEDGER_ID, name="Again",
                      description="", currency="USD", decimals=2,
                      creator=CREATOR)
    assert response == {"ok": False, "error": {
        "type": "DDBExistsError", "message": response["error"]["message"]}}


def test_dump_ledger_pages_every_row_kind(ok, txn):
    items, cursor = [], None
    while True:
        page = ok("dump_ledger", ledger_id=LEDGER_ID, limit=5,
                  **({"cursor": cursor} if cursor else {}))
        items += page["items"]
        cursor = page["cursor"]
        if cursor is None:
            break

    kinds = {item["type"] for item in items}
    assert {"LedgerInfo", "Account", "Transaction"} <= kinds
    # Name markers are an index of the live Accounts, rebuilt on restore.
    assert "AccountNameMarker" not in kinds
    for item in items:
        assert_no_keys(item)

    since = ok("dump_ledger", ledger_id=LEDGER_ID, since=txn["updated_at"])
    assert txn["txn_id"] in {i.get("txn_id") for i in since["items"]}


# --- Accounts ----------------------------------------------------------------

def test_create_and_get_account_by_path_or_id(ok, ledger):
    created = ok("create_account", ledger_id=LEDGER_ID,
                 parent="Expenses:Groceries", name="Costco",
                 creator=CREATOR, description="warehouse")
    assert created["path"] == "Expenses:Groceries:Costco"
    assert_no_keys(created)

    by_path = ok("get_account", ledger_id=LEDGER_ID,
                 account="expenses:groceries:costco")
    by_id = ok("get_account", ledger_id=LEDGER_ID,
               account=created["account_id"])
    assert by_path["account_id"] == by_id["account_id"]
    assert by_id["total"] == 0


def test_list_accounts_is_one_page(ok, ledger, txn):
    data = ok("list_accounts", ledger_id=LEDGER_ID)
    assert data["cursor"] is None
    paths = [a["path"] for a in data["items"]]
    assert paths == sorted(paths)
    expenses = next(a for a in data["items"] if a["path"] == "Expenses")
    assert (expenses["balance"], expenses["total"]) == (0, 8000)


def test_list_accounts_filters(ok, invoke, ledger, txn):
    ok("create_account", ledger_id=LEDGER_ID, parent="Expenses:Groceries",
       name="Costco", creator=CREATOR)
    subtree = ok("list_accounts", ledger_id=LEDGER_ID,
                 account="Expenses:Groceries")
    assert [a["path"] for a in subtree["items"]] == [
        "Expenses:Groceries", "Expenses:Groceries:Costco"]

    ok("close_account", ledger_id=LEDGER_ID,
       account="Expenses:Groceries:Costco")
    closed = ok("list_accounts", ledger_id=LEDGER_ID, status="CLOSED")
    assert [a["path"] for a in closed["items"]] == [
        "Expenses:Groceries:Costco"]

    refused = invoke("list_accounts", ledger_id=LEDGER_ID, status="DELETED")
    assert refused["error"]["type"] == "DDBArgsError"
    assert invoke("list_accounts", ledger_id=LEDGER_ID,
                  status="GONE")["error"]["type"] == "InvalidParams"


def test_account_lifecycle(ok, invoke, ledger):
    path = "Assets:Checking"
    ok("update_account", ledger_id=LEDGER_ID, account=path,
       creator=CREATOR, description="joint")
    cleared = ok("update_account", ledger_id=LEDGER_ID, account=path,
                 creator=CREATOR, description=None)
    assert cleared["description"] is None

    ok("create_account", ledger_id=LEDGER_ID, parent="Assets",
       name="Savings", creator=CREATOR)
    renamed = ok("update_account", ledger_id=LEDGER_ID, account=path,
                 creator=CREATOR, name="Current", description="main")
    assert (renamed["name"], renamed["description"]) == ("Current", "main")
    assert renamed["path"] == "Assets:Current"

    moved = ok("move_account", ledger_id=LEDGER_ID,
               account="Assets:Current", new_parent="Assets:Savings",
               creator=CREATOR)
    assert moved["parent_id"] is not None

    acct = "Assets:Savings:Current"
    assert ok("close_account", ledger_id=LEDGER_ID,
              account=acct)["status"] == "CLOSED"
    assert ok("reopen_account", ledger_id=LEDGER_ID,
              account=acct)["status"] == "OPEN"
    assert ok("delete_account", ledger_id=LEDGER_ID,
              account=acct)["status"] == "DELETED"

    response = invoke("get_account", ledger_id=LEDGER_ID, account=acct)
    assert response["error"]["type"] == "DDBMissingError"

    listed = ok("list_accounts", ledger_id=LEDGER_ID, include_deleted=True)
    assert "DELETED" in {a["status"] for a in listed["items"]}


def test_top_level_account_refusal(invoke, ledger):
    response = invoke("close_account", ledger_id=LEDGER_ID, account="Assets")
    assert response["error"]["type"] == "DDBTopLevelAccountError"


# --- Transactions ------------------------------------------------------------

def test_create_transaction(txn):
    assert txn["status"] == "ACTIVE"
    assert txn["source"] == "MANUAL"
    assert txn["needs_review"] is False
    assert [line["amount"] for line in txn["lines"]] == [8000, 8000]
    assert_no_keys(txn)


def test_unbalanced_transaction_is_args_error(invoke, ledger):
    response = invoke("create_transaction", ledger_id=LEDGER_ID,
                      txn_date="2026-12-03", creator=CREATOR,
                      lines=lines(("Expenses:Groceries", 8000),
                                  ("Liabilities:Visa", 7000)))
    assert response["error"]["type"] == "DDBArgsError"


def test_get_transaction_leaves_history_out_by_default(ok, txn):
    assert txn["history"] is None
    got = ok("get_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"])
    assert got["history"] is None


def test_get_transaction_with_history_is_decoded(ok, txn):
    ok("edit_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"],
       creator="editor", memo="split later")
    got = ok("get_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"],
             history=True)
    entries = got["history"]
    assert [(e["version"], e["creator"]) for e in entries] == [
        (1, CREATOR), (2, "editor")]
    assert entries[1]["transaction"]["memo"] == "split later"
    assert [line["path"] for line in entries[1]["transaction"]["lines"]] == [
        "Expenses:Groceries", "Liabilities:Visa"]


def test_dump_keeps_history_gzipped(ok, txn):
    dumped = ok("dump_ledger", ledger_id=LEDGER_ID)["items"]
    row = next(i for i in dumped if i.get("txn_id") == txn["txn_id"])
    history = json.loads(gzip.decompress(base64.b64decode(row["history"])))
    assert [entry["version"] for entry in history] == [1]


def test_balancing_line_and_cleared_accounts(ok, invoke, ledger):
    created = ok("create_transaction", ledger_id=LEDGER_ID,
                 txn_date="2026-12-03", creator=CREATOR,
                 cleared_accounts=["Liabilities:Visa"],
                 lines=[{"account": "Expenses:Groceries", "amount": 8000},
                        {"account": "Liabilities:Visa"}])
    assert [(ln["path"], ln["amount"], ln["cleared"])
            for ln in created["lines"]] == [
        ("Expenses:Groceries", 8000, False), ("Liabilities:Visa", 8000, True)]

    edited = ok("edit_transaction", ledger_id=LEDGER_ID,
                txn_id=created["txn_id"], creator=CREATOR,
                cleared_accounts=["Expenses:Groceries"],
                lines=[{"account": "Expenses:Groceries", "amount": 9000},
                       {"account": "Liabilities:Visa"}])
    assert [(ln["amount"], ln["cleared"]) for ln in edited["lines"]] == [
        (9000, True), (9000, False)]

    no_lines = invoke("edit_transaction", ledger_id=LEDGER_ID,
                      txn_id=created["txn_id"], creator=CREATOR,
                      cleared_accounts=["Expenses:Groceries"])
    assert no_lines["error"]["type"] == "DDBArgsError"


def test_clear_transaction(ok, txn):
    one = ok("clear_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"],
             creator=CREATOR, account="Liabilities:Visa")
    assert [ln["cleared"] for ln in one["lines"]] == [False, True]
    assert [ln["path"] for ln in one["lines"]] == [
        "Expenses:Groceries", "Liabilities:Visa"]

    every = ok("clear_transaction", ledger_id=LEDGER_ID,
               txn_id=txn["txn_id"], creator=CREATOR, version=one["version"])
    assert [ln["cleared"] for ln in every["lines"]] == [True, True]

    undone = ok("clear_transaction", ledger_id=LEDGER_ID,
                txn_id=txn["txn_id"], creator=CREATOR, cleared=False)
    assert [ln["cleared"] for ln in undone["lines"]] == [False, False]


def test_transaction_lines_carry_paths(ok, txn):
    """Every Transaction response names each line's Account by path as well
    as id; the interface passes denas-base's path through."""
    expected = ["Expenses:Groceries", "Liabilities:Visa"]
    assert [line["path"] for line in txn["lines"]] == expected
    assert all(line["account_id"] for line in txn["lines"])

    got = ok("get_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"])
    assert [line["path"] for line in got["lines"]] == expected

    ok("update_account", ledger_id=LEDGER_ID, account="Liabilities:Visa",
       name="Amex", creator=CREATOR)
    listed = ok("list_transactions", ledger_id=LEDGER_ID)["items"]
    assert [line["path"] for line in listed[0]["lines"]] == [
        "Expenses:Groceries", "Liabilities:Amex"]


def test_dump_lines_have_no_path(ok, txn):
    dumped = ok("dump_ledger", ledger_id=LEDGER_ID)["items"]
    row = next(i for i in dumped if i.get("txn_id") == txn["txn_id"])
    assert all("path" not in line for line in row["lines"])


def test_request_line_with_path_is_refused(invoke, ledger):
    response = invoke("create_transaction", ledger_id=LEDGER_ID,
                      txn_date="2026-12-03", creator=CREATOR,
                      lines=[{"account": "Expenses:Groceries", "amount": 1,
                              "path": "Expenses:Groceries"},
                             {"account": "Liabilities:Visa", "amount": 1}])
    assert response["error"]["type"] == "InvalidParams"


def test_list_transactions_and_review_queue(ok, ledger, txn):
    review = ok("create_transaction", ledger_id=LEDGER_ID,
                txn_date="2026-12-04", creator=CREATOR,
                lines=lines(("Expenses:Groceries", 4500),
                            ("Liabilities", 4500)))
    assert review["needs_review"] is True

    listed = ok("list_transactions", ledger_id=LEDGER_ID, newest_first=True)
    assert [t["txn_id"] for t in listed["items"]] == [review["txn_id"],
                                                      txn["txn_id"]]
    assert all(t["history"] is None for t in listed["items"])

    ranged = ok("list_transactions", ledger_id=LEDGER_ID,
                start_date="2026-12-04", end_date="2026-12-04")
    assert [t["txn_id"] for t in ranged["items"]] == [review["txn_id"]]

    queue = ok("list_review_queue", ledger_id=LEDGER_ID)
    assert [t["txn_id"] for t in queue["items"]] == [review["txn_id"]]

    ok("edit_transaction", ledger_id=LEDGER_ID, txn_id=review["txn_id"],
       creator=CREATOR, needs_review=False,
       lines=lines(("Expenses:Groceries", 4500), ("Liabilities:Visa", 4500)))
    assert ok("list_review_queue", ledger_id=LEDGER_ID)["items"] == []


def test_edit_transaction_changes_only_what_is_passed(ok, txn):
    edited = ok("edit_transaction", ledger_id=LEDGER_ID,
                txn_id=txn["txn_id"], creator=CREATOR, version=1,
                payee=None, tags=["food"],
                lines=[{"account": "Expenses:Groceries", "amount": 8000,
                        "cleared": True},
                       {"account": "Liabilities:Visa", "amount": 8000}])
    assert edited["payee"] is None
    assert edited["tags"] == ["food"]
    assert edited["txn_date"] == txn["txn_date"]
    assert [line["cleared"] for line in edited["lines"]] == [True, False]
    assert edited["version"] == 2


def test_delete_transaction_leaves_tombstone(ok, invoke, txn):
    deleted = ok("delete_transaction", ledger_id=LEDGER_ID,
                 txn_id=txn["txn_id"], creator=CREATOR)
    assert deleted["status"] == "DELETED"

    got = ok("get_transaction", ledger_id=LEDGER_ID, txn_id=txn["txn_id"],
             history=True)
    last = got["history"][-1]
    assert "deleted" not in last
    assert last["version"] == deleted["version"]
    assert last["transaction"]["status"] == "DELETED"

    again = invoke("delete_transaction", ledger_id=LEDGER_ID,
                   txn_id=txn["txn_id"], creator=CREATOR)
    assert again["error"]["type"] == "DDBTransactionStatusError"


# --- Recurring Rules ---------------------------------------------------------

def due_rule(ok, start_date, **params):
    return ok("create_rule", ledger_id=LEDGER_ID, name="Visa payment",
              rrule="FREQ=DAILY", start_date=start_date, creator=CREATOR,
              lines=lines(("Liabilities:Visa", -100), ("Assets:Checking",
                                                       -100)),
              **params)


def test_create_rule_catches_up(ok, ledger):
    start = (dt.datetime.now(dt.UTC).date() - dt.timedelta(days=2))
    result = due_rule(ok, start.isoformat(), payee="Visa")
    assert set(result) == {"rule", "txn_ids", "error", "more_due",
                           "contended"}
    assert len(result["txn_ids"]) == 3
    assert result["error"] is None
    assert result["more_due"] is False
    assert result["rule"]["status"] == "ACTIVE"
    assert [line["path"] for line in result["rule"]["template"]["lines"]] == [
        "Liabilities:Visa", "Assets:Checking"]
    assert_no_keys(result["rule"])


def test_rule_template_balancing_line_and_no_cleared(ok, invoke, ledger):
    result = ok("create_rule", ledger_id=LEDGER_ID, name="Pay Visa",
                rrule="FREQ=MONTHLY", start_date="2099-01-01",
                creator=CREATOR,
                lines=[{"account": "Liabilities:Visa", "amount": -100},
                       {"account": "Assets:Checking"}])
    assert [ln["amount"] for ln in result["rule"]["template"]["lines"]] == [
        -100, -100]

    cleared = invoke("create_rule", ledger_id=LEDGER_ID, name="Pay Visa",
                     rrule="FREQ=MONTHLY", start_date="2099-01-01",
                     creator=CREATOR,
                     lines=[{"account": "Liabilities:Visa", "amount": -100,
                             "cleared": True},
                            {"account": "Assets:Checking", "amount": -100}])
    assert cleared["error"]["type"] == "DDBArgsError"


def test_rule_lifecycle(ok, invoke, ledger):
    result = due_rule(ok, "2099-01-01", count=3)
    rule_id = result["rule"]["rule_id"]
    assert result["txn_ids"] == []

    assert ok("get_rule", ledger_id=LEDGER_ID,
              rule_id=rule_id)["template"]["payee"] is None
    assert [r["rule_id"] for r in ok("list_rules",
                                     ledger_id=LEDGER_ID)["items"]] == [
        rule_id]

    assert [line["path"] for line in ok(
        "get_rule", ledger_id=LEDGER_ID, rule_id=rule_id)["template"][
        "lines"]] == ["Liabilities:Visa", "Assets:Checking"]

    renamed = ok("rename_rule", ledger_id=LEDGER_ID, rule_id=rule_id,
                 name="Card", version=1)
    assert renamed["name"] == "Card"

    retry = invoke("retry_rule", ledger_id=LEDGER_ID, rule_id=rule_id,
                   creator=CREATOR)
    assert retry["error"]["type"] == "DDBRuleStatusError"

    assert ok("end_rule", ledger_id=LEDGER_ID,
              rule_id=rule_id)["status"] == "ENDED"

    assert ok("list_rules", ledger_id=LEDGER_ID,
              status="ACTIVE")["items"] == []
    ended = ok("list_rules", ledger_id=LEDGER_ID, status="ENDED")["items"]
    assert [r["rule_id"] for r in ended] == [rule_id]


def test_retry_failed_rule(ok, mgr, ledger):
    """A Rule goes FAILED when an occurrence can't be created. Arrange one
    through denas-base, which can hold back the catch-up, then retry it
    through the interface."""
    ok("create_account", ledger_id=LEDGER_ID, parent="Expenses",
       name="Gym", creator=CREATOR)
    start = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=1)
    rule = mgr.create_rule(ledger_id=LEDGER_ID, name="Gym",
                           rrule="FREQ=DAILY", start_date=start,
                           creator=CREATOR, catch_up_limit=0,
                           lines=lines(("Expenses:Gym", 100),
                                       ("Liabilities:Visa", 100))).rule
    ok("close_account", ledger_id=LEDGER_ID, account="Expenses:Gym")
    failed = mgr.catch_up_rule(ledger_id=LEDGER_ID, rule_id=rule.rule_id,
                               creator=CREATOR)
    assert failed.rule.status == "FAILED"

    ok("reopen_account", ledger_id=LEDGER_ID, account="Expenses:Gym")
    result = ok("retry_rule", ledger_id=LEDGER_ID, rule_id=rule.rule_id,
                creator=CREATOR)
    assert result["rule"]["status"] == "ACTIVE"
    assert len(result["txn_ids"]) == 2
    assert result["rule"]["version"] == 2


def test_internal_error_hides_detail(interface, invoke, ledger, monkeypatch):
    def broken(**kwargs):
        raise DDBInternalError("arn:aws:dynamodb:...:table/secret exploded")

    monkeypatch.setattr(interface._denas, "get_ledger", broken)
    response = invoke("get_ledger", ledger_id=LEDGER_ID)
    assert response == {"ok": False, "error": {
        "type": "DDBInternalError", "message": "Internal error"}}


def test_corrupted_error_is_internal(interface, invoke, monkeypatch):
    def broken(**kwargs):
        raise DDBCorruptedError("Malformed item: ...")

    monkeypatch.setattr(interface._denas, "list_ledgers", broken)
    assert invoke("list_ledgers")["error"] == {
        "type": "DDBCorruptedError", "message": "Internal error"}


def test_transaction_conflict_reaches_caller(interface, invoke, ledger,
                                             monkeypatch):
    """Contention that outlasts denas-base's retries keeps its type, so the
    CLI can tell the caller to retry unchanged."""
    client = interface._denas.dynamodb_client

    def conflicted(**kwargs):
        raise ClientError({"Error": {"Code": "TransactionCanceledException",
                                     "Message": "conflict"},
                           "CancellationReasons": [
                               {"Code": "TransactionConflict"}]},
                          "TransactWriteItems")

    monkeypatch.setattr(client, "transact_write_items", conflicted)
    monkeypatch.setattr("time.sleep", lambda s: None)
    response = invoke("create_account", ledger_id=LEDGER_ID,
                      parent="Assets", name="New", creator=CREATOR)
    assert response["error"]["type"] == "DDBTransactionConflictError"
