# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

# What the operator-only denas-delete-ledger script needs
# (src/denas-operator; denas-docs architecture/backend/ledger-deletion.md).
# It runs with an operator's own credentials, so this policy is attached to
# no one here: attach it outside this repo to the principal that may delete
# Ledgers, the same way invoke on denas-interface is granted outside it.
#
# Query and BatchWriteItem are what delete_ledger uses: it reads the Ledger's
# partition on the table itself, never an index, and deletes in batches.
# BatchWriteItem is the action denas-interface's role deliberately lacks. It
# can put as well as delete; IAM can't tell them apart.
# DescribeContinuousBackups lets the script say whether point-in-time
# recovery could bring the Ledger back. sts:GetCallerIdentity, which it uses
# to show the account, needs no permission.
data "aws_iam_policy_document" "denas_ledger_deletion" {
  statement {
    sid    = "DENASLedgerDeletion"
    effect = "Allow"
    actions = [
      "dynamodb:Query",
      "dynamodb:BatchWriteItem",
      "dynamodb:DescribeContinuousBackups",
    ]
    resources = [aws_dynamodb_table.denas_table.arn]
  }
}

resource "aws_iam_policy" "denas_ledger_deletion" {
  name        = "${var.environment}-denas-ledger-deletion"
  description = "Lets an operator delete a DENAS Ledger with denas-delete-ledger"
  policy      = data.aws_iam_policy_document.denas_ledger_deletion.json
}
