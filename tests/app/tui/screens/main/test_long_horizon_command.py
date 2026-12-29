# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""The chat slash command opens the long-horizon panel with the current session's defaults."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import PropertyMock, patch

import pytest

from chrys.app.tui.support.lh_session import LongHorizonSession
from chrys.service.profiles.models.registry import ModelProfileRegistry
from chrys.service.profiles.models.schema import ModelProfile
from tests.support.tui_app_harness import make_chrys_app


@pytest.mark.usefixtures("frozen_earlier_heap")
async def test_lh_routes_to_current_project_and_only_reopens_a_monitor_during_chat(tmp_path: Path) -> None:
    models = ModelProfileRegistry()
    models.register(ModelProfile(id="local", name="My Model", model_id="vendor/model"))
    app = make_chrys_app(tmp_path / "sessions", model_registry=models)
    async with app.run_test(size=(120, 40)):
        main = app._main_screen
        assert main is not None
        suggestions = main._suggestions
        assert "lh" in {command.name for command in suggestions._visible_slash_commands()}
        main._set_workspace_cwd(str(tmp_path))
        main._set_active_model_profile_id("My Model")
        with (
            patch("chrys.app.tui.screens.long_horizon.LongHorizonScreen", autospec=True) as panel,
            patch.object(app, "push_screen") as push,
        ):
            main._set_agent_running(True)
            assert suggestions.dispatch_slash_command("/lh")
            panel.assert_not_called()
            with patch.object(LongHorizonSession, "running", new_callable=PropertyMock, return_value=True):
                assert suggestions.dispatch_slash_command("/lh")
                push.assert_called_once_with(panel.return_value)
                assert not panel.call_args.kwargs["can_launch"]()

            main._set_agent_running(False)
            panel.reset_mock()
            push.reset_mock()
            assert suggestions.dispatch_slash_command("/lh")
            panel.assert_called_once_with(
                tmp_path,
                "local",
                session=main._lh_session,
                settings_handle=main._services.settings_handle,
                locale_controller=main._locale_controller,
                can_launch=main._can_switch_app_mode,
            )
            push.assert_called_once_with(panel.return_value)
