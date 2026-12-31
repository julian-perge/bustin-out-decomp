import os
import shutil
import subprocess
from pathlib import Path

from tests.hemofake import FakeHemo

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools/create-functions.sh"


def run(address_list: Path, hemo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [shutil.which("bash"), SCRIPT.as_posix(), str(address_list)],
        env={**os.environ, "HEMO": str(hemo)},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_refuses_without_an_address_list(tmp_path):
    result = run(tmp_path / "missing.txt", tmp_path / "hemo")
    assert result.returncode == 1
    assert "Write the address list first" in result.stderr


def test_changes_nothing_when_hemo_fails(tmp_path):
    answers = {"func": {}, "check": {"err": "hemo: boom\n", "code": 3}}
    fake = FakeHemo(tmp_path / "bin", answers)
    address_list = tmp_path / "list.txt"
    address_list.write_text("00011031\n")
    before = (ROOT / "config/symbols.txt").read_bytes()
    result = run(address_list, fake.path)
    assert result.returncode == 1
    assert "hemo: boom" in result.stderr
    assert [call[0] for call in fake.calls()] == ["func", "check"]
    assert (ROOT / "config/symbols.txt").read_bytes() == before
