# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import datetime as dt
from types import SimpleNamespace

LEDGER_ID = "home"      # conftest.LEDGER_ID
CREATOR = "tester"

RENT = [{"account": "Expenses:Rent", "amount": 100},
        {"account": "Assets:Checking", "amount": -100}]


def context(remaining_ms=900_000):
    return SimpleNamespace(
        function_name="denas-recurring",
        memory_limit_in_mb=256,
        invoked_function_arn=("arn:aws:lambda:us-east-1:123456789012:"
                              "function:denas-recurring"),
        aws_request_id="request-id",
        get_remaining_time_in_millis=lambda: remaining_ms,
    )


def held_back_rule(mgr, days_due, name="Rent", lines=RENT):
    """A daily Rule with days_due occurrences due and none created yet, as
    if the interface's catch-up had been cut short."""
    start = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=days_due - 1)
    return mgr.create_rule(ledger_id=LEDGER_ID, name=name, rrule="FREQ=DAILY",
                           start_date=start, lines=lines, creator=CREATOR,
                           catch_up_limit=0).rule


def test_nothing_due(handler, ledger):
    assert handler.lambda_handler({}, context()) == {
        "rules_seen": 0, "txns_created": 0, "failed_rule_ids": [],
        "errored_rule_ids": [], "stopped_early": False}


def test_catches_up_every_due_rule(handler, mgr, ledger):
    first = held_back_rule(mgr, 3)
    second = held_back_rule(mgr, 2, name="Rent again")

    result = handler.lambda_handler({}, context())
    assert result["rules_seen"] == 2
    assert result["txns_created"] == 5
    assert not result["stopped_early"]

    for rule in (first, second):
        rule = mgr.get_rule(ledger_id=LEDGER_ID, rule_id=rule.rule_id)
        assert rule.next_date > dt.datetime.now(dt.UTC).date().isoformat()

    txns, _ = mgr.list_transactions(ledger_id=LEDGER_ID)
    assert len(txns) == 5
    assert {t.creator for t in txns} == {"denas-recurring"}

    # A second run the same day finds nothing due.
    assert handler.lambda_handler({}, context())["txns_created"] == 0


def test_failed_rule_is_reported_and_others_go_on(handler, mgr, ledger):
    mgr.create_account(ledger_id=LEDGER_ID, parent="Expenses", name="Gym",
                       creator=CREATOR)
    gym = held_back_rule(mgr, 1, name="Gym", lines=[
        {"account": "Expenses:Gym", "amount": 50},
        {"account": "Assets:Checking", "amount": -50}])
    rent = held_back_rule(mgr, 1)
    mgr.close_account(ledger_id=LEDGER_ID, account="Expenses:Gym")

    result = handler.lambda_handler({}, context())
    assert result["failed_rule_ids"] == [gym.rule_id]
    assert result["txns_created"] == 1
    assert mgr.get_rule(ledger_id=LEDGER_ID,
                        rule_id=rent.rule_id).status == "ACTIVE"


def test_stops_before_the_timeout(handler, mgr, ledger):
    rule = held_back_rule(mgr, 3)

    # Less time left than the margin: stop before writing anything.
    result = handler.lambda_handler({}, context(remaining_ms=1_000))
    assert result["stopped_early"] is True
    assert result["txns_created"] == 0

    # The next run carries on from where it stopped.
    result = handler.lambda_handler({}, context())
    assert result["txns_created"] == 3
    assert mgr.get_rule(ledger_id=LEDGER_ID,
                        rule_id=rule.rule_id).status == "ACTIVE"


def test_stop_checker_margin(handler):
    should_stop = handler.stop_checker(context(remaining_ms=59_999),
                                       margin_ms=60_000)
    assert should_stop()
    assert not handler.stop_checker(context(remaining_ms=60_000),
                                    margin_ms=60_000)()
