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

  # GSI1PK/GSI1SK and GSI2PK/GSI2SK are NOT declared here. Each
  # aws_dynamodb_global_secondary_index (below) adds its own via its own
  # UpdateTable call, whose key_schema already carries their attribute_type.
  # Declaring them on the table too would put them in this resource's
  # CreateTable call unused by any key schema here, which AWS rejects with
  # "All attributes must be indexed".
}

# Ledgers (LEDGERS), each Ledger's ACTIVE Transactions by date, and ACTIVE
# Recurring Rules by next date (RULESDUE), which denas-recurring queries.
resource "aws_dynamodb_global_secondary_index" "gsi1" {
  table_name = aws_dynamodb_table.denas_table.name
  index_name = "GSI1"

  projection {
    projection_type = "ALL"
  }

  key_schema {
    attribute_name = "GSI1PK"
    attribute_type = "S"
    key_type       = "HASH"
  }

  key_schema {
    attribute_name = "GSI1SK"
    attribute_type = "S"
    key_type       = "RANGE"
  }
}

# The review queue: ACTIVE Transactions that need review, by date.
resource "aws_dynamodb_global_secondary_index" "gsi2" {
  table_name = aws_dynamodb_table.denas_table.name
  index_name = "GSI2"

  projection {
    projection_type = "ALL"
  }

  key_schema {
    attribute_name = "GSI2PK"
    attribute_type = "S"
    key_type       = "HASH"
  }

  key_schema {
    attribute_name = "GSI2SK"
    attribute_type = "S"
    key_type       = "RANGE"
  }
}
