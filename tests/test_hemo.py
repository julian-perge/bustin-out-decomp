import json
import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from bodecomp import hemo
from bodecomp.symbols import read_symbols, write_symbols
from tests.hemofake import FakeHemo

ROOT = Path(__file__).resolve().parent.parent
needs_hemo_and_game = pytest.mark.skipif(
    shutil.which(os.environ.get("HEMO") or "hemo") is None
    or not (ROOT / "orig/default.xbe").is_file(),
    reason="no hemo, or no orig/default.xbe",
)


def test_the_variable_hemo_wins_over_the_path(tmp_path, monkeypatch):
    on_path = FakeHemo(tmp_path / "bin", {})
    named = FakeHemo(tmp_path / "named", {})
    monkeypatch.setenv("PATH", str(on_path.folder))
    monkeypatch.setenv("HEMO", str(named.path))
    assert hemo.program().lower() == str(named.path).lower()


def test_hemo_is_found_on_the_path_when_the_variable_is_not_set(tmp_path, monkeypatch):
    on_path = FakeHemo(tmp_path / "bin", {})
    monkeypatch.setenv("PATH", str(on_path.folder))
    monkeypatch.delenv("HEMO", raising=False)
    assert hemo.program().lower() == str(on_path.path).lower()


@pytest.mark.parametrize("named", [None, "/no/such/hemo"])
def test_a_missing_hemo_exits_1_and_names_what_was_tried(
    tmp_path, monkeypatch, capfd, named
):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("HEMO", raising=False)
    if named:
        monkeypatch.setenv("HEMO", named)
    assert hemo.main(["info"]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert (f"HEMO={named}" if named else "hemo on the PATH") in err
    assert "docs/WORKFLOW.md" in err


def test_main_hands_on_the_arguments_the_output_and_the_exit_code(
    tmp_path, monkeypatch, capfd
):
    fake = FakeHemo(tmp_path / "bin", {"export": {"out": "wrote\n", "code": 3}})
    monkeypatch.setenv("HEMO", str(fake.path))
    assert hemo.main(["export", "build", "--only", "strings.tsv"]) == 3
    assert capfd.readouterr().out.splitlines() == ["wrote"]
    assert fake.calls() == [["export", "build", "--only", "strings.tsv"]]


def test_rows_takes_findings_and_refuses_a_failure(tmp_path, monkeypatch):
    answers = {
        "check": {"out": '{"findings":1}\n{"line":2}\n', "code": 1},
        "funcs": {"err": "hemo: boom\n", "code": 3},
    }
    fake = FakeHemo(tmp_path / "bin", answers)
    monkeypatch.setenv("HEMO", str(fake.path))
    assert hemo.rows("check") == [{"findings": 1}, {"line": 2}]
    assert fake.calls() == [["check", "--json"]]
    with pytest.raises(hemo.HemoError, match="hemo funcs: hemo: boom"):
        hemo.rows("funcs")


def test_problem_gives_the_reason_of_hemo(tmp_path, monkeypatch):
    fake = FakeHemo(tmp_path / "bin", {"info": {"out": "hemo 0.1.0\n"}})
    monkeypatch.setenv("HEMO", str(fake.path))
    assert hemo.problem() is None
    fake.answer({"info": {"err": "hemo: cannot read the game file\n", "code": 2}})
    assert hemo.problem() == "hemo: cannot read the game file"
    monkeypatch.setenv("HEMO", "/no/such/hemo")
    assert "HEMO=/no/such/hemo" in hemo.problem()


def test_tools_reads_the_list_of_the_mcp_server(tmp_path, monkeypatch):
    listed = [{"name": "dec", "annotations": {"readOnlyHint": True}}]
    lines = [{"id": 1, "result": {}}, {"id": 2, "result": {"tools": listed}}]
    out = "".join(json.dumps(x) + "\n" for x in lines)
    fake = FakeHemo(tmp_path / "bin", {"mcp": {"out": out}})
    monkeypatch.setenv("HEMO", str(fake.path))
    assert hemo.tools() == listed
    fake.answer({"mcp": {"err": "hemo: no config\n", "code": 2}})
    with pytest.raises(hemo.HemoError, match="listed no tools: hemo: no config"):
        hemo.tools()


@needs_hemo_and_game
def test_a_changed_name_and_a_removed_start_show_in_the_next_answer(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("HEMO_FACTS", raising=False)
    renamed, removed = 0x00123040, 0x00018140
    symbols = tmp_path / "symbols.txt"
    entries = read_symbols(ROOT / "config/symbols.txt")
    write_symbols(
        symbols,
        [
            replace(e, name="NewName") if e.address == renamed else e
            for e in entries
            if e.address != removed
        ],
    )

    def names(*options: str) -> dict[int, str]:
        listed = hemo.rows("funcs", "--limit", "0", *options, root=ROOT)
        return {int(row["address"], 16): row["name"] for row in listed}

    before, after = names(), names("--symbols", str(symbols))
    assert before.keys() - after.keys() == {removed}
    assert after.keys() <= before.keys()
    assert [a for a in after if after[a] != before[a]] == [renamed]
    assert after[renamed] == "NewName"
