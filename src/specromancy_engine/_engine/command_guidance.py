"""Build executable commands or describe the choices needed to complete them."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from .._config.config_models import PhaseConfig
from .._runs.run_records import RunRecord, VisitRecord
from .approvals import stale_transition_request
from .command_decisions import successful_outcomes


NextStep = tuple[list[str] | None, dict[str, Any] | None]


def cli_command(root: Path, *args: str) -> list[str]:
    """Keep emitted commands independent of the caller's working directory."""
    return ["specromancy", "--root", str(root), *args]


def completion_step(
    manifest: RunRecord, visit: VisitRecord, phase: PhaseConfig, *, root: Path,
) -> NextStep:
    """Choose the command that validates this output and respects its approval gate."""
    outcomes = successful_outcomes(phase)
    if not outcomes:
        return None, None

    previous_request = stale_transition_request(manifest, visit["ordinal"])
    if previous_request is not None:
        command = cli_command(root, "request-approval", manifest["run_id"])
        return _replacement_request(command, phase, previous_request, outcomes)

    command = cli_command(root, "validate", manifest["run_id"], phase.id)
    if len(outcomes) == 1:
        return command, None
    return None, {
        "kind": "validation",
        "cause": "outcome-required",
        "command_prefix": command,
        "choices": {"--outcome": outcomes},
    }


def _replacement_request(
    command: list[str], phase: PhaseConfig, previous_request: int, outcomes: list[str],
) -> NextStep:
    reasons = phase.transition_approval_conditions
    if not reasons:
        return None, None

    choices = {}
    if len(reasons) > 1:
        choices["--reason"] = list(reasons)
    elif phase.action_approval_conditions:
        # The CLI resolves an omitted reason across both approval kinds.
        command.extend(["--reason", reasons[0]])
    if len(outcomes) > 1:
        choices["--outcome"] = outcomes
    if not choices:
        return command, None
    return None, {
        "kind": "transition-approval",
        "cause": "stale-approval",
        "previous_request": previous_request,
        "command_prefix": command,
        "choices": choices,
    }


def render_required_input(required: dict[str, Any]) -> str:
    lines = []
    if required["cause"] == "stale-approval":
        lines.append(f"Previous approval request #{required['previous_request']} is stale.")
    lines.append("Required choices:")
    usage = list(required["command_prefix"])
    for flag, values in required["choices"].items():
        lines.append(f"  {flag}  {', '.join(values)}")
        usage.extend([flag, flag.removeprefix("--").upper()])
    lines.append("Usage: " + shlex.join(usage))
    return "\n".join(lines)
