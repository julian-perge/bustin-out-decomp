from pathlib import Path

import pytest

from bodecomp import gaps, hemo
from bodecomp.gaps import Gap, candidates, find_gaps, main, summarize
from bodecomp.symbols import Entry, read_symbols, write_symbols
from tests.hemofake import ROOT, needs_hemo_and_game
from tests.xbebuild import build_xbe


def test_gaps_are_the_text_bytes_no_function_covers():
    functions = [(0x1010, 0x10), (0x1018, 0x4), (0x1030, 0x8)]
    assert find_gaps(0x1000, 0x1040, functions) == [
        Gap(0x1000, 0x1010),
        Gap(0x101C, 0x1030),
        Gap(0x1038, 0x1040),
    ]


def test_functions_outside_text_are_ignored_and_straddlers_clipped():
    functions = [(0x0F00, 0x10), (0x0FF8, 0x10), (0x1040, 0x10), (0x1038, 0x20)]
    assert find_gaps(0x1000, 0x1040, functions) == [Gap(0x1008, 0x1038)]


def test_candidate_needs_padding_before_and_code_at_an_aligned_address():
    text = bytearray(b"\xcc" * 0x40)
    text[0x10] = 0x55
    text[0x1F] = 0xC3
    text[0x20] = 0x55
    text[0x28] = 0x55
    assert candidates(bytes(text), 0x1000, [Gap(0x1000, 0x1040)]) == [0x1010]


def test_candidates_stay_inside_gaps_and_round_the_gap_start_up():
    text = bytearray(b"\xcc" * 0x40)
    text[0x10] = 0x55
    assert candidates(bytes(text), 0x1000, [Gap(0x1018, 0x1040)]) == []
    assert candidates(bytes(text), 0x1000, [Gap(0x1001, 0x1040)]) == [0x1010]


def test_summary_counts_padding_only_gaps_and_non_padding_bytes():
    text = bytearray(b"\xcc" * 0x30)
    text[0x12] = 0x55
    text[0x13] = 0xC3
    text[0x25] = 0xC3
    gaps = [Gap(0x1000, 0x1010), Gap(0x1010, 0x1020), Gap(0x1020, 0x1030)]
    s = summarize(bytes(text), 0x1000, gaps)
    assert (s.gaps, s.gap_bytes, s.padding_gaps, s.code_bytes) == (3, 0x30, 1, 3)
    assert s.largest == [(Gap(0x1010, 0x1020), 2), (Gap(0x1020, 0x1030), 1)]


TEXT = (
    b"\x90" * 12
    + b"\xc3"
    + b"\xcc" * 3
    + b"\xc3"
    + b"\xcc" * 15
    + b"\x90" * 15
    + b"\xc3"
    + b"\xcc" * 16
)


def inputs(tmp_path):
    xbe = tmp_path / "default.xbe"
    sections = [(".text", 0x11000, TEXT), ("D3D", 0x12000, b"\xc3" * 16)]
    xbe.write_bytes(build_xbe(sections, [], 0x45410091, 0x11000))
    symbols = tmp_path / "symbols.txt"
    write_symbols(
        symbols,
        [
            Entry(0x11000, "function", 13, "A", "sdk", "lib:a"),
            Entry(0x11010, "data", 0, "x", "sdk", "xbe-loader"),
            Entry(0x11020, "function", 16, "FUN_00011020", "auto", ""),
            Entry(0x12000, "function", 16, "D", "sdk", "section:D3D"),
        ],
    )
    return ["--xbe", str(xbe), "--symbols", str(symbols)]


def test_candidates_command_writes_hex_addresses(tmp_path):
    out = tmp_path / "candidates.txt"
    assert main(["candidates", *inputs(tmp_path), "--out", str(out)]) == 0
    assert out.read_text() == "00011010\n"


def test_starts_command_lists_every_function_in_every_section(tmp_path):
    out = tmp_path / "starts.txt"
    assert main(["starts", *inputs(tmp_path), "--out", str(out)]) == 0
    assert out.read_text() == "00011000\n00011020\n00012000\n"


