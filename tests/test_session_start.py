import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools/session-start.sh"
FINDINGS = (
    "# Findings\n\n## F-0001 Done thing\n- Status: confirmed\n\n"
    "## F-0002 Open thing\n- Status: open\n"
)

# The hook may use only these tools. A test that needs one missing leaves it out.
HOOK_TOOLS = [
    "bash", "cat", "cut", "dirname", "find", "git", "head", "mkdir", "sed", "tail",
    "timeout", "tr", "uv", "wc",
]  # fmt: skip

FAKE_HEMO = """#!/bin/bash
# Answers `hemo info`, or fails with the text that the test put in hemo-fails.
[ "$*" = info ] || exit 2
if [ -e "$FAKE_DIR/hemo-fails" ]; then cat "$FAKE_DIR/hemo-fails" >&2; exit 2; fi
echo "game       orig/default.xbe"
echo "hemo       ${FAKE_VERSION:-0.1.0}"
"""

FAKE_GH = """#!/bin/bash
# Prints the file that the test put in $FAKE_DIR for the query that the hook asks.
args="$*"
echo "$args" >>"$FAKE_DIR/gh-calls"
if [ -e "$FAKE_DIR/gh-fails" ]; then echo "gh: not signed in" >&2; exit 1; fi
case "$args" in
  *"--label ghidra-writer"*) name=writers ;;
  *"--state merged"*) name=merged ;;
  "pr list"*) name=prs ;;
  "issue list"*) name=issues ;;
  *) exit 2 ;;
esac
cat "$FAKE_DIR/$name" 2>/dev/null
exit 0
"""

FAKE_PGREP = """#!/bin/bash
# Reports a process only for the pattern in $FAKE_RUNNING.
for last; do :; done
if [ "$last" = "${FAKE_RUNNING:-}" ]; then echo 4242; exit 0; fi
exit 1
"""


def project(tmp_path: Path) -> Path:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "FINDINGS.md").write_text(FINDINGS)

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "-q", "-b", "main")
    git("add", "docs")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "docs")
    return tmp_path


class Sources:
    """A PATH that holds the real hook tools and fakes of gh, hemo and pgrep."""

    def __init__(self, tmp_path: Path):
        self.fake_dir = tmp_path / "fake"
        self.fake_dir.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for tool in HOOK_TOOLS:
            real = shutil.which(tool)
            assert real, f"{tool} is not installed"
            if sys.platform == "win32":
                # A Windows program looks for its DLLs beside itself, so a link
                # in another folder does not start.
                self.install(tool, f'#!/bin/bash\nexec "{Path(real).as_posix()}" "$@"')
            else:
                (self.bin / tool).symlink_to(real)
        self.install("pgrep", FAKE_PGREP)
        self.install("gh", FAKE_GH)
        self.install("hemo", FAKE_HEMO)

    def install(self, name: str, text: str) -> None:
        path = self.bin / name
        path.write_text(text, newline="\n")
        path.chmod(0o755)

    def remove(self, name: str) -> None:
        (self.bin / name).unlink()

    def put(self, name: str, text: str) -> None:
        (self.fake_dir / name).write_text(text)

    def env(self, root: Path, **extra: str) -> dict[str, str]:
        # Python and uv need the last three on Windows.
        kept = ("HOME", "SYSTEMROOT", "LOCALAPPDATA", "APPDATA")
        return {
            **{name: os.environ[name] for name in kept if name in os.environ},
            "PATH": str(self.bin),
            "FAKE_DIR": self.fake_dir.as_posix(),
            "CLAUDE_PROJECT_DIR": root.as_posix(),
            "BODECOMP_HOOK_CACHE": (self.fake_dir.parent / "cache").as_posix(),
            **extra,
        }


def run(root: Path, sources: Sources, **extra: str):
    return subprocess.run(
        [shutil.which("bash"), SCRIPT.as_posix()],
        env=sources.env(root, **extra),
        capture_output=True,
        text=True,
        timeout=120,
    )


def full_sources(tmp_path: Path) -> Sources:
    sources = Sources(tmp_path)
    sources.put("writers", "#61 T4: point the agents (julian-perge)\n")
    sources.put("prs", "#70 feat: the hook (feat/60-x)\n#71 docs: a note (docs/y)\n")
    sources.put("issues", "#60 T3: generate the block\n")
    sources.put("merged", "#69 Merge pull request #69 from x\n")
    return sources


