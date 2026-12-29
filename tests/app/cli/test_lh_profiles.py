# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Long-horizon ACP homes load through iCode's ordinary profile and tool paths."""

from __future__ import annotations

import stat
from dataclasses import replace
from pathlib import Path

import pytest

from chrys.app.cli.lh_profiles import prepare_home, select_model
from chrys.foundation.config.settings import Settings
from chrys.foundation.models.session_env import SessionEnvironment
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.files import verify_owner_only_fd
from chrys.foundation.util.env_templates import resolve_env_templates
from chrys.service.profiles.agents.registry import AgentProfileRegistry
from chrys.service.profiles.models.options import parse_chat_options, parse_http_headers
from chrys.service.profiles.models.registry import ModelProfileRegistry
from chrys.service.profiles.models.resolver import resolve_for_agent
from chrys.service.profiles.models.schema import BoundModelProfile, ModelProfile
from chrys.service.profiles.models.serializer import save_profile
from chrys.service.tools.packs import ToolBuild, assemble_tools


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ModelProfile:
    for name in ("OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "OPENAI_CUSTOM_HEADERS", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return ModelProfile(
        id="local-test",
        name="Local Test",
        model_id="test-model",
        base_url="http://127.0.0.1:8080/v1",
        api_key="test-credential",
        http_headers='{"X-Test": "test-header"}',
        stream=False,
    )


def test_select_model_uses_local_id_or_unique_name(model: ModelProfile) -> None:
    save_profile(model)
    assert select_model("local-test") == select_model("local test") == model
    save_profile(replace(model, id="duplicate"))
    save_profile(replace(model, id="draft", name="Draft", model_id=""))
    for selector in ("Local Test", "draft", "missing", "pkg@source:model/test"):
        with pytest.raises(ValueError, match="configured local") as error:
            select_model(selector)
        assert model.api_key not in str(error.value)
    assert select_model("local-test") == model


def test_profile_connection_survives_isolated_environment(
    model: ModelProfile, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = replace(
        model,
        base_url="",
        api_key="{{LH_TEST_KEY}}",
        http_headers='{"X-Test":"Bearer {{LH_TEST_VALUE}}"}',
        chat_options='{"extra_headers":{"X-Extra":"{{LH_TEST_VALUE}}"},"temperature":0.1}',
    )
    source = save_profile(profile)
    value = 'quoted "value" with {{!literal}} and {{NESTED}}'
    with monkeypatch.context() as env:
        env.setenv("OPENAI_BASE_URL", model.base_url)
        env.setenv("OPENAI_API_KEY", "lower-priority")
        env.setenv("LH_TEST_KEY", model.api_key)
        env.setenv("LH_TEST_VALUE", value)
        selected = select_model(model.id)
    prepare_home(tmp_path, selected)
    models = ModelProfileRegistry()
    models.load_all(tmp_path / ".chrys" / "models")
    loaded = models.get(model.id)
    assert loaded is not None
    assert loaded.base_url == model.base_url
    assert loaded.api_key == model.api_key
    assert parse_http_headers(loaded) == {"X-Test": f"Bearer {value}"}
    assert parse_chat_options(loaded) == {"extra_headers": {"X-Extra": value}, "temperature": 0.1}
    assert model.api_key not in source.read_text(encoding="utf-8")


def test_provider_specific_fallback_and_keyless_endpoint(model: ModelProfile, monkeypatch: pytest.MonkeyPatch) -> None:
    save_profile(replace(model, api_key=""))
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unused.invalid")
    assert select_model(model.id).base_url == model.base_url
    assert select_model(model.id).api_key == ""
    save_profile(replace(model, provider="deepseek-openai", api_key="", base_url=""))
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "token-{{LITERAL}}")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", model.base_url)
    selected = select_model(model.id)
    assert selected.base_url == model.base_url
    assert resolve_env_templates(selected.api_key, location="test", allow_commands=False) == "token-{{LITERAL}}"


