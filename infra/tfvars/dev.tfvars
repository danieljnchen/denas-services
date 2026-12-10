# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

# Values specific to denas-services in the dev environment. aws_region and
# environment come from the shared tfconfig <environment>.tfvars.
denas_table_on_demand_read_request_units  = 1000
denas_table_on_demand_write_request_units = 1000
denas_interface_memory_mb                 = 256
denas_interface_timeout_seconds           = 30
denas_interface_log_retention_days        = 14
denas_recurring_memory_mb                 = 256
denas_recurring_timeout_seconds           = 900
denas_recurring_stop_margin_seconds       = 60
denas_recurring_log_retention_days        = 14
denas_recurring_schedule_expression       = "cron(15 0 * * ? *)"
