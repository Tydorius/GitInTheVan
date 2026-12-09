"""The single-instance check at startup (`python -m app.main`)."""

import ctypes
import os
import subprocess
import sys

import pytest

from app.main import _is_process_running

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The fault is in the Windows branch")

_SYNCHRONIZE = 0x00100000


def _handle_still_opens(pid: int) -> bool:
    """The call the check used to trust: `OpenProcess` on the process."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_SYNCHRONIZE, False, pid)
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


def test_an_ended_process_is_not_running_while_a_handle_to_it_is_open():
    """The stale `data/gitv.pid`.

    Startup refuses to run while the number in `data/gitv.pid` is a running
    process. A server that was killed leaves the file behind, and Windows
    keeps a process's object alive while anything holds a handle to it, so
    `OpenProcess` still succeeded and the next start was refused -- twice,
    on 2026-12-08 and 2026-12-09. `Popen` here is that "anything": it holds
    its handle after the child has ended.
    """
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=60)

    assert _handle_still_opens(child.pid), "the ended process no longer opens, so this test reproduces nothing"
    assert _is_process_running(child.pid) is False


def test_a_live_process_is_running():
    """The other direction: the check must still recognise a running server."""
    assert _is_process_running(os.getpid()) is True
