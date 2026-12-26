"""Immutable run-artifact addressing and integrity verification."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from ._config.config_models import PhaseConfig, PipelineConfig
from .errors import SpecromancyError
from .exit_codes import ExitCode
from .hashing import normalize_relative_path, resolve_relative_path, sha256_bytes, sha256_file


_RESERVED_PATHS = (".lock", "run.json", "events.jsonl", "commands", "artifacts/000-request.md")


class ArtifactError(SpecromancyError):
    """An expected missing, unsafe, or inconsistent artifact failure."""

    def __init__(
        self,
        message: str,
        *,
        diagnostic_code: str,
        details: dict[str, Any] | None = None,
        not_found: bool = False,
    ) -> None:
        values = {"error_code": diagnostic_code}
        if details:
            values.update(details)
        super().__init__(
            ExitCode.NOT_FOUND if not_found else ExitCode.INTERNAL_ERROR,
            message,
            values,
        )
        self.diagnostic_code = diagnostic_code


def paths_overlap(first: str, second: str) -> bool:
    """Two files cannot occupy the same path or be parents of one another."""

    left = PurePosixPath(first.casefold())
    right = PurePosixPath(second.casefold())
    return left.is_relative_to(right) or right.is_relative_to(left)


def check_output_path(path: str, repository_root: Path) -> None:
    """Check a normalized visit output against filesystem and run storage limits."""

    if "\0" in path or any(len(part.encode("utf-8")) > 255 for part in path.split("/")):
        raise ArtifactError(
            "output path components must be NUL-free and at most 255 UTF-8 bytes",
            diagnostic_code="invalid-output-path",
            details={"path": path},
        )
    # Run IDs have fixed width, so the absolute byte count is known before init.
    destination = repository_root / ".specromancy/runs/YYYYMMDDTHHMMSSZ-xxxxxxxx" / path
    limit = os.pathconf(repository_root, "PC_PATH_MAX")
    if limit != -1 and len(os.fsencode(destination)) >= limit:
        raise ArtifactError(
            f"absolute visit output path exceeds {limit - 1} bytes including the run directory",
            diagnostic_code="invalid-output-path",
            details={"path": path},
        )
    for reserved in _RESERVED_PATHS:
        if paths_overlap(path, reserved):
            raise ArtifactError(
                f"visit output {path!r} conflicts with reserved run path {reserved!r}",
                diagnostic_code="artifact-path-collision",
                details={"path": path},
            )


def render_output_path(
    pipeline: PipelineConfig, phase: PhaseConfig, visit_number: int
) -> str:
    """Render a phase's globally addressed output path inside a run."""

    if visit_number < 1:
        raise ValueError("visit number must be positive")
    try:
        output_name = phase.output_name.format(
            visit=visit_number,
            phase=phase.id,
            output_name="output.md",
        )
        rendered = pipeline.artifact_pattern.format(
            visit=visit_number,
            phase=phase.id,
            output_name=output_name,
        )
        path = normalize_relative_path(rendered)
    except (KeyError, IndexError, ValueError) as exc:
        raise ArtifactError(
            f"could not render output path for phase {phase.id!r}: {exc}",
            diagnostic_code="invalid-output-path",
            details={"phase": phase.id, "visit_number": visit_number},
        ) from exc
    check_output_path(path, pipeline.repository_root)
    return path


def artifact_record(
    run_directory: Path,
    path: str,
    *,
    reference: str | None = None,
) -> dict[str, Any]:
    """Create a literal path/hash record for an existing regular artifact."""

    resolved = _required_regular_artifact(run_directory, path)
    record: dict[str, Any] = {
        "path": normalize_relative_path(path),
        "sha256": sha256_file(resolved),
    }
    if reference is not None:
        record["reference"] = reference
    return record


def resolve_input_reference(
    reference: str,
    manifest: dict[str, Any],
    run_directory: Path,
) -> dict[str, Any]:
    """Resolve a symbolic input to a completed, immutable artifact record."""

    source: dict[str, Any] | None = None
    if reference == "request":
        value = manifest.get("request")
        if isinstance(value, dict):
            source = value
    elif reference.startswith("latest:"):
        phase_id = reference.removeprefix("latest:")
        if not phase_id:
            return _invalid_reference(reference)
        for visit in reversed(manifest.get("visits", [])):
            if (
                isinstance(visit, dict)
                and visit.get("phase_id") == phase_id
                and visit.get("status") == "completed"
            ):
                value = visit.get("output")
                if isinstance(value, dict):
                    source = value
                break
    elif reference.startswith("visit:"):
        raw_number = reference.removeprefix("visit:")
        if not raw_number.isascii() or not raw_number.isdigit() or int(raw_number) < 1:
            return _invalid_reference(reference)
        number = int(raw_number)
        for visit in manifest.get("visits", []):
            if (
                isinstance(visit, dict)
                and visit.get("ordinal") == number
                and visit.get("status") == "completed"
            ):
                value = visit.get("output")
                if isinstance(value, dict):
                    source = value
                break
    else:
        return _invalid_reference(reference)

    if source is None:
        raise ArtifactError(
            f"artifact reference is not available: {reference}",
            diagnostic_code="artifact-not-found",
            details={"reference": reference},
            not_found=True,
        )
    path = source.get("path")
    expected_hash = source.get("sha256")
    if not isinstance(path, str) or not isinstance(expected_hash, str):
        raise ArtifactError(
            f"artifact record for {reference!r} is incomplete",
            diagnostic_code="invalid-artifact-record",
            details={"reference": reference},
        )
    actual = artifact_record(run_directory, path, reference=reference)
    if actual["sha256"] != expected_hash:
        raise ArtifactError(
            f"artifact changed after it became immutable: {path}",
            diagnostic_code="artifact-hash-mismatch",
            details={
                "path": path,
                "expected": expected_hash,
                "actual": actual["sha256"],
            },
        )
    return actual


