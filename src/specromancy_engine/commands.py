"""Run trusted validation commands without a shell and capture bounded summaries."""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from secrets import token_hex
from typing import Any

from ._config.config_models import ValidationCommand
from .artifacts import checked_write_path, write_artifact_atomic


DEFAULT_SUMMARY_BYTES = 4096


def execute_validation_commands(
    commands: tuple[ValidationCommand, ...] | list[ValidationCommand],
    repository_root: Path,
    run_directory: Path,
    visit_number: int,
    *,
    summary_bytes: int = DEFAULT_SUMMARY_BYTES,
    fault_injector: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Execute commands sequentially, stopping at the first required failure."""

    if not commands:
        return []

    # Attempts can overlap or stop before their results reach the manifest.
    attempt_id = token_hex(16)
    results: list[dict[str, Any]] = []
    secret_values = _secret_environment_values()
    for index, command in enumerate(commands, 1):
        prefix = f"commands/{visit_number:03}-{attempt_id}-{index:02}"
        stdout_path = f"{prefix}-stdout.txt"
        stderr_path = f"{prefix}-stderr.txt"
        # Check both streams before running the command. Each write checks again.
        for path in (stdout_path, stderr_path):
            checked_write_path(run_directory, path, replace=False)
        started = time.monotonic()
        timed_out = False
        missing = False
        try:
            completed = subprocess.run(
                list(command.argv),
                cwd=repository_root,
                check=False,
                shell=False,
                capture_output=True,
                timeout=command.timeout_seconds,
                env=os.environ.copy(),
            )
            stdout = completed.stdout
            stderr = completed.stderr
            exit_code: int | None = completed.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = _as_bytes(exc.stdout)
            stderr = _as_bytes(exc.stderr)
            exit_code = None
        except OSError as exc:
            missing = isinstance(exc, FileNotFoundError)
            stdout = b""
            stderr = str(exc).encode("utf-8", "replace")
            exit_code = None
        duration = max(0.0, time.monotonic() - started)
        if fault_injector is not None:
            fault_injector("before-command-output-write")
        write_artifact_atomic(run_directory, stdout_path, stdout)
        if fault_injector is not None:
            fault_injector("after-command-stdout-write")
        write_artifact_atomic(run_directory, stderr_path, stderr)
        if fault_injector is not None:
            fault_injector("after-command-output-write")
        failed = timed_out or missing or exit_code != 0
        result = {
            "executable": command.argv[0],
            "arguments": list(command.argv[1:]),
            "required": command.required,
            "exit_code": exit_code,
            "duration_seconds": round(duration, 6),
            "timed_out": timed_out,
            "missing_executable": missing,
            "status": "failed" if failed else "passed",
            "stdout_path": stdout_path,
            "stderr_path": stderr_path,
            "stdout_summary": _summary(stdout, summary_bytes, secret_values),
            "stderr_summary": _summary(stderr, summary_bytes, secret_values),
        }
        results.append(result)
        if failed and command.required:
            break
    return results


def first_required_failure(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next(
        (
            result
            for result in results
            if result.get("required") and result.get("status") == "failed"
        ),
        None,
    )


def _summary(content: bytes, limit: int, secret_values: tuple[str, ...] = ()) -> str:
    if limit < 0:
        raise ValueError("summary byte limit must not be negative")
    text = content.decode("utf-8", "replace")
    for value in secret_values:
        text = text.replace(value, "[REDACTED]")
    redacted = text.encode("utf-8")
    prefix = redacted[:limit].decode("utf-8", "replace")
    if len(redacted) > limit:
        prefix += f"\n...[truncated {len(redacted) - limit} bytes]"
    return prefix


def _secret_environment_values() -> tuple[str, ...]:
    sensitive = re.compile(
        r"(?:SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|API[_-]?KEY|AUTH)",
        re.IGNORECASE,
    )
    return tuple(
        sorted(
            {
                value
                for name, value in os.environ.items()
                if value and sensitive.search(name)
            },
            key=len,
            reverse=True,
        )
    )


def _as_bytes(value: bytes | str | None) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8", "replace")
