from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from bodecomp import hemo
from bodecomp.symbols import Entry, make_unique, read_symbols, write_symbols
from bodecomp.xbe import Xbe

PAD = 0xCC
ALIGN = 16
CANDIDATES = Path("build/target/candidates.txt")
STARTS = Path("build/target/starts.txt")
TRIAL = Path("build/symbols-trial.txt")
REJECTED = Path("build/create-functions-rejected.txt")
LEAD_IN = 64
BATCH = 1000  # Windows allows 32,767 characters in one command.
NO_FALL_THROUGH = {"INT3", "JMP", "RET", "RETF", "IRET", "IRETD"}

# The address, the kind and the reason of a rejected start.
Reject = tuple[int, str, str]


@dataclass(frozen=True)
class Gap:
    start: int
    end: int


@dataclass(frozen=True)
class Summary:
    gaps: int
    gap_bytes: int
    padding_gaps: int
    code_bytes: int
    largest: list[tuple[Gap, int]]


def find_gaps(
    text_start: int, text_end: int, functions: list[tuple[int, int]]
) -> list[Gap]:
    # A size in symbols.txt counts the addresses in a function's body, which
    # can be in separate ranges, so a span that runs past the next
    # function start is cut there instead of hiding the code after it.
    ordered = sorted(functions)
    starts = [address for address, _ in ordered[1:]] + [text_end]
    gaps = []
    cursor = text_start
    for (address, size), next_start in zip(ordered, starts, strict=True):
        if address >= text_end or address + size <= text_start:
            continue
        if address > cursor:
            gaps.append(Gap(cursor, address))
        cursor = max(cursor, min(address + size, next_start, text_end))
    if cursor < text_end:
        gaps.append(Gap(cursor, text_end))
    return gaps


