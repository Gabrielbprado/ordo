"""Unit tests for decoding, cleaning and cutting extracted text.

Two guarantees carry weight here.  Whatever comes out of `normalize_text` must
render the way it reads — no bidirectional overrides, no escape sequences, no
zero-width splitting.  And `truncate_text` must respect its ceiling exactly,
because that ceiling is the whole of the promise that ordo sends an excerpt of
a document rather than the document.
"""

from __future__ import annotations

import time
import unicodedata
from collections.abc import Callable

import pytest

from ordo.extract.text import clean_text, decode_text, normalize_text, strip_tags, truncate_text

#: Characters that must never survive normalization, with the attack each one
#: enables.  Written as escapes so this file stays readable.
DANGEROUS: list[tuple[str, str]] = [
    ("\u202e", "right-to-left override: renders text backwards"),
    ("\u202d", "left-to-right override"),
    ("\u2066", "left-to-right isolate"),
    ("\u2069", "pop directional isolate"),
    ("\u200e", "left-to-right mark"),
    ("\u200f", "right-to-left mark"),
    ("\u200b", "zero width space: splits a word past a filter"),
    ("\u2060", "word joiner"),
    ("\ufeff", "byte order mark stranded mid-text"),
    ("\x1b", "escape: opens a terminal control sequence"),
    ("\x00", "NUL"),
    ("\x07", "bell"),
    ("\x9b", "C1 control sequence introducer"),
    ("\u034f", "combining grapheme joiner: a mark nobody sees"),
    ("\ufe0f", "variation selector, a mark as well"),
    ("\u3164", "Hangul filler: a letter that is blank"),
    ("\u115f", "Hangul initial filler"),
]

#: Every range Unicode 18 lists as `Default_Ignorable_Code_Point`, written out
#: here a second time so that a slip in the module's own list shows.
DEFAULT_IGNORABLE = (
    "00AD 034F 061C 115F..1160 17B4..17B5 180B..180F 200B..200F 202A..202E 2060..206F 3164 "
    "FE00..FE0F FEFF FFA0 FFF0..FFF8 1BCA0..1BCA3 1D173..1D17A E0000..E0FFF"
)


class TestDecoding:
    def test_plain_utf8(self) -> None:
        assert decode_text(b"nota fiscal\n") == ("nota fiscal\n", "utf-8")

    def test_utf8_with_a_byte_order_mark(self) -> None:
        text, encoding = decode_text("\ufeffrelat\u00f3rio".encode())
        assert encoding == "utf-8-sig"
        assert text == "relatório"

    @pytest.mark.parametrize(
        ("codec", "expected"),
        [("utf-16-le", "utf-16-le"), ("utf-16-be", "utf-16-be")],
    )
    def test_utf16_with_a_byte_order_mark(self, codec: str, expected: str) -> None:
        raw = "relatório".encode(codec if codec == "utf-16-le" else "utf-16-be")
        marker = b"\xff\xfe" if codec == "utf-16-le" else b"\xfe\xff"
        text, encoding = decode_text(marker + raw)
        assert encoding == expected
        assert text == "relatório"

    def test_cp1252_falls_through_to_cp1252(self) -> None:
        """An accent every few words is a different encoding, not corruption."""
        original = "relatório anual, com anotações e observações. " * 10
        text, encoding = decode_text(original.encode("cp1252"))
        assert encoding == "cp1252"
        assert text == original
        assert "�" not in text

    def test_undecodable_bytes_land_on_the_latin1_floor(self) -> None:
        """Latin-1 cannot fail, so the ladder always terminates."""
        text, encoding = decode_text(bytes(range(0x80, 0x100)) * 2)
        assert encoding in {"cp1252", "latin-1"}
        assert len(text) > 0

    def test_a_multibyte_sequence_cut_by_the_read_boundary_loses_no_character(self) -> None:
        raw = ("á" * 100).encode()[:-1]
        text, encoding = decode_text(raw)
        assert encoding == "utf-8"
        assert "�" not in text
        assert text == "á" * 99

    def test_a_few_bad_bytes_in_a_long_document_are_tolerated_as_utf8(self) -> None:
        """One bad byte in a whole document is damage, not another encoding."""
        clean = "uma nota fiscal perfeitamente legível, com acentuação. " * 10
        raw = clean.encode()
        corrupted = raw[:200] + b"\xff" + raw[200:]
        text, encoding = decode_text(corrupted)
        assert encoding == "utf-8"
        assert text.count("�") == 1
        assert "acentuação" in text

    def test_a_short_buffer_never_reaches_the_tolerance(self) -> None:
        """One bad byte in one line is over any ratio, so the ladder goes on."""
        text, encoding = decode_text(b"linha curta\xff aqui")
        assert encoding == "cp1252"
        assert "�" not in text

    def test_empty_input(self) -> None:
        assert decode_text(b"") == ("", "utf-8")


