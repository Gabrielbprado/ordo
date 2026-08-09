"""Unit tests for the path sanitization and destination-resolution funnel."""

from __future__ import annotations

from pathlib import Path

import pytest

from ordo.errors import ForbiddenZoneError, PathEscapeError, SymlinkError, UnsafeNameError
from ordo.safety.paths import (
    MAX_COMPONENT_BYTES,
    reject_hostile_component,
    resolve_safe_destination,
    sanitize_component,
    sanitize_filename,
)

# Payloads an LLM, a crafted filename, or a confused config could produce.
HOSTILE_COMPONENTS = [
    "",
    ".",
    "..",
    "../etc/passwd",
    "..",
    "/etc/passwd",
    "sub/dir",
    "back\\slash",
    "~/secrets",
    "~",
    "nul\x00byte",
    "bell\x07",
    "newline\nname",
    ".hidden",
    "-rf",
    "CON",
    "com1.txt",
    "x" * (MAX_COMPONENT_BYTES + 1),
    "á" * 200,  # 400 bytes once encoded
]


@pytest.mark.parametrize("raw", HOSTILE_COMPONENTS)
def test_reject_hostile_component_rejects_known_payloads(raw: str) -> None:
    with pytest.raises(UnsafeNameError):
        reject_hostile_component(raw)


@pytest.mark.parametrize("raw", ["nota.pdf", "2026-03-14__nf__hostinger.pdf", "a", "x" * 255])
def test_reject_hostile_component_accepts_reasonable_names(raw: str) -> None:
    assert reject_hostile_component(raw) == raw


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Relatório Final", "relatorio-final"),
        ("Nota Fiscal  #123", "nota-fiscal-123"),
        ("  spaces  ", "spaces"),
        ("UPPER_case", "upper_case"),
        ("a---b", "a-b"),
        ("...dots...", "dots"),
        ("café", "cafe"),
        ("ação-2026", "acao-2026"),
    ],
)
def test_sanitize_component_normalizes(raw: str, expected: str) -> None:
    assert sanitize_component(raw) == expected


@pytest.mark.parametrize("raw", ["", "...", "---", "\x00", "..", "///"])
def test_sanitize_component_raises_when_nothing_survives(raw: str) -> None:
    with pytest.raises(UnsafeNameError):
        sanitize_component(raw)


