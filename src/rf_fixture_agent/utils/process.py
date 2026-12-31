from __future__ import annotations

import os
import signal
import subprocess
from typing import Any


def _creation_flags() -> int:
    """Return Windows creation flags that keep helper processes invisible."""

    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def terminate_process_tree(process: subprocess.Popen[Any], *, timeout_s: float = 3.0) -> None:
    """Terminate a child process and all of its descendants.

    A plain ``Popen.kill()`` only signals the direct child.  ``lceda-pro`` and
    Python bridge scripts can start grandchildren that inherit stdout, which
    keeps pipes open long after the parent is gone.  On Windows ``taskkill
    /T`` is the only portable way to reap that tree; on POSIX the child is
    started in its own session and the whole process group is signalled.
    """

    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                creationflags=_creation_flags(),
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass
    try:
        process.wait(timeout=max(0.1, float(timeout_s)))
        return
    except subprocess.TimeoutExpired:
        pass
    if os.name != "nt":
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    else:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