class TestNormalizing:
    @pytest.mark.parametrize(("char", "why"), DANGEROUS, ids=[w for _, w in DANGEROUS])
    def test_removes_what_renders_unlike_it_reads(self, char: str, why: str) -> None:
        assert char not in normalize_text(f"antes{char}depois"), why

    def test_removes_every_character_unicode_calls_ignorable(self) -> None:
        for listed in DEFAULT_IGNORABLE.split():
            first, _, last = listed.partition("..")
            for code in range(int(first, 16), int(last or first, 16) + 1):
                assert normalize_text(f"a{chr(code)}b") == "ab", hex(code)

    def test_what_is_next_to_an_ignorable_range_stays(self) -> None:
        """Letters and marks a reader does see, one step outside the list."""
        for char in "\u034e\u0350\u115e\u1161\u17b3\u17b6\u3163\u3165\ufdff\ufe10\uff9f":
            assert char in normalize_text(f"a {char} b"), hex(ord(char))

    def test_keeps_tabs_and_newlines(self) -> None:
        assert normalize_text("a\tb\nc") == "a\tb\nc"

    def test_translates_every_kind_of_line_break(self) -> None:
        assert normalize_text("a\r\nb\rc\u2028d\u2029e\x0bf\x0cg") == "a\nb\nc\nd\ne\nf\ng"

    def test_collapses_horizontal_runs_and_blank_lines(self) -> None:
        assert normalize_text("a     b\n\n\n\n\nc") == "a b\n\nc"

    def test_strips_trailing_whitespace_per_line(self) -> None:
        assert normalize_text("a   \nb\t\t\n") == "a\nb"

    def test_normalizes_to_composed_form(self) -> None:
        """`o` followed by a combining acute is one character, not two."""
        decomposed = "relato\u0301rio"
        assert len(decomposed) == 10
        result = normalize_text(decomposed)
        assert result == "relat\u00f3rio"
        assert len(result) == 9
        assert result == unicodedata.normalize("NFC", result)

    @pytest.mark.parametrize(("char", "why"), DANGEROUS, ids=[w for _, w in DANGEROUS])
    def test_composes_an_accent_the_removed_character_kept_apart(self, char: str, why: str) -> None:
        assert normalize_text(f"relato{char}\u0301rio") == "relat\u00f3rio", why

    @pytest.mark.parametrize("marks", ["\u0301\u0316", "\u0f73\u0327", "\u0344\u2500\u0316"])
    def test_a_long_run_of_accents_composes_as_a_short_one_does(self, marks: str) -> None:
        text = f"nota e{marks * 40}a\u0301"
        assert normalize_text(text) == unicodedata.normalize("NFC", text)

    def test_is_idempotent(self) -> None:
        messy = "  a\u202eb\r\n\r\n\r\nc   d\t\u200b\n\n\n\ne  "
        once = normalize_text(messy)
        assert normalize_text(once) == once

    def test_a_terminal_escape_sequence_loses_its_escape(self) -> None:
        assert normalize_text("\x1b[31mvermelho\x1b[0m") == "[31mvermelho[0m"


