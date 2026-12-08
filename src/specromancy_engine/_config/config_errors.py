"""Stable pipeline diagnostics and JSON-safe diagnostic values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import SpecromancyError
from ..exit_codes import ExitCode


_MISSING = object()


class PipelineConfigError(SpecromancyError):
    """An expected pipeline error with a stable diagnostic code."""

    def __init__(
        self,
        diagnostic_code: str,
        message: str,
        *,
        path: Path,
        phase: str | None = None,
        field: str | None = None,
        value: Any = _MISSING,
        remediation: str,
    ) -> None:
        details: dict[str, Any] = {
            "error_code": diagnostic_code,
            "path": str(path),
            "remediation": remediation,
        }
        if phase is not None:
            details["phase"] = phase
        if field is not None:
            details["field"] = field
        if value is not _MISSING:
            details["value"] = value
        super().__init__(ExitCode.INVALID_PIPELINE, message, details)
        self.diagnostic_code = diagnostic_code
