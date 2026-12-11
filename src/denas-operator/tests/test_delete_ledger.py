# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import pytest
from denas_base.errors import DDBInternalError, DDBMissingError

from denas_operator import delete_ledger

ENVIRONMENT = "test"            # conftest.ENVIRONMENT
TABLE_NAME = "test-denas-table"
LEDGER_ID = "home"
OTHER_LEDGER_ID = "office"

# conftest.make_ledger(txns=30)
HOME_COUNTS = {"rules": 1, "transactions": 30, "name_markers": 7,
               "accounts": 7, "ledger": 1, "other": 0}


def partition(client, ledger_id):
    resp = client.query(
        TableName=TABLE_NAME,
        KeyConditionExpression="PK = :pk",
        ExpressionAttributeValues={":pk": {"S": f"LEDGER#{ledger_id}"}},
        ConsistentRead=True,
    )
    return [item["SK"]["S"] for item in resp["Items"]]


def run(session, *args):
    return delete_ledger.main([ENVIRONMENT, *args], session=session)


@pytest.fixture
def tty(monkeypatch):
    """Make stdin look like a terminal, answering each prompt in turn."""
    def answer(*answers):
        replies = iter(answers)
        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        monkeypatch.setattr("builtins.input", lambda prompt: next(replies))
    return answer


def test_table_name_follows_infra():
    assert delete_ledger.table_name_for("prod") == "prod-denas-table"


def test_counts_rows_by_kind(dynamodb_client, ledger):
    assert delete_ledger.count_rows(
        dynamodb_client, TABLE_NAME, LEDGER_ID) == HOME_COUNTS


def test_dry_run_shows_counts_and_deletes_nothing(
        session, dynamodb_client, ledger, capsys):
    before = partition(dynamodb_client, LEDGER_ID)

    assert run(session, LEDGER_ID, "--dry-run") == 0

    out = capsys.readouterr().out
    assert f"Table:         {TABLE_NAME} (us-east-1)" in out
    assert "Transactions:          30" in out
    assert "Accounts:              7" in out
    assert "Recovery:      OFF" in out
    assert "AWS account:   123456789012" in out
    assert "Dry run: nothing deleted." in out
    assert partition(dynamodb_client, LEDGER_ID) == before


def test_yes_deletes_only_that_ledger(session, dynamodb_client, mgr, ledger,
                                      capsys):
    other_before = partition(dynamodb_client, OTHER_LEDGER_ID)

    assert run(session, LEDGER_ID, "--yes") == 0

    assert partition(dynamodb_client, LEDGER_ID) == []
    assert partition(dynamodb_client, OTHER_LEDGER_ID) == other_before
    ledgers, _ = mgr.list_ledgers()
    assert [lg.ledger_id for lg in ledgers] == [OTHER_LEDGER_ID]

    out = capsys.readouterr().out
    assert f"Deleted Ledger {LEDGER_ID} in 1 pass(es):" in out
    assert "Transactions:          30" in out


def test_typed_ledger_id_confirms(session, dynamodb_client, ledger, tty):
    tty(LEDGER_ID)
    assert run(session, LEDGER_ID) == 0
    assert partition(dynamodb_client, LEDGER_ID) == []


@pytest.mark.parametrize("answer", ["y", "yes", "", OTHER_LEDGER_ID])
def test_anything_else_aborts(session, dynamodb_client, ledger, tty, capsys,
                              answer):
    before = partition(dynamodb_client, LEDGER_ID)
    tty(answer)

    assert run(session, LEDGER_ID) == 1

    assert "Not confirmed. Nothing deleted." in capsys.readouterr().err
    assert partition(dynamodb_client, LEDGER_ID) == before


def test_no_terminal_needs_yes(session, dynamodb_client, ledger, monkeypatch,
                               capsys):
    before = partition(dynamodb_client, LEDGER_ID)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    assert run(session, LEDGER_ID) == 1

    assert "pass --yes" in capsys.readouterr().err
    assert partition(dynamodb_client, LEDGER_ID) == before


def test_yes_and_dry_run_are_exclusive(session, ledger):
    with pytest.raises(SystemExit) as exc:
        run(session, LEDGER_ID, "--yes", "--dry-run")
    assert exc.value.code == 2


