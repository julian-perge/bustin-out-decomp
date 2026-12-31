"""A stand-in for hemo: a program that logs its arguments and gives fixed answers.

A test that needs the real hemo and the game has the mark needs_hemo_and_game.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
needs_hemo_and_game = pytest.mark.skipif(
    shutil.which(os.environ.get("HEMO") or "hemo") is None
    or not (ROOT / "orig/default.xbe").is_file(),
    reason="no hemo, or no orig/default.xbe",
)

PROGRAM = """
import json, pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
with (here / "calls.txt").open("a") as f:
    f.write(json.dumps(args) + "\\n")
answer = json.loads((here / "answers.json").read_text()).get(args[0])
if answer is None:
    sys.exit(f"hemo: no answer for {args}")
for path in answer.get("writes", []):
    target = pathlib.Path(args[1]) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("made by hemo\\n")
if "mcp" in args:
    sys.stdin.read()
sys.stdout.write(answer.get("out", ""))
sys.stderr.write(answer.get("err", ""))
sys.exit(answer.get("code", 0))
"""


class FakeHemo:
    """`path` is the program for the variable HEMO. `answers` maps a command to
    its `out`, `err`, `code` and the files that it `writes` below its folder."""

    def __init__(self, folder: Path, answers: dict[str, dict]):
        folder.mkdir()
        self.folder = folder
        (folder / "fake.py").write_text(PROGRAM)
        self.answer(answers)
        if sys.platform == "win32":
            self.path = folder / "hemo.cmd"
            self.path.write_text(f'@"{sys.executable}" "%~dp0fake.py" %*\n')
        else:
            self.path = folder / "hemo"
            self.path.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake.py" "$@"\n'
            )
            self.path.chmod(0o755)

    def answer(self, answers: dict[str, dict]) -> None:
        (self.folder / "answers.json").write_text(json.dumps(answers))

    def calls(self) -> list[list[str]]:
        log = self.folder / "calls.txt"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]
