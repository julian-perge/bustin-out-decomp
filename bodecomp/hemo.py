"""Finds and runs hemo, the headless decompiler that answers questions about the game.

`python -m bodecomp.hemo ARGS` runs hemo with ARGS, for the scripts in tools/.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


class HemoError(RuntimeError):
    pass


def program() -> str:
    """Return the program that the variable HEMO names, or else hemo on the PATH."""
    named = os.environ.get("HEMO")
    found = shutil.which(named or "hemo")
    if found is None:
        tried = f"HEMO={named}" if named else "hemo on the PATH"
        raise HemoError(
            f"hemo not found. Tried {tried}. "
            'docs/WORKFLOW.md, "hemo", says how to install it.'
        )
    return found


def run(
    *args: str, root: Path = Path(), stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [program(), *args], cwd=root, input=stdin, capture_output=True, encoding="utf-8"
    )


def rows(*args: str, root: Path = Path()) -> list[dict]:
    """Return the JSON lines of one command.

    Exit code 1 is an answer too: nothing found, or findings of `hemo check`.
    """
    done = run(*args, "--json", root=root)
    if done.returncode not in (0, 1):
        raise HemoError(f"hemo {' '.join(args)}: {done.stderr.strip()}")
    return [json.loads(line) for line in done.stdout.splitlines()]


def problem(root: Path = Path()) -> str | None:
    """Say why hemo cannot answer questions about the game, or return None."""
    try:
        done = run("info", root=root)
    except (HemoError, OSError) as error:
        return str(error)
    if done.returncode != 0:
        return (done.stderr.strip().splitlines() or ["hemo info failed"])[-1]
    return None


def tools() -> list[dict]:
    """Return the tools that `hemo mcp` serves, as an MCP client gets them."""
    messages = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "bodecomp", "version": "0"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    done = run("mcp", stdin=lines)
    for line in done.stdout.splitlines():
        answer = json.loads(line)
        if answer.get("id") == 2 and "result" in answer:
            return answer["result"]["tools"]
    raise HemoError(f"hemo mcp listed no tools: {done.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        return subprocess.run([program(), *args]).returncode
    except HemoError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