def test_sanitize_component_truncates_to_byte_budget() -> None:
    result = sanitize_component("a" * 400)
    assert len(result.encode()) == MAX_COMPONENT_BYTES


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Documento Final.PDF", "documento-final.pdf"),
        ("nota fiscal.tar.gz", "nota-fiscal.tar.gz"),
        ("sem-extensao", "sem-extensao"),
        ("Relatório 2026.docx", "relatorio-2026.docx"),
    ],
)
def test_sanitize_filename_keeps_extension(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitize_filename_truncates_stem_not_extension() -> None:
    result = sanitize_filename("a" * 400 + ".pdf")
    assert result.endswith(".pdf")
    assert len(result.encode()) <= MAX_COMPONENT_BYTES


def test_sanitize_filename_rejects_extension_that_does_not_fit() -> None:
    with pytest.raises(UnsafeNameError):
        sanitize_filename("documento.pdf", max_bytes=3)


def test_sanitize_filename_treats_absurd_suffix_as_part_of_the_stem() -> None:
    # A 300-character "extension" is not an extension; folding it into the
    # stem lets the normal truncation budget deal with it.
    result = sanitize_filename("x." + "e" * 300)
    assert "." not in result
    assert len(result.encode()) <= MAX_COMPONENT_BYTES


class TestResolveSafeDestination:
    @pytest.fixture
    def roots(self, tmp_path: Path) -> tuple[Path, list[Path]]:
        root = tmp_path / "documentos"
        root.mkdir()
        return root, [root]

    def test_returns_resolved_path_inside_root(self, roots: tuple[Path, list[Path]]) -> None:
        root, allowed = roots
        result = resolve_safe_destination(
            root=root,
            relative_parts=("financeiro", "notas"),
            filename="nota.pdf",
            allowed_roots=allowed,
        )
        assert result == (root / "financeiro" / "notas" / "nota.pdf").resolve()

    @pytest.mark.parametrize("hostile", ["../escape.pdf", "/etc/passwd", "a/b.pdf", "~/x.pdf"])
    def test_rejects_hostile_filename_before_resolution(
        self, roots: tuple[Path, list[Path]], hostile: str
    ) -> None:
        root, allowed = roots
        with pytest.raises(UnsafeNameError):
            resolve_safe_destination(root=root, filename=hostile, allowed_roots=allowed)

    def test_rejects_hostile_subdirectory(self, roots: tuple[Path, list[Path]]) -> None:
        root, allowed = roots
        with pytest.raises(UnsafeNameError):
            resolve_safe_destination(
                root=root, relative_parts=("..",), filename="x.pdf", allowed_roots=allowed
            )

    def test_rejects_root_outside_allow_list(self, tmp_path: Path) -> None:
        allowed = tmp_path / "documentos"
        allowed.mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        with pytest.raises(PathEscapeError):
            resolve_safe_destination(root=elsewhere, filename="x.pdf", allowed_roots=[allowed])

    def test_symlinked_parent_that_escapes_is_rejected(self, tmp_path: Path) -> None:
        allowed = tmp_path / "documentos"
        allowed.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        (allowed / "escape").symlink_to(outside, target_is_directory=True)

        with pytest.raises(PathEscapeError):
            resolve_safe_destination(
                root=allowed,
                relative_parts=("escape",),
                filename="x.pdf",
                allowed_roots=[allowed],
            )

    def test_symlinked_parent_that_stays_inside_is_allowed(self, tmp_path: Path) -> None:
        allowed = tmp_path / "documentos"
        (allowed / "real").mkdir(parents=True)
        (allowed / "alias").symlink_to(allowed / "real", target_is_directory=True)

        result = resolve_safe_destination(
            root=allowed,
            relative_parts=("alias",),
            filename="x.pdf",
            allowed_roots=[allowed],
        )
        assert result == (allowed / "real" / "x.pdf").resolve()

    def test_final_path_that_is_already_a_symlink_is_rejected(self, tmp_path: Path) -> None:
        allowed = tmp_path / "documentos"
        allowed.mkdir()
        target = tmp_path / "target.pdf"
        target.write_text("x")
        (allowed / "link.pdf").symlink_to(target)

        with pytest.raises(SymlinkError):
            resolve_safe_destination(root=allowed, filename="link.pdf", allowed_roots=[allowed])

    def test_dot_prefixed_component_never_gets_as_far_as_the_zone_check(
        self, tmp_path: Path
    ) -> None:
        # `.ssh` is refused as a hidden component before the forbidden-zone
        # rule is even consulted.  Both defences exist; this pins the order.
        home = tmp_path / "home" / "user"
        (home / ".ssh").mkdir(parents=True)
        with pytest.raises(UnsafeNameError):
            resolve_safe_destination(
                root=home,
                relative_parts=(".ssh",),
                filename="authorized_keys",
                allowed_roots=[home],
                home=home,
            )

    def test_symlink_into_a_forbidden_zone_inside_the_allow_list_is_rejected(
        self, tmp_path: Path
    ) -> None:
        # The dangerous shape: the allow-list is the whole home directory, so
        # ~/.ssh *is* inside it.  Only the forbidden-zone rule stops this.
        home = tmp_path / "home" / "user"
        (home / ".ssh").mkdir(parents=True)
        (home / "chaves").symlink_to(home / ".ssh", target_is_directory=True)

        with pytest.raises(ForbiddenZoneError):
            resolve_safe_destination(
                root=home,
                relative_parts=("chaves",),
                filename="authorized_keys",
                allowed_roots=[home],
                home=home,
            )

    def test_symlink_into_a_git_working_tree_is_rejected(self, tmp_path: Path) -> None:
        root = tmp_path / "code"
        (root / ".git").mkdir(parents=True)
        (root / "meta").symlink_to(root / ".git", target_is_directory=True)

        with pytest.raises(ForbiddenZoneError):
            resolve_safe_destination(
                root=root,
                relative_parts=("meta",),
                filename="config",
                allowed_roots=[root],
                home=tmp_path,
            )

    def test_root_itself_is_not_a_valid_destination(self, roots: tuple[Path, list[Path]]) -> None:
        # `filename` can never be empty, so this is really a guard against a
        # future caller passing something that resolves back to the root.
        root, allowed = roots
        with pytest.raises(UnsafeNameError):
            resolve_safe_destination(root=root, filename="", allowed_roots=allowed)

    def test_empty_allow_list_refuses_everything(self, tmp_path: Path) -> None:
        with pytest.raises(PathEscapeError):
            resolve_safe_destination(root=tmp_path, filename="x.pdf", allowed_roots=[])

    def test_relative_root_is_rejected(self) -> None:
        with pytest.raises(PathEscapeError):
            resolve_safe_destination(
                root=Path("relative"), filename="x.pdf", allowed_roots=[Path("/tmp")]
            )
