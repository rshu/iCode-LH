# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Run the installed long-horizon CLI without sharing the TUI's terminal."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from chrys.app.cli.lh_runtime import CONTROLLER_STOP_GRACE_SECONDS, STOP_TIMEOUT_CODE, STOP_TIMEOUT_MESSAGE
from chrys.foundation import guard
from chrys.foundation.branding import APP_COMMAND
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.process import managed_subprocess
from chrys.foundation.util.once_close import finish_close

# Allow the CLI to reap its controller group and remove the temporary model home.
_STOP_GRACE_SECONDS = CONTROLLER_STOP_GRACE_SECONDS + 15.0
_CLI_ERRORS = (
    "Choose a configured local iCode model by ID or unique name.",
    "Use a new or empty --output directory for a fresh run.",
    "The output directory belongs to a different trial.",
    "The saved revision changed. Reload the trial before resuming.",
    "--output must be a real directory.",
    "--output must be separate from the workspace, controller and iCode configuration.",
    "The workspace must be separate from the controller and iCode configuration.",
    "The task file is empty.",
    "Controller code or dependencies have local changes. Use a clean, pinned checkout.",
    "The external controller cannot enforce the selected iCode sandbox. Run in an isolated host.",
)


@dataclass(frozen=True, slots=True)
class TrialExit:
    code: int
    error: str = ""
    stopped: bool = False


async def _diagnostic(stream: asyncio.StreamReader) -> str:
    """Only the CLI's first line precedes controller output. Never relay free-form errors."""
    line = b""
    # StreamReader discards the over-limit line prefix before raising.
    with contextlib.suppress(ValueError):
        line = await stream.readline()
    while await stream.read(64 * 1024):
        pass
    if not line.startswith(b"iCode-LH: "):
        return ""
    detail = line.removeprefix(b"iCode-LH: ").rstrip().decode("utf-8", errors="replace")
    if detail in _CLI_ERRORS:
        return detail
    if detail.startswith("Controller checkout missing at "):
        return "Controller checkout missing. Set the controller path or ICODE_LH_CONTROLLER."
    if detail.startswith(("Expected controller revision ", "Controller or ACP dependencies unavailable.")):
        return f"Check the controller revision and ACP installation with {APP_COMMAND} lh doctor."
    if detail.startswith(("Cannot resolve a model credential", "iCode-LH cannot inherit ")):
        return "Check the model's credential and header settings. Credential commands are unsupported."
    return ""


async def _retire(
    process: asyncio.subprocess.Process,
    exited: asyncio.Task[int],
    requested: asyncio.Task[bool],
    diagnostic: asyncio.Task[str],
) -> None:
    requested.cancel()
    try:
        if process.returncode is None:
            # Before the CLI installs its forwarding handlers, SIGINT still
            # unwinds the temporary home containing the model credentials.
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(signal.SIGINT)
            # Process.wait() can still be waiting for stderr EOF after the CLI
            # has exited. A descendant retaining the pipe must not delay Stop.
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(_STOP_GRACE_SECONDS):
                    while process.returncode is None and not exited.done():
                        await asyncio.wait({exited}, timeout=1)
        if process.returncode is not None:
            await asyncio.wait({diagnostic}, timeout=1)
    finally:
        exited.cancel()
        diagnostic.cancel()
        await asyncio.gather(exited, requested, diagnostic, return_exceptions=True)


async def run_trial(arguments: list[str], stop: asyncio.Event) -> TrialExit:
    """Run one confirmed trial. Cancellation drains the child before propagating."""
    if stop.is_set():
        return TrialExit(130, stopped=True)
    if arguments[:1] != ["run"] or "--allow-unattended" not in arguments:
        return TrialExit(2, "Confirm unattended execution before starting the trial.")
    inherited = guard.startup_fork_selection()
    if guard.status().requested or guard.confined() or (inherited and (inherited.enabled or inherited.problem)):
        return TrialExit(1, "The long-horizon controller cannot enforce the current sandbox.")
    try:
        platform = get_platform()
        if not (platform.is_linux or platform.is_macos):
            return TrialExit(1, "Long-horizon trials require Linux or macOS.")
        executable = Path(sys.executable).with_name(APP_COMMAND)
        # Keep the normal CLI entrypoint and its sandbox checks. Evidence comes
        # from the trial directory. Neither output stream is safe to display.
        async with managed_subprocess(
            str(executable),
            "lh",
            *arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            limit=4096,
        ) as process:
            if process.stderr is None:
                raise OSError("Missing CLI error stream")
            exited = asyncio.create_task(process.wait())
            requested = asyncio.create_task(stop.wait())
            diagnostic = asyncio.create_task(_diagnostic(process.stderr))
            try:
                # A descendant can keep stderr open after the CLI exits. In
                # that case Process.wait() still waits for the pipe's EOF.
                while process.returncode is None:
                    done, _ = await asyncio.wait((exited, requested), timeout=1, return_when=asyncio.FIRST_COMPLETED)
                    if done:
                        break
                stopped = process.returncode is None
            finally:
                await finish_close(asyncio.create_task(_retire(process, exited, requested, diagnostic)))
            if stopped and process.returncode in (None, STOP_TIMEOUT_CODE):
                # Returning here lets managed_subprocess reap a stuck CLI.
                return TrialExit(STOP_TIMEOUT_CODE, STOP_TIMEOUT_MESSAGE)
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        return TrialExit(1, f"Could not start the trial. Check that {APP_COMMAND} lh doctor runs in this installation.")

    code = process.returncode
    if code is None:
        return TrialExit(1, "Trial exit could not be confirmed. Check the output directory before restarting.")
    if code < 0:
        code = 128 - code
    if stopped or code == 0:
        return TrialExit(code, stopped=stopped)
    error = "" if diagnostic.cancelled() or diagnostic.exception() else diagnostic.result()
    return TrialExit(code, error)
