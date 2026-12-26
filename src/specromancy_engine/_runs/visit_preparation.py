"""Read visit resources without locks, state mutation, or durable writes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..artifacts import (
    ArtifactError, checked_write_path, paths_overlap, render_output_path, resolve_input_reference,
)
from .._config.config_models import PhaseConfig, PipelineConfig
from ..hashing import relative_path, sha256_file
from .run_records import InputArtifactRecord, RunRecord, SealedArtifactRecord


@dataclass(frozen=True)
class VisitResources:
    """Detached evidence captured from borrowed state at preparation time."""

    inputs: list[InputArtifactRecord]
    output_path: str
    skill: SealedArtifactRecord
    template: SealedArtifactRecord | None


def available_output_path(
    directory: Path, manifest: RunRecord, pipeline: PipelineConfig, phase: PhaseConfig, ordinal: int,
) -> str:
    """Check both recorded reservations and the destination without creating files."""

    path = render_output_path(pipeline, phase, ordinal)
    for visit in manifest["visits"]:
        previous = visit["output"]["path"]
        if paths_overlap(path, previous):
            raise ArtifactError(
                f"visit output {path!r} conflicts with earlier output {previous!r}",
                diagnostic_code="artifact-path-collision",
                details={"path": path, "visit_number": ordinal},
            )
    try:
        checked_write_path(directory, path, replace=False)
    except (ArtifactError, OSError) as exc:
        raise ArtifactError(
            f"visit output {path!r} is unavailable: {exc}",
            diagnostic_code="artifact-path-collision",
            details={"path": path, "visit_number": ordinal},
        ) from exc
    return path


def collect_resources(
    directory: Path,
    manifest: RunRecord,
    pipeline: PipelineConfig,
    phase: PhaseConfig,
    *,
    repository_root: Path,
    ordinal: int,
) -> VisitResources:
    """Resolve inputs, reject output collisions, then capture skill/template hashes.

    The store supplies the current or sealed proposed manifest under its lock.
    This helper neither changes that manifest nor coordinates external writers.
    """

    inputs = [
        resolve_input_reference(reference, manifest, directory)
        for reference in phase.inputs
    ]
    output_path = available_output_path(directory, manifest, pipeline, phase, ordinal)
    skill = {
        "path": relative_path(phase.skill_path, repository_root),
        "sha256": sha256_file(phase.skill_path),
    }
    template = None
    if phase.output_template_path is not None:
        template = {
            "path": relative_path(phase.output_template_path, repository_root),
            "sha256": sha256_file(phase.output_template_path),
        }
    return VisitResources(inputs, output_path, skill, template)
