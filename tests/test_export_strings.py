import os
import shutil
import subprocess
from pathlib import Path

from tests.hemofake import FakeHemo

SCRIPT = Path(__file__).resolve().parent.parent / "tools/export-strings.sh"


def run(out: Path, hemo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [shutil.which("bash"), SCRIPT.as_posix(), out.as_posix()],
        env={**os.environ, "HEMO": str(hemo)},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_refuses_without_hemo(tmp_path):
    result = run(tmp_path / "out", tmp_path / "no-hemo")
    assert result.returncode == 1
    assert "hemo not found" in result.stderr


def test_prints_the_count_line(tmp_path):
    line = "wrote strings.tsv, 3 rows"
    answer = {"out": f"{line}\n", "writes": ["strings.tsv"]}
    fake = FakeHemo(tmp_path / "bin", {"export": answer})
    result = run(tmp_path / "out", fake.path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == line
    assert (tmp_path / "out/strings.tsv").is_file()
    ((command, _, *options),) = fake.calls()
    assert [command, *options] == ["export", "--only", "strings.tsv"]


def test_shows_the_error_of_hemo(tmp_path):
    fake = FakeHemo(tmp_path / "bin", {"export": {"err": "hemo: boom\n", "code": 3}})
    result = run(tmp_path / "out", fake.path)
    assert result.returncode == 3
    assert "boom" in result.stderr
