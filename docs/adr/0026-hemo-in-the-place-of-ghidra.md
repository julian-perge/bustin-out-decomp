# ADR-0026: hemo takes the place of Ghidra and ghidra-mcp

- **Status:** Proposed. The merge of the branch `feat/hemolysis` accepts it
- **Date:** 2026-12-31
- **Amends:** [ADR-0002](0002-text-is-the-source-of-truth.md) (no project is rebuilt from the text), [ADR-0003](0003-ghidra-mcp-first-one-writer.md) (hemo first, and no lock), [ADR-0008](0008-string-tier-names.md) (no `sync` after a name), [ADR-0014](0014-agent-skills-workflow-replaces-superpowers.md) (the permissions that are approved in advance), [ADR-0021](0021-generated-session-state-and-ghidra-freshness.md) points 2, 5, 6, 8, 9 and 10, [ADR-0023](0023-unattended-run.md) (the pre-flight check)
- **Supersedes:** [ADR-0022](0022-function-hash-covers-function-starts.md)

## Context

Every question about the original code went through a Ghidra project of 21,741 functions and the ghidra-mcp server. This had three costs.

- The project is a second copy of the names. `sync apply`, `sync check`, `sync export`, the rebuild and the sync stamp only kept it level with `config/symbols.txt`.
- One process at a time can open the project. The delink, the export of strings and the creation of functions needed a stopped server, and one writer held a lock.
- A machine needs Ghidra, Java, the XBE loader, the delinker extension and the server, each in a version that fits the others.

`hemo` is a headless decompiler for this game. Its engine is a translation of Ghidra 12.2's decompiler, and its analysis reads `default.xbe`, `config/symbols.txt` and three library tables. It keeps no project: what it finds out is in a cache that can be deleted at any time.

## Decision

1. **hemo answers the questions of ADR-0003.** Functions, references, strings, instructions and C come from `hemo`, in the shell or as the MCP tools `mcp__hemo__*`. A raw search result stays preliminary until hemo confirms it. The old findings keep `ghidra-mcp` in their `Checked` line, and new ones say `hemo`.
2. **`config/symbols.txt` is the only place of a name.** An edit there shows in the next answer, so nothing is synced. A function start is a row of kind `function`. `tools/create-functions.sh` adds rows for new functions, and `hemo check` finds wrong rows, though not all of them (F-0277).
3. **There is no lock.** The `ghidra-writer` label and its check are gone, because no shared project is left. Each worktree has its own `config/symbols.txt`, and git shows when two branches change the same row. One `namer` at a time still writes names.
4. **The target objects come from `hemo export`.** `tools/delink.sh` and `tools/export-strings.sh` call it. `bodecomp.unitsplit` cuts the units as before, and the re-link gate of ADR-0006 stays.
5. **The session hook and `overnight preflight` run `hemo info`.** That replaces the check of the server and the freshness of the project.
6. **The project permissions approve the read-only tools of hemo in advance.** `export` is not one of them.

## What was checked

Checked on 2026-12-31 on Windows. hemo had only `default.xbe`, `config/symbols.txt` and the tables of `config/hemo/`, and no file that Ghidra made:

- The whole way from an empty `build/` works: `split`, `tools/delink.sh`, `tools/export-strings.sh`, `relink`, `match --check` and `names check`. The re-link has 0 mismatched bytes, 0 unresolved names and 0 unit problems. `match --check` gives 4,692 matched, 0 nonmatching and 195 parked, and `trivial generate` writes the same files as with the units of Ghidra.
- The files in `build/` are not those of Ghidra byte for byte. Of its 129,370 relocations 128,824 are equal, of its 89,176 symbols 87,831, and of its 3,560 string rows 3,555. 2,437 of the 19,804 units are other files, most of them only because of a label name. hemolysis lists each difference with its reason in `docs/differences.tsv`, in the set `export`.
- `tools/create-functions.sh` ran on the 24 candidates of today's `config/symbols.txt`. It rejects the 11 that a function reaches by a jump, 0x000C3BF0 and 0x001C5D50, and no existing row changes. The other 11 are complete functions (F-0026).
- Two trials each took one half of the 18,403 functions with an automatic name out of `config/symbols.txt`. Of the 17,903 that were candidates, `gaps create` gave 17,469 starts back, 119 of them with another size than today, for example a thunk whose body now holds a rejected target. It rejected 433 that another function reaches by a jump and nothing calls, and 0x00105D50 with good reason (F-0277). It also made 10 starts at a return that a missing function jumps to, because that function was new too.
- No Java process started in any of these runs.

Checked on 2026-12-30, with a hemo that read the facts of Ghidra through its test variable `HEMO_FACTS`:

- `relocs.tsv`, `symbols.tsv`, `strings.tsv` and all 19,804 units have the bytes of those made with Ghidra. So the differences above come from the facts and not from the export.
- One matcher session with hemo matched 0x00023EB0 in a copy of the repo that did not hold the answer.

## The branch can be taken in two steps

1. **hemo beside Ghidra:** all commits before "chore: remove the Ghidra server, the rebuild and the sync". The agents and the scripts ask hemo. The server, the rebuild, `sync`, the Java scripts and the `ghidra-writer` lock are still there, so point 3 of the decision does not hold yet.
2. **Without Ghidra:** that commit and all after it. They remove what only served Ghidra, and change no answer and no unit.

The four checks of `AGENTS.md` pass at the end of each step.

## How hemo is installed, and which version

hemo is one program, `hemo` or `hemo.exe`. `docs/WORKFLOW.md`, "hemo", says how to build it and where to put it. No version number is pinned while hemo has no releases: this ADR was checked with hemo 0.1.0 from hemolysis at commit 927d3a6, and `config/hemo/README.md` names the commit of the tables. `hemo info` prints the version in use.

## When hemo is wrong

1. Compare two views. When `dec` and `dis` disagree, the instructions decide. When a name or a start looks wrong, run `hemo check` first.
2. Do not correct a file in `build/` by hand, and do not change a source to fit a wrong answer. Park the function with the reason, or leave the claim out.
3. Open an issue with the label `needs-triage`. It holds the hemo command, its output, the output of `hemo info`, and the evidence for the right answer, such as the bytes or a source that matches.
4. The repair belongs in hemolysis, with the question added to its replay list, which has Ghidra's recorded answers. A wrong library name or signature is a row in `config/hemo/`, see the README there.
5. Until then, the variable `HEMO` can name an older build. When no build helps, the last commit of the first step still has the server, the rebuild and the Java scripts, and works beside hemo.

## Consequences

- Agents can ask in parallel, also in several worktrees with different names, and no Java process runs.
- The relocation table decides which places in a unit are compared as addresses. The re-link gate and `bodecomp.match` both pass with a relocation missing, so an update of hemo needs the comparison of the units in `docs/WORKFLOW.md`, "Delink and re-link".
- Some abilities of Ghidra have no counterpart in hemo, and this repo used none of them for a result: data types and structs that are applied to memory, comments and bookmarks, the emulator, and prototypes set by hand. Function names that exist only in a Ghidra project cannot be taken over any more.
- hemo does not find the functions of an unknown game. It takes the starts from `config/symbols.txt`, which Ghidra's import and the later passes filled.
- `ExportUnits.java`, which cut the units with the delinker itself, is gone with the delinker. `bodecomp.unitsplit --compare` still compares two folders of units.
- The milestone results, the research notes and the specs describe the work with Ghidra as it was.
