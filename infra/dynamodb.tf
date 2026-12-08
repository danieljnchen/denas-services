# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

# The one table every DENAS entity lives in. Keys and indexes are what
# denas-base expects (denas-docs architecture/backend/table.md): string PK/SK,
# and two sparse GSIs projecting ALL attributes, since every listing reads
# whole rows from the index.
resource "aws_dynamodb_table" "denas_table" {
  name                        = "${var.environment}-denas-table"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "PK"
  range_key                   = "SK"
  deletion_protection_enabled = true

  # On by default (denas-docs architecture/backend/overview.md, "Stores"):
  # it is the only way back from a Ledger deleted by mistake.
  point_in_time_recovery {
    enabled                 = var.denas_table_point_in_time_recovery
    recovery_period_in_days = var.denas_table_point_in_time_recovery ? var.denas_table_point_in_time_recovery_days : null
  }

  on_demand_throughput {
    max_read_request_units  = var.denas_table_on_demand_read_request_units
    max_write_request_units = var.denas_table_on_demand_write_request_units
  }

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  attribute {
    name = "GSI1PK"
    type = "S"
  }

  attribute {
    name = "GSI1SK"
    type = "S"
  }

  attribute {
    name = "GSI2PK"
    type = "S"
  }

  attribute {
    name = "GSI2SK"
    type = "S"
  }

  # Inline rather than as aws_dynamodb_global_secondary_index resources (as
  # pl8-services does for its one GSI), so CreateTable builds both indexes
  # with the table, instead of two later UpdateTable calls, one index each,
  # that DynamoDB would have to run one after the other.

  # Ledgers (LEDGERS), each Ledger's ACTIVE Transactions by date, and ACTIVE
  # Recurring Rules by next date (RULESDUE), which denas-recurring queries.
  global_secondary_index {
    name            = "GSI1"
    projection_type = "ALL"

    key_schema {
      attribute_name = "GSI1PK"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "GSI1SK"
      key_type       = "RANGE"
    }
  }

  # The review queue: ACTIVE Transactions that need review, by date.
  global_secondary_index {
    name            = "GSI2"
    projection_type = "ALL"

    key_schema {
      attribute_name = "GSI2PK"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "GSI2SK"
      key_type       = "RANGE"
    }
  }
}