class TestSeams:
    def test_they_say_where_something_was_deleted(self) -> None:
        assert clean_text("nota\u200b123\u3164\ufe0f456") == ("nota123456", (4, 7))

    def test_a_clean_text_has_none(self) -> None:
        assert clean_text("nota 123\n456") == ("nota 123\n456", ())

    def test_they_count_in_the_cleaned_text(self) -> None:
        """Whitespace that collapses and accents that meet their letter move them."""
        assert clean_text("  a   relato\u0301rio\u200b7") == ("a relatório7", (11,))

    def test_none_is_kept_where_it_would_get_in_the_way(self) -> None:
        assert clean_text("a \u200b b\u200b\u0301 ") == ("a b\u0301", ())


class TestStrippingTags:
    def test_paragraph_ends_become_newlines(self) -> None:
        assert strip_tags("<w:p><w:r><w:t>um</w:t></w:r></w:p><w:p>dois</w:p>").split() == [
            "um",
            "dois",
        ]

    def test_opendocument_paragraphs(self) -> None:
        assert strip_tags("<text:p>um</text:p><text:h>dois</text:h>").split() == ["um", "dois"]

    def test_tabs_are_preserved_as_tabs(self) -> None:
        assert "\t" in strip_tags("a<w:tab/>b")

    def test_resolves_the_predefined_entities(self) -> None:
        assert strip_tags("<p>a &amp; b &lt;c&gt; &quot;d&quot; &apos;e&apos;</p>") == (
            "a & b <c> \"d\" 'e'\n"
        )

    def test_resolves_numeric_references(self) -> None:
        assert strip_tags("caf&#233; e &#x1F600;") == "café e 😀"

    def test_drops_references_outside_unicode(self) -> None:
        assert strip_tags("a&#99999999;b") == "a&#99999999;b"
        assert strip_tags("a&#x110000;b") == "ab"

    def test_drops_surrogate_references(self) -> None:
        assert strip_tags("a&#xD800;b") == "ab"

    def test_leaves_an_unknown_entity_alone(self) -> None:
        """Nothing the document itself declares is ever honoured."""
        assert "&segredo;" in strip_tags("<p>&segredo;</p>")

    def test_removes_comments_and_declarations(self) -> None:
        markup = '<!DOCTYPE x [<!ENTITY e "algo">]><!-- oculto --><p>visivel</p>'
        result = strip_tags(markup)
        assert "oculto" not in result
        assert "ENTITY" not in result
        assert "visivel" in result

    def test_drops_script_and_style_bodies(self) -> None:
        markup = "<style>p{color:red}</style><p>oi</p><script>alert(1)</script>"
        result = strip_tags(markup)
        assert "color" not in result
        assert "alert" not in result
        assert "oi" in result

    def test_an_unclosed_bracket_terminates_and_keeps_the_text(self) -> None:
        """`[^>]*` is linear, so a buffer with no `>` costs one scan and no more.

        An unterminated `<` is not a tag, so the text after it is prose that
        happens to follow a stray bracket, and dropping it would lose content.
        """
        result = strip_tags("texto <" + "a" * 100_000)
        assert result.startswith("texto <")
        assert len(result) == len("texto <") + 100_000

    def test_markup_with_no_tags_is_returned_as_is(self) -> None:
        assert strip_tags("sem marcacao") == "sem marcacao"

    @pytest.mark.parametrize(
        ("markup", "text"),
        [
            ("a<f>b<script>c</SCRIPT >d", "ab d"),
            ("a<f b<f c</f>d", "ad"),
            ("a<style>b</f>c<f>d</f>e</style>f", "a f"),
            ("a<style><f>b</f>c", "a c"),
            ("<!--a--><!--b", "<!--b"),
            ("<?a?><?b>c", "c"),
            ("a<w:tab / >b<w:tab  c", "a\tb<w:tab  c"),
        ],
    )
    def test_what_is_never_closed_hides_nothing_else(self, markup: str, text: str) -> None:
        assert strip_tags(markup) == text


#: Four times the text takes about 4 times as long, and about 16 when the time
#: grows with the square of the length.
_TOO_MUCH = 9


