"""Check the source-only consumer example and its portable procedures."""

from pathlib import Path
import unittest

from specromancy_engine.registry import load_registry


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/release-documentation"


class ConsumerExampleSourcesTests(unittest.TestCase):
    def test_example_ships_only_authored_sources(self) -> None:
        for relative in ("AGENTS.md", ".agents", ".claude", ".github", ".opencode", "adapters"):
            self.assertFalse((EXAMPLE / relative).exists(), relative)
        self.assertTrue((EXAMPLE / "workflow/instructions.md").is_file())

    def test_example_skills_use_the_installed_command(self) -> None:
        for pipeline in load_registry(EXAMPLE).load_all():
            for phase in pipeline.phases:
                with self.subTest(pipeline=pipeline.id, phase=phase.id):
                    self.assertNotIn("bin/specromancy", phase.skill_path.read_text(encoding="utf-8"))
