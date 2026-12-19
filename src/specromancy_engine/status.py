"""Read-only status projection for persisted runs."""

from __future__ import annotations

import shlex
from typing import Any

from ._config.config_models import PipelineConfig
from ._engine.approvals import approved_record
from ._engine.command_guidance import (
    NextStep, render_required_input, replacement_request, validation_step,
)
from ._engine.provenance import pipeline_matches
from ._runs.run_records import ApprovalRecord, RunRecord, current_visit, latest_approval


STATUS_SCHEMA_VERSION = 2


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


def _next_step(manifest: RunRecord, pipeline: PipelineConfig | None) -> NextStep:
    run_id = manifest["run_id"]
    state = manifest["status"]
    if state == "paused":
        return ["specromancy", "resume", run_id], None
    if state == "blocked":
        return ["specromancy", "status", run_id], None
    current = current_visit(manifest)
    if current is None:
        return None, None
    if state == "awaiting-agent":
        return ["specromancy", "phase", run_id, current["phase_id"]], None
    if state == "active":
        if any(record.get("kind") == "action" and record.get("visit_number") == current["ordinal"]
               and record.get("status") in {"approved", "declined"} for record in manifest["approvals"]):
            return ["specromancy", "phase", run_id, current["phase_id"]], None
    elif state == "awaiting-approval":
        pending = latest_approval(
            manifest, "pending", visit_number=current["ordinal"]
        )
        if pending:
            return describe_approval(manifest, pending).get(
                "approve_command", ["specromancy", "approve", run_id, current["phase_id"]]
            ), None
        if approved_record(manifest, current["ordinal"]) is not None:
            return ["specromancy", "run", run_id], None
    else:
        return None, None

    # Only the original graph can supply valid reasons and outcomes.
    if pipeline is None or not pipeline_matches(pipeline, manifest):
        return None, None
    phase = next((p for p in pipeline.phases if p.id == current["phase_id"]), None)
    if phase is None:
        return None, None
    if state == "active":
        return validation_step(run_id, phase)
    for number in range(len(manifest["approvals"]), 0, -1):
        record = manifest["approvals"][number - 1]
        if (record.get("visit_number") == current["ordinal"]
                and record.get("kind") == "transition" and record.get("status") == "stale"):
            return replacement_request(run_id, phase, number)
    return None, None


def render_next_step(status: dict[str, Any]) -> str:
    if status["next_command"] is not None:
        return "Next: " + shlex.join(status["next_command"])
    if status["required_input"] is not None:
        return render_required_input(status["required_input"])
    return ""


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
