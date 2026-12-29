# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise the long-horizon panel and the real CLI parser without calling a model."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from textual.widgets import Button, Static, TextArea

from chrys.app.cli.long_horizon import build_parser
from chrys.app.tui.screens.dialogs.confirm import ConfirmDialog
from chrys.app.tui.screens.long_horizon import LongHorizonScreen
from chrys.app.tui.support import lh_session
from chrys.app.tui.support.lh_process import TrialExit
from chrys.app.tui.widgets import EnhancedInput
from chrys.app.tui.widgets.select import Select
from chrys.foundation import guard
from chrys.foundation.config.settings import Settings
from chrys.foundation.platform import get_platform
from tests.support.secure_files import plant_owner_only_bytes
from tests.support.tui_app_harness import make_chrys_app
from tests.support.tui_helpers import click_when_settled
from tests.support.waiting import wait_for


def _selection(output: Path, task: str, trial: str, revision: int = 7) -> None:
    output.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": "chrys-acp-pact/benchmark-result/v1",
        "task_id": task,
        "trial_id": trial,
        "work_id": "work-12",
        "revision": revision,
        "status": "active",
        "stop_reason": "max_turns",
        "internal_accepted": True,
        "delivered": False,
        "public_verification": {"status": "passed"},
        "verify": "do not trust this command",
    }
    plant_owner_only_bytes(output / "selection.json", json.dumps(data).encode())


async def _open(app) -> LongHorizonScreen:
    assert app._main_screen._suggestions.dispatch_slash_command("/lh")
    await wait_for(lambda: isinstance(app.screen, LongHorizonScreen) and app.screen.is_mounted)
    return app.screen


async def test_start_hide_monitor_reopen_and_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = tmp_path / "output with spaces"
    launched = []
    complete = asyncio.Event()

    async def run(arguments: list[str], stop: asyncio.Event) -> TrialExit:
        args = build_parser().parse_args(arguments)
        launched.append(args)
        (output / "chrys-sessions" / "worker" / "sessions" / "abcdef123456").mkdir(parents=True, exist_ok=True)
        if not args.work_id:
            await wait_for(lambda: complete.is_set() or stop.is_set())
            _selection(output, args.task_id, args.trial_id)
            return TrialExit(0)
        await stop.wait()
        return TrialExit(130, stopped=True)

    monkeypatch.setattr(lh_session, "run_trial", run)
    app = make_chrys_app(tmp_path / "sessions")
    async with app.run_test(size=(90, 28)) as pilot:
        await pilot.press("/", "l", "h", "enter")
        await wait_for(lambda: isinstance(app.screen, LongHorizonScreen) and app.screen.is_mounted, pilot=pilot)
        panel = app.screen
        panel.query_one(TextArea).load_text("Fix the tests.\nKeep [x] literal.")
        panel.query_one("#lh-output", EnhancedInput).value = str(output)
        panel.query_one("#lh-workdir", EnhancedInput).value = str(tmp_path / "project")
        panel.query_one("#lh-model", EnhancedInput).value = "My Model"
        panel.query_one("#lh-max_turns", EnhancedInput).value = "3"
        panel.query_one("#lh-verify", EnhancedInput).value = "make test [literal]"
        panel.query_one("#lh-control_profile", Select).value = "bounded"
        await click_when_settled(pilot, "#lh-start")
        await wait_for(lambda: isinstance(app.screen, ConfirmDialog) and app.screen.is_mounted)
        assert "without approval" in str(app.screen.query_one("#confirm-message", Static).content)
        assert "make test [literal]" in str(app.screen.query_one("#confirm-message", Static).content)
        await pilot.press("escape")
        assert not launched and not lh_session.recent_trials()
        await click_when_settled(pilot, "#lh-start")
        await click_when_settled(pilot, "#confirm-yes")
        await wait_for(lambda: bool(launched), pilot=pilot)
        args = launched[0]
        assert args.allow_unattended and args.model == "My Model"
        assert args.work_id is None and args.expected_revision is None
        assert args.task.read_text(encoding="utf-8") == "Fix the tests.\nKeep [x] literal."
        assert args.output == output and args.max_turns == 3
        assert args.control_profile == "bounded" and args.verify == "make test [literal]"
        await click_when_settled(pilot, "#lh-close")
        assert app.screen is app._main_screen and app._main_screen.background_tasks_running
        await pilot.press("ctrl+q")
        await wait_for(lambda: isinstance(app.screen, ConfirmDialog) and app.screen.is_mounted, pilot=pilot)
        assert "selection.json" in str(app.screen.query_one("#confirm-message", Static).content)
        await click_when_settled(pilot, "#confirm-no")
        await wait_for(lambda: app.screen is app._main_screen, pilot=pilot)
        assert app._main_screen.background_tasks_running
        panel = await _open(app)
        assert not panel.query_one("#lh-start").display
        if not get_platform().is_windows:
            await wait_for(
                lambda: "Worker calls  1" in str(panel.query_one("#lh-progress", Static).content), pilot=pilot
            )
        complete.set()
        await wait_for(lambda: str(panel.query_one("#lh-start", Button).label) == "Resume", pilot=pilot)
        result = str(panel.query_one("#lh-result", Static).content)
        assert "Delivered  No" in result and "Accepted  Yes" in result and "passed" in result
        assert "work-12" in result and "max_turns" in result

    app = make_chrys_app(tmp_path / "sessions")
    async with app.run_test(size=(80, 24)) as pilot:
        panel = await _open(app)
        picker = panel.query_one("#lh-recent", Select)
        await wait_for(lambda: picker.display, pilot=pilot)
        picker.value = 0
        await wait_for(lambda: str(panel.query_one("#lh-start", Button).label) == "Resume", pilot=pilot)
        assert panel.query_one("#lh-verify", EnhancedInput).value == "make test [literal]"
        await click_when_settled(pilot, "#lh-start")
        assert len(launched) == 1
        await click_when_settled(pilot, "#confirm-yes")
        await wait_for(lambda: len(launched) == 2, pilot=pilot)
        resume = launched[-1]
        assert resume.work_id == "work-12" and resume.expected_revision == 7
        assert (resume.output, resume.task, resume.verify) == (args.output, args.task, args.verify)
        assert resume.task_id == args.task_id and resume.trial_id == args.trial_id
        await click_when_settled(pilot, "#lh-stop")
        await click_when_settled(pilot, "#confirm-yes")
        await wait_for(lambda: "Stopped" in str(panel.query_one("#lh-status", Static).content), pilot=pilot)


