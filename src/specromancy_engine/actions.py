"""Stable action packets for harness-neutral phase execution."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from ._config.config_models import PipelineConfig
from ._engine.command_guidance import cli_command, completion_step, render_required_input
from ._runs.run_records import RunRecord, SealedArtifactRecord, VisitRecord


ACTION_PACKET_SCHEMA_VERSION = 3


def build_action_packet(
    pipeline: PipelineConfig,
    manifest: RunRecord,
    visit: VisitRecord,
) -> dict[str, Any]:
    """Return a fully resolved, versioned packet for one visit."""

    phase = pipeline.phase(visit["phase_id"])
    run_directory = (
        pipeline.repository_root / ".specromancy" / "runs" / manifest["run_id"]
    )
    start_command = validate_command = required_input = None
    if visit["status"] == "pending":
        start_command = cli_command(pipeline.repository_root, "phase", manifest["run_id"], phase.id)
    elif visit["status"] == "active":
        validate_command, required_input = completion_step(
            manifest, visit, phase, root=pipeline.repository_root
        )
    return {
        "schema_version": ACTION_PACKET_SCHEMA_VERSION,
        "run_id": manifest["run_id"],
        "visit_id": visit["ordinal"],
        "visit_attempt": visit["attempt"],
        "visit_status": visit["status"],
        "start_command": start_command,
        "phase": phase.id,
        "skill": _repository_record(pipeline.repository_root, visit["skill"]),
        "inputs": [
            {
                **record,
                "absolute_path": str(run_directory / record["path"]),
            }
            for record in visit["inputs"]
        ],
        "output": {
            **visit["output"],
            "absolute_path": str(run_directory / visit["output"]["path"]),
        },
        "template": (
            _repository_record(pipeline.repository_root, visit["template"])
            if visit["template"] is not None
            else None
        ),
        "mutation": {
            "policy": phase.mutation,
            "allowlist": list(phase.allowlist),
        },
        "completion_criteria": list(phase.completion_criteria),
        "validation": {
            "type": phase.validator.type,
            "required_headings": list(phase.validator.required_headings),
            "heading_occurrence": phase.validator.heading_occurrence,
            "schema": phase.validator.declared_path,
            "commands": [
                {
                    "argv": list(command.argv),
                    "timeout_seconds": command.timeout_seconds,
                    "required": command.required,
                }
                for command in phase.commands
            ],
        },
        "action_approval_conditions": list(phase.action_approval_conditions),
        "transition_approval_conditions": list(phase.transition_approval_conditions),
        "action_decisions": [
            {**record, "request_number": number}
            for number, record in enumerate(manifest["approvals"], 1)
            if record.get("kind") == "action" and record.get("visit_number") == visit["ordinal"]
            and record.get("status") in {"approved", "declined"}
        ],
        "stop_conditions": list(phase.stop_conditions),
        "outcomes": [transition.outcome for transition in phase.transitions],
        "final_validation_command": validate_command,
        "required_input": required_input,
    }


def render_action_packet(packet: dict[str, Any]) -> str:
    """Render a concise terminal representation without losing exact paths."""

    inputs = "\n".join(
        f"- {item['reference']}: {item['absolute_path']} ({item['sha256']})"
        for item in packet["inputs"]
    )
    criteria = "\n".join(
        f"- {criterion}" for criterion in packet["completion_criteria"]
    )
    mutation = packet["mutation"]["policy"]
    allowlist = packet["mutation"]["allowlist"]
    if allowlist:
        mutation += f" ({', '.join(allowlist)})"
    approval_reasons = []
    for kind in ("action", "transition"):
        reasons = packet[f"{kind}_approval_conditions"]
        if reasons:
            approval_reasons.append(f"{kind.capitalize()} approval reasons: {', '.join(reasons)}")
    if packet["start_command"] is not None:
        guidance = "Start before editing: " + shlex.join(packet["start_command"])
    elif packet["required_input"] is not None:
        guidance = render_required_input(packet["required_input"])
    elif packet["final_validation_command"] is not None:
        guidance = "Validate: " + shlex.join(packet["final_validation_command"])
    else:
        guidance = "No validation outcome is available."
    return "\n".join(
        (
            f"Run: {packet['run_id']}",
            f"Visit: {packet['visit_id']} ({packet['visit_status']})",
            f"Phase: {packet['phase']}",
            f"Skill: {packet['skill']['absolute_path']}",
            "Inputs:",
            inputs or "- none",
            f"Output: {packet['output']['absolute_path']}",
            f"Mutation: {mutation}",
            *approval_reasons,
            *(f"Action {a['request_number']} ({a['status']}, {a['reason']}): {a['details']}"
              for a in packet["action_decisions"]),
            "Completion criteria:",
            criteria or "- none",
            guidance,
        )
    )


def _repository_record(root: Path, record: SealedArtifactRecord) -> dict[str, Any]:
    return {**record, "absolute_path": str(root / record["path"])}
