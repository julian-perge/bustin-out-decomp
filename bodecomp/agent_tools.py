from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bodecomp import hemo

PREFIX = "mcp__hemo__"
START, END = "# hemo-read:start", "# hemo-read:end"
AGENTS = (Path(".claude/agents/matcher.md"), Path(".claude/agents/reviewer.md"))
SETTINGS = Path(".claude/settings.json")


def read_only_tools(tools: list[dict]) -> list[str]:
    return sorted(
        PREFIX + tool["name"]
        for tool in tools
        if tool.get("annotations", {}).get("readOnlyHint") is True
    )


def replace_block(text: str, items: list[str]) -> str:
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.strip() == START]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise ValueError(f"expected one '{START}' line followed by one '{END}' line")
    marker = lines[starts[0]]
    indent = marker[: len(marker) - len(marker.lstrip())]
    body = [f"{indent}- {item}\n" for item in items]
    return "".join(lines[: starts[0] + 1] + body + lines[ends[0] :])


def update_settings(settings: dict, tools: list[str]) -> dict:
    out = json.loads(json.dumps(settings))
    allow = out.setdefault("permissions", {}).setdefault("allow", [])
    out["permissions"]["allow"] = [a for a in allow if not a.startswith(PREFIX)] + list(
        tools
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bodecomp.agent_tools")
    parser.parse_args(argv)
    try:
        tools = read_only_tools(hemo.tools())
    except hemo.HemoError as error:
        print(error, file=sys.stderr)
        return 1
    for agent in AGENTS:
        text = replace_block(agent.read_text(encoding="utf-8"), tools)
        agent.write_text(text, encoding="utf-8", newline="\n")
    settings = update_settings(json.loads(SETTINGS.read_text()), tools)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", newline="\n")
    print(f"{len(tools)} read-only tools of hemo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
