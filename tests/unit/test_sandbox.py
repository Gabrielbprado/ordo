"""Unit tests for running an external tool over an untrusted file.

Everything here uses real processes.  A mocked timeout proves that the mock
was called, not that a runaway parser dies; a mocked `RLIMIT_AS` proves nothing
at all.  The tools used are `sh`, `cat`, `env`, `sleep`, `yes` and `python3`,
all of which are on the fixed tool path on any system ordo targets.

A tool is run directly rather than through `sh -c`, and where a shell is used
it runs builtins or ends in `exec`.  The child cannot fork — that is the point
of `RLIMIT_NPROC` — and whether `sh -c "sleep 30"` forks is the shell's own
business: bash runs the last command in place of itself, dash forks first and
is told `Cannot fork`.  Tests written the first way passed on Fedora and failed
on Ubuntu while saying nothing different about ordo.
"""

from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import ExtractionError
from ordo.extract import sandbox
from ordo.extract.base import ExtractLimits
from ordo.extract.sandbox import INPUT, run_tool, tool_available

pytestmark = pytest.mark.slow

LIMITS = ExtractLimits(timeout_seconds=5.0, max_output_bytes=1024 * 1024)


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    path = tmp_path / "entrada.txt"
    path.write_bytes(b"conteudo original\n")
    return path


