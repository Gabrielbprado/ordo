"""Rendering a commented `config.toml`.

Written by hand rather than serialized from the model, because the comments
are the point: this file is the main place a user learns what ordo can do, and
a round-tripped TOML dump would explain nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

__all__ = ["render_config"]


def _quote(path: Path, home: Path) -> str:
    try:
        return f'"~/{path.relative_to(home)}"'
    except ValueError:
        return f'"{path}"'


def render_config(
    *,
    home: Path,
    watch_paths: Sequence[Path],
    triage: Path,
    categories: Sequence[tuple[str, str, Path, str]],
    rules: Sequence[tuple[str, str, Sequence[str]]],
    mode: str = "shadow",
) -> str:
    """Return a fully commented configuration file."""
    lines = [
        "# ordo configuration.",
        "# Every key is documented at:",
        "# https://github.com/Gabrielbprado/ordo/blob/main/CONFIG.md",
        "",
        "version = 1",
        "",
        "# shadow   — only record what it would do. Nothing moves. (the default at first)",
        "# assisted — queue the move and wait for you to approve it in `ordo review`.",
        "# auto     — move on its own; anything below the confidence threshold goes to triage.",
        "#",
        "#",
        "# A move you reject in assisted mode is remembered: ordo stops proposing it",
        "# until the file, or where it would go, changes.",
        "#",
        "# Start in shadow. Run `ordo history` for a few days, and only change this",
        "# once the decisions ordo recorded are the ones you would have made — then",
        "# try assisted before auto.",
        f'mode = "{mode}"',
        "",
        "# Where everything ordo is unsure about goes. On doubt, it lands here.",
        "[triage]",
        f"destination = {_quote(triage, home)}",
        "",
    ]

    for path in watch_paths:
        lines += [
            "# A watched folder. You can declare several, each with its own limits.",
            "[[watch]]",
            f"path = {_quote(path, home)}",
            "",
            "# How many seconds a file's size and timestamp must stay unchanged",
            "# before ordo treats the download as finished. Nothing reads this yet:",
            "# it describes the daemon, which arrives in phase 5. Until then an",
            "# unfinished download is recognised by its name — `.part`, `.crdownload`",
            "# and the rest of `ignore_globs` — rather than by settling down.",
            "stable_seconds = 5",
            "",
            "# Files larger than this are left alone.",
            "max_file_size_mb = 2048",
            "",
        ]

    lines += [
        "# Categories are the closed set of destinations. The classifier picks one of",
        "# these and nothing else — it cannot invent a path.",
        "# These folders are created by `ordo init` and `ordo doctor`, never at runtime.",
        "",
    ]
    for slug, label, destination, description in categories:
        lines += [
            "[[categories]]",
            f'slug = "{slug}"',
            f'label = "{label}"',
            f"destination = {_quote(destination, home)}",
            f'description = "{description}"',
            "",
        ]

    if rules:
        lines += [
            "# Deterministic rules: the cheapest layer of the cascade. Whatever a rule",
            "# settles, ordo never has to open the file for. They are evaluated in the",
            "# order they appear, and the first one that matches decides. When none",
            "# does, ordo reads the document and files it if its words settle it.",
            "",
        ]
        for name, category, extensions in rules:
            listed = ", ".join(f'"{ext}"' for ext in extensions)
            lines += [
                "[[rules]]",
                f'name = "{name}"',
                f'category = "{category}"',
                f"extensions = [{listed}]",
                "",
            ]

    lines += [
        "# How the final filename is composed. The classifier fills the fields in;",
        "# this template decides the shape. Fields: {date} {category} {slug} {ext}",
        "# {original}",
        "[naming]",
        "rename = true",
        'template = "{date}__{category}__{slug}{ext}"',
        'date_format = "%Y-%m-%d"',
        "",
        "# What ordo may read out of a file in order to classify it, and the",
        "# ceilings it reads under. These are not performance knobs: each one",
        "# bounds what a malformed or hostile file is able to cost.",
        "[extract]",
        "",
        "# Files larger than this are never opened for extraction.",
        "max_input_size_mb = 64",
        "",
        "# Wall-clock budget for reading one file, shared across every attempt.",
        "timeout_seconds = 10",
        "",
        "# The excerpt ceiling, and the number that matters most here. ordo never",
        "# sends a file anywhere, only up to this many characters of text pulled",
        "# out of one. Raising it raises how much of your document a classifier",
        "# would be able to see.",
        "max_chars = 4000",
        "",
        "# How many pages of a PDF are read. The first two carry the letterhead,",
        "# the date and the subject, which is what a classification turns on.",
        "pdf_max_pages = 2",
        "",
        "# GPS coordinates in a photo are left out by default. They are the most",
        "# identifying thing an image carries, and the excerpt is exactly what",
        "# would be sent to a remote provider if you ever configure one.",
        "image_include_gps = false",
        "",
        "# Extractors installed by other packages through the `ordo.extractors`",
        "# entry point are found but not loaded. Loading one runs its code inside",
        "# ordo, with your permissions and outside every sandbox here, so it stays",
        "# off until you say otherwise. `ordo doctor` lists what is installed.",
        "allow_plugins = false",
        "",
        "# Asking a local model where a file belongs, when neither a rule nor the",
        "# words in the document settled it.",
        "#",
        "# Off by default. ordo already files the common documents by the words",
        "# in them, on this machine and with nothing installed; a model gets only",
        "# what those words did not settle, and with this off that goes to",
        "# triage. Turning it on needs Ollama running and the model pulled.",
        "[classify]",
        "",
        "enabled = false",
        "",
        "# 'local' reaches Ollama on this machine and sends nothing anywhere.",
        "# 'remote' reaches an OpenAI-compatible API, and only works once you",
        "# have run `ordo consent` — and always redacts. Set the host to the",
        "# API you mean to use if you switch.",
        'provider = "local"',
        'model = "qwen2.5:7b"',
        'host = "http://127.0.0.1:11434"',
        "",
        "# The NAME of the environment variable holding the API key for a",
        "# remote provider — never the key itself. This file is written with",
        "# your ordinary umask and is what people paste into bug reports.",
        'api_key_env = "ORDO_API_KEY"',
        "",
        "# The first call after a boot loads several gigabytes of weights and",
        "# takes most of a minute; later ones are well under a second.",
        "timeout_seconds = 120",
        "",
        "# Below this, the model is treated as saying 'I do not know' and the",
        "# file goes to triage. This applies in every mode, including auto.",
        "confidence_threshold = 0.6",
        "",
        "# Remember answers, so the same content is never paid for twice. The",
        "# memory is discarded automatically when you change your categories or",
        "# ordo changes the question it asks.",
        "cache = true",
        "",
        "# Answer by resemblance to what you already filed, before asking the",
        "# model.  It embeds the excerpt with a local embedding model and looks",
        "# at the documents most like it; if they agree and are close enough, it",
        "# answers, and if not it stays quiet and the model is asked as usual.",
        "#",
        "# What it learns from is what you LET STAND: moves that were applied and",
        "# not undone or rejected.  So it is worth nothing on a fresh install and",
        "# gets better every time you work the queue in `ordo review`.",
        "#",
        "# Always local.  There is deliberately no remote embedder: a vector is a",
        "# lossy picture of your document, so sending one would need the same",
        "# consent a classification needs.",
        "neighbours = false",
        'embedding_model = "bge-m3"',
        "neighbour_count = 5",
        "neighbour_threshold = 0.75",
        "neighbour_agreement = 0.6",
        "",
        "# What is stripped before a model sees anything, and what ordo keeps.",
        "#",
        "# A remote provider ALWAYS redacts — CPF, CNPJ, cards, phones, e-mail,",
        "# PIX keys and API tokens become typed placeholders like [CPF]. There",
        "# is no key here that turns that off, and no way to disable one",
        "# detector. Run `ordo extract --redact <file>` to see exactly what",
        "# would leave the machine.",
        "[privacy]",
        "",
        "# The local model runs here and sends nothing anywhere, so its excerpt",
        "# is not redacted by default — placeholders cost the classifier signal.",
        "# Set this to true if you would rather the rule be the same either way.",
        "redact_local = false",
        "",
        "# The model's own sentence about what the document is, kept so that",
        "# `ordo explain` can show you why a file went where it went. It is the",
        "# most revealing text ordo stores; set false to keep none of it.",
        "keep_reasoning = true",
        "",
        "# ordo never really deletes: every removal goes to the system trash.",
        "[safety]",
        "",
        "# What to do with the source when the destination already holds an",
        "# identical file.",
        'duplicate_disposal = "trash"',
        "",
        "# What to do with the source after a copy across different devices that has",
        '# already been verified by hash. "trash" keeps a second copy in the trash.',
        'cross_fs_source_disposal = "unlink"',
        "",
        "[journal]",
        "",
        "# How many days of operation history to keep before purging. Only",
        "# finished operations are purged; one still in flight describes a file",
        "# whose fate is unresolved, and one waiting for your approval is a",
        "# question you have not answered. A rejection is finished, so it does",
        "# expire — after this many days ordo will ask about that file again.",
        "# `ordo purge` does it on demand too.",
        "retention_days = 180",
        "",
        "# Whether that happens on its own. There is no daemon yet, so it is",
        "# applied by the commands that already write — run, scan and doctor.",
        "enforce_retention = true",
        "",
    ]

    return "\n".join(lines)
