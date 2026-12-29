from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from specromancy_engine.adapters import generate_adapters
from specromancy_engine.exit_codes import ExitCode
from specromancy_engine.registry import load_adapter_registry, load_registry
from tests.engine.support import MultiPipelineFixture, write_workflow_skill


ROOT = Path(__file__).resolve().parents[3]


class PipelineCLICase(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = MultiPipelineFixture()
        self.root = self.fixture.root

    def tearDown(self) -> None:
        self.fixture.close()

    def command(self, *arguments: str) -> tuple[int, dict]:
        result = self.invoke("--json", *arguments)
        return result.returncode, json.loads(result.stdout or result.stderr)

    def invoke(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "specromancy_engine", "--root", str(self.root), *arguments],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )

    def initialize(self, pipeline_id: str) -> dict:
        code, payload = self.command("init", "Record evidence", "--pipeline", pipeline_id)
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        return payload["action"]


class WorkflowOnlyContractTests(PipelineCLICase):
    def test_parent_terminators_preserve_nested_adapter_options(self) -> None:
        result = self.invoke("--", "adapters", "--", "generate", "--json")
        if sys.version_info < (3, 12):
            self.assertEqual(result.returncode, ExitCode.USAGE_ERROR, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("invalid choice: '--'", result.stderr)
            self.assertFalse((self.root / "adapters/manifest.json").exists())
            return

        self.assertEqual(result.returncode, ExitCode.SUCCESS, result.stderr)
        self.assertEqual(json.loads(result.stdout)["kind"], "adapters")

    def test_discovery_and_action_identify_the_same_canonical_procedure(self) -> None:
        source = self.root / "workflow/skills/compose/SKILL.md"
        source.write_text(source.read_text().replace("Follow the action packet.", "Read [notes](notes.md)."))
        source.with_name("notes.md").write_text("Canonical support file.")
        generate_adapters(self.root, load_adapter_registry(self.root))
        action = self.initialize("alpha")
        self.assertEqual(Path(action["skill"]["absolute_path"]), source)
        for harness in (".agents", ".claude"):
            wrapper = self.root / harness / "skills/compose/SKILL.md"
            text = wrapper.read_text()
            self.assertIn("name: compose", text)
            self.assertIn("description: Record evidence.", text)
            relative = source.relative_to(self.root).as_posix()
            self.assertIn(f"Load `{relative}` from the consumer repository root", text)
            self.assertIn("directory containing the canonical file", text)
            self.assertIn("skill.absolute_path", text)
            self.assertIn("Stop if the canonical file is missing", text)
            self.assertIn("packet identifies a different file", text)
            self.assertNotIn("notes.md", text)
            self.assertFalse(wrapper.with_name("notes.md").exists())
        shutil.rmtree(self.root / ".agents")
        code, payload = self.command("phase", action["run_id"], "compose")
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        canonical = Path(payload["action"]["skill"]["absolute_path"])
        self.assertIn("[notes](notes.md)", canonical.read_text())
        self.assertEqual(canonical.with_name("notes.md").read_text(), "Canonical support file.")

    def test_cli_guards_registry_before_reading_valid_or_malformed_generated_toml(self) -> None:
        registry = self.root / "workflow/pipelines.toml"
        valid = registry.read_bytes()
        target = self.root / "AGENTS.md"
        generate_adapters(self.root, load_adapter_registry(self.root))
        registry.unlink()
        registry.symlink_to(target)

        def snapshot():
            return {p: (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in self.root.rglob("*")}

        for content in (valid, b"[invalid"):
            target.write_bytes(content)
            before = snapshot()
            for args in ((), ("--check",)):
                with self.subTest(content=content, args=args):
                    code, payload = self.command("adapters", "generate", *args)
                    self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
                    self.assertEqual(payload["details"]["error_code"], "unsafe-path")
                    self.assertEqual(payload["details"]["field"], "registry")
                    self.assertTrue(registry.is_symlink())
                    self.assertEqual(snapshot(), before)

    def test_selected_workflow_completes_independently_of_other_registrations(self) -> None:
        beta = self.root / "workflow/pipelines/beta.toml"
        graph = beta.read_text()
        source = "workflow/skills/compose/SKILL.md"
        write_workflow_skill(self.root, source="workflow/conflict.md")
        for document, error in (("invalid [", "invalid-toml"),
                                (graph.replace(source, "workflow/absent.md"), "missing-file"),
                                (graph.replace(source, "workflow/conflict.md"), "conflicting-skill-source")):
            with self.subTest(error=error):
                beta.write_text(document)
                self.assertEqual(load_registry(self.root).load("alpha").phases[0].skill_source, source)
                code, failure = self.command("adapters", "generate")
                self.assertEqual(code, ExitCode.INVALID_PIPELINE, failure)
                self.assertEqual(failure["details"]["error_code"], error)
                action = self.initialize("alpha")
                run = action["run_id"]
                self.assertEqual(action["skill"]["absolute_path"], str(self.root / source))
                code, active = self.command("phase", run, "compose")
                self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, active)
                Path(active["action"]["output"]["absolute_path"]).write_text("## Result\nEvidence.\n")
                code, payload = self.command("validate", run)
                self.assertEqual(code, ExitCode.SUCCESS, payload)
                code, payload = self.command("resume", run)
                self.assertEqual(code, ExitCode.SUCCESS, payload)
                self.assertEqual(payload["status"]["terminal_result"]["outcome"], "done")
        self.assertEqual({p.name for p in self.root.iterdir()}, {".git", "workflow", ".specromancy"})

    def test_missing_or_escaped_canonical_procedure_blocks_init_despite_wrapper(self) -> None:
        generate_adapters(self.root, load_adapter_registry(self.root))
        skill = self.root / "workflow/skills/compose/SKILL.md"
        skill.unlink()
        for target, diagnostic in ((None, "missing-file"), (self.root / "AGENTS.md", "unsafe-path"),
                                   (self.root / ".agents/skills/compose/SKILL.md", "unsafe-path")):
            with self.subTest(target=target):
                if target is not None:
                    skill.symlink_to(target)
                code, payload = self.command("init", "Record evidence", "--pipeline", "alpha")
                self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
                self.assertEqual(payload["details"]["error_code"], diagnostic)
                self.assertFalse((self.root / ".specromancy").exists())
                if target is not None:
                    skill.unlink()

    def test_retargeted_workflow_link_cannot_redirect_a_prepared_visit(self) -> None:
        skill = self.root / "workflow/skills/compose/SKILL.md"
        original = skill.with_name("original.md")
        skill.rename(original)
        skill.symlink_to(original)
        action = self.initialize("alpha")
        self.assertEqual(Path(action["skill"]["absolute_path"]), original)
        generate_adapters(self.root, load_adapter_registry(self.root))
        other = skill.with_name("other.md")
        other.write_bytes(original.read_bytes())
        skill.unlink()
        skill.symlink_to(other)
        # Even identical bytes at the old recorded location cannot make a
        # discovery wrapper the procedure for an existing visit.
        wrapper = self.root / ".agents/skills/compose/SKILL.md"
        wrapper.write_bytes(original.read_bytes())
        original.unlink()
        original.symlink_to(wrapper)
        directory = self.root / ".specromancy/runs" / action["run_id"]
        before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        code, payload = self.command("resume", action["run_id"])
        self.assertEqual(code, ExitCode.INTERNAL_ERROR, payload)
        self.assertEqual(payload["details"]["error_code"], "provenance-path-mismatch")
        self.assertEqual({p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}, before)

    def test_only_canonical_procedure_edits_affect_prepared_skill_provenance(self) -> None:
        action = self.initialize("alpha")
        run = action["run_id"]
        directory = self.root / ".specromancy/runs" / run
        before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        generate_adapters(self.root, load_adapter_registry(self.root))
        code, payload = self.command("resume", run)
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        self.assertEqual(payload["action"]["skill"], action["skill"])
        skill = Path(action["skill"]["absolute_path"])
        skill.write_bytes(skill.read_bytes() + b"Changed procedure.\n")
        code, payload = self.command("phase", run, "compose")
        self.assertEqual(code, ExitCode.INTERNAL_ERROR, payload)
        self.assertEqual(payload["details"]["error_code"], "provenance-hash-mismatch", payload)
        self.assertEqual({p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}, before)


class MultiPipelineContractTests(PipelineCLICase):
    def test_branching_validation_requires_a_choice_in_action_and_status(self) -> None:
        path = self.root / "workflow/pipelines/alpha.toml"
        graph = path.read_text().replace('["done"]', '["done", "blocked", "alternate"]')
        graph = graph.replace("stop_conditions = []", 'stop_conditions = ["stop"]')
        path.write_text(graph + '[[phases.transitions]]\noutcome = "blocked"\n'
                                '[[phases.transitions]]\noutcome = "alternate"\n')
        for source, cwd in (("action", ROOT), ("status", self.root)):
            with self.subTest(source=source):
                initial = self.initialize("alpha")
                run_id = initial["run_id"]
                pending = self.invoke("resume", run_id).stdout
                self.assertIn(f"phase {run_id} compose", pending)
                self.assertNotIn("--outcome", pending)
                action = self.command("run", run_id)[1]["action"]
                status = self.command("status", run_id)[1]["status"]
                self.assertIsNone(initial["final_validation_command"])
                self.assertIsNone(action["final_validation_command"])
                self.assertIsNone(status["next_command"])
                self.assertIsNone(initial["required_input"])
                suffix = ["validate", run_id, "compose"]
                expected = {
                    "kind": "validation", "cause": "outcome-required",
                    "choices": {"--outcome": ["done", "alternate"]},
                    "command_prefix": ["specromancy", "--root", str(self.root), *suffix],
                }
                self.assertEqual(status["required_input"], expected)
                self.assertEqual(action["required_input"], expected)
                for verb in ("resume", "status"):
                    text = self.invoke(verb, run_id).stdout
                    self.assertIn("--outcome  done, alternate", text)
                    self.assertIn(f"validate {run_id} compose --outcome OUTCOME", text)
                    self.assertNotIn("stale", text)

                Path(action["output"]["absolute_path"]).write_text("## Result\nEvidence.\n")
                required = (action if source == "action" else status)["required_input"]
                argv = [*required["command_prefix"], "--outcome", required["choices"]["--outcome"][1]]
                result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
                self.assertEqual(result.returncode, ExitCode.SUCCESS, result.stderr)
                terminal = self.command("status", run_id)[1]["status"]["terminal_result"]
                self.assertEqual(terminal["outcome"], "alternate")

    def test_init_rejects_stop_only_phase_without_a_reason_before_creating_run(self) -> None:
        path = self.root / "workflow/pipelines/alpha.toml"
        path.write_text(path.read_text().replace('"done"', '"blocked"'))

        code, payload = self.command("init", "Record evidence", "--pipeline", "alpha")
        self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
        self.assertEqual(payload["details"]["error_code"], "missing-stop-condition")
        self.assertEqual(payload["details"]["phase"], "compose")
        self.assertEqual(payload["details"]["field"], "stop_conditions")
        self.assertFalse((self.root / ".specromancy").exists())

    def test_stop_only_phase_does_not_advertise_validation(self) -> None:
        path = self.root / "workflow/pipelines/alpha.toml"
        graph = path.read_text().replace('"done"', '"blocked"')
        path.write_text(graph.replace("stop_conditions = []", 'stop_conditions = ["stop"]'))
        run_id = self.initialize("alpha")["run_id"]
        action = self.command("run", run_id)[1]["action"]
        status = self.command("status", run_id)[1]["status"]
        self.assertIsNone(action["final_validation_command"])
        self.assertIsNone(action["required_input"])
        self.assertIsNone(status["next_command"])
        self.assertIsNone(status["required_input"])
        self.assertEqual(self.command("block", run_id, "--reason", "stop")[0], ExitCode.RUN_BLOCKED)

    def test_init_requires_registered_id_even_for_one_pipeline(self) -> None:
        for ids in (("alpha", "beta"), ("alpha",)):
            self.fixture.register(*ids)
            code, payload = self.command("init", "Record evidence")
            self.assertEqual(code, ExitCode.USAGE_ERROR, payload)
            self.assertIn("no default", payload["message"])
            for selector in ("absent", str(self.root / "workflow/pipelines/alpha.toml")):
                code, payload = self.command("--pipeline", selector, "init", "Record evidence")
                self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
            self.assertFalse((self.root / ".specromancy").exists())

    def test_fresh_processes_complete_two_graphs_using_recorded_selection(self) -> None:
        actions = [self.initialize("alpha"), self.initialize("beta")]
        for action, pipeline_id, phase in zip(actions, ("alpha", "beta"), ("compose", "inspect")):
            run_id = action["run_id"]
            self.assertNotIn("--pipeline", action["start_command"])
            code, payload = self.command("status", run_id)
            self.assertEqual(code, ExitCode.SUCCESS, payload)
            self.assertEqual(payload["status"]["pipeline"]["id"], pipeline_id)
            code, payload = self.command(phase, run_id)
            self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
            self.assertEqual(payload["action"]["phase"], phase)
            Path(payload["action"]["output"]["absolute_path"]).write_text("## Result\nRecorded evidence.\n", encoding="utf-8")
            validation = payload["action"]["final_validation_command"]
            self.assertEqual(validation, ["specromancy", "--root", str(self.root), "validate", run_id, phase])
            result = subprocess.run(validation, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, ExitCode.SUCCESS, result.stderr)
            code, payload = self.command("resume", run_id)
            self.assertEqual(code, ExitCode.SUCCESS, payload)
            self.assertEqual(payload["status"]["terminal_result"]["outcome"], "done")

    def test_alias_and_selector_cannot_switch_a_runs_graph(self) -> None:
        run_id = self.initialize("alpha")["run_id"]
        for selector in (
            "beta", "absent", "workflow/pipelines/beta.toml",
            "workflow/pipelines/alpha.toml", str(self.root / "workflow/pipelines/alpha.toml"),
        ):
            code, payload = self.command("status", run_id, "--pipeline", selector)
            self.assertEqual(code, ExitCode.USAGE_ERROR, payload)
        code, payload = self.command("inspect", run_id)
        self.assertEqual(code, ExitCode.USAGE_ERROR, payload)
        code, payload = self.command("status", run_id, "--pipeline", "alpha")
        self.assertEqual(code, ExitCode.SUCCESS, payload)
        code, payload = self.command("phase", run_id, "inspect")
        self.assertEqual(code, ExitCode.ILLEGAL_TRANSITION, payload)

    def test_unrelated_graph_edits_and_registry_reordering_preserve_run(self) -> None:
        run_id = self.initialize("alpha")["run_id"]
        self.fixture.register("beta", "alpha")
        (self.root / "workflow/pipelines/beta.toml").write_text("invalid [", encoding="utf-8")
        code, payload = self.command("resume", run_id)
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        self.assertEqual(self.command("run", run_id)[0], ExitCode.AGENT_ACTION_REQUIRED)
        path = self.root / "workflow/pipelines/alpha.toml"
        path.write_text(path.read_text().replace("\nversion = 1", "\nversion = 2"), encoding="utf-8")
        code, payload = self.command("status", run_id)
        self.assertEqual(code, ExitCode.SUCCESS, payload)
        self.assertIsNone(payload["status"]["next_command"])
        self.assertIsNone(payload["status"]["required_input"])
        self.assertIn("pipeline-drift", {item["code"] for item in payload["status"]["warnings"]})
        code, payload = self.command("resume", run_id)
        self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
        self.assertEqual(payload["details"]["error_code"], "pipeline-hash-mismatch")

    def test_removed_registration_disables_init_and_preserves_existing_run(self) -> None:
        run_id = self.initialize("alpha")["run_id"]
        self.fixture.register("beta")
        code, payload = self.command("init", "New request", "--pipeline", "alpha")
        self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
        code, payload = self.command("compose", run_id)
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        Path(payload["action"]["output"]["absolute_path"]).write_text("## Result\nEvidence.\n", encoding="utf-8")
        code, payload = self.command("validate", run_id)
        self.assertEqual(code, ExitCode.SUCCESS, payload)

    def test_common_option_positions_and_description_file(self) -> None:
        description = self.root / "request.md"
        description.write_text("A file request\n", encoding="utf-8")
        code, payload = self.command("--pipeline=beta", "init", "--description-file", "request.md")
        self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
        request = Path(payload["action"]["inputs"][0]["absolute_path"])
        self.assertEqual(request.read_text(), "A file request\n")
        run_id = payload["action"]["run_id"]
        code, payload = self.command("--pipeline", "beta", "status", run_id)
        self.assertEqual(code, ExitCode.SUCCESS, payload)
        code, payload = self.command("init", "Inline", "--description-file", "request.md", "--pipeline", "alpha")
        self.assertEqual(code, ExitCode.USAGE_ERROR, payload)

    def test_init_treats_flags_after_terminator_as_request_text(self) -> None:
        for description in ("--help", "-h", "--json", "--quiet"):
            with self.subTest(description=description):
                arguments = ("init", "--pipeline", "alpha", "--", description)
                code, payload = self.command(*arguments)
                self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
                request = Path(payload["action"]["inputs"][0]["absolute_path"])
                self.assertEqual(request.read_text(encoding="utf-8"), description + "\n")

                result = self.invoke(*arguments)
                self.assertEqual(result.returncode, ExitCode.AGENT_ACTION_REQUIRED, result.stderr)
                self.assertIn("\nRun: ", result.stdout)

    def test_root_terminator_preserves_init_options(self) -> None:
        arguments = ("--", "init", "--pipeline", "alpha")
        if sys.version_info < (3, 12):
            result = self.invoke(*arguments, "--json", "--", "--help")
            self.assertEqual(result.returncode, ExitCode.USAGE_ERROR, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("invalid choice: '--'", result.stderr)
            self.assertFalse((self.root / ".specromancy/runs").exists())
            return

        for request_args in (("draft",), ("--", "--help")):
            with self.subTest(request_args=request_args):
                result = self.invoke(*arguments, "--json", *request_args)
                self.assertEqual(result.returncode, ExitCode.AGENT_ACTION_REQUIRED, result.stderr)
                payload = json.loads(result.stdout)
                request = Path(payload["action"]["inputs"][0]["absolute_path"])
                self.assertEqual(request.read_text(encoding="utf-8"), request_args[-1] + "\n")

        result = self.invoke(*arguments, "--quiet", "draft")
        self.assertEqual(result.returncode, ExitCode.AGENT_ACTION_REQUIRED, result.stderr)
        self.assertEqual(result.stdout, "")

        result = self.invoke(*arguments, "--json", "--help")
        self.assertEqual(result.returncode, ExitCode.SUCCESS, result.stderr)
        self.assertEqual(json.loads(result.stdout)["kind"], "help")

    def test_status_distinguishes_invalid_and_missing_run_ids(self) -> None:
        for run_id, code, message in (
            ("invalid-run", ExitCode.USAGE_ERROR, "invalid run ID"),
            ("20261301T000000Z-00000000", ExitCode.USAGE_ERROR, "invalid run ID timestamp"),
            ("20260101T000000Z-00000000", ExitCode.NOT_FOUND, "run not found"),
        ):
            with self.subTest(run_id=run_id):
                result = self.invoke("--json", "status", run_id)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stdout, "")
                payload = json.loads(result.stderr)
                self.assertEqual(payload["kind"], "error")
                self.assertEqual(payload["code"], code)
                self.assertIn(message, payload["message"])
                self.assertIn(run_id, payload["message"])
                if code == ExitCode.NOT_FOUND:
                    self.assertEqual(payload["details"]["error_code"], "run-not-found")

    def test_existing_run_commands_reject_malformed_ids(self) -> None:
        run_id = "invalid-run"
        for arguments in (
            ("phase", run_id, "compose"), ("compose", run_id), ("validate", run_id),
            ("approve", run_id, "compose"), ("decline", run_id, "compose", "--request", "1"),
            ("request-approval", run_id), ("block", run_id), ("resume", run_id), ("run", run_id),
        ):
            with self.subTest(arguments=arguments):
                result = self.invoke(*arguments)
                self.assertEqual(result.returncode, ExitCode.USAGE_ERROR, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr.strip(), f"invalid run ID: {run_id!r}")

    def test_missing_registry_and_corrupt_run_are_reported(self) -> None:
        action = self.initialize("alpha")
        manifest = self.root / ".specromancy/runs" / action["run_id"] / "run.json"
        # Deliberately tamper only with test-owned state to exercise corruption.
        manifest.write_text("{}", encoding="utf-8")
        code, payload = self.command("status", action["run_id"])
        self.assertEqual(code, ExitCode.INTERNAL_ERROR, payload)
        (self.root / "workflow/pipelines.toml").unlink()
        code, payload = self.command("init", "Request", "--pipeline", "alpha")
        self.assertEqual(code, ExitCode.INVALID_PIPELINE, payload)
        code, payload = self.command("--help")
        self.assertEqual(code, ExitCode.SUCCESS, payload)

    def test_overlapping_phase_names_keep_pipeline_provenance(self) -> None:
        self.fixture.add_pipeline("beta", "compose")
        for pipeline_id in ("alpha", "beta"):
            action = self.initialize(pipeline_id)
            code, payload = self.command("compose", action["run_id"])
            self.assertEqual(code, ExitCode.AGENT_ACTION_REQUIRED, payload)
            code, payload = self.command("status", action["run_id"])
            self.assertEqual(payload["status"]["pipeline"]["id"], pipeline_id)
