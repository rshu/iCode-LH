# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Bounded, offline progress snapshots for the long-horizon screen."""

from __future__ import annotations

import errno
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from chrys.app.lh_progress import MAX_ENTRIES_PER_ROLE, read_progress
from chrys.app.lh_receipt import selection_summary

_MAX_ENTRIES_PER_ROLE = MAX_ENTRIES_PER_ROLE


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


def _read_receipt(output: Path) -> Receipt:
    data = selection_summary(output)
    if data["task_id"] is None or data["trial_id"] is None:
        raise ValueError("Missing identifiers for trial recovery.")
    return Receipt(
        task_id=data["task_id"],
        trial_id=data["trial_id"],
        work_id=data["work_id"],
        revision=data["revision"],
        status=data["status"] or "",
        stop_reason=data["stop_reason"] or "",
        verification=data["verification"] or "",
        internal_accepted=data["internal_accepted"] or False,
        delivered=data["delivered"] or False,
    )


def inspect_trial(output: Path) -> TrialSnapshot:
    """Run off the UI thread. Missing evidence is normal until the controller starts."""
    progress = read_progress(output, limit=_MAX_ENTRIES_PER_ROLE)
    receipt = None
    malformed = False
    try:
        receipt = _read_receipt(output.absolute())
    except OSError as exc:
        malformed = exc.errno != errno.ENOENT
    except ValueError:
        malformed = True
    return TrialSnapshot(progress.worker_calls, progress.reviewer_calls, progress.latest_role, receipt, malformed)
