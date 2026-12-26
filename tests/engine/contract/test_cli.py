from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from specromancy_engine.cli import main
from specromancy_engine.exit_codes import ExitCode
from specromancy_engine.run_store import RunStore, RunStoreError


ROOT = Path(__file__).resolve().parents[3]


class CliContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / ".git").mkdir()
        skill = self.root / "workflow" / "skills" / "compose" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(
            "---\nname: compose\ndescription: Fixture.\n---\n", encoding="utf-8"
        )
        self.pipeline = self.root / "workflow/pipelines/cli-fixture.toml"
        self.pipeline.parent.mkdir(parents=True)
        (self.root / "workflow/pipelines.toml").write_text(
            'schema_version = 1\n[[pipelines]]\nid = "cli-fixture"\npath = "pipelines/cli-fixture.toml"\n', encoding="utf-8"
        )
        self.pipeline.write_text(
            textwrap.dedent(
                """
                schema_version = 2
                id = "cli-fixture"
                version = 1
                start = "compose"
                terminal_outcomes = ["done"]
                artifact_pattern = "artifacts/{visit:03}-{phase}.md"
                allow_non_git = true
                [[phases]]
                id = "compose"
                skill = "compose"
                skill_source = "workflow/skills/compose/SKILL.md"
                inputs = ["request"]
                output_name = "{visit:03}-result.md"
                mutation = "read-only"
                completion_criteria = ["Write a result."]
                validator = "file"
                transition_approval_conditions = []
                action_approval_conditions = []
                stop_conditions = []
                max_visits = 1
                [[phases.transitions]]
                outcome = "done"
                """
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def command(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "specromancy_engine",
                "--json",
                "--root",
                str(self.root),
                "--pipeline",
                "cli-fixture",
                *arguments,
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

    def test_fresh_process_drives_full_run_with_dynamic_alias(self) -> None:
        initialized = self.command("init", "Build the fixture")
        self.assertEqual(initialized.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        init_payload = json.loads(initialized.stdout)
        self.assertEqual(init_payload["schema_version"], 1)
        self.assertEqual(init_payload["action"]["visit_status"], "pending")
        run_id = init_payload["action"]["run_id"]

        started = self.command("compose", run_id)
        self.assertEqual(started.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        action = json.loads(started.stdout)["action"]
        self.assertEqual(action["visit_status"], "active")
        Path(action["output"]["absolute_path"]).write_text(
            "complete\n", encoding="utf-8"
        )

        status = self.command("status", run_id)
        self.assertEqual(status.returncode, ExitCode.SUCCESS)
        self.assertEqual(json.loads(status.stdout)["status"]["status"], "active")
        completed = self.command("validate", run_id, "compose")
        self.assertEqual(completed.returncode, ExitCode.SUCCESS, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["status"]["status"], "completed")
        resumed = self.command("resume", run_id)
        self.assertEqual(resumed.returncode, ExitCode.SUCCESS)

    def test_terminal_status_takes_precedence_over_a_pending_visit(self) -> None:
        store = RunStore(self.root)
        for status, code in (("completed", ExitCode.SUCCESS), ("blocked", ExitCode.RUN_BLOCKED)):
            with self.subTest(status=status):
                run_id = json.loads(self.command("init", "terminal").stdout)["action"]["run_id"]
                # Reproduce a run-level result recorded without closing the visit.
                store.mutate(run_id, "test-result", lambda m: m.update(status=status))
                directory = store.run_directory(run_id)
                files = [directory / name for name in ("run.json", "events.jsonl")]
                before = [path.read_bytes() for path in files]
                for command in ("run", "resume"):
                    result = self.command(command, run_id)
                    self.assertEqual(result.returncode, code)
                    self.assertEqual(json.loads(result.stdout)["status"]["status"], status)
                for command in (("phase", run_id, "compose"), ("compose", run_id)):
                    self.assertEqual(self.command(*command).returncode, ExitCode.ILLEGAL_TRANSITION)
                with self.assertRaises(RunStoreError) as raised:
                    store.mutate(run_id, "restart", lambda m: m.update(status="awaiting-agent"))
                self.assertEqual(raised.exception.code, ExitCode.ILLEGAL_TRANSITION)
                self.assertEqual([path.read_bytes() for path in files], before)

    def test_validate_rejects_linked_command_logs_before_writing_either_stream(self) -> None:
        graph = self.pipeline.read_text(encoding="utf-8")
        graph = graph.replace("max_visits = 1", 'commands = [["echo", "log"]]')
        self.pipeline.write_text(graph, encoding="utf-8")
        note = self.root / "note.txt"
        for name, target, link in (
            ("commands/001-fixed-01-stdout.txt", note, Path.symlink_to),
            ("commands/001-fixed-01-stderr.txt", note, Path.symlink_to),
            ("commands/001-fixed-01-stdout.txt", note, Path.hardlink_to),
            ("commands", self.root, Path.symlink_to),
        ):
            with self.subTest(name=name, link=link):
                note.write_bytes(b"original")
                init = self.command("init", "Capture logs")
                run_id = json.loads(init.stdout)["action"]["run_id"]
                action = json.loads(self.command("compose", run_id).stdout)["action"]
                Path(action["output"]["absolute_path"]).write_bytes(b"done")
                directory = self.root / ".specromancy/runs" / run_id
                records = [directory / "run.json", directory / "events.jsonl"]
                before = [path.read_bytes() for path in records]
                destination = directory / name
                if destination.is_dir():
                    destination.rmdir()
                link(destination, target)

                errors = StringIO()
                with patch("specromancy_engine.commands.token_hex", return_value="fixed"):
                    code = main(
                        ["--json", "--root", str(self.root), "validate", run_id],
                        stderr=errors,
                    )
                self.assertEqual(code, ExitCode.INTERNAL_ERROR, errors.getvalue())
                details = json.loads(errors.getvalue())["details"]
                self.assertEqual(details["error_code"], "unsafe-artifact-path")
                self.assertEqual(note.read_bytes(), b"original")
                self.assertEqual([path.read_bytes() for path in records], before)
                self.assertTrue(destination.samefile(target))
                destination.unlink()
                logs = directory / "commands"
                self.assertFalse(logs.exists() and any(logs.iterdir()))

                logs.mkdir(exist_ok=True)
                legacy_log = logs / "001-01-stdout.txt"
                legacy_log.write_bytes(b"previous")
                retry = self.command("validate", run_id)
                self.assertEqual(retry.returncode, ExitCode.SUCCESS, retry.stderr)
                self.assertEqual(legacy_log.read_bytes(), b"previous")
                manifest = json.loads((directory / "run.json").read_bytes())
                result = manifest["visits"][0]["command_results"][0]
                self.assertEqual((directory / result["stdout_path"]).read_bytes(), b"log\n")
                self.assertEqual((directory / result["stderr_path"]).read_bytes(), b"")

    def test_init_rejects_unsafe_output_paths_before_creating_a_run(self) -> None:
        graph = self.pipeline.read_text(encoding="utf-8")
        for artifact_pattern, output_name, field in (
            ("artifacts//{output_name}", "{visit:03}-result.md", "artifact_pattern"),
            ("{output_name}", r"bad\u0000name", "artifact_pattern"),
            ("{output_name}", "x" * 256, "artifact_pattern"),
            ("{output_name}", "é" * 128 + "/result", "artifact_pattern"),
            ("{output_name}", ("a" * 200 + "/") * 21 + "result", "artifact_pattern"),
            ("artifacts/{output_name}", "./result.md", "output_name"),
            ("artifacts/{output_name:.1}/result.md", ".hidden", "artifact_pattern"),
            (".", "result.md", "artifact_pattern"),
            ("{output_name}", "commands/002-01-stdout.txt", "artifact_pattern"),
            ("commands/{visit:03}-01-stderr.txt", "result.md", "artifact_pattern"),
            ("Commands/log.txt/result.md", "result.md", "artifact_pattern"),
            ("commands", "result.md", "artifact_pattern"),
            (".lock/report", "result.md", "artifact_pattern"),
            ("run.json", "result.md", "artifact_pattern"),
            ("events.jsonl/report", "result.md", "artifact_pattern"),
            ("artifacts", "result.md", "artifact_pattern"),
            ("artifacts/{output_name}", "000-request.md", "artifact_pattern"),
        ):
            with self.subTest(artifact_pattern=artifact_pattern, output_name=output_name):
                self.pipeline.write_text(
                    graph.replace("artifacts/{visit:03}-{phase}.md", artifact_pattern)
                    .replace("{visit:03}-result.md", output_name),
                    encoding="utf-8",
                )
                result = self.command("init", "Invalid output path")
                self.assertEqual(result.returncode, ExitCode.INVALID_PIPELINE, result.stderr)
                details = json.loads(result.stderr)["details"]
                self.assertEqual(details["error_code"], "unsafe-output-path")
                self.assertEqual(details["field"], field)
                self.assertFalse((self.root / ".specromancy/runs").exists())

    def test_init_rejects_fixed_output_conflicts_before_creating_a_run(self) -> None:
        graph = self.pipeline.read_text().replace("artifacts/{visit:03}-{phase}.md", "{output_name}")
        loop = graph.replace("max_visits = 1", "max_visits = 2").replace("{output_name}", "{phase}.md")
        loop += '\n[[phases.transitions]]\noutcome = "again"\ntarget = "compose"\n'
        first = graph.replace('outcome = "done"', 'outcome = "next"\ntarget = "finish"')
        last = graph[graph.index("[[phases]]"):].replace('id = "compose"', 'id = "finish"')
        cases = [loop]
        for a, b in (("result", "result"), ("report", "Report/end"), ("report/end", "report")):
            cases.append(first.replace("{visit:03}-result.md", a) + last.replace("{visit:03}-result.md", b))
        for source in cases:
            with self.subTest(graph=source):
                self.pipeline.write_text(source)
                result = self.command("init", "Conflicting outputs")
                self.assertEqual(result.returncode, ExitCode.INVALID_PIPELINE, result.stderr)
                self.assertEqual(json.loads(result.stderr)["details"]["error_code"], "unsafe-output-path")
                self.assertFalse((self.root / ".specromancy/runs").exists())

    def test_unusable_commands_are_rejected_before_run_creation(self) -> None:
        graph = self.pipeline.read_text(encoding="utf-8")
        for command, field, code in (
            (r'["check", "a\u0000b"]', "commands.argv", "invalid-command-argument"),
            (r'{argv=["ch\u0000eck"], required=false}', "commands.argv", "invalid-command-argument"),
            ('{argv=["check"], timeout_seconds=1e30}', "commands.timeout_seconds", "invalid-command-timeout"),
        ):
            with self.subTest(command=command):
                self.pipeline.write_text(
                    graph.replace("max_visits = 1", f"commands = [{command}]"), encoding="utf-8"
                )
                result = self.command("init", "Invalid command")
                self.assertEqual(result.returncode, ExitCode.INVALID_PIPELINE)
                details = json.loads(result.stderr)["details"]
                self.assertEqual(details["error_code"], code)
                self.assertEqual(details["phase"], "compose")
                self.assertEqual(details["field"], field)
                self.assertFalse((self.root / ".specromancy/runs").exists())

    def test_nonfinite_timeout_has_a_strict_json_diagnostic(self) -> None:
        graph = self.pipeline.read_text(encoding="utf-8")
        for value in ("inf", "-inf", "nan"):
            with self.subTest(value=value):
                command = f'commands = [{{argv = ["check"], timeout_seconds = {value}}}]'
                self.pipeline.write_text(
                    graph.replace("max_visits = 1", command), encoding="utf-8"
                )
                result = self.command("init", "Invalid timeout")
                self.assertEqual(result.returncode, ExitCode.INVALID_PIPELINE)
                self.assertEqual(result.stdout, "")
                payload = json.loads(result.stderr, parse_constant=self.fail)
                self.assertEqual(payload["schema_version"], 1)
                self.assertEqual(payload["kind"], "error")
                self.assertEqual(payload["code"], result.returncode)
                self.assertEqual(payload["details"]["error_code"], "invalid-command-timeout")
                self.assertEqual(payload["details"]["value"], value)

    def test_generic_phase_and_run_commands_stop_at_agent_boundary(self) -> None:
        first = json.loads(self.command("init", "Generic phase").stdout)
        run_id = first["action"]["run_id"]
        generic = self.command("phase", run_id, "compose")
        self.assertEqual(generic.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        self.assertEqual(json.loads(generic.stdout)["action"]["phase"], "compose")

        second = json.loads(self.command("init", "Deterministic run").stdout)
        run_id = second["action"]["run_id"]
        run = self.command("run", run_id)
        self.assertEqual(run.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        self.assertEqual(json.loads(run.stdout)["action"]["visit_status"], "active")

    def test_malformed_status_fails_before_recovery_without_changing_files(self) -> None:
        initialized = self.command("init", "Malformed status fixture")
        self.assertEqual(initialized.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        run_id = json.loads(initialized.stdout)["action"]["run_id"]
        directory = self.root / ".specromancy" / "runs" / run_id
        manifest_path = directory / "run.json"
        events_path = directory / "events.jsonl"
        original_manifest = manifest_path.read_bytes()
        original_events = events_path.read_bytes()
        events = original_events.splitlines(keepends=True)
        self.assertGreater(len(events), 1)
        self.assertEqual(json.loads(events[-1])["manifest_revision"],
                         json.loads(original_manifest)["revision"])

        for gap in (False, True):
            for level, message in (("run", "manifest status is invalid"),
                                   ("visit", "visit identity or status is invalid")):
                for invalid in (None, False, True, 0, 1, 1.5, "unknown", [], {}):
                    with self.subTest(gap=gap, level=level, invalid=invalid):
                        manifest = json.loads(original_manifest)
                        target = manifest if level == "run" else manifest["visits"][0]
                        target["status"] = invalid
                        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                        events_path.write_bytes(b"".join(events[:-1]) if gap else original_events)
                        before = {path.relative_to(directory): path.read_bytes()
                                  for path in directory.rglob("*") if path.is_file()}

                        result = self.command("status", run_id)

                        self.assertEqual(result.returncode, ExitCode.INTERNAL_ERROR)
                        self.assertEqual(result.stdout, "")
                        self.assertEqual(json.loads(result.stderr), {
                            "schema_version": 1,
                            "kind": "error",
                            "code": 12,
                            "message": message,
                            "details": {"error_code": "corrupt-run", "run_id": run_id},
                        })
                        self.assertEqual(
                            {path.relative_to(directory): path.read_bytes()
                             for path in directory.rglob("*") if path.is_file()},
                            before,
                        )

    def test_valid_manifest_recovers_before_artifact_verification_fails(self) -> None:
        initialized = self.command("init", "Artifact recovery fixture")
        self.assertEqual(initialized.returncode, ExitCode.AGENT_ACTION_REQUIRED)
        run_id = json.loads(initialized.stdout)["action"]["run_id"]
        directory = self.root / ".specromancy" / "runs" / run_id
        manifest_path = directory / "run.json"
        events_path = directory / "events.jsonl"
        original_manifest = manifest_path.read_bytes()
        manifest = json.loads(original_manifest)
        retained_events = b"".join(events_path.read_bytes().splitlines(keepends=True)[:-1])
        events_path.write_bytes(retained_events)
        (directory / manifest["request"]["path"]).write_text("changed\n", encoding="utf-8")

        result = self.command("resume", run_id)

        self.assertEqual(result.returncode, ExitCode.INTERNAL_ERROR)
        self.assertEqual(result.stdout, "")
        self.assertEqual(json.loads(result.stderr)["details"]["error_code"],
                         "artifact-hash-mismatch")
        self.assertEqual(manifest_path.read_bytes(), original_manifest)
        recovered_events = events_path.read_bytes()
        self.assertTrue(recovered_events.startswith(retained_events))
        appended = recovered_events[len(retained_events):].splitlines()
        self.assertEqual(len(appended), 1)
        recovery = json.loads(appended[0])
        self.assertEqual(recovery["type"], "recovery")
        self.assertEqual(recovery["manifest_revision"], manifest["revision"])


if __name__ == "__main__":
    unittest.main()
