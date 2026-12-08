"""Expected, user-facing failures raised by the Specromancy engine."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .exit_codes import ExitCode


def _json_value(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return isoformat()
    return repr(value)


class SpecromancyError(Exception):
    """A failure with a stable exit code and serializable diagnostics."""

    def __init__(
        self,
        code: ExitCode | int,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = ExitCode(code)
        self.message = message
        self.details = _json_value(details) if details is not None else None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": int(self.code),
            "message": self.message,
        }
        if self.details is not None:
            payload["details"] = self.details
        return payload


class UsageError(SpecromancyError):
    """Invalid command-line input."""

    def __init__(
        self, message: str, details: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(ExitCode.USAGE_ERROR, message, details)

