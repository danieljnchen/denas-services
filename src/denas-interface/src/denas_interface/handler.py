# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

import os

import boto3
from aws_lambda_powertools import Logger
from denas_base.manager import DENASBase

from denas_interface.manager import InterfaceManager

logger = Logger()

manager = InterfaceManager(
    DENASBase(
        dynamodb_client=boto3.client("dynamodb"),
        table_name=os.environ["DENAS_TABLE_NAME"],
        logger=logger,
    ),
    logger,
)


@logger.inject_lambda_context
def lambda_handler(event, context):
    return manager.handle_event(event)
