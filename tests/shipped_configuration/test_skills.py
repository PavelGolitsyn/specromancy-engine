from __future__ import annotations

import re
import unittest
from pathlib import Path

from specromancy_engine.registry import load_registry
from specromancy_engine.contracts import RESERVED_COMMANDS


ROOT = Path(__file__).resolve().parents[2]


class ShippedSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pipelines = load_registry(ROOT).load_all()
        cls.paths = sorted({phase.skill_path for pipeline in pipelines for phase in pipeline.phases})

    def test_skill_references_resolve_to_supported_commands_and_files(self) -> None:
        for path in self.paths:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertNotIn("bin/specromancy", text)
                commands = re.findall(r"(?<![\w/-])specromancy\s+([a-z-]+)", text)
                self.assertTrue(commands)
                self.assertTrue(set(commands).issubset(RESERVED_COMMANDS))
                for relative in re.findall(
                    r"workflow/templates/[a-z0-9-]+\.md", text
                ):
                    self.assertTrue((ROOT / relative).is_file(), relative)

    def test_skills_have_no_vendor_or_unsafe_execution_instructions(self) -> None:
        forbidden = (
            "http://",
            "https://",
            "curl ",
            "wget ",
            "git reset",
            "git clean",
            "git add",
            "git commit",
            "rm -",
            "api key",
            "access token",
            "codex",
            "claude",
            "cursor",
        )
        for path in self.paths:
            text = path.read_text(encoding="utf-8").lower()
            with self.subTest(path=path.relative_to(ROOT)):
                for value in forbidden:
                    self.assertNotIn(value, text)

    def test_skills_never_direct_agents_to_edit_runtime_state(self) -> None:
        for path in self.paths:
            for line in path.read_text(encoding="utf-8").splitlines():
                lowered = line.lower()
                if "edit" in lowered and (
                    "run.json" in lowered or "events.jsonl" in lowered
                ):
                    with self.subTest(skill=path.parent.name, line=line):
                        self.assertTrue("never" in lowered or "do not" in lowered)


if __name__ == "__main__":
    unittest.main()
