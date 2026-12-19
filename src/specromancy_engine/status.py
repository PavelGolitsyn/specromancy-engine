"""Read-only status projection for persisted runs."""

from __future__ import annotations

import shlex
from typing import Any

from ._config.config_models import PhaseConfig, PipelineConfig
from ._engine.approvals import approved_record
from ._engine.command_decisions import successful_outcomes
from ._engine.provenance import pipeline_matches
from ._runs.run_records import ApprovalRecord, RunRecord, current_visit, latest_approval


STATUS_SCHEMA_VERSION = 2
NextStep = tuple[list[str] | None, dict[str, Any] | None]


def describe_approval(manifest: RunRecord, approval: ApprovalRecord) -> dict[str, Any]:
    if not approval.get("phase_id") or not approval.get("reason"):
        return approval
    number = manifest["approvals"].index(approval) + 1
    target = [manifest["run_id"], approval.get("phase_id"), "--request", str(number)]
    result = {**approval, "request_number": number, "approve_command": ["specromancy", "approve", *target]}
    if approval.get("kind") == "action":
        result["decline_command"] = ["specromancy", "decline", *target]
    return result


def render_approval(record: dict[str, Any]) -> str:
    if "request_number" not in record:
        return f"Approval: {record.get('reason', 'pending')}"
    lines = [f"Request {record['request_number']}: {record['reason']}",
             f"Phase: {record['phase_id']}"]
    if record.get("details") is not None:
        lines.append(f"Details: {record['details']}")
    lines.append("Approve: " + shlex.join(record["approve_command"]))
    if "decline_command" in record:
        lines.append("Decline: " + shlex.join(record["decline_command"]))
    return "\n".join(lines)


def build_status(
    manifest: RunRecord,
    pipeline: PipelineConfig | None,
    *,
    warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    current = current_visit(manifest)
    completed = [
        {
            "visit_id": visit["ordinal"],
            "phase": visit["phase_id"],
            "outcome": visit["chosen_outcome"],
            "output": visit["output"],
        }
        for visit in manifest["visits"]
        if visit["status"] == "completed"
    ]
    pending_approval = latest_approval(manifest, "pending")
    command, required_input = _next_step(manifest, pipeline)
    return {
        "schema_version": STATUS_SCHEMA_VERSION,
        "run_id": manifest["run_id"],
        "pipeline": {
            **manifest["pipeline"],
            "current_sha256": pipeline.config_hash if pipeline is not None else None,
        },
        "status": manifest["status"],
        "current": (
            {
                "visit_id": current["ordinal"],
                "phase": current["phase_id"],
                "status": current["status"],
                "output": current["output"],
            }
            if current is not None
            else None
        ),
        "completed_visits": completed,
        "pending_approval": describe_approval(manifest, pending_approval) if pending_approval else None,
        "block": manifest["block_reason"],
        "terminal_result": manifest["terminal_result"],
        "next_command": command,
        "required_input": required_input,
        "warnings": list(warnings or []),
    }


def _replacement_request(run_id: str, phase: PhaseConfig, previous_request: int) -> NextStep:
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


def _next_step(manifest: RunRecord, pipeline: PipelineConfig | None) -> NextStep:
    run_id = manifest["run_id"]
    current = current_visit(manifest)
    if manifest["status"] == "awaiting-agent" and current is not None:
        return ["specromancy", "phase", run_id, current["phase_id"]], None
    if manifest["status"] == "active" and current is not None:
        if any(record.get("kind") == "action" and record.get("visit_number") == current["ordinal"]
               and record.get("status") in {"approved", "declined"} for record in manifest["approvals"]):
            return ["specromancy", "phase", run_id, current["phase_id"]], None
        return ["specromancy", "validate", run_id, current["phase_id"]], None
    if manifest["status"] == "awaiting-approval" and current is not None:
        pending = latest_approval(
            manifest, "pending", visit_number=current["ordinal"]
        )
        if pending:
            return describe_approval(manifest, pending).get(
                "approve_command", ["specromancy", "approve", run_id, current["phase_id"]]
            ), None
        if approved_record(manifest, current["ordinal"]) is not None:
            return ["specromancy", "run", run_id], None
        if pipeline is None or not pipeline_matches(pipeline, manifest):
            return None, None
        for number in range(len(manifest["approvals"]), 0, -1):
            record = manifest["approvals"][number - 1]
            if (record.get("visit_number") == current["ordinal"]
                    and record.get("kind") == "transition" and record.get("status") == "stale"):
                return _replacement_request(run_id, pipeline.phase(current["phase_id"]), number)
    if manifest["status"] == "paused":
        return ["specromancy", "resume", run_id], None
    if manifest["status"] == "blocked":
        return ["specromancy", "status", run_id], None
    return None, None


def render_next_step(status: dict[str, Any]) -> str:
    if status["next_command"] is not None:
        return "Next: " + shlex.join(status["next_command"])
    required = status["required_input"]
    if required is None:
        return ""
    lines = [f"Previous approval request #{required['previous_request']} is stale.", "Required choices:"]
    usage = list(required["command_prefix"])
    for flag, values in required["choices"].items():
        lines.append(f"  {flag}  {', '.join(values)}")
        usage.extend([flag, flag.removeprefix("--").upper()])
    lines.append("Usage: " + shlex.join(usage))
    return "\n".join(lines)


def render_status(status: dict[str, Any]) -> str:
    current = status["current"]
    lines = [
        f"Run: {status['run_id']}",
        f"Pipeline: {status['pipeline']['id']} v{status['pipeline']['version']}",
        f"Status: {status['status']}",
    ]
    if current is not None:
        lines.append(
            f"Current: visit {current['visit_id']} / {current['phase']} / {current['status']}"
        )
    lines.append(f"Completed visits: {len(status['completed_visits'])}")
    if status["pending_approval"] is not None:
        lines.append(render_approval(status["pending_approval"]))
    if status["block"] is not None:
        lines.append(f"Block: {status['block']}")
    if guidance := render_next_step(status):
        lines.append(guidance)
    for warning in status["warnings"]:
        lines.append(f"Warning: {warning['message']}")
    return "\n".join(lines)