def test_prints_every_source(tmp_path):
    sources = full_sources(tmp_path)
    result = run(project(_repo(tmp_path)), sources, FAKE_RUNNING="tools/delink.sh")
    assert result.returncode == 0
    out = result.stdout
    assert "branch: main, uncommitted: 0" in out
    assert "hemo: ready, version 0.1.0" in out
    assert "running: delink (pid 4242)" in out
    assert "ghidra writer: #61 T4: point the agents (julian-perge)" in out
    assert "warning" not in out.lower()
    assert "open pull requests:" in out
    assert "  #70 feat: the hook (feat/60-x)" in out
    assert "assigned issues:" in out
    assert "  #60 T3: generate the block" in out
    assert "last merged pull request: #69 Merge pull request #69 from x" in out
    assert "F-0002 open: Open thing" in out
    assert "F-0001" not in out
    assert len(out.splitlines()) <= 40


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


def test_no_process_and_no_writer_say_none(tmp_path):
    sources = Sources(tmp_path)
    result = run(project(_repo(tmp_path)), sources)
    assert result.returncode == 0
    assert "running: none" in result.stdout
    assert "ghidra writer: none" in result.stdout
    assert "open pull requests: none" in result.stdout
    assert "assigned issues: none" in result.stdout


def test_gh_missing_prints_one_line_per_source_and_goes_on(tmp_path):
    sources = full_sources(tmp_path)
    sources.remove("gh")
    result = run(project(_repo(tmp_path)), sources)
    assert result.returncode == 0
    out = result.stdout
    for source in (
        "ghidra writer",
        "open pull requests",
        "assigned issues",
        "last merged pull request",
    ):
        assert f"{source}: unavailable (gh is not installed)" in out
    assert "F-0002 open: Open thing" in out
    assert "branch: main, uncommitted: 0" in out
    assert len(out.splitlines()) <= 40


def test_gh_failing_prints_one_line_per_source(tmp_path):
    sources = full_sources(tmp_path)
    sources.put("gh-fails", "")
    result = run(project(_repo(tmp_path)), sources)
    assert result.returncode == 0
    assert "ghidra writer: unavailable (gh failed)" in result.stdout
    assert "last merged pull request: unavailable (gh failed)" in result.stdout
    assert len(result.stdout.splitlines()) <= 40


def test_two_assigned_ghidra_writer_tasks_print_a_warning(tmp_path):
    sources = full_sources(tmp_path)
    sources.put(
        "writers",
        "#61 T4: point the agents (julian-perge)\n#62 T5: find Ghidra (someone)\n",
    )
    result = run(project(_repo(tmp_path)), sources)
    assert result.returncode == 0
    out = result.stdout
    assert "WARNING: 2 open ghidra-writer tasks are assigned" in out
    assert "#61 T4: point the agents (julian-perge)" in out
    assert "#62 T5: find Ghidra (someone)" in out
    assert len(out.splitlines()) <= 40


def test_long_lists_are_capped_to_forty_lines(tmp_path):
    sources = full_sources(tmp_path)
    many = "".join(f"#{i} title {i}\n" for i in range(100, 160))
    sources.put("prs", many)
    sources.put("issues", many)
    sources.put("writers", many)
    root = project(_repo(tmp_path))
    (root / "docs/FINDINGS.md").write_text(
        "".join(f"## F-{i:04d} T{i}\n- Status: open\n\n" for i in range(1, 60))
    )
    result = run(root, sources)
    assert result.returncode == 0
    assert "... and 47 more" in result.stdout
    assert len(result.stdout.splitlines()) <= 40


def hemo_line(tmp_path: Path, sources: Sources, **extra: str) -> str:
    result = run(project(_repo(tmp_path)), sources, **extra)
    assert result.returncode == 0
    assert "last merged pull request: none" in result.stdout
    assert len(result.stdout.splitlines()) <= 40
    lines = [x for x in result.stdout.splitlines() if x.startswith("hemo:")]
    assert len(lines) == 1, result.stdout
    return lines[0]


def test_the_variable_hemo_names_the_program(tmp_path):
    sources = Sources(tmp_path)
    sources.install("other-hemo", FAKE_HEMO)
    sources.remove("hemo")
    named = (sources.bin / "other-hemo").as_posix()
    line = hemo_line(tmp_path, sources, HEMO=named, FAKE_VERSION="0.2.0")
    assert line == "hemo: ready, version 0.2.0"


