"""What `ordo.visible` spells out, and what it leaves as it is."""

from __future__ import annotations

import io
import json
from collections.abc import Callable

import pytest
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ordo.cli import render
from ordo.visible import one_line, printable, visible_json

C0 = [chr(code) for code in range(0x20)]
DEL_AND_C1 = [chr(code) for code in range(0x7F, 0xA0)]
DIRECTIONS = [chr(code) for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))]

ORDINARY = [
    "Relatório de março.pdf",
    "férias 🏖️ 👩‍👩‍👧 🇧🇷.png",
    "تقرير.pdf",
    "דוח \u200fשנה\u200e 2024.pdf",
    "報告書.txt",
    r"a\b [x] :smile:",
]


@pytest.mark.parametrize("char", [*C0, *DEL_AND_C1, *DIRECTIONS], ids=ascii)
def test_every_one_is_spelled_out_in_a_line(char: str) -> None:
    shown = one_line(f"a{char}b")

    assert shown == {
        "\t": r"a\tb",
        "\n": r"a\nb",
        "\r": r"a\rb",
    }.get(char, f"a\\x{ord(char):02x}b" if ord(char) < 0x100 else f"a\\u{ord(char):04x}b")
    assert printable(f"a{char}b") == (f"a{char}b" if char in "\t\n" else shown)


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_text_is_left_as_it_is(text: str) -> None:
    assert one_line(text) == printable(text) == visible_json(text) == text


def test_a_byte_that_is_not_utf_8() -> None:
    assert one_line("caf\udce9") == printable("caf\udce9") == r"caf\xe9"


def test_json_reads_back_the_same() -> None:
    value = {"".join(C0): "".join([*DEL_AND_C1, *DIRECTIONS, *ORDINARY])}

    document = visible_json(json.dumps(value, ensure_ascii=False))

    assert json.loads(document) == value
    assert not set(document) & {*C0, *DEL_AND_C1, *DIRECTIONS}
    assert "\\u009b" in document
    assert "\\u202e" in document
    assert "Relatório" in document


@pytest.mark.parametrize("colour", [False, True], ids=["plain", "colour"])
def test_a_command_that_takes_no_care_is_covered_too(colour: bool) -> None:
    screen = io.StringIO()
    console = type(render.console)(
        file=screen,
        force_terminal=colour,
        color_system="standard" if colour else None,
        markup=False,
        emoji=False,
        width=100,
    )
    text = "a\x1b[2K\x9b\u202eb"
    table = Table(title=text)
    table.add_column(text)
    table.add_row(text)

    console.print(text)
    console.print(Text(text, style="red"))
    console.print(Panel(text, title=text))
    console.print(table)

    shown = screen.getvalue()
    # Whole, so the columns were measured with what is shown.
    assert Text.from_ansi(shown).plain.count(r"a\x1b[2K\x9b\u202eb") == 7
    assert ("\x1b[31m" in shown) is colour
    assert not {"\x9b", "\u202e"} & set(shown)
    assert "\x1b[2K" not in shown


@pytest.mark.parametrize("say", [render.error, render.warn])
def test_a_message_stays_in_its_line(
    say: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    say("a\nb")

    assert capsys.readouterr().out.endswith(": a\\nb\n")
