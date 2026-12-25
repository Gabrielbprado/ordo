"""Warnings about program names that look like documents, such as `nota.pdf.exe`."""

from __future__ import annotations

__all__ = ["disguise_warning"]

#: Extensions that run as a program or script on a common desktop.
_PROGRAMS = frozenset(
    {
        "appimage",
        "bat",
        "bash",
        "cmd",
        "com",
        "cpl",
        "desktop",
        "exe",
        "hta",
        "jar",
        "lnk",
        "msc",
        "msi",
        "msp",
        "pif",
        "ps1",
        "psm1",
        "reg",
        "scr",
        "sh",
        "vbe",
        "vbs",
        "wsf",
        "wsh",
        "zsh",
    }
)

#: Extensions that only store or show content, with the words the warning uses.
_DOCUMENTS = {
    "pdf": "a PDF",
    **dict.fromkeys(
        ("doc", "docx", "epub", "md", "mobi", "odt", "rtf", "tex", "txt"), "a document"
    ),
    **dict.fromkeys(("csv", "ods", "xls", "xlsx"), "a spreadsheet"),
    **dict.fromkeys(("odp", "ppt", "pptx"), "a presentation"),
    **dict.fromkeys(
        ("bmp", "gif", "heic", "ico", "jpeg", "jpg", "png", "psd", "svg", "tif", "tiff", "webp"),
        "an image",
    ),
    **dict.fromkeys(
        ("aac", "flac", "m4a", "mid", "midi", "mp3", "oga", "ogg", "opus", "wav", "wma"),
        "an audio file",
    ),
    **dict.fromkeys(
        ("3gp", "avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "webm", "wmv"),
        "a video",
    ),
    **dict.fromkeys(
        ("7z", "bz2", "cab", "gz", "iso", "rar", "tar", "tgz", "xz", "zip"), "an archive"
    ),
}


def _split_extension(text: str) -> tuple[str, str] | None:
    """Split `text` at its last dot, ignoring a leading dot as part of a hidden name."""
    dot = text.rfind(".")
    if dot <= 0 or dot == len(text) - 1:
        return None
    return text[:dot], text[dot + 1 :]


def disguise_warning(name: str) -> str | None:
    """Return the warning line for a program whose name looks like a document.

    Only the name is read: no file access and no network. The last extension
    must be one that runs, and the extension before it must be a common
    document, image, audio, video or archive extension. Letter case and spaces
    before the last extension do not hide it. Ordinary names such as
    `setup-1.2.exe`, `app.v2.AppImage`, `backup.tar.gz` and `install.sh` return
    None.
    """
    trimmed = name.rstrip(" ")
    last = _split_extension(trimmed)
    if last is None:
        return None
    stem, extension = last
    if extension.lower() not in _PROGRAMS:
        return None
    previous = _split_extension(stem.rstrip(" "))
    if previous is None:
        return None
    kind = _DOCUMENTS.get(previous[1].lower())
    if kind is None:
        return None
    return f"{trimmed} is a program, although its name looks like {kind}."