def verify_manifest_artifacts(
    manifest: dict[str, Any], run_directory: Path
) -> tuple[dict[str, Any], ...]:
    """Verify the request and every completed visit output from disk alone."""

    records: list[dict[str, Any]] = []
    request = manifest.get("request")
    if not isinstance(request, dict):
        raise ArtifactError(
            "run manifest has no request artifact record",
            diagnostic_code="invalid-artifact-record",
        )
    records.append(_verify_record(request, run_directory, "request"))
    for visit in manifest.get("visits", []):
        if not isinstance(visit, dict) or visit.get("status") != "completed":
            continue
        records.append(
            _verify_record(
                visit.get("output"),
                run_directory,
                f"visit:{visit.get('ordinal')}",
            )
        )
    return tuple(records)


def checked_write_path(run_directory: Path, path: str, *, replace: bool) -> Path:
    """Check each existing component without following links below the run root."""

    normalized = normalize_relative_path(path)
    target = run_directory / normalized
    current = run_directory
    for part in normalized.split("/"):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return target
        if current == target:
            safe = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        else:
            safe = stat.S_ISDIR(info.st_mode)
        if not safe:
            raise ArtifactError(
                f"unsafe run file destination: {path!r}",
                diagnostic_code="unsafe-artifact-path",
                details={"path": path},
            )
    if not replace:
        raise ArtifactError(
            f"artifact already exists and will not be overwritten: {path}",
            diagnostic_code="artifact-already-exists",
            details={"path": path},
        )
    return target


def write_artifact_atomic(
    run_directory: Path,
    path: str,
    content: str | bytes,
    *,
    replace: bool = False,
) -> str:
    """Atomically write an artifact, refusing accidental replacement by default."""

    target = checked_write_path(run_directory, path, replace=replace)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = content.encode("utf-8") if isinstance(content, str) else content
    # A deep output directory may fit the target but not a temporary filename.
    descriptor, temporary_name = tempfile.mkstemp(dir=run_directory, prefix=".artifact-", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        checked_write_path(run_directory, path, replace=replace)
        os.replace(temporary, target)
        _fsync_directory(target.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return sha256_bytes(payload)


def _invalid_reference(reference: str) -> dict[str, Any]:
    raise ArtifactError(
        f"invalid artifact reference: {reference!r}",
        diagnostic_code="invalid-artifact-reference",
        details={"reference": reference},
        not_found=True,
    )


def _required_regular_artifact(run_directory: Path, path: str) -> Path:
    try:
        normalized = normalize_relative_path(path)
        resolved = resolve_relative_path(run_directory, normalized, must_exist=True)
    except (OSError, ValueError) as exc:
        raise ArtifactError(
            f"artifact path is missing or unsafe: {path!r}",
            diagnostic_code="unsafe-artifact-path",
            details={"path": path},
            not_found=True,
        ) from exc
    literal = run_directory / normalized
    if literal.is_symlink() or not resolved.is_file():
        raise ArtifactError(
            f"artifact is not a regular file: {path!r}",
            diagnostic_code="invalid-artifact-type",
            details={"path": path},
        )
    return resolved


def _verify_record(value: Any, run_directory: Path, reference: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ArtifactError(
            f"artifact record for {reference!r} is invalid",
            diagnostic_code="invalid-artifact-record",
            details={"reference": reference},
        )
    path = value.get("path")
    expected = value.get("sha256")
    if not isinstance(path, str) or not isinstance(expected, str):
        raise ArtifactError(
            f"artifact record for {reference!r} is incomplete",
            diagnostic_code="invalid-artifact-record",
            details={"reference": reference},
        )
    actual = artifact_record(run_directory, path, reference=reference)
    if actual["sha256"] != expected:
        raise ArtifactError(
            f"artifact changed after it became immutable: {path}",
            diagnostic_code="artifact-hash-mismatch",
            details={"path": path, "expected": expected, "actual": actual["sha256"]},
        )
    return actual


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
