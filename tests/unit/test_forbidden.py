"""Unit tests for the hard-coded forbidden zones."""

from __future__ import annotations

from pathlib import Path

import pytest

from ordo.safety.forbidden import forbidden_reason

HOME = Path("/home/user")


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/etc",
        "/etc/passwd",
        "/usr/lib/python3",
        "/boot/grub",
        "/proc/1/mem",
        "/sys/kernel",
        "/dev/sda",
        "/var/log/messages",
        "/home",
        "/root",
        "/media",
        "/mnt",
        "/run/media",
        "/home/user/.ssh/id_ed25519",
        "/home/user/.gnupg",
        "/home/user/.config/ordo",
        "/home/user/.local/share/keyrings/login.keyring",
        "/home/user/.aws/credentials",
        "/home/user/projects/app/.git/config",
        "/home/user/code/.git",
    ],
)
def test_forbidden_paths_are_rejected(path: str) -> None:
    assert forbidden_reason(Path(path), home=HOME) is not None


@pytest.mark.parametrize(
    "path",
    [
        "/home/user",
        "/home/user/Documentos/notas/nota.pdf",
        "/home/user/Downloads",
        "/home/user/.local/share/ordo/journal.sqlite3",
        "/media/user/backup/arquivo.pdf",
        "/mnt/dados/arquivo.pdf",
        "/srv/shared/file.txt",
        "/opt/data/file.txt",
        "/data/arquivo.pdf",
    ],
)
def test_acceptable_paths_are_allowed(path: str) -> None:
    assert forbidden_reason(Path(path), home=HOME) is None


def test_home_under_var_is_allowed() -> None:
    """Fedora Silverblue keeps real home directories under /var/home.

    The `/var` rule must not swallow the user's own files there, while the
    credential rules must still apply.
    """
    home = Path("/var/home/user")
    assert forbidden_reason(Path("/var/home/user/Documentos/x.pdf"), home=home) is None
    assert forbidden_reason(Path("/var/log/messages"), home=home) is not None
    assert forbidden_reason(Path("/var/home/user/.ssh/id_rsa"), home=home) is not None


def test_relative_path_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="absolute"):
        forbidden_reason(Path("relative/path"), home=HOME)