def _growth(work: Callable[[str], object], unit: str, end: str) -> float:
    """How many times longer four times the text takes.

    A busy machine only ever makes a measurement too long.  So the two lengths
    take turns, each keeps its shortest time, and a result that is too much is
    measured again, for up to a second, before it counts.  The short one comes
    last and more often: a time too long there would hide what is looked for.
    """

    def spent(text: str) -> float:
        start = time.process_time()
        work(text)
        return time.process_time() - start

    short, long = unit * 3_000 + end, unit * 12_000 + end
    shorts: list[float] = []
    longs: list[float] = []
    while len(longs) < 3 or (
        min(longs) >= _TOO_MUCH * min(shorts) and sum(shorts) + sum(longs) < 1
    ):
        longs.append(spent(long))
        shorts += [spent(short) for _ in range(4)]
    return min(longs) / min(shorts)


class TestTimeGrowsWithTheLength:
    """Four times the text takes four times as long, and not sixteen."""

    @pytest.mark.parametrize("unfinished", [False, True])
    @pytest.mark.parametrize("end", ["", "/>", "</f>"])
    @pytest.mark.parametrize(
        "unit",
        [
            *("<", "<!", "<!--", "<?", "<script", "<style", "<f", "<f>", "<w:tab", "<w:p"),
            "<!--<?<script<style<f<w:tab<w:p<!<",
            "<script><style><f><!--<?",
        ],
    )
    def test_marks_that_are_never_closed(self, unit: str, end: str, unfinished: bool) -> None:
        assert _growth(lambda text: strip_tags(text, unfinished=unfinished), unit, end) < _TOO_MUCH

    @pytest.mark.parametrize("start", ["<w:tab", "<w:p", "<"])
    def test_blanks_inside_a_tag(self, start: str) -> None:
        assert _growth(lambda text: strip_tags(start + text), " ", "") < _TOO_MUCH

    @pytest.mark.parametrize("unit", ["\x01", "\u0600", "\u0301\u0316", "\u0f73"])
    def test_characters_that_are_deleted_or_put_in_order(self, unit: str) -> None:
        assert _growth(clean_text, unit, "a") < _TOO_MUCH


class TestTruncating:
    def test_shorter_than_the_ceiling_is_untouched(self) -> None:
        assert truncate_text("abc", max_chars=10) == ("abc", False)

    def test_exactly_the_ceiling_is_not_marked_truncated(self) -> None:
        assert truncate_text("a" * 10, max_chars=10) == ("a" * 10, False)

    def test_longer_is_cut_and_marked(self) -> None:
        text, truncated = truncate_text("a" * 100, max_chars=10)
        assert truncated
        assert len(text) == 10

    @pytest.mark.parametrize("size", [1, 2, 7, 40, 999, 4000])
    def test_the_ceiling_is_never_exceeded(self, size: int) -> None:
        for text in ("", "a", "palavra " * 900, "\n".join("linha" for _ in range(500))):
            result, _ = truncate_text(text, max_chars=size)
            assert len(result) <= size

    def test_backs_off_to_a_word_boundary(self) -> None:
        """The backing-off window is a share of the ceiling, so it needs one."""
        text, truncated = truncate_text("palavra " * 20, max_chars=100)
        assert truncated
        assert not text.endswith("palav")
        assert text == ("palavra " * 12).strip()

    def test_does_not_back_off_past_the_floor(self) -> None:
        """A single long word is cut rather than thrown away entirely."""
        text, _ = truncate_text("a " + "b" * 100, max_chars=50)
        assert len(text) == 50

    def test_appends_nothing(self) -> None:
        """An ellipsis would be indistinguishable from real content."""
        text, _ = truncate_text("alfa beta gama", max_chars=6)
        assert "…" not in text
        assert "..." not in text

    def test_a_ceiling_of_zero_yields_nothing(self) -> None:
        assert truncate_text("abc", max_chars=0) == ("", True)
        assert truncate_text("", max_chars=0) == ("", False)
