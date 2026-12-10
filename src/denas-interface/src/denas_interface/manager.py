# SPDX-FileCopyrightText: 2026 Daniel Chen
#
# SPDX-License-Identifier: MIT

from importlib.resources import files

import fastjsonschema
import msgspec
import yaml
from denas_base.errors import DDBError, DDBInternalError
from denas_base.types.base import BaseObject

from denas_interface.errors import (
    InterfaceError,
    InvalidParams,
    InvalidRequest,
    UnknownOperation,
)

DEFAULT_OPERATIONS = files(__package__) / "operations.yaml"

INTERNAL_ERROR_MESSAGE = "Internal error"

# Methods that must never be reachable, whatever operations.yaml says.
# delete_ledger is operator-only (denas-docs entities.md, "Deleting a
# Ledger"): IAM on the table is its only guard, and this Lambda's role must
# not become a way round it. run_due_rules and catch_up_rule belong to
# denas-recurring; the interface catches up through create_rule and
# retry_rule, which cap how much one call does.
FORBIDDEN_METHODS = frozenset({"delete_ledger", "run_due_rules",
                               "catch_up_rule"})

# The response shapes an operations.yaml entry can declare beyond the
# default (one entity, or null). At most one per entry.
SHAPE_MARKERS = ("paginated", "listing", "returns")

ENVELOPE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["operation"],
    "properties": {
        "operation": {"type": "string"},
        "params": {"type": "object", "default": {}},
    },
}


def error(exc, message=None):
    """The failure envelope. type is always the exception's class name."""
    return {"ok": False, "error": {"type": type(exc).__name__,
                                   "message": message or str(exc)}}


def public_result(value):
    """Shape one result value for the response body.

    An entity (a table row) becomes its public_dict(), without key
    attributes. Any other msgspec Struct (CatchUpResult, HistoryEntry) is
    walked field by field, since it may hold entities -- CatchUpResult holds
    the Rule. Dicts, lists and tuples are walked too. The result is passed
    through msgspec.to_builtins, so enums become strings and bytes (a
    Transaction's gzipped history) base64, and the Lambda runtime can encode
    it as JSON.

    Args:
        value: an entity, a Struct, or any JSON-encodable value, or a
            container of them

    Returns:
        The value as plain JSON types
    """
    if isinstance(value, BaseObject):
        return msgspec.to_builtins(value.public_dict())

    if isinstance(value, msgspec.Struct):
        return {name: public_result(getattr(value, name))
                for name in value.__struct_fields__}

    if isinstance(value, dict):
        return {key: public_result(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [public_result(item) for item in value]

    return msgspec.to_builtins(value)


def response_shape(entry):
    """Validate and return one entry's response shape marker.

    Returns:
        tuple: (marker, names) where marker is one of SHAPE_MARKERS or None,
            and names is the returns list for "returns", else None

    Raises:
        ValueError: if more than one marker is set, or returns is malformed
    """
    method = entry["method"]
    set_markers = [m for m in SHAPE_MARKERS
                   if entry.get(m) not in (None, False)]

    if len(set_markers) > 1:
        raise ValueError(f"Operation {method!r} sets more than one response "
                         f"shape: {set_markers}")

    if not set_markers:
        return None, None

    marker = set_markers[0]
    if marker != "returns":
        if entry[marker] is not True:
            raise ValueError(f"Operation {method!r} has a malformed "
                             f"{marker}: {entry[marker]!r}; expected true")
        return marker, None

    names = entry["returns"]
    if (not isinstance(names, list) or not names
            or not all(isinstance(name, str) and name for name in names)):
        raise ValueError(f"Operation {method!r} has a malformed returns: "
                         f"{names!r}; expected a list of names")

    if len(set(names)) != len(names):
        raise ValueError(f"Operation {method!r} repeats a returns name: "
                         f"{names!r}")

    return marker, tuple(names)


class InterfaceManager:
    """Validates invoke events and dispatches them onto a DENASBase."""

    def __init__(self, denas, logger, operations=DEFAULT_OPERATIONS):
        self._denas = denas
        self._logger = logger
        self._validate_envelope = fastjsonschema.compile(ENVELOPE_SCHEMA)
        self._validators = {}
        self._shapes = {}

        for entry in yaml.safe_load(operations.read_text())["operations"]:
            method = entry["method"]
            # Only allow-listed public methods are reachable.
            if (method.startswith("_") or method in FORBIDDEN_METHODS
                    or not callable(getattr(denas, method, None))):
                raise ValueError(
                    f"Operation {method!r} is not an invokable DENASBase "
                    f"method")
            self._validators[method] = fastjsonschema.compile(entry["schema"])
            self._shapes[method] = response_shape(entry)

    @property
    def operations(self):
        return frozenset(self._validators)

    def handle_event(self, event):
        try:
            operation, params = self._parse(event)
        except InterfaceError as exc:
            return error(exc)

        try:
            result = getattr(self._denas, operation)(**params)
        except DDBInternalError as exc:
            # Server-side fault (DDBCorruptedError included): log the detail,
            # but don't hand raw AWS error text (account, role and table ARNs)
            # back to the caller.
            self._logger.exception("Operation failed with internal error",
                                   operation=operation,
                                   error_type=type(exc).__name__)
            return error(exc, INTERNAL_ERROR_MESSAGE)
        except DDBError as exc:
            self._logger.info("Operation failed", operation=operation,
                              error_type=type(exc).__name__)
            return error(exc)

        return {"ok": True, "data": self._shape(operation, result)}

    def _parse(self, event):
        """The operation and its validated params.

        Raises:
            InvalidRequest, UnknownOperation, InvalidParams
        """
        try:
            event = self._validate_envelope(event, name_prefix="event")
        except fastjsonschema.JsonSchemaValueException as exc:
            raise InvalidRequest(exc.message) from exc

        operation = event["operation"]
        validate_params = self._validators.get(operation)
        if validate_params is None:
            raise UnknownOperation(f"Unknown operation: {operation}")

        try:
            params = validate_params(event["params"], name_prefix="params")
        except fastjsonschema.JsonSchemaValueException as exc:
            raise InvalidParams(exc.message) from exc

        return operation, params

    def _shape(self, operation, result):
        marker, names = self._shapes[operation]

        if marker == "paginated":
            items, cursor = result
            return {"items": public_result(items), "cursor": cursor}

        if marker == "listing":
            # A list the method returns whole (list_accounts). Shaped like a
            # page with no next one, so every list operation answers
            # {"items", "cursor"} (denas-docs user_docs/usage.md, "Lists").
            return {"items": public_result(result), "cursor": None}

        if marker == "returns":
            # A length mismatch means the marker and the method disagree,
            # which would otherwise silently drop a part of the result. That
            # is a bug in the pairing, not a caller error, so let it fault.
            if len(names) != len(result):
                raise ValueError(
                    f"Operation {operation!r} returned {len(result)} values "
                    f"for names {names}")
            return {name: public_result(part)
                    for name, part in zip(names, result)}

        return public_result(result)