class TestToolResolution:
    def test_finds_a_tool_on_the_fixed_path(self) -> None:
        found = tool_available("cat")
        assert found is not None
        assert found.startswith("/")

    def test_a_missing_tool_is_none(self) -> None:
        assert tool_available("ferramenta-que-nao-existe") is None

    def test_the_user_path_is_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tool planted on the user's PATH must never be resolved.

        This is the hardening most easily lost in a refactor: switching to a
        bare `shutil.which` would silently reintroduce it, and the consequence
        is arbitrary code execution with a hostile file as the argument.
        """
        planted = tmp_path / "pdftotext"
        planted.write_text("#!/bin/sh\necho comprometido\n")
        planted.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
        assert tool_available("pdftotext") != str(planted)

    def test_running_a_missing_tool_says_so(self, sample: Path) -> None:
        with pytest.raises(ExtractionError, match="nao-existe"):
            run_tool("ferramenta-que-nao-existe", [INPUT], source=sample, limits=LIMITS)


class TestHandingOverTheInput:
    def test_the_tool_reads_the_file(self, sample: Path) -> None:
        result = run_tool("cat", [INPUT], source=sample, limits=LIMITS)
        assert result.exit_code == 0
        assert result.stdout == b"conteudo original\n"

    def test_the_tool_never_sees_the_name(self, sample: Path) -> None:
        """The argument is a descriptor handle, so the name cannot leak."""
        result = run_tool("sh", ["-c", 'echo "$0"', INPUT], source=sample, limits=LIMITS)
        assert result.stdout.strip().startswith(b"/proc/self/fd/")
        assert b"entrada.txt" not in result.stdout

    def test_replacing_the_name_does_not_change_what_is_read(self, sample: Path) -> None:
        """The descriptor is opened before the child starts, so a swap loses.

        This is the property the whole handing-over dance exists for: what the
        tool parses is provably what the caller opened and checked.
        """
        impostor = sample.parent / "impostor.txt"
        impostor.write_bytes(b"conteudo trocado\n")

        # Open first, exactly as the runner does, then re-point the name.
        fd = os.open(sample, os.O_RDONLY | os.O_CLOEXEC)
        try:
            sample.unlink()
            sample.symlink_to(impostor)
            result = run_tool("cat", [INPUT], source=Path(f"/proc/self/fd/{fd}"), limits=LIMITS)
        finally:
            os.close(fd)

        assert result.stdout == b"conteudo original\n"

    def test_refuses_something_that_is_not_a_regular_file(self, tmp_path: Path) -> None:
        with pytest.raises(ExtractionError, match="not a regular file"):
            run_tool("cat", [INPUT], source=tmp_path, limits=LIMITS)


class TestConfinement:
    def test_the_environment_is_stripped(
        self, sample: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ORDO_SEGREDO", "nao-deveria-vazar")
        monkeypatch.setenv("LD_PRELOAD", "/tmp/malicioso.so")
        result = run_tool("env", [], source=sample, limits=LIMITS)
        printed = result.stdout.decode()
        assert "ORDO_SEGREDO" not in printed
        assert "LD_PRELOAD" not in printed
        assert "LC_ALL=C.UTF-8" in printed
        assert "HOME=/nonexistent" in printed

    def test_the_working_directory_is_the_root(self, sample: Path) -> None:
        result = run_tool("sh", ["-c", "pwd"], source=sample, limits=LIMITS)
        assert result.stdout.strip() == b"/"

    def test_stdin_is_closed(self, sample: Path) -> None:
        result = run_tool(
            "python3",
            ["-I", "-c", "import sys; sys.stdout.write(repr(sys.stdin.read()))"],
            source=sample,
            limits=LIMITS,
        )
        assert result.exit_code == 0
        assert result.stdout == b"''"

    def test_a_memory_limit_really_stops_an_allocation(self, sample: Path) -> None:
        """`RLIMIT_AS` is the limit that actually stops a malicious document."""
        limits = replace(LIMITS, max_memory_bytes=64 * 1024 * 1024)
        result = run_tool(
            "python3",
            ["-I", "-c", "bytearray(1 << 30)"],
            source=sample,
            limits=limits,
        )
        assert result.exit_code != 0
        assert "MemoryError" in result.stderr

    def test_the_child_cannot_fork(self, sample: Path) -> None:
        """No fork means no fork bomb, which the group kill only races.

        The cost is documented rather than hidden: a tool that expects to spawn
        a helper does not fail gracefully here.  Every built-in runs a single
        process, so nothing in ordo pays it.
        """
        result = run_tool(
            "python3",
            ["-I", "-c", "import os; os.fork()"],
            source=sample,
            limits=LIMITS,
        )
        assert result.exit_code != 0
        assert "BlockingIOError" in result.stderr

    def test_the_child_cannot_start_a_thread_either(self, sample: Path) -> None:
        """The kernel counts threads against `RLIMIT_NPROC`, not only processes.

        Nothing in ordo asks for one.  A tool might: this is the wall Ubuntu's
        tesseract walked into, and the reason for the test below.
        """
        result = run_tool(
            "python3",
            ["-I", "-c", "import threading; threading.Thread(target=print).start()"],
            source=sample,
            limits=LIMITS,
        )
        assert result.exit_code != 0
        assert "can't start new thread" in result.stderr

    def test_openmp_is_told_to_stay_at_one_thread(self, sample: Path) -> None:
        """A tool built with OpenMP dies asking for threads it cannot have.

        Ubuntu's tesseract is one.  It asks for its team before recognising
        anything, the cage refuses, and libgomp treats the refusal as fatal:
        `Thread creation failed`, exit 1, for every scanned PDF.  The variable
        is how the runtime is told beforehand to ask for none.

        The end-to-end proof is `tests/integration/test_ocr.py`, which needs a
        tesseract and so skips where there is none.  This one runs everywhere.
        """
        result = run_tool("env", [], source=sample, limits=LIMITS)
        assert "OMP_THREAD_LIMIT=1" in result.stdout.decode().splitlines()


class TestTimeout:
    def test_a_hanging_tool_is_stopped(self, sample: Path) -> None:
        limits = replace(LIMITS, timeout_seconds=0.5)
        started = time.monotonic()
        with pytest.raises(ExtractionError, match="did not finish"):
            run_tool("sleep", ["30"], source=sample, limits=limits)
        assert time.monotonic() - started < 10

    def test_a_zero_budget_is_refused_before_starting(self, sample: Path) -> None:
        with pytest.raises(ExtractionError, match="no time left"):
            run_tool("cat", [INPUT], source=sample, limits=LIMITS, timeout_seconds=0)

    def test_the_whole_process_group_dies(self, sample: Path) -> None:
        """A timeout that leaves anything of the child's group running is not one.

        The child writes its own process-group id out before hanging; after the
        timeout, signalling that group must find nothing left alive.  The id is
        the fifth field of `/proc/self/stat`, asked of the kernel rather than
        taken to be `$$`: a child that did not lead a group of its own would
        otherwise name a group that never existed, and "nothing is left in it"
        would be true of nothing.

        It hangs through `exec`, so no shell has to fork to get there.  Under
        the sandbox that also means the group only ever holds the child itself;
        what the kill does to a helper is `TestKillingTheGroup`, below.
        """
        marker = sample.parent / "pgid"
        script = 'read -r _ _ _ _ pgid _ < /proc/self/stat; echo "$pgid" > "$0"; exec sleep 30'
        limits = replace(LIMITS, timeout_seconds=0.5)
        with pytest.raises(ExtractionError, match="did not finish"):
            run_tool("sh", ["-c", script, str(marker)], source=sample, limits=limits)

        pgid = int(marker.read_text().strip())
        assert pgid != os.getpgrp(), "the child must lead a group of its own"
        with pytest.raises(ProcessLookupError):
            os.killpg(pgid, 0)


class TestKillingTheGroup:
    """`_terminate` against a process tree, which `run_tool` can never produce.

    The helper that `killpg` exists for is a grandchild, and a confined child
    cannot fork one: asking a shell for `sleep 30 & sleep 30` under the sandbox
    only tests how that shell copes with being refused.  So the tree is started
    here with no limits at all — the way a tool would run if `RLIMIT_NPROC`
    ever had to be relaxed — and handed to the function the timeout calls.
    """

    @pytest.mark.parametrize(
        "script",
        [
            "sleep 30 & echo pronto; wait",
            '(trap "" TERM; echo pronto; exec sleep 30) & wait',
        ],
        ids=["a helper", "a helper deaf to SIGTERM"],
    )
    def test_a_helper_dies_with_the_child(self, script: str) -> None:
        """End of file on the pipe is the proof that nobody is left.

        The helper inherits the child's standard output, so the pipe stays open
        for exactly as long as either of them is alive.  That is the leak a
        timeout must not leave, and unlike a pid it cannot be mistaken for a
        zombie nobody has reaped yet.  `pronto` is said only once the helper
        exists and has its signals arranged, so the kill cannot arrive before
        there is something to miss.

        The second helper ignores `SIGTERM` while its parent dies of it.  That
        is the one a kill that stops as soon as the child is gone leaves
        behind, so it is the one that shows `SIGKILL` reaching the group
        whether the child went quietly or not.
        """
        process = subprocess.Popen(
            ["sh", "-c", script],
            stdout=subprocess.PIPE,
            start_new_session=True,
        )
        with process:
            assert process.stdout is not None
            assert process.stdout.readline() == b"pronto\n"

            sandbox._terminate(process)

            readable, _, _ = select.select([process.stdout], [], [], 5.0)
            assert readable, "something still holds the pipe after the group was killed"
            assert process.stdout.read() == b""


class TestInterruption:
    """Whatever ends the reading, the tool must not go on without ordo.

    The child is in a session of its own, so the Ctrl+C of a terminal never
    reaches it.  Every tool here ignores `SIGTERM` and says `pronto` once it
    does.  The proof is again the end of file on its output, read from a copy
    because `run_tool` closes its own.
    """

    SCRIPT = 'trap "" TERM; echo pronto; exec sleep 30'

    @pytest.fixture
    def output(self) -> Iterator[list[int]]:
        copies: list[int] = []
        yield copies
        for copy in copies:
            os.close(copy)

    def interrupt(self, sample: Path, expected: type[BaseException], output: list[int]) -> None:
        handler = signal.getsignal(signal.SIGINT)
        started = time.monotonic()
        with pytest.raises(expected):
            run_tool("sh", ["-c", self.SCRIPT], source=sample, limits=LIMITS)
        assert time.monotonic() - started < 2, "nobody waits for the tool after an interruption"
        assert signal.getsignal(signal.SIGINT) is handler

        readable, _, _ = select.select(output, [], [], 1.0)
        assert readable, "the tool is still running"
        assert os.read(output[0], 64) == b""

    @staticmethod
    def once_ready(process: subprocess.Popen[bytes], output: list[int]) -> None:
        assert process.stdout is not None
        output.append(os.dup(process.stdout.fileno()))
        assert os.read(output[0], 64) == b"pronto\n"

    def test_ctrl_c_stops_the_tool(
        self, sample: Path, output: list[int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def drain(process: subprocess.Popen[bytes], **_: object) -> None:
            self.once_ready(process, output)
            signal.raise_signal(signal.SIGINT)

        monkeypatch.setattr(sandbox, "_drain", drain)
        self.interrupt(sample, KeyboardInterrupt, output)

    def test_any_other_exception_stops_the_tool(
        self, sample: Path, output: list[int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def drain(process: subprocess.Popen[bytes], **_: object) -> None:
            self.once_ready(process, output)
            raise MemoryError

        monkeypatch.setattr(sandbox, "_drain", drain)
        self.interrupt(sample, MemoryError, output)

    def test_a_second_ctrl_c_during_the_cleanup_stops_it_too(
        self, sample: Path, output: list[int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def again(**_: object) -> None:
            signal.raise_signal(signal.SIGINT)

        def drain(process: subprocess.Popen[bytes], **_: object) -> None:
            self.once_ready(process, output)
            monkeypatch.setattr(process, "wait", again)
            signal.raise_signal(signal.SIGINT)

        monkeypatch.setattr(sandbox, "_drain", drain)
        self.interrupt(sample, KeyboardInterrupt, output)

    def test_ctrl_c_while_the_tool_is_being_started_stops_it(
        self, sample: Path, output: list[int], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The child exists by then, and `run_tool` has no way to name it yet."""
        popen = subprocess.Popen

        def start(*args: Any, **options: Any) -> subprocess.Popen[bytes]:
            process: subprocess.Popen[bytes] = popen(*args, **options)
            self.once_ready(process, output)
            signal.raise_signal(signal.SIGINT)
            return process

        monkeypatch.setattr(subprocess, "Popen", start)
        self.interrupt(sample, KeyboardInterrupt, output)

    def test_ctrl_c_is_not_lost_when_the_tool_does_not_start(
        self, sample: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def start(*_: object, **__: object) -> None:
            signal.raise_signal(signal.SIGINT)
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(subprocess, "Popen", start)
        handler = signal.getsignal(signal.SIGINT)
        with pytest.raises(KeyboardInterrupt):
            run_tool("cat", [INPUT], source=sample, limits=LIMITS)
        assert signal.getsignal(signal.SIGINT) is handler

    def test_reading_leaves_the_handler_as_it_was(self, sample: Path) -> None:
        handler = signal.getsignal(signal.SIGINT)
        run_tool("cat", [INPUT], source=sample, limits=LIMITS)
        assert signal.getsignal(signal.SIGINT) is handler

    def test_a_thread_other_than_the_main_one_can_read(self, sample: Path) -> None:
        """Only the main thread may set a handler, and the window reads in another."""
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(run_tool, "cat", [INPUT], source=sample, limits=LIMITS).result()
        assert result.stdout == b"conteudo original\n"


class TestOutputCeiling:
    def test_the_ceiling_is_exact_and_prompt(self, sample: Path) -> None:
        limits = replace(LIMITS, max_output_bytes=64 * 1024, timeout_seconds=10.0)
        started = time.monotonic()
        result = run_tool("yes", ["ordo"], source=sample, limits=limits)
        assert len(result.stdout) == 64 * 1024
        assert result.truncated
        assert time.monotonic() - started < 5, "hitting the ceiling must stop the read at once"

    def test_hitting_the_ceiling_is_not_a_timeout(self, sample: Path) -> None:
        limits = replace(LIMITS, max_output_bytes=8 * 1024, timeout_seconds=10.0)
        result = run_tool("yes", ["ordo"], source=sample, limits=limits)
        assert result.truncated

    def test_output_under_the_ceiling_is_not_truncated(self, sample: Path) -> None:
        result = run_tool("cat", [INPUT], source=sample, limits=LIMITS)
        assert not result.truncated


class TestFailingTools:
    def test_a_nonzero_exit_comes_back_rather_than_raising(self, sample: Path) -> None:
        """Only the caller knows what a given tool's exit code means."""
        result = run_tool("sh", ["-c", "echo problema >&2; exit 3"], source=sample, limits=LIMITS)
        assert result.exit_code == 3
        assert result.stderr == "problema"

    def test_a_flood_of_stderr_does_not_hang(self, sample: Path) -> None:
        """A child blocked writing into a full stderr pipe looks like a hang.

        Draining standard error is therefore not tidiness; without it this test
        would sit until the wall clock stopped it.
        """
        limits = replace(LIMITS, timeout_seconds=10.0)
        started = time.monotonic()
        result = run_tool(
            "python3",
            ["-I", "-c", "import sys; sys.stderr.write('erro-repetido\\n' * 20000)"],
            source=sample,
            limits=limits,
        )
        assert result.exit_code == 0
        assert len(result.stderr) <= 8 * 1024
        assert time.monotonic() - started < 5

    def test_a_tool_killed_by_a_signal_reports_a_negative_code(self, sample: Path) -> None:
        result = run_tool("sh", ["-c", "kill -9 $$"], source=sample, limits=LIMITS)
        assert result.exit_code == -signal.SIGKILL

    def test_duration_is_measured(self, sample: Path) -> None:
        result = run_tool("cat", [INPUT], source=sample, limits=LIMITS)
        assert result.duration_ms >= 0


def test_the_module_never_uses_a_shell() -> None:
    """A grep, because this is the invariant that quoting bugs come from."""
    source = Path(__file__).parent.parent.parent / "src" / "ordo" / "extract" / "sandbox.py"
    text = source.read_text(encoding="utf-8")
    assert "shell=True" not in text
    assert "os.system" not in text


def test_python_is_the_one_used_by_the_tests() -> None:
    """Guard for the memory-limit test: it needs a python3 on the tool path."""
    assert tool_available("python3") is not None, sys.executable


def test_subprocess_is_imported_only_here() -> None:
    """Confinement is worthless if another module spawns tools directly."""
    root = Path(__file__).parent.parent.parent / "src" / "ordo"
    offenders = [
        path.relative_to(root)
        for path in root.rglob("*.py")
        if "import subprocess" in path.read_text(encoding="utf-8")
    ]
    assert offenders == [Path("extract/sandbox.py")], offenders
