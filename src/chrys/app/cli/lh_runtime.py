# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Local, separately installed controller runtime used by iCode-LH."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from chrys import __version__
from chrys.foundation.platform.process import managed_subprocess, windows_hidden_subprocess_kwargs

CONTROLLER_REVISION = "7998b701d5b76c47a3cd1139e5aafc3709d44777"

# Stopping includes exporting a workspace snapshot before the controller
# can publish a new selection.json. Even a healthy export can take minutes.
CONTROLLER_STOP_GRACE_SECONDS = 300.0
STOP_TIMEOUT_CODE = 124
STOP_TIMEOUT_MESSAGE = "Stop timed out. The saved checkpoint may be missing or out of date."


# Import from the installed environment, with the same isolated Python search
# path as the campaign. A stale editable install can point at a different tree.
_PROBE = """\
from pathlib import Path
import long_horizon.cli
import long_horizon.plugins.chrys_acp
print(Path(long_horizon.cli.__file__).resolve())
"""


def _environment() -> dict[str, str]:
    """Keep build tools on PATH without inheriting agent settings or unrelated credentials."""
    allowed = {
        "HOME",
        "PATH",
        "SHELL",
        "LANG",
        "TMPDIR",
        "TEMP",
        "TMP",
        "TZ",
        "SSL_CERT_DIR",
        "SSL_CERT_FILE",
        "NO_PROXY",
        "no_proxy",
    }
    env = {k: v for k, v in os.environ.items() if k in allowed or k.startswith("LC_")}
    # Python probes launched from a review checkout must not add cache files to its snapshot.
    env.update(CHRYS_SESSION_TITLE_AUTO="0", GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
    return env


def _check(cwd: Path, message: str, *argv: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603 - fixed probes of Git and the selected local installations.
            argv,
            cwd=cwd,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            check=True,
            **windows_hidden_subprocess_kwargs(),
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError(message) from exc
    return os.fsdecode(result.stdout).strip()


@dataclass(frozen=True)
class Controller:
    root: Path
    python: Path
    icode: Path

    @classmethod
    def locate(cls, directory: Path | None) -> Controller:
        location = directory or Path(os.environ.get("ICODE_LH_CONTROLLER") or "~/.local/share/icode-lh/controller")
        root = location.expanduser().resolve()
        if not (root / ".git").exists():
            raise ValueError(f"Controller checkout missing at {root}. Set --controller or ICODE_LH_CONTROLLER.")
        git = ("git", "--no-optional-locks")
        revision = _check(
            root, "Cannot read controller revision. Check Git and the checkout.", *git, "rev-parse", "HEAD"
        )
        if revision != CONTROLLER_REVISION:
            raise ValueError(f"Expected controller revision {CONTROLLER_REVISION}, found {revision}.")
        dirty = _check(
            root,
            "Cannot inspect the controller checkout.",
            *git,
            "status",
            "--porcelain",
            "--untracked-files=normal",
            "--",
            "pyproject.toml",
            "uv.lock",
            "src",
            "vendor",
        )
        if dirty:
            raise ValueError("Controller code or dependencies have local changes. Use a clean, pinned checkout.")
        python = root / ".venv" / "bin" / "python"
        setup = "In the controller checkout run 'uv sync --locked --extra chrys --python 3.12'."
        module = _check(root, f"Controller or ACP dependencies unavailable. {setup}", str(python), "-I", "-c", _PROBE)
        if Path(module) != root / "src" / "long_horizon" / "cli.py":
            raise ValueError(f"The controller environment points to a different checkout. {setup}")
        # Bind both ACP processes to this installation. An unrelated icode
        # earlier on PATH may have a different version or tool policy.
        icode = Path(sys.executable).with_name("icode")
        if _check(root, "Cannot start the local icode executable.", str(icode), "--version") != __version__:
            raise ValueError("The local icode executable does not match the running iCode version.")
        return cls(root, python, icode)

    async def run(self, home: Path, arguments: list[str], *, stdout_fd: int | None = None) -> int:
        command = [
            str(self.python),
            "-I",
            "-m",
            "long_horizon",
            "--backend",
            "chrys-acp",
            "--chrys-bin",
            str(self.icode),
            "--allow-chrys-version",
            __version__,
            "--chrys-home",
            str(home),
            *arguments,
        ]
        # The controller owns its own signal handlers and closes its ACP
        # sessions on cancellation. Keep stdout as its machine-readable result.
        control_home = home.parent / "controller"
        control_home.mkdir(mode=0o700)
        env = _environment()
        env["HOME"] = str(control_home)
        async with managed_subprocess(
            *command, stdin=subprocess.DEVNULL, stdout=stdout_fd, cwd=str(control_home), env=env
        ) as process:
            return await _wait_for_controller(process)


async def _wait_for_controller(process: asyncio.subprocess.Process) -> int:
    loop = asyncio.get_running_loop()
    interrupted = asyncio.Event()
    received: int | None = None

    def forward(signum: int) -> None:
        nonlocal received
        # A second interrupt must not abort an in-flight checkpoint export.
        if received is not None:
            return
        # Honor Stop even if the child just exited with a retryable error.
        received = signum
        interrupted.set()
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(signum)

    wait = asyncio.create_task(process.wait())
    stop = asyncio.create_task(interrupted.wait())
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, forward, signum)
        await asyncio.wait((wait, stop), return_when=asyncio.FIRST_COMPLETED)
        if received is not None:
            try:
                await asyncio.wait_for(wait, timeout=CONTROLLER_STOP_GRACE_SECONDS)
            except TimeoutError:
                # Leaving managed_subprocess reaps the unfinished process group.
                # An old selection.json from a prior invocation can still exist.
                sys.stderr.write(f"iCode-LH: {STOP_TIMEOUT_MESSAGE}\n")
                return STOP_TIMEOUT_CODE
            return 128 + received
        code = wait.result()
        return code if code >= 0 else 128 - code
    finally:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(signum)
        stop.cancel()
        wait.cancel()
        await asyncio.gather(stop, wait, return_exceptions=True)