def test_report_command_prints_the_totals(tmp_path, capsys):
    assert main(["report", *inputs(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "gaps 2, bytes 35, padding-only gaps 1, non-padding bytes 1" in out
    assert "0x0001100D-0x00011020 1 non-padding bytes" in out


def test_a_function_span_stops_at_the_next_function_start():
    functions = [(0x1000, 0x40), (0x1010, 0x10)]
    assert find_gaps(0x1000, 0x1040, functions) == [Gap(0x1020, 0x1040)]


class Hemo:
    """Stands in for hemo.rows. `wrong` maps an address to the kind of its finding
    and the start that causes it, and `bodies` gives the size and the target of the
    functions that the trial file adds or changes. `inside` maps an address to the
    function that reaches it, and `refs` to the type of a reference to it. `stray`
    has the size and the text of each instruction in code of no function, which
    begins at STRAY."""

    def __init__(
        self, symbols, wrong=None, bodies=None, inside=None, refs=None, stray=None
    ):
        self.symbols = symbols
        self.wrong, self.bodies = wrong or {}, bodies or {}
        self.inside, self.refs, self.stray = inside or {}, refs or {}, stray or {}

    def func(self, at):
        if at not in self.inside:
            return {"at": f"0x{at:08X}", "error": "no function has this address in it"}
        owner = f"0x{self.inside[at]:08X}"
        return {"at": f"0x{at:08X}", "name": "Owner", "function": owner}

    def dis(self, at, length):
        code, end = [], at
        while end in self.stray and end < at + length:
            size, text = self.stray[end]
            code.append({"address": f"0x{end:08X}", "text": text})
            end += size
        if not code:
            return {"at": f"0x{at:08X}", "error": "the bytes are no instruction"}
        return {"at": f"0x{at:08X}", "size": end - at, "instructions": code}

    def __call__(self, command, *args):
        if command == "info":
            return [{"sections": [{"start": f"0x{a:08X}"} for a in SECTIONS]}]
        path = Path(args[args.index("--symbols") + 1])
        entries = [e for e in read_symbols(path) if e.kind == "function"]
        starts = {e.address for e in entries}
        asked = [int(a, 16) for a in args if a.startswith("0x")]
        if command == "func":
            return [self.func(a) for a in asked]
        if command == "refs":
            types = [(a, [self.refs[a]] if a in self.refs else []) for a in asked]
            return [
                {
                    "at": f"0x{a:08X}",
                    "refs": [{"type": t, "number": t == NUMBER} for t in found],
                }
                for a, found in types
            ]
        if command == "dis":
            return [self.dis(a, int(args[args.index("--len") + 1])) for a in asked]
        if "--gaps" in args:
            return [
                {"start": f"0x{STRAY:08X}", "end": f"0x{a - 1:08X}"}
                for a in starts
                if self.stray and a > STRAY and a not in {e.address for e in ROWS}
            ]
        if command == "check":
            found = [
                {"address": f"0x{a:08X}", "kind": kind, "why": "because"}
                for a, (kind, cause) in self.wrong.items()
                if a in starts and cause in starts
            ]
            size = {"address": "0x00011030", "kind": "size", "why": "no size yet"}
            return [{"findings": len(found) + 1}, *found, size]
        rows = []
        for e in entries:
            size, target = e.size, None
            if path != self.symbols:
                size, target = self.bodies.get(e.address, (size, None))
            if size is not None:
                rows.append(
                    {
                        "address": f"0x{e.address:08X}",
                        "size": size,
                        "thunk": target is not None,
                        "target": target and f"0x{target:08X}",
                    }
                )
        return rows


ROWS = [
    Entry(0x11000, "function", 64, "UpdateHud", "string", "string:0x002EF6D8"),
    Entry(0x11010, "data", 0, "RtlUnwind_00011010", "sdk", "xbe-loader"),
    Entry(0x11080, "function", 8, "FUN_00011080", "auto", ""),
]
STRAY = 0x11101
SECTIONS = [0x11000, 0x11200]
NUMBER = "DATA by a plain number"


def create(tmp_path, monkeypatch, wanted, wrong=None, bodies=None, **answers):
    symbols = tmp_path / "symbols.txt"
    write_symbols(symbols, ROWS)
    fake = Hemo(symbols, wrong, bodies, **answers)
    monkeypatch.setattr(hemo, "rows", fake)
    monkeypatch.setattr(gaps, "TRIAL", tmp_path / "trial.txt")
    monkeypatch.setattr(gaps, "REJECTED", tmp_path / "rejected.txt")
    listed = tmp_path / "list.txt"
    listed.write_text("".join(f"{a:08X}\n" for a in wanted))
    code = main(["create", "--symbols", str(symbols), "--list", str(listed)])
    assert not (tmp_path / "trial.txt").exists()
    return code, read_symbols(symbols)


def test_create_adds_a_row_and_takes_the_sizes_from_hemo(tmp_path, monkeypatch, capsys):
    bodies = {0x11030: (12, None), 0x11000: (48, None)}
    code, rows = create(tmp_path, monkeypatch, [0x11030, 0x11080], bodies=bodies)
    assert code == 0
    # The function around the new one is shorter now and keeps its name, and the data
    # row and the start that was there already stay as they are.
    assert rows == [
        Entry(0x11000, "function", 48, "UpdateHud", "string", "string:0x002EF6D8"),
        ROWS[1],
        Entry(0x11030, "function", 12, "FUN_00011030", "auto", ""),
        ROWS[2],
    ]
    out = capsys.readouterr().out
    assert "functions created 1, rejected 0" in out
    assert "0x00011000 UpdateHud has 48 bytes now" in out


def test_create_rejects_a_wrong_start_with_the_reason(tmp_path, monkeypatch, capsys):
    wrong = {0x11031: ("inside-instruction", 0x11000)}
    code, rows = create(tmp_path, monkeypatch, [0x11031], wrong)
    assert (code, rows) == (0, ROWS)
    assert (tmp_path / "rejected.txt").read_text() == (
        "00011031 inside-instruction: because\n"
    )
    assert "functions created 0, rejected 1\n  inside-instruction 1" in (
        capsys.readouterr().out
    )


def test_create_keeps_a_start_that_only_a_wrong_start_runs_into(tmp_path, monkeypatch):
    wrong = {
        0x11031: ("inside-instruction", 0x11000),
        0x11040: ("falls-into", 0x11031),
        0x11050: ("falls-into", 0x11040),
    }
    _, rows = create(tmp_path, monkeypatch, [0x11031, 0x11040, 0x11050], wrong)
    assert {e.address for e in rows} - {e.address for e in ROWS} == {0x11040}


def test_create_rejects_a_place_that_a_function_jumps_to(tmp_path, monkeypatch):
    inside, refs = {0x11030: 0x11000}, {0x11030: "UNCONDITIONAL_JUMP"}
    bodies = {0x11030: (3, None)}
    code, rows = create(
        tmp_path, monkeypatch, [0x11030], bodies=bodies, inside=inside, refs=refs
    )
    assert (code, rows) == (0, ROWS)
    assert (tmp_path / "rejected.txt").read_text() == (
        "00011030 inside-function: in Owner at 0x00011000\n"
    )


def test_create_keeps_a_start_that_is_jumped_to_and_called(tmp_path, monkeypatch):
    inside, refs = {0x11030: 0x11000}, {0x11030: "UNCONDITIONAL_CALL"}
    bodies = {0x11030: (3, None), 0x11000: (61, None)}
    _, rows = create(
        tmp_path, monkeypatch, [0x11030], bodies=bodies, inside=inside, refs=refs
    )
    assert [(e.address, e.size) for e in rows if e.address in bodies] == [
        (0x11000, 61),
        (0x11030, 3),
    ]


MULSS, PUSH, RET, PAD = (4, "MULSS XMM1,XMM4"), (5, "PUSH 0x1"), (1, "RET"), (1, "INT3")


@pytest.mark.parametrize(
    ("stray", "refs", "rejected"),
    [
        ({0x1110C: MULSS}, {}, "falls-into: 0x0001110C MULSS XMM1,XMM4"),
        ({0x1110D: PUSH}, {}, "inside-instruction: 0x0001110D PUSH 0x1"),
        ({0x1110C: MULSS}, {0x11110: "DATA"}, None),
        (
            {0x1110C: MULSS},
            {0x11110: NUMBER},
            "falls-into: 0x0001110C MULSS XMM1,XMM4",
        ),
        ({0x1110E: RET, 0x1110F: PAD}, {}, None),
        ({0x1110F: RET}, {}, None),
    ],
)
def test_create_reads_the_code_of_no_function_before_a_start(
    tmp_path, monkeypatch, stray, refs, rejected
):
    # The code begins with bytes that are no instruction, and goes on in the start.
    stray = {**stray, 0x11110: MULSS, 0x11112: MULSS}
    bodies = {0x11110: (12, None)}
    _, rows = create(
        tmp_path, monkeypatch, [0x11110], bodies=bodies, stray=stray, refs=refs
    )
    assert (0x11110 in {e.address for e in rows}) == (rejected is None)
    assert (tmp_path / "rejected.txt").read_text() == (
        f"00011110 {rejected}\n" if rejected else ""
    )


def test_create_does_not_look_before_the_section_of_a_start(tmp_path, monkeypatch):
    stray = {0x111FC: MULSS, 0x11200: MULSS}
    bodies = {0x11200: (12, None)}
    _, rows = create(tmp_path, monkeypatch, [0x11200], bodies=bodies, stray=stray)
    assert (tmp_path / "rejected.txt").read_text() == ""
    assert 0x11200 in {e.address for e in rows}


@needs_hemo_and_game
def test_create_on_the_real_names_rejects_every_wrong_candidate(tmp_path, monkeypatch):
    monkeypatch.delenv("HEMO_FACTS", raising=False)
    monkeypatch.chdir(ROOT)
    symbols, listed = Path("config/symbols.txt"), tmp_path / "candidates.txt"
    assert main(["candidates", "--out", str(listed)]) == 0
    jump_target_in_fun_0006f148, first_byte_of_text = 0x0006F16C, 0x00011000
    wanted = [int(a, 16) for a in listed.read_text().split()]
    wanted += [jump_target_in_fun_0006f148, first_byte_of_text]
    rows, rejected = gaps.create(symbols, wanted, tmp_path / "trial.txt")
    kinds = {address: kind for address, kind, _ in rejected}
    assert first_byte_of_text in {e.address for e in rows}
    assert kinds.pop(0x000C3BF0) == "falls-into"
    assert kinds.pop(0x001C5D50) == "inside-instruction"
    assert set(kinds.values()) == {"inside-function"}
    assert {jump_target_in_fun_0006f148, 0x0015D6D0, 0x0021E320} <= kinds.keys()
    # No row of today changes, so no function got shorter.
    assert set(read_symbols(symbols)) <= set(rows)


@needs_hemo_and_game
def test_create_rejects_a_start_inside_an_instruction_that_only_it_leads_to(
    tmp_path, monkeypatch
):
    # 0x00223DE0 is in the JNZ at 0x00223DDD of FUN_002237f2, and jumps back before it.
    monkeypatch.delenv("HEMO_FACTS", raising=False)
    monkeypatch.chdir(ROOT)
    symbols = tmp_path / "symbols.txt"
    entries = read_symbols(Path("config/symbols.txt"))
    write_symbols(symbols, [e for e in entries if e.address != 0x002237F2])
    _, rejected = gaps.create(symbols, [0x00223DE0], tmp_path / "trial.txt")
    kinds = [(address, kind) for address, kind, _ in rejected]
    assert kinds == [(0x00223DE0, "inside-instruction")]


def test_create_names_a_thunk_after_its_target(tmp_path, monkeypatch):
    bodies = {a: (5, 0x11080) for a in (0x11030, 0x11040)}
    _, rows = create(tmp_path, monkeypatch, [0x11030, 0x11040], bodies=bodies)
    assert [e.name for e in rows if e.address in bodies] == [
        "thunk_FUN_00011080_00011030",
        "thunk_FUN_00011080_00011040",
    ]


def test_create_names_a_thunk_after_the_last_target_of_its_chain(tmp_path, monkeypatch):
    bodies = {0x11030: (5, 0x11040), 0x11040: (5, 0x11080)}
    _, rows = create(tmp_path, monkeypatch, [0x11030, 0x11040], bodies=bodies)
    assert {e.name for e in rows if e.address in bodies} == {
        "thunk_FUN_00011080_00011030",
        "thunk_FUN_00011080_00011040",
    }


def test_create_gives_a_thunk_of_an_import_the_name_that_relink_looks_for(
    tmp_path, monkeypatch
):
    bodies = {0x11030: (6, 0x11010)}
    _, rows = create(tmp_path, monkeypatch, [0x11030], bodies=bodies)
    assert rows[2] == Entry(
        0x11030, "function", 6, "thunk_RtlUnwind", "sdk", "xbe-loader"
    )


def test_create_changes_nothing_when_hemo_does_not_know_the_function(
    tmp_path, monkeypatch, capsys
):
    bodies = {0x11030: (None, None)}
    code, rows = create(tmp_path, monkeypatch, [0x11030], bodies=bodies)
    assert (code, rows) == (1, ROWS)
    assert "Unset HEMO_FACTS" in capsys.readouterr().err


@pytest.mark.parametrize("address", [0x11000, 0x11080])
def test_create_leaves_a_function_that_is_there_already(tmp_path, monkeypatch, address):
    assert create(tmp_path, monkeypatch, [address]) == (0, ROWS)
