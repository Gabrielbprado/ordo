"""Running someone else's parser on a file we do not trust.

A PDF is a program written for a C parser.  So is a font, an image and a
compressed stream.  ordo's answer is not to hope the parser is correct but to
assume it is not: the tool runs in its own session, under memory and CPU
limits, with a working directory it cannot write to, an environment stripped of
everything that could redirect it, and a wall clock that kills its whole
process group.

Two design points deserve to be read before the code.

**The input is handed over as an open descriptor, never as a name.**  The
caller opened the file with `O_NOFOLLOW` and checked that it is a regular file;
`pass_fds` carries that same descriptor number into the child, which then finds
it at `/proc/self/fd/N` in its own descriptor table.  Nothing in between can
re-point it — a rename, a replacement or a fresh symlink at the original path
changes what the *name* means and not what the *descriptor* refers to.  This is
the guarantee `safe_move` already relies on, obtained the same way.

**`preexec_fn` runs Python between `fork` and `exec`, which is a hazard with a
shelf life.**  `fork` copies only the calling thread, so a lock another thread
happened to hold — the allocator's, the import lock, a logging handler's — is
held forever in the child, and the callback can deadlock before it reaches
`exec`.  Today ordo is a single-threaded CLI and the callback below allocates
nothing, formats nothing and takes no lock: every value it needs is captured as
a plain integer when the closure is built.  When the daemon grows an event
loop, the replacement is a tiny module exec'd as `python -I -m ...` that sets
its own rlimits and then `execv`s the real tool — pure exec, no fork-time
Python, at the cost of one interpreter start per call.  It is not built now
because that would be paying the cost for a hazard that does not yet exist.

Two alternatives were considered and rejected.  `resource.prlimit` after
`Popen` races with the child's own first allocation, which is precisely the
allocation worth stopping.  `systemd-run --user --scope -p MemoryMax=` would
add a runtime dependency on systemd to a library that otherwise has none.
"""

from __future__ import annotations

import contextlib
import os
import resource
import selectors
import shutil
import signal
import stat as stat_module
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from ordo.errors import ExtractionError, FileSystemError
from ordo.extract.base import ExtractLimits

__all__ = [
    "INPUT",
    "ToolResult",
    "run_tool",
    "tool_available",
]

#: Placeholder in an argument list, replaced with the `/proc/self/fd/N` handle
#: of the input.  Callers never build that path themselves: it has to be
#: derived from the descriptor this module opened, or the child would be handed
#: a name that something else could have re-pointed in the meantime.
INPUT = "{input}"

#: External tools are looked for here and nowhere else.  Honouring the user's
#: `PATH` would mean that anything landing in `~/.local/bin` gets executed with
#: a hostile file as its argument — which is a way to turn "ordo read my PDF"
#: into arbitrary code execution without ordo doing anything wrong.
_TOOL_PATH = "/usr/local/bin:/usr/bin:/bin"

#: How long a child gets to die politely after `SIGTERM` before `SIGKILL`.
_GRACE_SECONDS = 2.0

#: Enough of a failing tool's complaint to put in an error message, and no
#: more.  Standard error is drained rather than ignored because a child blocked
#: writing to a full pipe never exits and looks exactly like a hang.
_MAX_STDERR_BYTES = 8 * 1024

#: A parser that needs more open files than this is doing something we did not
#: ask it to do.
_MAX_OPEN_FILES = 64

