from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from specromancy_engine.cli import (
    RESERVED_COMMANDS, adapter_command_metadata, build_parser,
    discover_repository_root, main,
)
from specromancy_engine._cli.cli_commands import COMMANDS
from specromancy_engine.exit_codes import ExitCode
from specromancy_engine.errors import UsageError


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_FIXTURE = ROOT / "tests" / "engine" / "fixtures" / "example-pipeline"


def fixture_arguments(*arguments: str) -> list[str]:
    return [
        "--root",
        str(WORKFLOW_FIXTURE),
        "--pipeline",
        "engine-example",
        *arguments,
    ]


class RootDiscoveryTests(unittest.TestCase):
    def test_discovers_directory_marker_from_root_nested_directory_and_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / ".git").mkdir()
            nested = root / "one" / "two"
            nested.mkdir(parents=True)
            file = nested / "request.md"
            file.touch()
            for start in (root, nested, file):
                with self.subTest(start=start):
                    self.assertEqual(discover_repository_root(start), root)
            with patch("specromancy_engine.cli.Path.cwd", return_value=nested):
                self.assertEqual(discover_repository_root(), root)

    def test_explicit_root_overrides_discovery_and_rejects_invalid_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / ".git").mkdir()
            consumer = root / "consumer"
            consumer.mkdir()
            self.assertEqual(discover_repository_root(root, consumer), consumer)
            file = root / "file"
            file.touch()
            for path, message in ((root / "absent", "does not exist"), (file, "is not a directory")):
                with self.subTest(path=path), self.assertRaises(UsageError) as raised:
                    discover_repository_root(root, path)
                self.assertIn(message, raised.exception.message)
                self.assertEqual(raised.exception.details, {"root": str(path)})

    def test_discovers_worktree_marker_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
            nested = root / "one" / "two"
            nested.mkdir(parents=True)
            self.assertEqual(discover_repository_root(nested), root.resolve())

    def test_explicit_fixture_root_does_not_require_git(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(
                discover_repository_root(explicit_root=temporary),
                Path(temporary).resolve(),
            )


class ParserTests(unittest.TestCase):
    def test_metadata_uses_definitions_without_constructing_a_parser(self) -> None:
        self.assertEqual({command.name for command in COMMANDS}, RESERVED_COMMANDS)
        with patch("specromancy_engine.cli.CommandParser", side_effect=AssertionError("parser access")):
            metadata = adapter_command_metadata(["survey", "status"])["commands"]
        names = [item["name"] for item in metadata]
        self.assertEqual(names, sorted(RESERVED_COMMANDS | {"survey"}))
        self.assertEqual(
            next(item["help"] for item in metadata if item["name"] == "status"),
            "show run status",
        )
        self.assertNotIn("survey", {item["name"] for item in adapter_command_metadata()["commands"]})

    def test_builtins_are_reserved_before_dynamic_aliases(self) -> None:
        parser = build_parser(["status", "survey"])
        status = parser.parse_args(["status", "run-1"])
        survey = parser.parse_args(["survey", "run-1"])
        self.assertEqual(status.command, "status")
        self.assertEqual(survey.command, "dynamic-phase")
        self.assertEqual(survey.phase, "survey")
        self.assertIn("status", RESERVED_COMMANDS)

    def test_unknown_command_is_usage_error(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = main(fixture_arguments("unknown"), stdout=stdout, stderr=stderr)
        self.assertEqual(code, ExitCode.USAGE_ERROR)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("invalid choice", stderr.getvalue())

    def test_json_error_has_stable_shape(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = main(
            fixture_arguments("--json", "unknown"), stdout=stdout, stderr=stderr
        )
        self.assertEqual(code, ExitCode.USAGE_ERROR)
        self.assertEqual(stdout.getvalue(), "")
        payload = json.loads(stderr.getvalue())
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["kind"], "error")
        self.assertEqual(payload["code"], ExitCode.USAGE_ERROR)
        self.assertIsInstance(payload["message"], str)
        self.assertIn("details", payload)

    def test_json_help_is_exactly_one_object(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = main(["--json", "--help"], stdout=stdout, stderr=stderr)
        self.assertEqual(code, ExitCode.SUCCESS)
        self.assertEqual(stderr.getvalue(), "")
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["kind"], "help")
        self.assertEqual(payload["code"], ExitCode.SUCCESS)
        self.assertIn("request-approval", payload["message"])

    def test_json_internal_error_uses_error_envelope(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("specromancy_engine.cli.load_registry", side_effect=RuntimeError("unexpected")):
            code = main(fixture_arguments("--json", "init", "request"), stdout=stdout, stderr=stderr)

        self.assertEqual(code, ExitCode.INTERNAL_ERROR)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(json.loads(stderr.getvalue()), {
            "schema_version": 1,
            "kind": "error",
            "code": 12,
            "message": "internal Specromancy error",
            "details": {"error": "unexpected"},
        })

    def test_value_error_loading_a_valid_run_id_is_an_internal_error(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("specromancy_engine.run_store.RunStore.load", side_effect=ValueError("load failed")):
            code = main(fixture_arguments("--json", "status", "20260101T000000Z-00000000"),
                        stdout=stdout, stderr=stderr)

        self.assertEqual(code, ExitCode.INTERNAL_ERROR)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(json.loads(stderr.getvalue())["details"]["error"], "load failed")
