# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Bounded, owner-verified long-horizon receipts shared by the CLI and TUI."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any, Never

from chrys.foundation.platform import get_platform
from chrys.foundation.platform.files import secure_open_owner_verified_binary

_MAX_RECEIPT_BYTES = 4 * 1024 * 1024
_TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,254}")


def is_trial_token(value: object) -> bool:
    return isinstance(value, str) and _TOKEN.fullmatch(value) is not None


def _reject_constant(value: str) -> Never:
    # The stdlib decoder otherwise accepts NaN and infinities outside JSON.
    raise ValueError("Invalid JSON number.")


def _check_token(value: object, *, optional: bool = False) -> None:
    if optional and (value is None or value == ""):
        return
    if not is_trial_token(value):
        raise ValueError("Invalid trial identifier or status.")


def read_selection(output: Path) -> dict[str, Any]:
    """Validate every display field. Only the recovery path needs the private data."""
    with secure_open_owner_verified_binary(output / "selection.json") as stream:
        # Check the open handle so a path swap cannot change which file is verified.
        if not get_platform().is_windows and os.fstat(stream.fileno()).st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError("The trial receipt is writable by other users.")
        payload = stream.read(_MAX_RECEIPT_BYTES + 1)
    if len(payload) > _MAX_RECEIPT_BYTES:
        raise ValueError("Oversized trial selection.")
    try:
        data = json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
    except ValueError, RecursionError:
        raise ValueError("Malformed iCode-LH selection.json.") from None
    if not isinstance(data, dict) or data.get("schema") != "chrys-acp-pact/benchmark-result/v1":
        raise ValueError("Unrecognized iCode-LH selection.json.")
    _check_token(data.get("work_id"))
    # Older status records may omit task and trial IDs. Resume still requires both.
    for field in ("task_id", "trial_id"):
        if field in data:
            _check_token(data[field])
    revision = data.get("revision")
    if type(revision) is not int or not 0 <= revision <= sys.maxsize:
        raise ValueError("Invalid trial revision.")
    for field in ("internal_accepted", "delivered"):
        if field in data and not isinstance(data[field], bool):
            raise ValueError("Invalid trial result.")
    for field in ("status", "stop_reason"):
        _check_token(data.get(field), optional=True)
    verification = data.get("public_verification")
    if verification is not None:
        if not isinstance(verification, dict):
            raise ValueError("Invalid trial verification.")
        _check_token(verification.get("status"), optional=True)
    return data


def selection_summary(output: Path) -> dict[str, Any]:
    """Project only the public scalar fields, preserving missing values as JSON null."""
    data = read_selection(output)
    fields = ("task_id", "trial_id", "work_id", "revision", "status", "stop_reason", "internal_accepted", "delivered")
    summary = {key: data.get(key) for key in fields}
    summary["verification"] = (data.get("public_verification") or {}).get("status")
    return summary
