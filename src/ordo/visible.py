"""Showing characters that do not show themselves.

A file name may hold any byte but `/` and NUL, and a document or a model may
write any character.  Some of them are not drawn but obeyed: they move the
cursor, change a colour, or reverse the order of what comes after.  Text with
one of these does not look like what it is, so it is shown spelled out, as
`\\x1b` or `\\u202e`.

This is about what is shown and nothing else.  Names on disk, the journal and
destinations keep the characters they have.  Accents, emoji, and the letters and
marks of right-to-left languages are not touched.

The spelling is not reversible: a name that has a backslash and `x1b` in it as
ordinary characters looks the same.  Output for another program uses
`visible_json`, which loses nothing.
"""

from __future__ import annotations

__all__ = ["decodable", "one_line", "printable", "visible_json"]

#: Bytes of a file name that are not valid UTF-8, as Python carries them, and
#: how they are shown.
_UNDECODABLE = {0xDC00 + byte: f"\\x{byte:02x}" for byte in range(0x80, 0x100)}

#: C0, DEL and C1.
_CONTROLS = (*range(0x20), *range(0x7F, 0xA0))

#: The embeddings, overrides and isolates, which change the direction of the
#: text that follows them.  Not the marks U+200E, U+200F and U+061C, which
#: ordinary Arabic and Hebrew use and which only act on their neighbours.
_DIRECTIONS = (*range(0x202A, 0x202F), *range(0x2066, 0x206A))

_IN_ONE_LINE = {
    **_UNDECODABLE,
    **{code: f"\\x{code:02x}" for code in _CONTROLS},
    **{code: f"\\u{code:04x}" for code in _DIRECTIONS},
    ord("\t"): "\\t",
    ord("\n"): "\\n",
    ord("\r"): "\\r",
}
_IN_TEXT = {code: shown for code, shown in _IN_ONE_LINE.items() if chr(code) not in "\t\n"}

#: `json.dumps` spells C0 itself, whatever `ensure_ascii` says.
_IN_JSON = {code: f"\\u{code:04x}" for code in (*range(0x7F, 0xA0), *_DIRECTIONS)}


def decodable(text: str) -> str:
    """Show the bytes of a name that are not valid UTF-8 as `\\xe9`.

    Printing them as they are raises `UnicodeEncodeError`.
    """
    return text.translate(_UNDECODABLE)


def printable(text: str) -> str:
    """Spell out what a terminal would obey, keeping line breaks and tabs."""
    return text.translate(_IN_TEXT)


def one_line(text: str) -> str:
    """`printable`, for what has to stay in its line: a name, a path, a message.

    A line break in a name would otherwise start a line of the screen, and that
    line could say anything.
    """
    return text.translate(_IN_ONE_LINE)


def visible_json(document: str) -> str:
    """The same JSON document, with those characters as `\\uXXXX`.

    It takes the output of `json.dumps`, where they can only be inside a string.
    Whoever parses it gets the same values.
    """
    return document.translate(_IN_JSON)
