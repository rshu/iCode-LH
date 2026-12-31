# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Prepare the private iCode home used by a long-horizon run's ACP processes."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from typing import TYPE_CHECKING

from chrys.foundation.platform.files import atomic_write_owner_only_text, create_owner_only_directory
from chrys.foundation.text.yaml_io import dump_yaml
from chrys.foundation.util.env_templates import EnvVarResolutionError, resolve_env_templates
from chrys.service.llm.model_list import ConnectionSnapshot, resolve_model_connection
from chrys.service.llm.providers import PROVIDERS
from chrys.service.profiles.agents.schema import AgentProfile, ModelConfig, ToolsConfig
from chrys.service.profiles.agents.serializer import profile_to_dict as agent_profile_to_dict
from chrys.service.profiles.file_scan import is_filename_safe_profile_name
from chrys.service.profiles.models.registry import ModelProfileRegistry
from chrys.service.profiles.models.resolver import resolve_selectable_profile
from chrys.service.profiles.models.schema import BoundModelProfile
from chrys.service.profiles.models.serializer import profile_to_dict as model_profile_to_dict

if TYPE_CHECKING:
    from pathlib import Path

    from chrys.service.profiles.models.schema import ModelProfile

_ROLES = (
    (
        "LH-Worker",
        "ce61e0ad5710",
        (
            "Implement the assigned change in your checkout. Preserve unrelated work. Use the supplied verification "
            "command when present. Once it passes, check the requested scope and report changes and remaining "
            "limitations promptly. Do not repeat identical checks without a change."
        ),
    ),
    (
        "LH-Reviewer",
        "a2ecd371c058",
        (
            "Work only on the review step requested in this call. Treat the project and candidate as read-only. "
            "For clarification, synthesis and goal definition, use the supplied evidence. Investigate only "
            "unresolved questions, then return the requested result promptly. Do not implement the task. "
            "When asked to verify a candidate, run relevant checks in the assigned checkout, keep any probes "
            "in a temporary directory, and report reproducible failures and evidence for your verdict."
        ),
    ),
)


def _literal(value: str) -> str:
    # ACP loads the temporary YAML through the normal template resolver. A
    # credential containing braces must stay data on that second pass.
    return value.replace("{{", "{{{{").replace("}}", "}}}}")


def _freeze_options(raw: str, field: str) -> str:
    """Expand JSON string values before the controller drops the parent environment."""
    if not raw:
        return ""
    try:
        options = json.loads(raw)
    except TypeError, ValueError:
        raise ValueError(f"Model {field} must be a JSON object.") from None
    if not isinstance(options, dict):
        raise ValueError(f"Model {field} must be a JSON object.")
    headers = options if field == "http_headers" else options.get("extra_headers", {})
    if not isinstance(headers, dict) or not all(isinstance(value, str) for value in headers.values()):
        raise ValueError(f"Model headers in {field} must be a JSON object with string values.")

    def freeze(value: object) -> object:
        if isinstance(value, str):
            return _literal(resolve_env_templates(value, location=field, allow_commands=False))
        if isinstance(value, dict):
            return {k: freeze(v) for k, v in value.items()}
        if isinstance(value, list):
            return [freeze(v) for v in value]
        return value

    frozen = freeze(options)
    return raw if frozen == options else json.dumps(frozen)


def select_model(selector: str) -> ModelProfile:
    """Resolve a local model and freeze its connection for the isolated ACP environment."""
    registry = ModelProfileRegistry()
    registry.load_all()
    model = resolve_selectable_profile(registry, selector)
    if model is None or isinstance(model, BoundModelProfile):
        raise ValueError("Choose a configured local iCode model by ID or unique name.")
    provider = PROVIDERS.get(model.provider)
    if provider is None:  # The in-process mock has no provider connection.
        return model
    if model.base_url != model.base_url.strip() or model.api_key != model.api_key.strip():
        raise ValueError("Remove leading or trailing whitespace from the model base URL and API key.")
    sdk_settings = (
        ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS")
        if provider.sdk == "anthropic"
        else ("OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "OPENAI_CUSTOM_HEADERS")
    )
    for name in sdk_settings:
        if os.environ.get(name):
            raise ValueError(f"iCode-LH cannot inherit {name}. Configure the required headers in the model profile.")
    try:
        connection = resolve_model_connection(
            ConnectionSnapshot(provider=model.provider, base_url=model.base_url, api_key=model.api_key)
        )
        headers = _freeze_options(model.http_headers, "http_headers")
        options = _freeze_options(model.chat_options, "chat_options")
    except EnvVarResolutionError:
        raise ValueError(
            "Cannot resolve a model credential or option. Set the referenced environment variables and use "
            "literal values or {{ENV_VAR}} placeholders. Credential commands are unsupported in iCode-LH."
        ) from None
    if not connection.base_url or "{{" in connection.base_url or "}}" in connection.base_url:
        raise ValueError("Set a literal provider base URL in the model profile or provider environment.")
    return replace(
        model,
        base_url=connection.base_url,
        api_key=_literal(connection.api_key),
        http_headers=headers,
        chat_options=options,
    )


def prepare_home(home: Path, model: ModelProfile) -> None:
    """Populate an empty temporary home with one model and two independent agents."""
    if isinstance(model, BoundModelProfile) or not is_filename_safe_profile_name(model.id):
        raise ValueError("The selected model cannot be saved as a local profile.")
    config = home.resolve(strict=True) / ".chrys"
    models = config / "models"
    agents = config / "agents"
    for directory in (config, models, agents):
        create_owner_only_directory(directory)

    atomic_write_owner_only_text(models / f"{model.id}.yaml", dump_yaml(model_profile_to_dict(model)))
    for name, profile_id, instructions in _ROLES:
        agent = AgentProfile(
            name=name,
            id=profile_id,
            instructions=(
                f"{instructions} Keep all writes inside the assigned workspace. "
                "When the prompt specifies a response format, return only that format, including any required markers."
            ),
            tools=ToolsConfig(builtins=["filesystem.read", "filesystem.write", "shell", "search", "todo"]),
            model=ModelConfig(profile_id=model.id),
        )
        atomic_write_owner_only_text(agents / f"{name}.yaml", dump_yaml(agent_profile_to_dict(agent)))