def candidates(text: bytes, va: int, gaps: list[Gap]) -> list[int]:
    found = []
    for gap in gaps:
        first = -(-gap.start // ALIGN) * ALIGN
        for address in range(first, gap.end, ALIGN):
            offset = address - va
            if offset > 0 and text[offset - 1] == PAD and text[offset] != PAD:
                found.append(address)
    return found


def summarize(text: bytes, va: int, gaps: list[Gap], top: int = 10) -> Summary:
    counted = []
    for gap in gaps:
        chunk = text[gap.start - va : gap.end - va]
        counted.append((gap, len(chunk) - chunk.count(PAD)))
    with_code = sorted((c for c in counted if c[1]), key=lambda c: (-c[1], c[0].start))
    return Summary(
        gaps=len(gaps),
        gap_bytes=sum(g.end - g.start for g in gaps),
        padding_gaps=sum(1 for _, code in counted if code == 0),
        code_bytes=sum(code for _, code in counted),
        largest=with_code[:top],
    )


def write_addresses(path: Path, addresses: list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{a:08X}\n" for a in addresses))


def _bodies(symbols: Path) -> dict[int, dict]:
    listed = hemo.rows("funcs", "--limit", "0", "--symbols", str(symbols))
    return {int(row["address"], 16): row for row in listed}


def _new_entry(address: int, bodies: dict[int, dict], named: dict[int, str]) -> Entry:
    """Return the row of a new function. `named` has the SDK names by address.

    A thunk is named after the last target of its chain (F-0005), and `relink`
    finds an import by the name thunk_<import>. make_unique adds the function's
    own address when several thunks have the same target.
    """
    end, passed = address, set()
    while end in bodies and bodies[end]["target"] and end not in passed:
        passed.add(end)
        end = int(bodies[end]["target"], 16)
    size = bodies[address]["size"]
    if not passed:
        return Entry(address, "function", size, f"FUN_{address:08x}", "auto", "")
    if end in named:
        name = "thunk_" + named[end].removesuffix(f"_{end:08X}")
        return Entry(address, "function", size, name, "sdk", "xbe-loader")
    return Entry(address, "function", size, f"thunk_FUN_{end:08x}", "auto", "")


def _ask(symbols: Path, command: str, addresses: list[int], *options: str) -> list:
    """Return the answers for all addresses, which can be too many for one command."""
    out = []
    for i in range(0, len(addresses), BATCH):
        some = [f"0x{a:08X}" for a in addresses[i : i + BATCH]]
        out += hemo.rows(command, *some, *options, "--symbols", str(symbols))
    return out


def _used(symbols: Path, addresses: list[int], how: str = "") -> set[int]:
    return {
        int(row["at"], 16)
        for row in _ask(symbols, "refs", addresses, "--limit", "0")
        if any(
            how in ref["type"] and not _could_be_a_size_or_a_flag(ref)
            for ref in row["refs"]
        )
    }


def _could_be_a_size_or_a_flag(ref: dict) -> bool:
    return ref.get("number", False)


def _inside_functions(symbols: Path, addresses: list[int]) -> list[Reject]:
    """Reject what an existing function reaches, unless something calls it.

    `hemo check` accepts a start at the target of a jump, and the function would lose
    that part of its body.
    """
    found = [
        (int(f["at"], 16), "inside-function", f"in {f['name']} at {f['function']}")
        for f in _ask(symbols, "func", addresses, "--limit", "0")
        if "error" not in f
    ]
    called = _used(symbols, [a for a, _, _ in found], "CALL")
    return [f for f in found if f[0] not in called]


def _inside_other_code(trial: Path, starts: list[int]) -> list[Reject]:
    """Reject what the code before it goes on into, unless something refers to it.

    `hemo check` knows only the code that another function reaches, so this decodes
    the bytes before each start. A decoding that begins inside an instruction finds
    the real ones after a few, so LEAD_IN bytes are enough in a long gap.
    """
    gaps = hemo.rows("funcs", "--gaps", "--limit", "0", "--symbols", str(trial))
    begins = {int(g["end"], 16) + 1: int(g["start"], 16) for g in gaps if "end" in g}
    sections = [int(s["start"], 16) for s in hemo.rows("info")[0]["sections"]]
    lead_in = {}
    for start in starts:
        section = max((s for s in sections if s <= start), default=0)
        begin = max(begins.get(start, 0), section, start - LEAD_IN)
        if begin < start:
            lead_in[start] = begin
    found = []
    while lead_in:
        places = sorted(set(lead_in.values()))
        rows = _ask(trial, "dis", places, "--len", str(LEAD_IN))
        decoded = {int(row["at"], 16): row for row in rows}
        after_bad_byte = {}
        for start, begin in lead_in.items():
            row = decoded[begin]
            end = begin + row.get("size", 0)
            if end < start:
                if end + 1 < start:
                    after_bad_byte[start] = end + 1
                continue
            for i in reversed(row["instructions"]):
                address = int(i["address"], 16)
                if address < start:
                    break
                end = address
            why = f"{i['address']} {i['text']}"
            if end > start:
                found.append((start, "inside-instruction", why))
            elif i["text"].split()[0] not in NO_FALL_THROUGH:
                found.append((start, "falls-into", why))
        lead_in = after_bad_byte
    used = _used(trial, [a for a, _, _ in found])
    return [f for f in found if f[0] not in used]


def create(
    symbols: Path, addresses: list[int], trial: Path
) -> tuple[list[Entry], list[Reject]]:
    """Return the rows of `symbols` with a function at each good address, and the
    address, the kind and the reason of each rejected one. `symbols` stays as it is.

    `hemo check` judges the starts in `trial`, a copy of `symbols` with all of them.
    """
    entries = read_symbols(symbols)
    known = {e.address for e in entries if e.kind == "function"}
    wanted = sorted(set(addresses) - known)
    rejected = _inside_functions(symbols, wanted)
    while True:
        gone = {address for address, _, _ in rejected}
        wanted = [a for a in wanted if a not in gone]
        rows = [Entry(a, "function", 1, f"FUN_{a:08x}", "auto", "") for a in wanted]
        write_symbols(trial, [*entries, *rows])
        # The first row has the counts. The size of a new row is not known yet.
        found = {
            int(f["address"], 16): f
            for f in hemo.rows("check", "--limit", "0", "--symbols", str(trial))[1:]
            if f["address"] and f["kind"] != "size"
        }
        wrong = [(a, found[a]["kind"], found[a]["why"]) for a in wanted if a in found]
        # A wrong start can be the reason that code runs into a good one, so the
        # starts that are wrong by themselves go first.
        wrong = (
            [f for f in wrong if f[1] != "falls-into"]
            or _inside_other_code(trial, wanted)
            or wrong
        )
        if not wrong:
            break
        rejected += wrong

    before, after = _bodies(symbols), _bodies(trial)
    out = []
    for e in entries:
        # A new start takes code from the function around it.
        old, new = before.get(e.address), after.get(e.address)
        if e.kind == "function" and old and new and old["size"] != new["size"]:
            e = replace(e, size=new["size"])
        out.append(e)
    named = {e.address: e.name for e in entries if e.tier == "sdk"}
    for address in wanted:
        if address not in after:
            raise hemo.HemoError(
                f"hemo funcs does not list 0x{address:08X}. "
                "Unset HEMO_FACTS, which fixes the functions for a test."
            )
        out.append(_new_entry(address, after, named))
    return make_unique(out), sorted(rejected)


def _create(symbols: Path, addresses: list[int]) -> int:
    old = read_symbols(symbols)
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    try:
        new, rejected = create(symbols, addresses, TRIAL)
    except hemo.HemoError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        TRIAL.unlink(missing_ok=True)
    write_symbols(symbols, new)
    REJECTED.write_text(
        "".join(f"{a:08X} {kind}: {why}\n" for a, kind, why in rejected)
    )
    sizes = {(e.address, e.kind): e.size for e in old}
    changed = [e for e in new if sizes.get((e.address, e.kind), e.size) != e.size]
    kinds = Counter(kind for _, kind, _ in rejected)
    print(f"functions created {len(new) - len(old)}, rejected {len(rejected)}")
    for kind, count in sorted(kinds.items()):
        print(f"  {kind} {count}")
    for e in changed:
        print(f"  0x{e.address:08X} {e.name} has {e.size} bytes now")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bodecomp.gaps")
    parser.add_argument("command", choices=("candidates", "starts", "report", "create"))
    parser.add_argument("--xbe", type=Path, default=Path("orig/default.xbe"))
    parser.add_argument("--symbols", type=Path, default=Path("config/symbols.txt"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--list", type=Path, default=CANDIDATES)
    args = parser.parse_args(argv)
    functions = [e for e in read_symbols(args.symbols) if e.kind == "function"]

    if args.command == "starts":
        out = args.out or STARTS
        starts = sorted({e.address for e in functions})
        write_addresses(out, starts)
        print(f"wrote {len(starts)} function starts to {out}")
        return 0

    if args.command == "create":
        lines = args.list.read_text().split()
        return _create(args.symbols, [int(line, 16) for line in lines])

    xbe = Xbe.parse(args.xbe.read_bytes())
    section = next(s for s in xbe.sections if s.name == ".text")
    text = xbe.read(section.va, section.raw_size)
    gaps = find_gaps(
        section.va,
        section.va + section.raw_size,
        [(e.address, e.size) for e in functions],
    )
    if args.command == "candidates":
        out = args.out or CANDIDATES
        found = candidates(text, section.va, gaps)
        write_addresses(out, found)
        print(f"wrote {len(found)} candidates from {len(gaps)} gaps to {out}")
        return 0

    s = summarize(text, section.va, gaps)
    print(
        f"gaps {s.gaps}, bytes {s.gap_bytes:,}, padding-only gaps {s.padding_gaps}, "
        f"non-padding bytes {s.code_bytes:,}"
    )
    for gap, code in s.largest:
        print(f"  0x{gap.start:08X}-0x{gap.end:08X} {code:,} non-padding bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