_READ_CHUNK = 64 * 1024


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What a confined tool produced, and what it cost."""

    stdout: bytes
    stderr: str
    exit_code: int
    duration_ms: int
    #: Set when the output ceiling stopped the read, rather than the tool
    #: finishing.  The bytes are still usable; there are simply more of them
    #: that were never collected.
    truncated: bool


def tool_available(executable: str) -> str | None:
    """Return the absolute path of `executable`, or `None` if it is missing.

    Resolution goes through the fixed tool path, never `os.environ["PATH"]`, so
    this answers the same question `run_tool` will answer later.  A `pdftotext`
    dropped into a directory on the user's own path is not found here and is
    not run there.
    """
    return shutil.which(executable, path=_TOOL_PATH)


def _clean_env() -> dict[str, str]:
    """The smallest environment a text-extraction tool can work in.

    Inheriting the user's environment hands an untrusted-input parser
    `LD_PRELOAD`, `LD_LIBRARY_PATH`, `GCONV_PATH`, proxy variables and a locale
    in one move.  Passing nothing at all breaks UTF-8 output, so the locale is
    set to a fixed one rather than borrowed.  `HOME` points nowhere so the tool
    cannot read per-user configuration, and `TZ` is fixed so any timestamp it
    prints is the same on every machine.

    `OMP_THREAD_LIMIT` is the one entry that is there for the cage rather than
    for the tool.  `RLIMIT_NPROC` counts threads as well as processes, and a
    tool built with OpenMP asks for a team of them before it does any work:
    Ubuntu's tesseract does, is refused, and libgomp treats the refusal as
    fatal — `Thread creation failed`, on every page it is given.  One thread is
    all the limit allows anyway, and this is how the runtime is told
    beforehand.  `OMP_NUM_THREADS` would not do: it is only a default, and
    tesseract asks for its threads by number.
    """
    return {
        "PATH": _TOOL_PATH,
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        "HOME": "/nonexistent",
        "OMP_THREAD_LIMIT": "1",
    }


def _limiter(limits: ExtractLimits) -> Callable[[], None]:
    """Build the callback that confines the child, capturing only integers.

    Each limit answers a specific way a parser can go wrong:

    * `RLIMIT_AS` is the one that actually stops a malicious document, which
      typically attacks by asking for memory rather than by looping.
    * `RLIMIT_CPU` stops the one that loops instead.  Soft and hard are set
      equal so that `SIGXCPU` is followed by `SIGKILL` with no window.  It does
      not replace the wall clock: a tool blocked on I/O burns no CPU at all.
    * `RLIMIT_FSIZE` bounds anything the tool writes.  Zero would be more
      honest, since it has no business writing at all, but some tools create a
      scratch file, so it is bounded to the output budget instead.
    * `RLIMIT_NOFILE` bounds descriptors.
    * `RLIMIT_NPROC` of zero means this descendant cannot fork, which makes a
      fork bomb impossible rather than merely survivable — the process-group
      kill below races a bomb, and loses if the bomb calls `setsid`.  The limit
      is per-process, so the parent is unaffected.

      Zero is the only useful setting: `RLIMIT_NPROC` counts every process the
      real user owns, already in the hundreds on a desktop, so any value large
      enough not to block the first fork is also large enough to be no limit at
      all.  The price is real and worth stating: a tool that expects to spawn a
      helper does not fail cleanly, it usually spins retrying `fork` on EAGAIN
      until `RLIMIT_CPU` or the wall clock stops it.  Every built-in extractor
      runs a single process; this is the knob to revisit if one ever must not.

      The kernel counts threads against the same limit, so the child cannot
      start a second thread either.  A tool that wants them only for speed has
      to be told to do without, which is what `OMP_THREAD_LIMIT` in
      `_clean_env` is for.
    * `RLIMIT_CORE` of zero stops a crash from writing a core dump, which would
      put the user's document contents in a file on disk.
    """
    address_space = limits.max_memory_bytes
    cpu_seconds = limits.max_cpu_seconds
    file_size = limits.max_output_bytes

    def apply() -> None:  # pragma: no cover — runs in the forked child
        resource.setrlimit(resource.RLIMIT_AS, (address_space, address_space))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_size, file_size))
        resource.setrlimit(resource.RLIMIT_NOFILE, (_MAX_OPEN_FILES, _MAX_OPEN_FILES))
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def _open_for_tool(source: Path) -> int:
    """Open `source` for handing to a child, checking it is a regular file.

    This deliberately does **not** pass `O_NOFOLLOW`, and the omission is not
    an oversight.  The `source` an extractor hands over is normally already
    `/proc/self/fd/N` — itself a magic symlink — so `O_NOFOLLOW` would fail
    with `ELOOP` on precisely the safe case.  What matters is re-checked on the
    resulting descriptor instead: that it is a regular file.  Where the caller
    got the path from is the caller's guarantee, and for every path in ordo it
    came from `open_regular_file`.
    """
    try:
        fd = os.open(source, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError as exc:
        msg = f"cannot open {source} to read: {exc.strerror}"
        raise FileSystemError(msg) from exc

    if not stat_module.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        msg = f"refusing to hand {source} to a tool: it is not a regular file"
        raise ExtractionError(msg)
    return fd


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Kill the child *and everything it spawned*.

    `start_new_session=True` made the child a session and process-group leader,
    so one `killpg` reaches any helper it forked.  Signalling the child alone
    would leave a grandchild holding the pipe open and a descriptor to the
    user's file: a timeout that leaks a process is not a timeout.

    `SIGKILL` follows whether or not the child went quietly, because the child
    leaving says nothing about what it spawned: a helper that ignores `SIGTERM`
    outlives a parent that died of it.
    """
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=_GRACE_SECONDS)
    # shortcut: once the child is reaped an empty group gives its number back,
    # so this could hit a stranger if pids wrapped all the way round since the
    # line above; a group that still has members keeps its number, and that is
    # the only case the signal is for.  Wait with WNOWAIT instead, so the
    # zombie holds the number until the signal is sent, if pid allocation ever
    # stops being sequential.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=_GRACE_SECONDS)


