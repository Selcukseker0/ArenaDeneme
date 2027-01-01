"""The script must know every file the workflow adds.

The script merges the history of ``main`` into the files it is given
and pushes them. A file that the workflow adds but does not hand to
the script is pushed without being merged, so a record of another run
can still be lost.
"""
from __future__ import annotations

import re
import shlex
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

# `git add file` and the lines that continue it.
ADD = re.compile(r"git add (?:-f )?(?P<files>[^\n]*)")
CONTINUATION = re.compile(r"\\\s*$")
FILE_OPTION = re.compile(
    r"--file\s+(?:\"(?P<quoted>[^\"]+)\"|(?P<plain>[^\s\\]+))"
)
# A name that the workflow fills in at run time.
TEMPLATE = re.compile(r"\$\{\{[^}]*\}\}")


def _normalise(name: str) -> str:
    return TEMPLATE.sub("<name>", name)


def _added_files(text: str) -> set[str]:
    """The files that the workflow puts into the index."""
    files: set[str] = set()
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if "git add" not in line:
            index += 1
            continue
        # The line may continue on the next one.
        while CONTINUATION.search(line) and index + 1 < len(lines):
            index += 1
            line = line.rstrip("\\") + " " + lines[index].strip()
        try:
            parts = shlex.split(line)
        except ValueError:
            parts = line.split()
        for part in parts[parts.index("add") + 1 :] if "add" in parts else []:
            if part in ("||", "true", "\\"):
                continue
            if part.startswith("-") or part.startswith("$") or ">" in part:
                continue
            files.add(_normalise(part))
        index += 1
    return files


def _script_files(text: str) -> set[str]:
    """The files that the workflow hands to the push script."""
    files: set[str] = set()
    for match in FILE_OPTION.finditer(text):
        name = match.group("quoted") or match.group("plain")
        files.add(_normalise(name))
    return files


class PushedFilesTests(unittest.TestCase):
    """Every file that is added is also handed to the script."""

    def test_the_files_of_the_script_cover_the_added_files(self) -> None:
        for workflow in WORKFLOWS:
            text = workflow.read_text(encoding="utf-8")
            if "push_history.py" not in text:
                continue
            added = _added_files(text)
            given = _script_files(text)
            missing = {name for name in added if name not in given}
            self.assertEqual(
                missing, set(), f"{workflow.name} does not merge {sorted(missing)}"
            )

    def test_the_script_is_never_given_a_switch_as_a_file(self) -> None:
        for workflow in WORKFLOWS:
            text = workflow.read_text(encoding="utf-8")
            if "push_history.py" not in text:
                continue
            self.assertNotIn("--file -", text, workflow.name)

    def test_every_file_the_script_is_given_is_a_real_name(self) -> None:
        for workflow in WORKFLOWS:
            text = workflow.read_text(encoding="utf-8")
            if "push_history.py" not in text:
                continue
            for name in _script_files(text):
                self.assertTrue(
                    name.endswith(".json") or name.endswith(".txt"),
                    f"{workflow.name}: {name}",
                )


if __name__ == "__main__":
    unittest.main()
