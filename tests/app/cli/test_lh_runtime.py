# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""The wrapper waits for a graceful controller export and distinguishes a forced stop."""

from __future__ import annotations

import asyncio
import signal
from unittest.mock import Mock

import pytest

from chrys.app.cli import lh_runtime


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("timeout", [False, True])
async def test_stop_forwards_once_and_reports_checkpoint_timeout(
    monkeypatch: pytest.MonkeyPatch, capsys, signum: int, timeout: bool
) -> None:
    loop = asyncio.get_running_loop()
    callbacks = {}
    monkeypatch.setattr(loop, "add_signal_handler", lambda sig, fn, arg: callbacks.update({sig: (fn, arg)}))
    monkeypatch.setattr(loop, "remove_signal_handler", callbacks.pop)
    process = Mock(spec=asyncio.subprocess.Process)
    process.returncode = None
    export = asyncio.Event()

    async def finish() -> int:
        # Drain duplicate shutdown requests before finishing the simulated export.
        for sig in (signum, signal.SIGTERM):
            handler, arg = callbacks[sig]
            handler(arg)
        await export.wait()
        process.returncode = 0
        return 0

    process.wait.side_effect = finish
    if timeout:
        monkeypatch.setattr(lh_runtime, "CONTROLLER_STOP_GRACE_SECONDS", 0)
    else:
        loop.call_soon(export.set)
    code = await lh_runtime._wait_for_controller(process)
    process.send_signal.assert_called_once_with(signum)
    assert not callbacks
    diagnostic = capsys.readouterr().err
    if timeout:
        assert code == 124
        assert lh_runtime.STOP_TIMEOUT_MESSAGE in diagnostic
    else:
        assert code == 128 + signum
        assert not diagnostic


@pytest.mark.parametrize("already_exited", [False, True])
async def test_stop_vetoes_retry_even_if_controller_exits_at_the_same_time(
    monkeypatch: pytest.MonkeyPatch, already_exited: bool
) -> None:
    loop = asyncio.get_running_loop()
    callbacks = {}
    monkeypatch.setattr(loop, "add_signal_handler", lambda sig, fn, arg: callbacks.update({sig: (fn, arg)}))
    monkeypatch.setattr(loop, "remove_signal_handler", callbacks.pop)
    process = Mock(spec=asyncio.subprocess.Process)
    process.returncode = 3 if already_exited else None
    process.send_signal.side_effect = ProcessLookupError

    async def finish() -> int:
        handler, arg = callbacks[signal.SIGINT]
        handler(arg)
        process.returncode = 3
        return 3

    process.wait.side_effect = finish
    assert await lh_runtime._wait_for_controller(process) == 130
    assert process.send_signal.call_count == (0 if already_exited else 1)
    assert not callbacks
