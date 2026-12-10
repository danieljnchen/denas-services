# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

"""Errors the interface raises itself, before a request reaches denas-base.

The wire error type is always an exception class name: these, or a
denas_base.errors class. They share no base with DDBError, so a caller can
tell "the request never reached DENAS" from "DENAS refused it".
"""


class InterfaceError(Exception):
    """Base class for requests refused before dispatch."""


class InvalidRequest(InterfaceError):
    """The event isn't {"operation": str, "params": object}."""


class UnknownOperation(InterfaceError):
    """operation isn't listed in operations.yaml."""


class InvalidParams(InterfaceError):
    """params fail the operation's schema."""
