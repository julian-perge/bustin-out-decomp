import json
from pathlib import Path

import pytest

from bodecomp import agent_tools, hemo
from bodecomp.agent_tools import main, read_only_tools, replace_block, update_settings

ROOT = Path(__file__).resolve().parent.parent
TOOLS = [
    {"name": "refs", "annotations": {"readOnlyHint": True}},
    {"name": "dec", "annotations": {"readOnlyHint": True}},
    {"name": "export", "annotations": {"readOnlyHint": False}},
    {"name": "unclassified"},
]


def test_only_read_only_tools_are_listed():
    assert read_only_tools(TOOLS) == ["mcp__hemo__dec", "mcp__hemo__refs"]


AGENT = (
    "---\nname: matcher\ntools:\n  - Read\n  # hemo-read:start\n"
    "  - old\n  # hemo-read:end\n---\nBody\n"
)


def test_replace_block_rewrites_only_between_markers():
    out = replace_block(AGENT, ["a", "b"])
    assert out == (
        "---\nname: matcher\ntools:\n  - Read\n  # hemo-read:start\n"
        "  - a\n  - b\n  # hemo-read:end\n---\nBody\n"
    )
    assert replace_block(out, ["a", "b"]) == out


def test_missing_markers_are_an_error():
    with pytest.raises(ValueError, match="hemo-read:start"):
        replace_block("tools:\n  - Read\n", ["a"])


def test_update_settings_keeps_other_entries():
    settings = {
        "hooks": {"SessionStart": []},
        "permissions": {"allow": ["Bash(tools/session-start.sh)", "mcp__hemo__old"]},
    }
    out = update_settings(settings, ["mcp__hemo__a"])
    assert out == {
        "hooks": {"SessionStart": []},
        "permissions": {"allow": ["Bash(tools/session-start.sh)", "mcp__hemo__a"]},
    }
    assert settings["permissions"]["allow"][1] == "mcp__hemo__old"
    assert update_settings(out, ["mcp__hemo__a"]) == out


@pytest.fixture
def files(tmp_path, monkeypatch):
    agent, settings = tmp_path / "matcher.md", tmp_path / "settings.json"
    agent.write_text(AGENT)
    settings.write_text(json.dumps({"permissions": {"allow": ["mcp__hemo__old"]}}))
    monkeypatch.setattr(agent_tools, "AGENTS", (agent,))
    monkeypatch.setattr(agent_tools, "SETTINGS", settings)
    return agent, settings


def test_main_writes_the_tools_of_the_installed_hemo(files, monkeypatch):
    agent, settings = files
    monkeypatch.setattr(hemo, "tools", lambda: TOOLS)
    assert main([]) == 0
    assert "  - mcp__hemo__dec\n  - mcp__hemo__refs\n  # hemo-read:end" in (
        agent.read_text()
    )
    allow = json.loads(settings.read_text())["permissions"]["allow"]
    assert allow == ["mcp__hemo__dec", "mcp__hemo__refs"]


def test_main_changes_nothing_without_hemo(files, monkeypatch, capsys):
    before = [path.read_bytes() for path in files]
    monkeypatch.setenv("HEMO", "/no/such/hemo")
    assert main([]) == 1
    assert "hemo not found" in capsys.readouterr().err
    assert [path.read_bytes() for path in files] == before


def test_matcher_reviewer_and_settings_hold_the_same_tools():
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    allowed = [
        rule
        for rule in settings["permissions"]["allow"]
        if rule.startswith(agent_tools.PREFIX)
    ]
    assert "mcp__hemo__dec" in allowed
    assert "mcp__hemo__export" not in allowed
    for agent in agent_tools.AGENTS:
        text = (ROOT / agent).read_text(encoding="utf-8")
        assert replace_block(text, allowed) == text, agent
