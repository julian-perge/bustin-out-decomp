# Architecture of the tooling

Checked against the repo at commit 8260a0c on 2026-11-17.

This file describes how the repo's tools fit together. It does not describe the game's engine. [SUBSYSTEMS.md](SUBSYSTEMS.md) gives the detail of each part, [CODE_MAP.md](CODE_MAP.md) says where to start reading, and [WORKFLOW.md](WORKFLOW.md) gives the procedures.

## The central design

Text files in git are the source of truth ([ADR-0002](adr/0002-text-is-the-source-of-truth.md)). `config/symbols.txt` holds every function start and every name with its tier and evidence. `config/functions.csv` holds the match status of every claimed function. The C++ in `src/` is the decomp itself. `hemo` reads `orig/default.xbe` and `config/symbols.txt` and derives everything else from them at each call, so there is no project to keep level with the text ([ADR-0026](adr/0026-hemo-in-the-place-of-ghidra.md)).

## Data flow

```
disc image ----------- bodecomp.setup_inputs ----> orig/default.xbe
XDK 5558.2 archive --- bodecomp.setup_xdk -------> tools/xdk/ (VC71, libs), tools/wibo/
                                                      |
orig/default.xbe + config/symbols.txt + config/hemo/  |
   -- hemo ----------------------------------------> answers for people, agents and scripts
   <- bodecomp.names set, bodecomp.gaps create ----  (new names and functions in symbols.txt)
   -- bodecomp.split, tools/delink.sh -------------> build/target/units/<unit>.obj
build/target/units/ -- bodecomp.relink -----------> gate: the units re-link to .text exactly
                                                      |
src/**/*.cpp -- VC71 CL.Exe under wibo --- bodecomp.match ---> config/functions.csv
config/symbols.txt + config/functions.csv
   -- bodecomp.ledger ---> docs/LEDGER.md
   -- bodecomp.readme ---> the progress block of README.md
```

1. Inputs and setup. `bodecomp.setup_inputs` extracts `default.xbe` from the user's disc image into `orig/` and checks its SHA-256. `bodecomp.setup_xdk` unpacks VC71 and the SDK libraries from the user's XDK archive into `tools/xdk/`, and installs wibo. Windows runs CL.Exe directly, without wibo.
2. Questions and names. `hemo` gives C, instructions, references, strings and memory, in the shell and over MCP. An edit of `config/symbols.txt` shows in its next answer. SDK functions get names from byte matches against the XDK libraries (`bodecomp.libmatch`, [ADR-0005](adr/0005-sdk-names-from-stamped-libraries.md)), and game functions from their strings (`bodecomp.names`).
3. Delink. `bodecomp.split` lists the units from the function starts. `tools/delink.sh` writes the relocations and the symbols of `.text` with `hemo export`, and `bodecomp.unitsplit` cuts one COFF object per unit into `build/target/units/` ([ADR-0006](adr/0006-per-unit-objects-and-the-relink-gate.md)).
4. The re-link gate. `bodecomp.relink` links every unit at its original address. It must report 0 mismatched bytes, 0 unresolved names and 0 unit problems, which shows that the units are an exact cut of `.text`.
5. Matching. `bodecomp.match` compiles every `src/**/*.cpp` except `src/m0` with VC71 under wibo at `/O2 /G7 /arch:SSE /GX` ([ADR-0004](adr/0004-toolchain-and-default-flags.md), [ADR-0017](adr/0017-default-flags-gain-gx.md)). It pairs each function with its unit by the address comment before it, compares bytes and relocations, and writes `config/functions.csv`. `bodecomp.trivial` writes and matches the small functions in `src/game/trivial/`.
6. The ledger and the README block. `bodecomp.ledger` writes `docs/LEDGER.md` from `config/symbols.txt` and `config/functions.csv`. `bodecomp.readme` writes the progress block of `README.md`.

## Agent roles

Three agents in `.claude/agents/` do most of the work, under a lead session ([ADR-0007](adr/0007-agent-workflow.md), [ADR-0015](adr/0015-agents-md-is-the-entry-file.md)):

- `namer` names functions and data in `config/symbols.txt`, from what hemo shows.
- `matcher` writes C++ for a batch of functions in its own git worktree. It reads the original code with hemo and writes no names.
- `reviewer` checks a batch against the rules `S1` to `S4` of [CODING_STANDARDS.md](../CODING_STANDARDS.md) and changes nothing.

Analysis questions go to hemo, not to a raw search of the binary ([ADR-0003](adr/0003-ghidra-mcp-first-one-writer.md), [ADR-0026](adr/0026-hemo-in-the-place-of-ghidra.md)). Any number of agents can ask at the same time, and one `namer` at a time writes names. A session writes its `docs/FINDINGS.md` entries in its own pull request, and the review checks them ([ADR-0020](adr/0020-agent-push-and-merge-commit.md)). Only the lead session edits the milestone table in `docs/STATUS.md`. `tools/session-start.sh` prints the generated state of the work and the open findings at the start of each session.

## Boundaries

What stays out of git (`.gitignore`): the disc image and every archive (`*.iso`, `*.zip`, `*.7z`, `*.rar`), `orig/`, `tools/xdk/`, `tools/wibo/`, `build/`, `ghidra/`, `.venv/`, `.recall/` and `tasks/`. The tests never read the disc image. The tests that compile with VC71 use `tools/xdk/` and `tools/wibo/` when they are set up, and are skipped otherwise.

What is out of scope for the tooling now:

- The recomp harness, which runs rebuilt code in a build of bustinout-recomp on the XboxXBERecomp fork (ADR-0025). It is milestone M6.
- Source-file splits and the matching of `.data` and `.rdata`. They are milestone M7.
- Setup on another machine. The scripts in `tools/` have default paths for one machine, which a later milestone replaces.
