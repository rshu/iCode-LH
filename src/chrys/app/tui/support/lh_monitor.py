# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Bounded, offline progress snapshots for the long-horizon screen."""

from __future__ import annotations

import errno
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Literal

from chrys.foundation.platform.files import secure_open_owner_verified_binary
from chrys.foundation.util.session_ids import SESSION_SHORT_ID_LEN, normalized_session_id

_MAX_RECEIPT_BYTES = 4 * 1024 * 1024
_MAX_ENTRIES_PER_ROLE = 4096
_TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,254}")


@dataclass(frozen=True, slots=True)
class Receipt:
    task_id: str
    trial_id: str
    work_id: str
    revision: int
    status: str
    stop_reason: str
    verification: str
    internal_accepted: bool
    delivered: bool


@dataclass(frozen=True, slots=True)
class TrialSnapshot:
    worker_calls: int = 0
    reviewer_calls: int = 0
    latest_role: Literal["worker", "reviewer", ""] = ""
    receipt: Receipt | None = None
    malformed: bool = False


def _token(value: object, *, optional: bool = False) -> str:
    if optional and (value is None or value == ""):
        return ""
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise ValueError("Invalid trial identifier or status")
    return value


def _read_receipt(path: Path) -> Receipt:
    # Read one extra byte to catch a concurrent append, without trusting stat's size.
    with secure_open_owner_verified_binary(path) as stream:
        payload = stream.read(_MAX_RECEIPT_BYTES + 1)
    if len(payload) > _MAX_RECEIPT_BYTES:
        raise ValueError("Oversized trial selection")
    data = json.loads(payload.decode("utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "chrys-acp-pact/benchmark-result/v1":
        raise ValueError("Unknown trial selection")
    revision = data.get("revision")
    if type(revision) is not int or not 0 <= revision <= sys.maxsize:
        raise ValueError("Invalid trial revision")
    accepted = data.get("internal_accepted", False)
    delivered = data.get("delivered", False)
    if not isinstance(accepted, bool) or not isinstance(delivered, bool):
        raise ValueError("Invalid trial result")
    verification = data.get("public_verification")
    if verification is not None and not isinstance(verification, dict):
        raise ValueError("Invalid trial verification")
    return Receipt(
        task_id=_token(data.get("task_id")),
        trial_id=_token(data.get("trial_id")),
        work_id=_token(data.get("work_id")),
        revision=revision,
        status=_token(data.get("status"), optional=True),
        stop_reason=_token(data.get("stop_reason"), optional=True),
        verification=_token(verification.get("status") if verification else None, optional=True),
        internal_accepted=accepted,
        delivered=delivered,
    )


def _sessions(path: Path) -> tuple[int, int]:
    """Each ACP role call opens a new session. Inspect directory metadata only."""
    if sys.platform == "win32":
        # Controller processes and descriptor-relative directory scans require POSIX.
        return 0, 0
    count = latest = 0
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        # Pin each directory while opening the next. A concurrent symlink swap
        # must never redirect the scan into an unrelated session root.
        directory = os.open(path.anchor, flags)
        try:
            for part in path.parts[1:]:
                child = os.open(part, flags, dir_fd=directory)
                os.close(directory)
                directory = child
            with os.scandir(directory) as entries:
                for entry in islice(entries, _MAX_ENTRIES_PER_ROLE):
                    if len(entry.name) != SESSION_SHORT_ID_LEN or normalized_session_id(entry.name) is None:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        count += 1
                        latest = max(latest, info.st_mtime_ns)
        finally:
            os.close(directory)
    except OSError, ValueError:
        pass
    return count, latest


def inspect_trial(output: Path) -> TrialSnapshot:
    """Run off the UI thread. Missing evidence is normal until the controller starts."""
    output = output.absolute()
    sessions = output / "chrys-sessions"
    workers, worker_time = _sessions(sessions / "worker" / "sessions")
    reviewers, reviewer_time = _sessions(sessions / "reviewer" / "sessions")
    latest: Literal["worker", "reviewer", ""] = ""
    if worker_time > reviewer_time:
        latest = "worker"
    elif reviewer_time > worker_time:
        latest = "reviewer"
    receipt = None
    malformed = False
    try:
        receipt = _read_receipt(output / "selection.json")
    except OSError as exc:
        malformed = exc.errno != errno.ENOENT
    except ValueError, RecursionError:
        malformed = True
    return TrialSnapshot(workers, reviewers, latest, receipt, malformed)
