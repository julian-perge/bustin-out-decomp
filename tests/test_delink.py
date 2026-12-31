import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools/delink.sh"
FAKE_UV = """#!/bin/bash
# Logs its arguments, and fails for the module in $FAKE_FAILS.
echo "$*" >>calls.txt
ls build/target >>calls.txt
if [ "$4" = "${FAKE_FAILS:-}" ]; then exit 3; fi
"""
EXPORT = (
    "run python -m bodecomp.hemo export build --only text.obj,relocs.tsv,symbols.tsv"
)


@pytest.fixture
def repo(tmp_path):
    """A repo with the script, the units of an older list and a uv that only logs."""
    (tmp_path / "tools").mkdir()
    shutil.copy(SCRIPT, tmp_path / "tools")
    (tmp_path / "build/target/units").mkdir(parents=True)
    (tmp_path / "build/target/units/00011000.obj").write_bytes(b"old")
    (tmp_path / "build/target/units.txt").write_text("00011000 00011010\n")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text(FAKE_UV, newline="\n")
    (tmp_path / "bin/uv").chmod(0o755)
    return tmp_path


def run(repo: Path, **extra: str) -> subprocess.CompletedProcess:
    path = f"{repo / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(
        [shutil.which("bash"), (repo / "tools/delink.sh").as_posix()],
        env={**os.environ, "PATH": path, **extra},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_old_units_go_after_the_export_and_before_the_new_ones(repo):
    result = run(repo)
    assert result.returncode == 0, result.stderr
    assert (repo / "calls.txt").read_text().splitlines() == [
        EXPORT,
        "units",
        "units.txt",
        "run python -m bodecomp.unitsplit",
        "units.txt",
    ]


def test_a_failed_export_keeps_the_units(repo):
    assert run(repo, FAKE_FAILS="bodecomp.hemo").returncode == 3
    assert (repo / "build/target/units/00011000.obj").is_file()
    assert "bodecomp.unitsplit" not in (repo / "calls.txt").read_text()


def test_refuses_without_a_units_list(repo):
    (repo / "build/target/units.txt").unlink()
    result = run(repo)
    assert result.returncode == 1
    assert "Write the units list first" in result.stderr
    assert not (repo / "calls.txt").exists()
