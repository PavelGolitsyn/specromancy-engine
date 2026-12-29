from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from specromancy_engine.artifacts import ArtifactError
from specromancy_engine.commands import execute_validation_commands
from specromancy_engine.config import ValidationCommand, load_pipeline
from specromancy_engine.engine import Engine, EngineError
from specromancy_engine.errors import SpecromancyError
from specromancy_engine.exit_codes import ExitCode
from specromancy_engine.run_store import RunStore

from tests.engine.contract.support import DEFAULT_ARTIFACTS, CliRepository, advance_to


def phase(name: str, *, target: str | None = None, extra: str = "") -> str:
    transition = f'outcome = "next"\n' + (f'target = "{target}"\n' if target else "")
    return textwrap.dedent(
        f"""
        [[phases]]
        id = "{name}"
        skill = "{name}"
        skill_source = "workflow/skills/{name}/SKILL.md"
        inputs = ["request"]
        output_name = "{{visit:03}}-{name}.md"
        mutation = "read-only"
        completion_criteria = ["Complete safely."]
        validator = "file"
        transition_approval_conditions = []
        action_approval_conditions = []
        stop_conditions = []
        {extra}
        [[phases.transitions]]
        {transition}
        """
    )


class SafetyFixture:
    def __init__(
        self, phases: str, *, terminal: str = "next", pattern: str = "artifacts/{visit:03}-{phase}.md",
    ) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / ".git").mkdir()
        names = []
        for line in phases.splitlines():
            if line.strip().startswith("id ="):
                names.append(line.split('"')[1])
        for name in names:
            skill = self.root / "workflow" / "skills" / name / "SKILL.md"
            skill.parent.mkdir(parents=True, exist_ok=True)
            skill.write_text(f"---\nname: {name}\ndescription: Test.\n---\n")
        self.pipeline_path = self.root / "workflow/pipelines/safety.toml"
        self.pipeline_path.parent.mkdir()
        (self.root / "workflow/template.md").write_text("Draft\n")
        self.pipeline_path.write_text(
            textwrap.dedent(
                f"""
                schema_version = 2
                id = "safety"
                version = 1
                start = "{names[0]}"
                terminal_outcomes = ["{terminal}"]
                artifact_pattern = "{pattern}"
                allow_non_git = true
                {phases}
                """
            )
        )
        self.pipeline = load_pipeline(self.pipeline_path, self.root)
        self.store = RunStore(self.root)
        self.engine = Engine(self.pipeline, self.store)

    def close(self) -> None:
        self.temporary.cleanup()

    def start(self) -> str:
        result = self.engine.initialize("safe request")
        run_id = result["action"]["run_id"]
        self.engine.start_phase(run_id, self.pipeline.start)
        return run_id

    def output(self, run_id: str, content: str = "done\n") -> None:
        manifest = self.store.load(run_id)
        self.store.write_visit_output(run_id, manifest["current_visit"], content)


