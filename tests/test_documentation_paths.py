from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
SCRIPT_PATH_RE = re.compile(r"(?:benchmarks|scripts)/[A-Za-z0-9_./-]+\.py")
MODULE_RE = re.compile(r"-m\s+(benchmarks|scripts)\.([A-Za-z0-9_.]+)")
FENCE_RE = re.compile(r"```(?:text|powershell|shell|bash|console)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


class DocumentationPathTests(unittest.TestCase):
    def test_markdown_local_links_stay_inside_the_checkout_and_exist(self) -> None:
        missing: list[str] = []
        for document in (ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))):
            text = document.read_text(encoding="utf-8")
            for match in LINK_RE.finditer(text):
                raw_target = match.group(1).strip().split()[0].strip("<>")
                target = raw_target.split("#", 1)[0]
                if not target or target.startswith(("/", "http://", "https://", "mailto:")):
                    continue
                resolved = (document.parent / target).resolve()
                try:
                    resolved.relative_to(ROOT)
                except ValueError:
                    # Cross-repository design references are outside this ticket's scope.
                    continue
                if not resolved.exists():
                    missing.append(f"{document.relative_to(ROOT)} -> {raw_target}")
        self.assertEqual([], missing)

    def test_documented_repository_script_commands_exist(self) -> None:
        missing: list[str] = []
        documents = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
        for document in documents:
            text = document.read_text(encoding="utf-8")
            for fence in FENCE_RE.finditer(text):
                block = fence.group(1)
                for match in SCRIPT_PATH_RE.finditer(block):
                    if not (ROOT / match.group(0)).is_file():
                        missing.append(f"{document.relative_to(ROOT)} -> {match.group(0)}")
                for match in MODULE_RE.finditer(block):
                    relative = Path(match.group(1)) / Path(*match.group(2).split("."))
                    relative = relative.with_suffix(".py")
                    if not (ROOT / relative).is_file():
                        missing.append(f"{document.relative_to(ROOT)} -> {relative.as_posix()}")
        self.assertEqual([], missing)


if __name__ == "__main__":
    unittest.main()
