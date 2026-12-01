"""Public facade for declarative pipeline configuration."""

from __future__ import annotations

from ._config.config_errors import PipelineConfigError
from ._config.config_fields import IDENTIFIER_PATTERN
from ._config.config_loader import SUPPORTED_SCHEMA_VERSION, load_pipeline
from ._config.config_phase_parser import MUTATION_POLICIES, VALIDATOR_TYPES
from ._config.config_models import (
    PhaseConfig,
    PipelineConfig,
    TransitionConfig,
    ValidationCommand,
    ValidatorConfig,
)
from .contracts import RESERVED_COMMANDS


def require_pipeline_hash(pipeline: PipelineConfig, expected_hash: str) -> None:
    """Reject configuration drift for a persisted in-progress run."""

    if pipeline.config_hash != expected_hash:
        raise PipelineConfigError(
            "pipeline-hash-mismatch",
            "pipeline configuration changed after the run was created",
            path=pipeline.path,
            field="config_hash",
            value={"expected": expected_hash, "actual": pipeline.config_hash},
            remediation="restore the original pipeline or start a new run",
        )