@pytest.mark.parametrize(("locale", "start"), [("en", "Start"), ("zh-Hans", "启动")])
async def test_import_requires_a_valid_selection_and_explicit_consent(tmp_path: Path, locale: str, start: str) -> None:
    app = make_chrys_app(tmp_path / "sessions", settings=Settings(locale=locale))
    async with app.run_test(size=(60, 24)) as pilot:
        screen = await _open(app)
        assert str(screen.query_one("#lh-start", Button).label) == start
        await click_when_settled(pilot, "#lh-start")
        assert screen.query_one("#lh-notice").display
        output = tmp_path / "imported"
        screen.query_one("#lh-output", EnhancedInput).value = str(output)
        await click_when_settled(pilot, "#lh-load")
        assert "selection.json" in str(screen.query_one("#lh-notice", Static).content)
        _selection(output, "old-task", "previous")
        await click_when_settled(pilot, "#lh-load")
        assert screen.query_one("#lh-task_id", EnhancedInput).value == "old-task"
        assert screen.query_one("#lh-verify", EnhancedInput).value == ""
        assert screen.query_one("#lh-output", EnhancedInput).disabled
        screen.query_one("#lh-task", EnhancedInput).value = "instructions.md"
        screen.query_one("#lh-model", EnhancedInput).value = "model"
        await click_when_settled(pilot, "#lh-start")
        await wait_for(lambda: isinstance(app.screen, ConfirmDialog) and app.screen.is_mounted)
        assert "work-12" in str(app.screen.query_one("#confirm-message", Static).content)
        await pilot.press("escape")
        await click_when_settled(pilot, "#lh-new")
        assert not screen.query_one("#lh-output", EnhancedInput).disabled
        assert app._main_screen._lh_session.current is None
        await click_when_settled(pilot, "#lh-close")


async def test_reject_existing_output_and_changed_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launched = []

    async def run(arguments, stop):
        launched.append(arguments)
        return TrialExit(1)

    monkeypatch.setattr(lh_session, "run_trial", run)
    app = make_chrys_app(tmp_path / "sessions")
    output = tmp_path / "saved"
    _selection(output, "old-task", "old-trial")
    async with app.run_test(size=(90, 30)) as pilot:
        panel = await _open(app)
        panel.query_one("#lh-output", EnhancedInput).value = str(output)
        panel.query_one("#lh-task", EnhancedInput).value = "task.md"
        panel.query_one("#lh-model", EnhancedInput).value = "local"
        await click_when_settled(pilot, "#lh-start")
        assert "empty output" in str(panel.query_one("#lh-notice", Static).content)
        await click_when_settled(pilot, "#lh-load")
        await click_when_settled(pilot, "#lh-start")
        await wait_for(lambda: isinstance(app.screen, ConfirmDialog) and app.screen.is_mounted)
        (output / "selection.json").unlink()
        _selection(output, "old-task", "old-trial", revision=8)
        await click_when_settled(pilot, "#confirm-yes")
        await wait_for(lambda: "changed" in str(panel.query_one("#lh-status", Static).content), pilot=pilot)
        assert not panel.query_one("#lh-result").display
        assert not lh_session.recent_trials()
        await click_when_settled(pilot, "#lh-load")
        monkeypatch.setattr(guard, "status", lambda: guard.GuardStatus(requested=True))
        await click_when_settled(pilot, "#lh-start")
        assert "sandbox" in str(panel.query_one("#lh-notice", Static).content)
        assert not launched