def _kill(process: subprocess.Popen[bytes]) -> None:
    """Kill the child and everything it spawned, with nothing to wait for."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


@contextlib.contextmanager
def _running(start: Callable[[], subprocess.Popen[bytes]]) -> Iterator[subprocess.Popen[bytes]]:
    """The child that `start` starts, which no exception leaves running.

    The child is in a session of its own, so the Ctrl+C of a terminal reaches
    only ordo.  An `except` alone would miss one that arrives while `Popen` is
    starting the child, before there is anything to kill, and a second one that
    arrives before the `except` has killed it.  So `SIGINT` kills the child
    first and becomes an exception after that.

    There is no `SIGTERM` first here, unlike in `_terminate`: whoever pressed
    Ctrl+C is waiting, and nobody wants what the tool would still write.
    """
    process: subprocess.Popen[bytes] | None = None
    early = False
    before = signal.getsignal(signal.SIGINT)

    def interrupted(signum: int, frame: FrameType | None) -> None:
        nonlocal early
        if process is None:
            early = True
            return
        _kill(process)
        # Before the exception, because a second one could skip the `finally`.
        signal.signal(signal.SIGINT, before)
        if callable(before):
            before(signum, frame)

    # Python handles signals in the main thread, whichever thread reads the file,
    # and only that one may set a handler.  One that is not a function raises
    # nothing: `SIGINT` is then ignored, or ends ordo without running any of this.
    ours = callable(before) and threading.current_thread() is threading.main_thread()
    if ours:
        signal.signal(signal.SIGINT, interrupted)
    try:
        process = start()
        with process:
            try:
                if early:
                    interrupted(signal.SIGINT, None)
                yield process
            except BaseException:
                _kill(process)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=_GRACE_SECONDS)
                raise
    finally:
        if ours:
            signal.signal(signal.SIGINT, before)
        if early and process is None and callable(before):
            before(signal.SIGINT, None)


@dataclass(frozen=True, slots=True)
class _Drained:
    """The bytes read from a child, and why reading stopped."""

    stdout: bytes
    stderr: bytes
    #: Both pipes reached end of file, so the tool is done writing.
    complete: bool
    #: The output ceiling stopped the read.  Not a failure — the excerpt only
    #: ever needed the first few thousand characters anyway.
    truncated: bool


def _drain(
    process: subprocess.Popen[bytes],
    *,
    deadline: float,
    max_stdout: int,
) -> _Drained:
    """Read both pipes until the tool finishes, the ceiling hits, or time runs out.

    `communicate(timeout=...)` cannot be used here for two independent reasons.
    It buffers the child's output without any bound, and a malformed document
    making a parser emit gigabytes of text is documented behaviour rather than
    a hypothetical — `RLIMIT_FSIZE` does not apply to a pipe.  And it signals
    only the child, leaving whatever the child spawned still running.

    Reading goes through `os.read` on the raw descriptors rather than through
    the buffered wrappers.  `BufferedReader.read(n)` blocks until it has all
    `n` bytes or reaches end of file, which would undo the point of selecting
    on the descriptors in the first place.

    Standard error is drained alongside standard output, and that is not
    tidiness: a child blocked writing into a full stderr pipe never exits, and
    is indistinguishable from one that hung.
    """
    stdout = bytearray()
    stderr = bytearray()
    truncated = False

    assert process.stdout is not None
    assert process.stderr is not None
    out_fd = process.stdout.fileno()
    err_fd = process.stderr.fileno()

    selector = selectors.DefaultSelector()
    selector.register(out_fd, selectors.EVENT_READ, "out")
    selector.register(err_fd, selectors.EVENT_READ, "err")

    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            for key, _ in selector.select(timeout=min(remaining, 0.2)):
                try:
                    chunk = os.read(key.fd, _READ_CHUNK)
                except OSError:  # pragma: no cover — the child died mid-read
                    selector.unregister(key.fd)
                    continue
                if not chunk:
                    selector.unregister(key.fd)
                    continue
                if key.data == "out":
                    stdout.extend(chunk)
                else:
                    room = _MAX_STDERR_BYTES - len(stderr)
                    if room > 0:
                        stderr.extend(chunk[:room])
            if len(stdout) >= max_stdout:
                truncated = True
                del stdout[max_stdout:]
                break
    finally:
        complete = not selector.get_map()
        selector.close()

    return _Drained(
        stdout=bytes(stdout),
        stderr=bytes(stderr),
        complete=complete and not truncated,
        truncated=truncated,
    )


def _settle(
    process: subprocess.Popen[bytes],
    drained: _Drained,
    *,
    deadline: float,
) -> bool:
    """Reap the child and say whether it ran out of wall clock.

    Reaching end of file on both pipes is not the same as the process having
    exited, so a child that closed its output and then hung would look
    finished.  It gets whatever is left of the budget to actually exit, and is
    killed either way before this returns — the only question left is whether
    to call that a timeout.
    """
    if drained.complete:
        try:
            process.wait(timeout=max(deadline - time.monotonic(), 0.1))
        except subprocess.TimeoutExpired:  # pragma: no cover — closed output, then hung
            _terminate(process)
            return True
        return False

    _terminate(process)
    # Hitting the output ceiling is a deliberate stop, not a failure to finish.
    return not drained.truncated


def run_tool(
    executable: str,
    arguments: Sequence[str],
    *,
    source: Path,
    limits: ExtractLimits,
    timeout_seconds: float | None = None,
) -> ToolResult:
    """Run `executable` over `source`, confined, and return what it wrote.

    Every occurrence of `INPUT` in `arguments` becomes the child's handle on the
    input.  Anything else in `arguments` is passed through verbatim; there is no
    shell, so no quoting question arises and no argument can become a command.

    Raises `ExtractionError` if the tool is missing, cannot be started, or does
    not finish within the budget.  A tool that runs and fails is not an error
    here — its exit code and standard error come back in the result, because
    only the caller knows what a given code means.
    """
    binary = tool_available(executable)
    if binary is None:
        msg = f"{executable} is not installed, or is not on {_TOOL_PATH}"
        raise ExtractionError(msg)

    budget = limits.timeout_seconds if timeout_seconds is None else timeout_seconds
    if budget <= 0:
        msg = f"no time left to run {executable}"
        raise ExtractionError(msg)

    started = time.monotonic()
    fd = _open_for_tool(source)
    try:
        # Built from the descriptor just opened rather than from the caller's
        # path.  It happens to be the same string when the caller was already
        # working through /proc, but the code should say what it means.
        handle = f"/proc/self/fd/{fd}"
        argv = [binary, *(handle if argument == INPUT else argument for argument in arguments)]

        def start() -> subprocess.Popen[bytes]:
            try:
                # No shell, argv as a list, and `binary` already resolved to an
                # absolute path inside the fixed tool path.  The bandit rules for
                # this call are disabled for the whole module in pyproject, with
                # the reasoning written there.
                return subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=_clean_env(),
                    cwd="/",
                    close_fds=True,
                    pass_fds=(fd,),
                    start_new_session=True,
                    preexec_fn=_limiter(limits),
                )
            except OSError as exc:
                msg = f"could not start {executable}: {exc.strerror}"
                raise ExtractionError(msg) from exc

        deadline = started + budget
        with _running(start) as process:
            drained = _drain(process, deadline=deadline, max_stdout=limits.max_output_bytes)
            timed_out = _settle(process, drained, deadline=deadline)
            exit_code = (
                process.returncode if process.returncode is not None else -int(signal.SIGKILL)
            )
    finally:
        os.close(fd)

    duration_ms = int((time.monotonic() - started) * 1000)
    if timed_out:
        msg = f"{executable} did not finish within {budget:.1f}s and was stopped"
        raise ExtractionError(msg)

    return ToolResult(
        stdout=drained.stdout,
        stderr=drained.stderr.decode("utf-8", errors="replace").strip(),
        exit_code=exit_code,
        duration_ms=duration_ms,
        truncated=drained.truncated,
    )
