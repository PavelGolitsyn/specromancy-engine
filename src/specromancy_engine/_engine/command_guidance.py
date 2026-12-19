"""Build executable commands or describe the choices needed to complete them."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from .._config.config_models import PhaseConfig
from .command_decisions import successful_outcomes


NextStep = tuple[list[str] | None, dict[str, Any] | None]


def validation_step(run_id: str, phase: PhaseConfig, *, root: Path | None = None) -> NextStep:
    outcomes = successful_outcomes(phase)
    if not outcomes:
        return None, None

    command = ["specromancy"]
    if root is not None:
        command.extend(["--root", str(root)])
    command.extend(["validate", run_id, phase.id])
    if len(outcomes) == 1:
        return command, None
    return None, {
        "kind": "validation",
        "cause": "outcome-required",
        "command_prefix": command,
        "choices": {"--outcome": outcomes},
    }


def replacement_request(run_id: str, phase: PhaseConfig, previous_request: int) -> NextStep:
    reasons = phase.transition_approval_conditions
    outcomes = successful_outcomes(phase)
    if not reasons or not outcomes:
        return None, None

    command = ["specromancy", "request-approval", run_id]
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
