# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""The TUI owns the trial CLI, never the controller's terminal or private logs."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

from chrys.app.cli import lh_runtime
from chrys.app.tui.support import lh_process
from chrys.app.tui.support.lh_process import TrialExit, run_trial
from chrys.foundation import guard
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.process import managed_subprocess
from chrys.foundation.sandbox.selection import SandboxSelection
from tests.support.waiting import ENGINE_TURN_TIMEOUT, wait_for

_ARGS = ["run", "--allow-unattended", "--task", "task with spaces.md", "--verify=echo 'a && b'"]


@pytest.fixture
def child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if get_platform().is_windows:
        pytest.skip("The long-horizon CLI supports macOS and Linux")
    for name in ("HOME", "USERPROFILE", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))

    def install(script: str) -> None:
        def spawn(*argv, **kwargs):
            assert argv == (str(Path(sys.executable).with_name("icode")), "lh", *_ARGS)
            assert kwargs["stdin"] == kwargs["stdout"] == subprocess.DEVNULL
            assert kwargs["stderr"] == subprocess.PIPE
            return managed_subprocess(sys.executable, "-I", "-c", script, **kwargs)

        monkeypatch.setattr(lh_process, "managed_subprocess", spawn)

    return install


async def test_preflight_rejects_unconfirmed_stopped_and_sandboxed_launches(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_spawn(*args, **kwargs):
        pytest.fail("No child should start")

    monkeypatch.setattr(lh_process, "managed_subprocess", no_spawn)
    event = asyncio.Event()
    assert (await run_trial(["run"], event)).code == 2
    monkeypatch.setattr(guard, "status", lambda: guard.GuardStatus(requested=True))
    assert "sandbox" in (await run_trial(_ARGS, event)).error
    monkeypatch.setattr(guard, "status", guard.GuardStatus)
    monkeypatch.setattr(guard, "startup_fork_selection", lambda: SandboxSelection("jiuwenbox", True))
    assert "sandbox" in (await run_trial(_ARGS, event)).error
    event.set()
    assert await run_trial(_ARGS, event) == TrialExit(130, stopped=True)


async def test_launch_failure_hides_system_message(child, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args, **kwargs):
        raise FileNotFoundError("private-token")

    monkeypatch.setattr(lh_process, "managed_subprocess", fail)
    result = await run_trial(_ARGS, asyncio.Event())
    assert result.code != 0 and not result.stopped
    assert "icode lh doctor" in result.error and "private-token" not in result.error


@pytest.mark.parametrize(
    ("first", "code", "expected"),
    [
        ("iCode-LH: The task file is empty.", 1, "The task file is empty."),
        ("iCode-LH: The saved revision changed. Reload the trial before resuming.", 1, "The saved revision changed."),
        ("iCode-LH: Controller checkout missing at /private-token", 1, "Controller checkout missing"),
        ("iCode-LH: Both agents can edit files and execute shell commands without approval.", 3, ""),
        ("iCode-LH: private-token", 2, ""),
        ("private-token" * 1000, 1, ""),
        ("iCode-LH: The task file is empty.", 0, ""),
    ],
)
async def test_bounded_output_and_only_first_safe_diagnostic(
    child, capfd, first: str, code: int, expected: str
) -> None:
    child(
        f"""import sys
assert sys.stdin.read() == ""
print("private-token" * 100000)
print({first!r}, file=sys.stderr)
print("iCode-LH: The task file is empty.", file=sys.stderr)
print("private-token" * 100000, file=sys.stderr)
sys.exit({code})
"""
    )
    async with asyncio.timeout(ENGINE_TURN_TIMEOUT):
        result = await run_trial(_ARGS, asyncio.Event())
    assert result.code == code and not result.stopped
    assert result.error.startswith(expected) if expected else not result.error
    output = capfd.readouterr()
    assert "private-token" not in output.out + output.err + result.error


def test_stop_allows_slow_exports_before_the_tui_reaps_the_cli() -> None:
    assert 30 < lh_runtime.CONTROLLER_STOP_GRACE_SECONDS < lh_process._STOP_GRACE_SECONDS
    assert lh_process._STOP_GRACE_SECONDS - lh_runtime.CONTROLLER_STOP_GRACE_SECONDS >= 5


@pytest.mark.parametrize("mode", ["stop", "cancel", "ignore", "controller_timeout"])
async def test_stop_reaps_the_child_even_if_it_ignores_termination(
    child, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    ready = tmp_path / "pid"
    signalled = tmp_path / "signalled"
    child(
        f"""import os, signal
from pathlib import Path
def stop(signum, frame):
    Path({str(signalled)!r}).touch()
    if {mode!r} == "controller_timeout":
        raise SystemExit(124)
    if {mode!r} != "ignore":
        raise SystemExit(130)
signal.signal(signal.SIGINT, stop)
Path({str(ready)!r}).write_text(str(os.getpid()), encoding="utf-8")
while True:
    signal.pause()
"""
    )
    monkeypatch.setattr(lh_process, "_STOP_GRACE_SECONDS", 0.5 if mode == "ignore" else 5)
    stop = asyncio.Event()
    task = asyncio.create_task(run_trial(_ARGS, stop))
    try:
        await wait_for(
            lambda: (ready.exists() and ready.stat().st_size) or task.done(),
            timeout=ENGINE_TURN_TIMEOUT,
            description="trial signal handler installed",
        )
        assert not task.done()
        process = psutil.Process(int(await asyncio.to_thread(ready.read_text, encoding="utf-8")))
        if mode == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            stop.set()
            result = await task
            if mode == "stop":
                assert result == TrialExit(130, stopped=True)
            else:
                assert result == TrialExit(124, lh_runtime.STOP_TIMEOUT_MESSAGE)
        assert not process.is_running()
        assert signalled.exists()
    finally:
        stop.set()
        await asyncio.gather(task, return_exceptions=True)
