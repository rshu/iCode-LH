# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Launch the interactive app without starting any unattended work."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Button, TextArea

from chrys.app.tui.screens.long_horizon import LongHorizonScreen
from chrys.app.tui.widgets import EnhancedInput
from chrys.service.llm.mock import MockChatClient
from tests.app.tui.behaviors.test_app_startup import workspace_argv as workspace_argv
from tests.orchestration import _session_host_helpers as helpers
from tests.support.tui_app_harness import await_engine_startup
from tests.support.tui_helpers import click_when_settled
from tests.support.waiting import wait_for


@pytest.mark.parametrize("entry", ["bare", "project", "chat"])
def test_tui_long_horizon_startup(workspace_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str) -> None:
    _, launch, _ = workspace_argv
    client = MockChatClient()
    helpers._patch_runtime(monkeypatch, [client], [])
    project = tmp_path / "my project" if entry == "project" else tmp_path
    project.mkdir(exist_ok=True)
    args = {"bare": [], "project": ["-C", str(project)], "chat": ["--chat"]}[entry]

    async def examine(app, pilot):
        await await_engine_startup(app, pilot)
        main = app._main_screen
        assert main is not None
        if entry == "chat":
            await wait_for(lambda: app.screen is main, pilot=pilot, description="direct chat startup")
        else:
            await wait_for(
                lambda: isinstance(app.screen, LongHorizonScreen) and app.screen.is_mounted,
                pilot=pilot,
                description="long-horizon task editor at startup",
            )
            panel = app.screen
            assert panel.focused is panel.query_one("#lh-prompt", TextArea)
            assert Path(panel.query_one("#lh-workdir", EnhancedInput).value).samefile(project)
            if entry == "project":
                assert panel.query_one("#lh-model", EnhancedInput).value == "mock-profile"
            assert str(panel.query_one("#lh-close", Button).label) == "Chat"
            await pilot.press("escape")
            await wait_for(lambda: app.screen is main, pilot=pilot, description="chat after Escape")

        await pilot.press("/", "l", "h", "enter")
        await wait_for(lambda: isinstance(app.screen, LongHorizonScreen) and app.screen.is_mounted, pilot=pilot)
        await click_when_settled(pilot, "#lh-close")
        await wait_for(lambda: app.screen is main, pilot=pilot, description="chat after closing the panel")
        assert main._lh_session.current is None
        assert client.call_count == 0

    launch(args, examine, with_profiles=entry != "bare")