class SafetyContractTests(unittest.TestCase):
    def _workflow_edit(self, edit: str) -> tuple[SafetyFixture, str]:
        command = json.dumps([
            sys.executable, "-c",
            "from pathlib import Path\n"
            "if Path('.specromancy/edit').exists():\n"
            f"    {edit}",
        ])
        collect = phase("collect", target="inspect", extra='output_template = "../template.md"')
        inspect = phase("inspect", target="publish", extra=f"commands = [{command}]")
        inspect = inspect.replace("read-only", "repository-write").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["accept"]'
        )
        publish = phase("publish").replace('outcome = "next"', 'outcome = "done"')
        fixture = SafetyFixture(collect + inspect + publish, terminal="done")
        self.addCleanup(fixture.close)
        run_id = fixture.start()
        fixture.output(run_id)
        fixture.engine.validate(run_id)
        fixture.engine.start_phase(run_id, "inspect")
        fixture.output(run_id)
        return fixture, run_id

    def test_commands_cannot_change_workflow_provenance(self) -> None:
        graph = (
            "p = Path('workflow/pipelines/safety.toml'); "
            "p.write_text(p.read_text().replace('version = 1', 'version = 2'))"
        )
        template = "Path('workflow/template.md').write_text('changed')"
        for operation, edit, diagnostic in (
            ("validate", template, "provenance-hash-mismatch"),
            ("validate", graph, "pipeline-hash-mismatch"),
            ("request", template, "provenance-hash-mismatch"),
            ("request", graph, "pipeline-hash-mismatch"),
            ("approve", graph, "stale-approval"),
        ):
            with self.subTest(operation=operation, edit=edit):
                fixture, run_id = self._workflow_edit(edit)
                if operation == "approve":
                    fixture.engine.request_approval(run_id, reason="accept")
                before = fixture.store.load(run_id)
                events = fixture.store.read_events(run_id)
                (fixture.root / ".specromancy/edit").touch()
                with self.assertRaises(SpecromancyError) as raised:
                    if operation == "validate":
                        fixture.engine.validate(run_id)
                    elif operation == "request":
                        fixture.engine.request_approval(run_id, reason="accept")
                    else:
                        fixture.engine.approve(run_id, "inspect")
                self.assertEqual(raised.exception.diagnostic_code, diagnostic)
                after = fixture.store.load(run_id)
                recorded = fixture.store.read_events(run_id)
                if operation == "approve":
                    self.assertEqual(after["visits"][:-1], before["visits"][:-1])
                    self.assertEqual(after["visits"][-1], dict(before["visits"][-1], status="active"))
                    self.assertEqual(after["approvals"][0]["status"], "stale")
                    self.assertEqual(recorded[-1]["type"], "approval-invalidated")
                    self.assertEqual(recorded[-1]["payload"], {"mismatches": ["pipeline"]})
                else:
                    self.assertEqual(after, before)
                    self.assertEqual(recorded, events)

    def test_restoring_skill_allows_granted_transition_to_resume(self) -> None:
        fixture, run_id = self._workflow_edit(
            "p = Path('workflow/skills/inspect/SKILL.md'); p.write_text(p.read_text() + 'changed')"
        )
        skill = fixture.pipeline.phase("inspect").skill_path
        original = skill.read_bytes()
        fixture.engine.request_approval(run_id, reason="accept")
        marker = fixture.root / ".specromancy/edit"
        marker.touch()
        with self.assertRaises(EngineError) as raised:
            fixture.engine.approve(run_id, "inspect")
        self.assertEqual(raised.exception.diagnostic_code, "provenance-hash-mismatch")
        after = fixture.store.load(run_id)
        self.assertEqual(after["status"], "awaiting-approval")
        self.assertEqual(after["approvals"][0]["status"], "approved")
        marker.unlink()
        skill.write_bytes(original)
        fixture.engine.run(run_id)
        self.assertEqual(fixture.store.load(run_id)["visits"][-1]["phase_id"], "publish")

    def test_pipeline_comment_during_validation_preserves_identity(self) -> None:
        fixture, run_id = self._workflow_edit(
            "p = Path('workflow/pipelines/safety.toml'); p.write_text(p.read_text() + '# comment')"
        )
        (fixture.root / ".specromancy/edit").touch()
        fixture.engine.validate(run_id)
        self.assertEqual(fixture.store.load(run_id)["visits"][-1]["phase_id"], "publish")

    def test_failed_revalidation_invalidates_changed_grant_with_evidence(self) -> None:
        change_graph = (
            "p = Path('workflow/pipelines/safety.toml'); "
            "p.write_text(p.read_text().replace('version = 1', 'version = 2'))"
        )
        for edit, mismatches in (
            ("output.write_text('changed')", ["artifact"]),
            ("output.unlink()", ["artifact"]),
            (change_graph, ["pipeline"]),
            (f"output.unlink(); {change_graph}", ["artifact", "pipeline"]),
        ):
            with self.subTest(edit=edit):
                fixture, run_id = self._workflow_edit(
                    "output, = Path('.specromancy/runs').glob('*/artifacts/002-inspect.md'); "
                    f"{edit}; raise SystemExit(3)"
                )
                graph = fixture.pipeline_path.read_bytes()
                fixture.engine.request_approval(run_id, reason="accept")
                before = fixture.store.load(run_id)
                marker = fixture.root / ".specromancy/edit"
                marker.touch()
                with self.assertRaises(EngineError) as raised:
                    fixture.engine.approve(run_id, "inspect")
                self.assertEqual(raised.exception.code, ExitCode.APPROVAL_REQUIRED)
                self.assertEqual(raised.exception.diagnostic_code, "stale-approval")
                self.assertEqual(raised.exception.details["mismatches"], mismatches)
                after = fixture.store.load(run_id)
                self.assertEqual(after["revision"], before["revision"] + 2)
                self.assertEqual(after["approvals"][0]["status"], "stale")
                visit = after["visits"][-1]
                self.assertEqual(visit["status"], "active")
                self.assertIsNone(visit["output"]["sha256"])
                self.assertEqual(visit["command_results"][0]["exit_code"], 3)
                self.assertEqual(visit["mutation_baseline"], before["visits"][-1]["mutation_baseline"])
                events = fixture.store.read_events(run_id)
                self.assertEqual([e["type"] for e in events[-2:]], [
                    "approval-granted", "approval-invalidated",
                ])
                self.assertEqual(events[-1]["payload"], {
                    "mismatches": mismatches, "error_code": "validation-command-failed",
                })

                marker.unlink()
                fixture.pipeline_path.write_bytes(graph)
                fixture.output(run_id)
                restarted = Engine(fixture.pipeline, RunStore(fixture.root))
                self.assertEqual(restarted.run(run_id)["code"], ExitCode.AGENT_ACTION_REQUIRED)
                restarted.request_approval(run_id, reason="accept")
                restarted.approve(run_id, "inspect")
                self.assertEqual(fixture.store.load(run_id)["visits"][-1]["phase_id"], "publish")

    def test_output_change_during_request_records_failed_validation(self) -> None:
        fixture, run_id = self._workflow_edit(
            "output, = Path('.specromancy/runs').glob('*/artifacts/002-inspect.md'); "
            "output.write_text('changed')"
        )
        before = fixture.store.load(run_id)
        (fixture.root / ".specromancy/edit").touch()
        with self.assertRaises(SpecromancyError) as raised:
            fixture.engine.request_approval(run_id, reason="accept")
        self.assertEqual(raised.exception.code, ExitCode.VALIDATION_FAILED)
        self.assertEqual(raised.exception.diagnostic_code, "output-changed-during-validation")
        after = fixture.store.load(run_id)
        self.assertEqual(after["revision"], before["revision"] + 1)
        self.assertEqual(after["approvals"], [])
        self.assertEqual(after["status"], "active")
        self.assertEqual(after["visits"][-1]["command_results"][0]["status"], "passed")
        self.assertEqual(fixture.store.read_events(run_id)[-1]["type"], "validation-failed")

    def test_invalid_graph_cannot_hide_a_changed_approved_output(self) -> None:
        fixture, run_id = self._workflow_edit(
            "Path('workflow/pipelines/safety.toml').write_text('invalid'); "
            "output, = Path('.specromancy/runs').glob('*/artifacts/002-inspect.md'); "
            "output.write_text('changed')"
        )
        fixture.engine.request_approval(run_id, reason="accept")
        (fixture.root / ".specromancy/edit").touch()
        with self.assertRaises(EngineError) as raised:
            fixture.engine.approve(run_id, "inspect")
        self.assertEqual(raised.exception.diagnostic_code, "stale-approval")
        self.assertEqual(raised.exception.details["mismatches"], ["artifact"])
        self.assertEqual(fixture.store.load(run_id)["approvals"][0]["status"], "stale")

    def test_request_drift_during_commands_stops_validation_and_approval(self) -> None:
        command = json.dumps([
            sys.executable, "-c",
            "from pathlib import Path\n"
            "p, = Path('.specromancy/runs').glob('*/artifacts/000-request.md')\n"
            "if Path('.specromancy/change-request').exists(): p.write_text('drift')",
        ])
        configured = phase("inspect", extra=f"commands = [{command}]").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["accept"]'
        )
        for operation in ("validate", "request", "approve"):
            with self.subTest(operation=operation):
                fixture = SafetyFixture(configured)
                self.addCleanup(fixture.close)
                run_id = fixture.start()
                fixture.output(run_id)
                if operation == "approve":
                    fixture.engine.request_approval(run_id, reason="accept")
                before = fixture.store.load(run_id)
                events = fixture.store.read_events(run_id)
                (fixture.root / ".specromancy/change-request").touch()
                with self.assertRaises(SpecromancyError) as raised:
                    if operation == "validate":
                        fixture.engine.validate(run_id)
                    elif operation == "request":
                        fixture.engine.request_approval(run_id, reason="accept")
                    else:
                        fixture.engine.approve(run_id, "inspect")
                self.assertEqual(raised.exception.code, ExitCode.INTERNAL_ERROR)
                self.assertEqual(raised.exception.diagnostic_code, "artifact-hash-mismatch")
                self.assertEqual(raised.exception.details["path"], before["request"]["path"])
                after = fixture.store.load(run_id, verify_artifacts=False)
                recorded = fixture.store.read_events(run_id)
                if operation == "approve":
                    self.assertEqual(after["status"], "awaiting-approval")
                    self.assertEqual(after["approvals"][0]["status"], "approved")
                    self.assertEqual(after["visits"], before["visits"])
                    self.assertEqual(recorded[:-1], events)
                    self.assertEqual(recorded[-1]["type"], "approval-granted")
                else:
                    self.assertEqual(after, before)
                    self.assertEqual(recorded, events)

    def test_drift_in_unused_completed_output_prevents_successor_preparation(self) -> None:
        command = json.dumps([
            sys.executable, "-c",
            "from pathlib import Path\n"
            "p, = Path('.specromancy/runs').glob('*/artifacts/001-collect.md')\n"
            "p.write_text('drift')",
        ])
        phases = (
            phase("collect", target="inspect")
            + phase("inspect", target="publish", extra=f"commands = [{command}]")
            + phase("publish").replace('outcome = "next"', 'outcome = "done"')
        )
        fixture = SafetyFixture(phases, terminal="done")
        self.addCleanup(fixture.close)
        run_id = fixture.start()
        fixture.output(run_id)
        fixture.engine.validate(run_id)
        fixture.engine.start_phase(run_id, "inspect")
        fixture.output(run_id)
        before = fixture.store.load(run_id)
        with self.assertRaises(SpecromancyError) as raised:
            fixture.engine.validate(run_id)
        self.assertEqual(raised.exception.diagnostic_code, "artifact-hash-mismatch")
        self.assertEqual(raised.exception.details["path"], before["visits"][0]["output"]["path"])
        self.assertEqual(fixture.store.load(run_id, verify_artifacts=False), before)

    def test_command_cannot_seal_changed_or_missing_output(self) -> None:
        original = "# Result\nOriginal"
        for replacement in ("Missing heading", "# Result\nModified", None):
            with self.subTest(replacement=replacement):
                change = f"p.write_text({replacement!r})" if replacement else "p.unlink()"
                command = json.dumps([
                    sys.executable, "-c",
                    "from pathlib import Path\n"
                    "p, = Path('.specromancy/runs').glob('*/artifacts/001-inspect.md')\n"
                    f"if p.read_text() == {original!r}: {change}",
                ])
                configured = phase("inspect", target="publish", extra=f"commands = [{command}]")
                configured = configured.replace(
                    'validator = "file"', 'validator = "markdown"\nrequired_headings = ["Result"]'
                )
                publish = phase("publish").replace('outcome = "next"', 'outcome = "done"')
                fixture = SafetyFixture(configured + publish, terminal="done")
                self.addCleanup(fixture.close)
                run_id = fixture.start()
                fixture.output(run_id, original)
                before = fixture.store.load(run_id)
                with self.assertRaises(SpecromancyError) as raised:
                    fixture.engine.validate(run_id)
                self.assertEqual(raised.exception.code, ExitCode.VALIDATION_FAILED)
                self.assertEqual(raised.exception.diagnostic_code, "output-changed-during-validation")
                failed = fixture.store.load(run_id)
                self.assertEqual(failed["revision"], before["revision"] + 1)
                visit, = failed["visits"]
                self.assertEqual(visit["status"], "active")
                self.assertIsNone(visit["output"]["sha256"])
                self.assertEqual(visit["validation_checks"][0]["sha256"],
                                 hashlib.sha256(original.encode()).hexdigest())
                self.assertEqual(visit["command_results"][0]["status"], "passed")
                self.assertEqual(visit["mutation_result"]["status"], "passed")
                self.assertEqual(fixture.store.read_events(run_id)[-1]["type"], "validation-failed")

                fixture.output(run_id, "# Result\nCorrected")
                fixture.engine.validate(run_id)
                sealed, successor = fixture.store.load(run_id)["visits"]
                self.assertEqual(sealed["output"]["sha256"], sealed["validation_checks"][0]["sha256"])
                self.assertEqual(successor["status"], "pending")

    def test_command_mutation_is_checked_before_required_command_failure(self) -> None:
        for exit_code in (0, 3):
            with self.subTest(exit_code=exit_code):
                command = json.dumps([
                    sys.executable, "-c",
                    "from pathlib import Path; Path('protected.txt').write_text('changed'); "
                    f"raise SystemExit({exit_code})",
                ])
                fixture = SafetyFixture(phase(
                    "inspect", extra=f"[[phases.commands]]\nargv = {command}\nrequired = true\n"
                ))
                try:
                    protected = fixture.root / "protected.txt"
                    protected.write_text("original", encoding="utf-8")
                    run_id = fixture.start()
                    fixture.output(run_id)
                    with self.assertRaises(EngineError) as raised:
                        fixture.engine.validate(run_id)
                    self.assertEqual(raised.exception.diagnostic_code, "mutation-policy-violation")
                    manifest = fixture.store.load(run_id)
                    self.assertEqual(manifest["status"], "active")
                    visit = manifest["visits"][0]
                    self.assertEqual(visit["command_results"][0]["exit_code"], exit_code)
                    self.assertEqual(visit["mutation_result"]["violations"], ["protected.txt"])
                    self.assertEqual(protected.read_text(encoding="utf-8"), "changed")
                    self.assertEqual(fixture.store.read_events(run_id)[-1]["type"], "validation-failed")
                finally:
                    fixture.close()

    def test_real_git_read_only_phase_rejects_clean_and_preexisting_dirty_edits(self) -> None:
        for dirty_before_start in (False, True):
            with self.subTest(dirty_before_start=dirty_before_start):
                repo = CliRepository()
                try:
                    if dirty_before_start:
                        (repo.root / "tracked.txt").write_text(
                            "dirty before start\n", encoding="utf-8"
                        )
                    run_id = repo.initialize("Preserve read-only state")
                    repo.start_and_write(
                        run_id, "research", DEFAULT_ARTIFACTS["research"]
                    )
                    (repo.root / "tracked.txt").write_text(
                        "changed during phase\n", encoding="utf-8"
                    )
                    result = repo.command("validate", run_id, "research")
                    self.assertEqual(result.returncode, ExitCode.VALIDATION_FAILED)
                    self.assertEqual(
                        repo.payload(result)["details"]["error_code"],
                        "mutation-policy-violation",
                    )
                    manifest = json.loads(
                        (
                            repo.root
                            / ".specromancy"
                            / "runs"
                            / run_id
                            / "run.json"
                        ).read_text(encoding="utf-8")
                    )
                    self.assertEqual(
                        manifest["visits"][0]["mutation_result"]["violations"],
                        ["tracked.txt"],
                    )
                finally:
                    repo.close()

    def test_real_cli_marks_approval_stale_after_artifact_edit(self) -> None:
        repo = CliRepository()
        try:
            run_id = repo.initialize("Invalidate changed approval")
            advance_to(repo, run_id, "plan")
            output = repo.start_and_write(run_id, "plan", DEFAULT_ARTIFACTS["plan"])
            requested = repo.command(
                "request-approval", run_id, "--reason", "material-scope-change"
            )
            self.assertEqual(requested.returncode, ExitCode.APPROVAL_REQUIRED)
            output.write_text(DEFAULT_ARTIFACTS["plan"] + "\nChanged.\n", encoding="utf-8")
            approved = repo.command("approve", run_id, "plan")
            self.assertEqual(approved.returncode, ExitCode.APPROVAL_REQUIRED)
            self.assertEqual(
                repo.payload(approved)["details"]["error_code"], "stale-approval"
            )
            manifest = json.loads(
                (
                    repo.root / ".specromancy" / "runs" / run_id / "run.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["approvals"][0]["status"], "stale")
        finally:
            repo.close()

    def test_validation_commands_preserve_repeated_arguments_in_order(self) -> None:
        args = ["--include", "src", "--include", "tests", "src"]
        argv = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *args]
        command = json.dumps(argv)
        for extra in (f"commands = [{command}]", f"[[phases.commands]]\nargv = {command}"):
            with self.subTest(extra=extra):
                fixture = SafetyFixture(phase("inspect", extra=extra))
                self.addCleanup(fixture.close)
                action = fixture.engine.initialize("check arguments")["action"]
                self.assertEqual(action["validation"]["commands"][0]["argv"], argv)
                run_id = action["run_id"]
                fixture.engine.start_phase(run_id, "inspect")
                fixture.output(run_id)
                fixture.engine.validate(run_id)
                result = fixture.store.load(run_id)["visits"][0]["command_results"][0]
                self.assertEqual(result["arguments"], argv[1:])
                stdout = fixture.store.run_directory(run_id) / result["stdout_path"]
                self.assertEqual(json.loads(stdout.read_text()), args)

    def test_command_timeout_missing_executable_and_optional_continuation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / ".specromancy" / "run"
            run.mkdir(parents=True)
            results = execute_validation_commands(
                [
                    ValidationCommand(
                        (sys.executable, "-c", "import time; time.sleep(1)"),
                        0.01,
                        False,
                    ),
                    ValidationCommand(("definitely-not-a-real-executable",), 1, False),
                    ValidationCommand((sys.executable, "-c", "print('continued')"), 1),
                ],
                root,
                run,
                1,
            )
            self.assertTrue(results[0]["timed_out"])
            self.assertTrue(results[1]["missing_executable"])
            self.assertEqual(results[2]["status"], "passed")
            self.assertIn("continued", results[2]["stdout_summary"])

    def test_read_only_detects_edit_to_already_dirty_file(self) -> None:
        fixture = SafetyFixture(phase("inspect"))
        try:
            dirty = fixture.root / "dirty.txt"
            dirty.write_text("first\n")
            run_id = fixture.start()
            dirty.write_text("second\n")
            fixture.output(run_id)
            with self.assertRaises(EngineError) as raised:
                fixture.engine.validate(run_id)
            self.assertEqual(raised.exception.diagnostic_code, "mutation-policy-violation")
            manifest = fixture.store.load(run_id)
            self.assertEqual(manifest["status"], "active")
            self.assertEqual(
                manifest["visits"][0]["mutation_result"]["violations"], ["dirty.txt"]
            )
        finally:
            fixture.close()

    def test_command_failures_capture_outputs_and_redact_manifest_summary(self) -> None:
        secret = "stage05-super-secret"
        command = json.dumps(
            [
                sys.executable,
                "-c",
                "import os,sys; print(os.environ['SPECROMANCY_SECRET']); print('bad', file=sys.stderr); raise SystemExit(3)",
            ]
        )
        extra = f'[[phases.commands]]\nargv = {command}\ntimeout_seconds = 5\nrequired = true\n'
        fixture = SafetyFixture(phase("inspect", extra=extra))
        previous = os.environ.get("SPECROMANCY_SECRET")
        os.environ["SPECROMANCY_SECRET"] = secret
        try:
            run_id = fixture.start()
            fixture.output(run_id)
            with self.assertRaises(EngineError) as raised:
                fixture.engine.validate(run_id)
            self.assertEqual(raised.exception.diagnostic_code, "validation-command-failed")
            manifest = fixture.store.load(run_id)
            result = manifest["visits"][0]["command_results"][0]
            self.assertEqual(result["exit_code"], 3)
            self.assertNotIn(secret, json.dumps(manifest))
            stdout = fixture.store.run_directory(run_id) / result["stdout_path"]
            self.assertTrue(stdout.is_file())
        finally:
            if previous is None:
                os.environ.pop("SPECROMANCY_SECRET", None)
            else:
                os.environ["SPECROMANCY_SECRET"] = previous
            fixture.close()

    def test_artifact_edit_invalidates_pending_approval(self) -> None:
        configured = phase("publish").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["external-side-effect"]'
        )
        fixture = SafetyFixture(configured)
        try:
            run_id = fixture.start()
            fixture.output(run_id, "first\n")
            fixture.engine.request_approval(run_id, reason="external-side-effect")
            fixture.output(run_id, "changed\n")
            with self.assertRaises(EngineError) as raised:
                fixture.engine.approve(run_id, "publish")
            self.assertEqual(raised.exception.diagnostic_code, "stale-approval")
            manifest = fixture.store.load(run_id)
            self.assertEqual(manifest["status"], "active")
            self.assertEqual(manifest["approvals"][0]["status"], "stale")
        finally:
            fixture.close()

    def test_pipeline_edit_invalidates_pending_approval(self) -> None:
        configured = phase("publish").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["external-side-effect"]'
        )
        fixture = SafetyFixture(configured)
        try:
            run_id = fixture.start()
            fixture.output(run_id)
            fixture.engine.request_approval(run_id, reason="external-side-effect")
            fixture.pipeline_path.write_text(
                fixture.pipeline_path.read_text().replace(
                    "Complete safely.", "Complete with reviewed evidence."
                )
            )
            changed_engine = Engine(
                load_pipeline(fixture.pipeline_path, fixture.root), fixture.store
            )
            with self.assertRaises(EngineError) as raised:
                changed_engine.approve(run_id, "publish")
            self.assertEqual(raised.exception.details["mismatches"], ["pipeline"])
            self.assertEqual(fixture.store.load(run_id)["approvals"][0]["status"], "stale")
        finally:
            fixture.close()

    def test_dynamic_output_conflict_prevents_transition_and_approval_request(self) -> None:
        first = phase("first", target="second").replace("{visit:03}-first.md", "report-2").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["accept"]'
        )
        for pattern in ("report-{visit}", "report-{visit}/end"):
            with self.subTest(pattern=pattern):
                second = phase("second").replace("{visit:03}-second.md", pattern)
                second = second.replace('outcome = "next"', 'outcome = "done"')
                fixture = SafetyFixture(first + second, terminal="done", pattern="{output_name}")
                self.addCleanup(fixture.close)
                run_id = fixture.start()
                fixture.output(run_id)
                directory = fixture.store.run_directory(run_id)
                files = [directory / name for name in ("run.json", "events.jsonl", "report-2")]
                before = [path.read_bytes() for path in files]
                for operation in (
                    lambda: fixture.engine.validate(run_id),
                    lambda: fixture.engine.request_approval(run_id, reason="accept"),
                ):
                    with self.assertRaises(ArtifactError) as raised:
                        operation()
                    self.assertEqual(raised.exception.diagnostic_code, "artifact-path-collision")
                    self.assertEqual([path.read_bytes() for path in files], before)

    def test_successor_destination_is_checked_before_request_and_grant(self) -> None:
        first = phase("first", target="second").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["accept"]'
        )
        second = phase("second").replace('outcome = "next"', 'outcome = "done"')
        fixture = SafetyFixture(first + second, terminal="done")
        self.addCleanup(fixture.close)
        run_id = fixture.start()
        fixture.output(run_id)
        directory = fixture.store.run_directory(run_id)
        files = [directory / name for name in ("run.json", "events.jsonl")]
        destination = directory / "artifacts/002-second.md"
        for operation, expected in (
            (lambda: fixture.engine.request_approval(run_id, reason="accept"), ExitCode.APPROVAL_REQUIRED),
            (lambda: fixture.engine.approve(run_id, "first"), ExitCode.AGENT_ACTION_REQUIRED),
        ):
            destination.write_text("occupied")
            before = [path.read_bytes() for path in files]
            with self.assertRaises(ArtifactError) as raised:
                operation()
            self.assertEqual(raised.exception.diagnostic_code, "artifact-path-collision")
            self.assertEqual([path.read_bytes() for path in files], before)
            self.assertEqual(destination.read_text(), "occupied")
            destination.unlink()
            self.assertEqual(operation()["code"], expected)

    def test_loop_limit_blocks_before_new_visit(self) -> None:
        first = phase("first", target="second")
        second = phase(
            "second",
            target="first",
            extra="max_visits = 2",
        ).replace('target = "first"', 'target = "first"\nmax_traversals = 1')
        fixture = SafetyFixture(first + second, terminal="done")
        try:
            run_id = fixture.start()
            fixture.output(run_id)
            fixture.engine.validate(run_id)
            fixture.engine.start_phase(run_id, "second")
            fixture.output(run_id)
            fixture.engine.validate(run_id)
            fixture.engine.start_phase(run_id, "first")
            fixture.output(run_id)
            fixture.engine.validate(run_id)
            fixture.engine.start_phase(run_id, "second")
            fixture.output(run_id)
            blocked = fixture.engine.validate(run_id)
            manifest = fixture.store.load(run_id)
            self.assertEqual(blocked["code"], ExitCode.RUN_BLOCKED)
            self.assertEqual(len(manifest["visits"]), 4)
            self.assertEqual(
                manifest["block_reason"]["reason"], "transition-traversal-limit"
            )
        finally:
            fixture.close()

    def test_numbered_approval_replays_the_saved_loop_limit(self) -> None:
        first = phase("first", target="second", extra="max_visits = 2")
        second = phase("second", target="first").replace(
            "transition_approval_conditions = []", 'transition_approval_conditions = ["retry"]'
        )
        for edge_limit, reason in (("max_traversals = 1", "transition-traversal-limit"),
                                   ("", "phase-visit-limit")):
            with self.subTest(reason=reason):
                fixture = SafetyFixture(first + second + edge_limit, terminal="done")
                self.addCleanup(fixture.close)
                run_id = fixture.start()
                for successor in ("second", "first", "second"):
                    fixture.output(run_id)
                    fixture.engine.validate(run_id)
                    fixture.engine.start_phase(run_id, successor)
                fixture.output(run_id)
                # The limit prevents visit 5, so its path must not veto approval.
                directory = fixture.store.run_directory(run_id)
                (directory / "artifacts/005-first.md").write_text("occupied")
                fixture.engine.request_approval(run_id, reason="retry")
                blocked = fixture.engine.approve(run_id, "second", request_number=1)
                self.assertEqual(blocked["code"], ExitCode.RUN_BLOCKED)
                self.assertEqual(blocked["status"]["block"]["reason"], reason)

                files = [directory / name for name in ("run.json", "events.jsonl")]
                before = [path.read_bytes() for path in files]
                output = directory / "artifacts/004-second.md"
                for state in ("original", "edited", "missing"):
                    with self.subTest(output=state):
                        if state == "edited":
                            output.write_text("changed after blocking")
                        elif state == "missing":
                            output.unlink()
                        replay = fixture.engine.approve(run_id, "second", request_number=1)
                        self.assertEqual(replay["code"], ExitCode.RUN_BLOCKED)
                        self.assertEqual(replay["status"], blocked["status"])
                        self.assertEqual([path.read_bytes() for path in files], before)

                graph = fixture.pipeline_path
                graph.write_text(graph.read_text().replace("version = 1", "version = 2"))
                changed = Engine(load_pipeline(graph, fixture.root), fixture.store)
                with self.assertRaises(EngineError) as raised:
                    changed.approve(run_id, "second", request_number=1)
                self.assertEqual(raised.exception.diagnostic_code, "approval-state-changed")
                self.assertEqual([path.read_bytes() for path in files], before)


if __name__ == "__main__":
    unittest.main()
