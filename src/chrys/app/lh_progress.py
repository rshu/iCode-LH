# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Estimate trial progress for the CLI and TUI from ACP session directory metadata."""

from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Final, Literal

from chrys.foundation.util.session_ids import SESSION_SHORT_ID_LEN, normalized_session_id

MAX_ENTRIES_PER_ROLE: Final = 4096


@dataclass(frozen=True, slots=True)
class TrialProgress:
    """Role call counts and the role with the most recent session directory."""

    worker_calls: int = 0
    reviewer_calls: int = 0
    latest_role: Literal["worker", "reviewer", ""] = ""


def _role_sessions(path: Path, *, limit: int) -> tuple[int, int | None]:
    """Count role directories and return their newest mtime, including epoch zero."""
    if sys.platform == "win32":
        # Descriptor-relative directory scans require POSIX.
        return 0, None
    count = 0
    latest: int | None = None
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
                for entry in islice(entries, limit):
                    if len(entry.name) != SESSION_SHORT_ID_LEN or normalized_session_id(entry.name) is None:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        count += 1
                        if latest is None or info.st_mtime_ns > latest:
                            latest = info.st_mtime_ns
        finally:
            os.close(directory)
    except OSError, ValueError:
        pass
    return count, latest


def _latest_role(worker_time: int | None, reviewer_time: int | None) -> Literal["worker", "reviewer", ""]:
    if worker_time is not None and (reviewer_time is None or worker_time > reviewer_time):
        return "worker"
    if reviewer_time is not None and (worker_time is None or reviewer_time > worker_time):
        return "reviewer"
    return ""


def read_progress(output: Path, *, limit: int | None = None) -> TrialProgress:
    """Scan the output directory's role sessions without opening any transcript."""
    cap = MAX_ENTRIES_PER_ROLE if limit is None else min(limit, MAX_ENTRIES_PER_ROLE)
    sessions = output.absolute() / "chrys-sessions"
    workers, worker_time = _role_sessions(sessions / "worker" / "sessions", limit=cap)
    reviewers, reviewer_time = _role_sessions(sessions / "reviewer" / "sessions", limit=cap)
    return TrialProgress(workers, reviewers, _latest_role(worker_time, reviewer_time))
