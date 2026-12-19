from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from specromancy_engine.config import ValidatorConfig
from specromancy_engine.schema_validation import SchemaDefinitionError, validate_schema_definition
from specromancy_engine.validation import (
    ValidationFailure,
    markdown_heading_counts,
    validate_artifact,
)


class ValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.run = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write(self, content: str, name: str = "output.md") -> Path:
        path = self.run / name
        path.write_text(content, encoding="utf-8")
        return path

    def assert_failure(self, code: str, validator: ValidatorConfig) -> None:
        with self.assertRaises(ValidationFailure) as raised:
            validate_artifact(self.run, "output.md", validator)
        self.assertEqual(raised.exception.diagnostic_code, code)

    def test_missing_empty_and_unresolved_outputs_fail(self) -> None:
        validator = ValidatorConfig("file")
        self.assert_failure("missing-output", validator)
        self.write(" \n")
        self.assert_failure("empty-output", validator)
        self.write("{{ unresolved }}\n")
        self.assert_failure("unresolved-template-marker", ValidatorConfig("markdown"))

    def test_unchanged_template_fails(self) -> None:
        template = self.write("# Result\n", "template.md")
        self.write("# Result\n")
        with self.assertRaises(ValidationFailure) as raised:
            validate_artifact(
                self.run, "output.md", ValidatorConfig("markdown"), template_path=template
            )
        self.assertEqual(raised.exception.diagnostic_code, "unchanged-template")

    def test_hash_identifies_the_bytes_checked_even_if_output_changes_during_read(self) -> None:
        original = b"# Result\r\n"
        output = self.run / "output.md"
        output.write_bytes(original)
        read_bytes = Path.read_bytes

        def read_then_replace(path):
            content = read_bytes(path)
            path.write_bytes(b"replacement")
            return content

        with patch.object(Path, "read_bytes", read_then_replace):
            check = validate_artifact(self.run, output.name, ValidatorConfig("markdown", ("Result",)))
        self.assertEqual(check["sha256"], hashlib.sha256(original).hexdigest())

    def test_markdown_headings_are_scanned_outside_fences(self) -> None:
        content = "# Report\n\n## Evidence\n\n```md\n## Evidence\n```\n"
        self.write(content)
        check = validate_artifact(
            self.run,
            "output.md",
            ValidatorConfig("markdown", ("Evidence",)),
        )
        self.assertEqual(check["headings"], {"Evidence": 1})
        self.assertEqual(markdown_heading_counts("Title\n=====\n"), {"Title": 1})

    def test_atx_closing_hashes_require_a_space_or_tab(self) -> None:
        self.assertEqual(markdown_heading_counts("# C#"), {"C#": 1})
        self.assertEqual(markdown_heading_counts("# C\n## C#\n"), {"C": 1, "C#": 1})
        self.assertEqual(markdown_heading_counts("# Result ##"), {"Result": 1})
        self.assertEqual(markdown_heading_counts("## C#\t###  "), {"C#": 1})

    def test_shorter_fence_cannot_expose_a_required_heading(self) -> None:
        self.write("````markdown\n```\n# Result\n````\n")
        self.assert_failure("invalid-markdown-headings", ValidatorConfig("markdown", ("Result",)))

    def test_only_a_matching_fence_resumes_heading_scanning(self) -> None:
        for marker in ("`", "~"):
            opener = marker * 4
            other_marker = "~" if marker == "`" else "`"
            for candidate, closes in (
                (marker * 3, False),
                (other_marker * 4, False),
                (opener + " text", False),
                ("    " + opener, False),
                (opener, True),
                ("   " + marker * 5 + "\t", True),
            ):
                with self.subTest(opener=opener, candidate=candidate):
                    content = f"{opener}markdown\n{candidate}\n# Result\n"
                    self.assertEqual(markdown_heading_counts(content), {"Result": 1} if closes else {})

    def test_markdown_heading_occurrence_is_configurable(self) -> None:
        self.write("## Evidence\n\n## Evidence\n")
        self.assert_failure(
            "invalid-markdown-headings",
            ValidatorConfig(
                "markdown", ("Evidence",), heading_occurrence="exactly-once"
            ),
        )
        validate_artifact(
            self.run,
            "output.md",
            ValidatorConfig(
                "markdown", ("Evidence",), heading_occurrence="at-least-once"
            ),
        )

    def test_json_subset_accepts_and_rejects_values(self) -> None:
        schema = {
            "type": "object",
            "required": ["name", "tags"],
            "properties": {
                "name": {"type": "string", "pattern": "^[a-z]+$"},
                "tags": {"type": "array", "items": {"enum": ["safe", "fast"]}},
            },
            "additionalProperties": False,
        }
        validate_schema_definition(schema)
        validator = ValidatorConfig("json", json_schema=schema)
        self.write(json.dumps({"name": "demo", "tags": ["safe"]}))
        validate_artifact(self.run, "output.md", validator)
        self.write(json.dumps({"name": "Demo", "tags": ["unknown"], "extra": True}))
        self.assert_failure("json-schema-failed", validator)
        self.write("{")
        self.assert_failure("malformed-json", validator)

    def test_json_enum_rejects_distinct_values(self) -> None:
        for allowed, value in (
            (1, True),
            ([1], [True]),
            ({"x": False}, {"x": 0}),
            ({"items": [0.0]}, {"items": [False]}),
            ([1], [1, 2]),
            ([1, 2], [2, 1]),
            ({"x": None}, {"y": None}),
        ):
            with self.subTest(allowed=allowed, value=value):
                validator = ValidatorConfig("json", json_schema={"enum": [allowed]})
                self.write(json.dumps(value))
                self.assert_failure("json-schema-failed", validator)

    def test_json_enum_matches_equivalent_values(self) -> None:
        validator = ValidatorConfig(
            "json", json_schema={"enum": [1, {"items": [1.0], "enabled": False}]}
        )
        for value in (1.0, {"enabled": False, "items": [1]}):
            with self.subTest(value=value):
                self.write(json.dumps(value))
                validate_artifact(self.run, "output.md", validator)

    def test_unsupported_schema_keyword_fails_definition(self) -> None:
        with self.assertRaises(SchemaDefinitionError):
            validate_schema_definition({"type": "string", "minLength": 1})


if __name__ == "__main__":
    unittest.main()