def test_ledger_id_is_required(session):
    with pytest.raises(SystemExit) as exc:
        delete_ledger.main([ENVIRONMENT], session=session)
    assert exc.value.code == 2


def test_invalid_ledger_id(session, dynamodb_client, capsys):
    assert run(session, "LEDGER#home", "--yes") == 2
    assert "Invalid ledger id" in capsys.readouterr().err


def test_missing_ledger(session, dynamodb_client, ledger, capsys):
    assert run(session, "nope", "--yes") == 1
    assert "Ledger not found: nope" in capsys.readouterr().err


def test_missing_table(session, dynamodb_client, capsys):
    assert delete_ledger.main(["prod", LEDGER_ID, "--yes"],
                              session=session) == 1
    assert "Couldn't read Ledger home from prod-denas-table" in (
        capsys.readouterr().err)


def test_finishes_an_interrupted_delete(session, dynamodb_client, ledger,
                                        capsys):
    """The Ledger row goes last, so a delete cut short leaves it; running
    again removes what's left."""
    for sk in partition(dynamodb_client, LEDGER_ID):
        if sk.startswith(("400#", "500#")):
            dynamodb_client.delete_item(
                TableName=TABLE_NAME,
                Key={"PK": {"S": f"LEDGER#{LEDGER_ID}"}, "SK": {"S": sk}})

    assert run(session, LEDGER_ID, "--yes") == 0

    assert partition(dynamodb_client, LEDGER_ID) == []
    out = capsys.readouterr().out
    assert "Recurring Rules:       0" in out
    assert "Accounts:              7" in out


def test_finishes_when_only_stragglers_are_left(session, dynamodb_client,
                                                ledger, capsys):
    for sk in partition(dynamodb_client, LEDGER_ID):
        if not sk.startswith("500#"):
            dynamodb_client.delete_item(
                TableName=TABLE_NAME,
                Key={"PK": {"S": f"LEDGER#{LEDGER_ID}"}, "SK": {"S": sk}})

    assert run(session, LEDGER_ID, "--yes") == 0

    assert partition(dynamodb_client, LEDGER_ID) == []
    assert "The Ledger row is already gone" in capsys.readouterr().out


def test_refuses_rows_delete_ledger_cannot_remove(session, dynamodb_client,
                                                  ledger, capsys):
    before = partition(dynamodb_client, LEDGER_ID)
    dynamodb_client.put_item(TableName=TABLE_NAME, Item={
        "PK": {"S": f"LEDGER#{LEDGER_ID}"}, "SK": {"S": "900#UNKNOWN"}})

    assert run(session, LEDGER_ID, "--yes") == 1

    assert "1 row(s) in no group" in capsys.readouterr().err
    assert partition(dynamodb_client, LEDGER_ID) == [*before, "900#UNKNOWN"]


def test_failed_delete_says_rerun_is_safe(session, dynamodb_client, ledger,
                                          monkeypatch, capsys):
    def fail(self, *, ledger_id):
        raise DDBInternalError("boom")
    monkeypatch.setattr(delete_ledger.DENASBase, "delete_ledger", fail)

    assert run(session, LEDGER_ID, "--yes") == 1

    err = capsys.readouterr().err
    assert "Delete failed: boom" in err
    assert "running this again is safe" in err


def test_deleted_meanwhile(session, dynamodb_client, ledger, monkeypatch,
                           capsys):
    def gone(self, *, ledger_id):
        raise DDBMissingError(f"Ledger not found: {ledger_id}")
    monkeypatch.setattr(delete_ledger.DENASBase, "delete_ledger", gone)

    assert run(session, LEDGER_ID, "--yes") == 1
    assert "Ledger not found: home" in capsys.readouterr().err


def test_shows_recovery_when_on(session, dynamodb_client, ledger, capsys):
    dynamodb_client.update_continuous_backups(
        TableName=TABLE_NAME,
        PointInTimeRecoverySpecification={
            "PointInTimeRecoveryEnabled": True})

    assert run(session, LEDGER_ID, "--dry-run") == 0
    assert "Recovery:      on, " in capsys.readouterr().out