@pytest.mark.parametrize(
    "changes",
    [
        {"api_key": "{{!echo secret-test}}"},
        {"api_key": "{{MISSING_LH_TEST_ENV}}"},
        {"http_headers": '{"X-Header":"{{!echo secret-test}}"}'},
        {"chat_options": '{"extra_headers":{"X-Header":"{{!echo secret-test}}"}}'},
        {"base_url": "{{SECRET_URL}}"},
        {"base_url": "   "},
        {"http_headers": '{"X-Header":{"unexpected":"secret-test"}}'},
        {"http_headers": "secret-test"},
    ],
)
def test_unsupported_connection_fails_without_disclosing_values(
    model: ModelProfile, monkeypatch: pytest.MonkeyPatch, changes: dict[str, str]
) -> None:
    monkeypatch.delenv("MISSING_LH_TEST_ENV", raising=False)
    save_profile(replace(model, **changes))
    with pytest.raises(ValueError) as error:
        select_model(model.id)
    assert "secret-test" not in str(error.value)
    assert model.api_key not in str(error.value)


def test_sdk_only_environment_cannot_silently_change_identity(
    model: ModelProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_profile(model)
    monkeypatch.setenv("OPENAI_PROJECT_ID", "secret-test")
    with pytest.raises(ValueError, match="OPENAI_PROJECT_ID") as error:
        select_model(model.id)
    assert "secret-test" not in str(error.value)


def test_home_contains_only_the_selected_profile_and_private_role_files(tmp_path: Path, model: ModelProfile) -> None:
    save_profile(model)
    save_profile(replace(model, id="unrelated", name="Other"))
    prepare_home(tmp_path, select_model(model.id))
    config = tmp_path / ".chrys"
    models = ModelProfileRegistry()
    assert models.load_all(config / "models") == 1
    assert models.get(model.id) == model
    for directory in (config, config / "agents", config / "models"):
        if not get_platform().is_windows:
            assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    for path in config.glob("*/*.yaml"):
        with path.open("rb") as file:
            verify_owner_only_fd(file.fileno())
        if not get_platform().is_windows:
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
        if path.parent.name == "agents":
            contents = path.read_text(encoding="utf-8")
            assert model.api_key not in contents
            assert "test-header" not in contents


def test_home_refuses_unsafe_or_managed_model_before_writing(tmp_path: Path, model: ModelProfile) -> None:
    managed = BoundModelProfile(id="bound", name="Bound", model_id="test", binding="plugin", key_env="API_KEY")
    for invalid in (replace(model, id=f"../{model.api_key}"), managed):
        with pytest.raises(ValueError) as error:
            prepare_home(tmp_path, invalid)
        assert model.api_key not in str(error.value)
    assert not (tmp_path / ".chrys").exists()


@pytest.fixture
def roles(tmp_path: Path, model: ModelProfile) -> AgentProfileRegistry:
    prepare_home(tmp_path, model)
    other = tmp_path / "second"
    other.mkdir()
    prepare_home(other, model)
    agents = AgentProfileRegistry()
    agents.load_all(tmp_path / ".chrys" / "agents")
    for name in ("LH-Worker", "LH-Reviewer"):
        path = Path(".chrys", "agents", f"{name}.yaml")
        assert (tmp_path / path).read_bytes() == (other / path).read_bytes()
    return agents


async def test_role_model_and_tool_availability(
    roles: AgentProfileRegistry, tmp_path: Path, model: ModelProfile
) -> None:
    models = ModelProfileRegistry()
    models.load_all(tmp_path / ".chrys" / "models")
    settings = Settings()
    ids = set()
    for name in ("LH-Worker", "LH-Reviewer"):
        agent = roles.resolve_selector(name)
        assert agent is not None
        assert agent.id and agent.id not in ids
        ids.add(agent.id)
        assert agent.approval.default == "auto"
        assert not agent.sub_agents.agents
        assert agent.model.profile_id == model.id
        assert resolve_for_agent(models, settings, agent) == model
        tools = await assemble_tools(
            ToolBuild(tools=agent.tools, agent_name=name, runtime=SessionEnvironment.capture(), settings=settings)
        )
        assert set(tools.by_pack) == {"filesystem.read", "filesystem.write", "shell", "search", "todo", "sleep"}
        assert {"read_file", "write_file", "edit_file", "grep", "glob", "todo_write"} <= {t.name for t in tools.tools}