def test_a_missing_hemo_gives_one_line_and_the_hook_goes_on(tmp_path):
    sources = Sources(tmp_path)
    sources.remove("hemo")
    line = hemo_line(tmp_path, sources)
    assert line.startswith("hemo: not ready (")
    assert "No such file" in line or "not found" in line


def test_the_last_line_of_hemo_says_why_it_is_not_ready(tmp_path):
    sources = Sources(tmp_path)
    sources.put("hemo-fails", "a warning\nhemo: no names file config/symbols.txt\n")
    line = hemo_line(tmp_path, sources)
    assert line == "hemo: not ready (hemo: no names file config/symbols.txt)"


def test_uv_missing_prints_one_line_for_the_findings_and_goes_on(tmp_path):
    sources = Sources(tmp_path)
    sources.remove("uv")
    result = run(project(_repo(tmp_path)), sources)
    assert result.returncode == 0
    assert "(could not read docs/FINDINGS.md)" in result.stdout
    assert "last merged pull request: none" in result.stdout
    assert len(result.stdout.splitlines()) <= 40


def test_a_second_run_within_a_minute_does_not_call_gh_again(tmp_path):
    sources = full_sources(tmp_path)
    root = project(_repo(tmp_path))
    first = run(root, sources)
    calls = (sources.fake_dir / "gh-calls").read_text().splitlines()
    assert len(calls) == 4
    sources.put("merged", "#99 something newer\n")
    second = run(root, sources)
    assert (sources.fake_dir / "gh-calls").read_text().splitlines() == calls
    assert second.stdout == first.stdout


RUN_LINE = re.compile(
    r"^overnight run: 1h1[56]m of 8h, branch main, 0 batches merged; "
    r'run "uv run python -m bodecomp.overnight status", '
    r"rules in docs/WORKFLOW.md \(An unattended run\)$"
)


def write_run(root: Path, text: str) -> None:
    (root / "build/overnight").mkdir(parents=True)
    (root / "build/overnight/run.json").write_text(text)


def live_run(root: Path, ended: str | None = None) -> str:
    base = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    start = datetime.now(UTC) - timedelta(minutes=75)
    return json.dumps(
        {
            "start": start.isoformat(timespec="seconds"),
            "limit_minutes": 480,
            "branch": "main",
            "base": base,
            "matched_at_start": 0,
            "parked_at_start": 0,
            "ended": ended,
        }
    )


@pytest.mark.parametrize("case", ["live", "ended", "absent", "broken", "empty"])
def test_an_overnight_run_line_only_for_a_live_run(tmp_path, case):
    root = project(_repo(tmp_path))
    if case == "live":
        write_run(root, live_run(root))
    elif case == "ended":
        write_run(root, live_run(root, ended="2026-11-25T06:00:00+00:00"))
    elif case == "broken":
        write_run(root, '{"start": "not a time", "branch": ')
    elif case == "empty":
        write_run(root, "")
    result = run(root, Sources(tmp_path))
    assert result.returncode == 0
    lines = [x for x in result.stdout.splitlines() if x.startswith("overnight run")]
    if case == "live":
        assert len(lines) == 1, result.stdout
        assert RUN_LINE.match(lines[0]), lines[0]
    else:
        assert lines == [], result.stdout
    assert "branch: main, uncommitted:" in result.stdout
    assert len(result.stdout.splitlines()) <= 40


FAKE_TIMEOUT = """#!/bin/bash
# Records its arguments, then runs the command without a limit.
echo "$*" >>"$FAKE_DIR/timeout-calls"
shift
exec "$@"
"""


def test_the_overnight_line_runs_under_the_time_limit(tmp_path):
    root = project(_repo(tmp_path))
    write_run(root, live_run(root))
    sources = Sources(tmp_path)
    sources.remove("timeout")
    sources.install("timeout", FAKE_TIMEOUT)
    result = run(root, sources)
    assert result.returncode == 0
    assert any(RUN_LINE.match(x) for x in result.stdout.splitlines()), result.stdout
    calls = (sources.fake_dir / "timeout-calls").read_text().splitlines()
    module = "uv run --quiet python -m bodecomp.overnight"
    assert f"4 {module} --root {root.as_posix()} hook-line" in calls
