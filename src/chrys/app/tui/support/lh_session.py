# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Keep one supervised controller run alive while its dialog is closed."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from chrys.app.tui.support.lh_monitor import inspect_trial
from chrys.app.tui.support.lh_process import TrialExit, run_trial
from chrys.foundation.i18n.formatting import sanitize_legacy_scalar
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.files import (
    atomic_write_owner_only_bytes,
    atomic_write_owner_only_text,
    secure_open_owner_only_binary,
)
from chrys.foundation.util.lock import FileLock

if TYPE_CHECKING:
    from collections.abc import Callable

    from chrys.app.tui.support.lh_monitor import Receipt

logger = logging.getLogger(__name__)
_HISTORY_LIMIT = 12


@dataclass(frozen=True, slots=True)
class Trial:
    """Only editable launch parameters. Authority to run and resume tokens are never persisted."""

    task: str
    workdir: str
    output: str
    task_id: str
    trial_id: str
    model: str
    verify: str = ""
    workflow: str = "suite"
    control_profile: str = "legacy"
    budget_seconds: str = ""
    max_turns: str = ""
    max_role_calls: str = ""
    turn_timeout: str = ""

    def arguments(self, resume: Receipt | None) -> list[str]:
        args = ["run", "--allow-unattended"]
        args.extend(f"--{key.replace('_', '-')}={value}" for key, value in asdict(self).items() if value)
        if resume is not None:
            args.extend((f"--work-id={resume.work_id}", f"--expected-revision={resume.revision}"))
        return args


def recent_trials() -> list[Trial]:
    """History comes only from the user's configuration directory, never a project's evidence."""
    path = get_platform().config_dir / "lh-trials.json"
    entries: list[Trial] = []
    try:
        with secure_open_owner_only_binary(path) as stream:
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            return []
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        for item in data[:_HISTORY_LIMIT]:
            if not isinstance(item, dict) or any(
                not isinstance(v, str) or not v.isprintable() or sanitize_legacy_scalar(v) != v for v in item.values()
            ):
                continue
            try:
                trial = Trial(**item)
            except TypeError:
                continue
            if trial.control_profile in ("legacy", "bounded") and trial.workflow in ("suite", "benchmark"):
                entries.append(trial)
    except OSError, ValueError, RecursionError:
        return []
    return entries


def _remember(trial: Trial) -> None:
    root = get_platform().config_dir
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    with FileLock(root / "lh-trials.lock", timeout=2):
        trials = [trial, *(t for t in recent_trials() if t.output != trial.output)]
        atomic_write_owner_only_text(root / "lh-trials.json", json.dumps([asdict(t) for t in trials[:_HISTORY_LIMIT]]))


@dataclass(slots=True)
class TrialRun:
    trial: Trial
    unsaved_prompt: str
    previous: Receipt | None
    started: float = field(default_factory=time.monotonic)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    result: TrialExit | None = None
    changed: bool = False
    save_failed: bool = False

    def matches(self, receipt: Receipt) -> bool:
        return (receipt.task_id, receipt.trial_id) == (self.trial.task_id, self.trial.trial_id) and (
            not self.previous or receipt.work_id == self.previous.work_id
        )


class LongHorizonSession:
    """Owned by the main screen. Closing a monitor never cancels the child."""

    def __init__(self) -> None:
        self.current: TrialRun | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, trial: Trial, resume: Receipt | None, prompt: str, finished: Callable[[], None]) -> TrialRun:
        if self.running:
            raise RuntimeError("A long-horizon trial is already running.")
        run = TrialRun(trial, prompt, resume)
        self.current = run
        self._task = asyncio.create_task(self._execute(run, resume, prompt, finished))
        return run

    async def _execute(self, run: TrialRun, resume: Receipt | None, prompt: str, finished: Callable[[], None]) -> None:
        trial = run.trial
        result = TrialExit(1)
        try:
            if resume is not None:
                latest = await asyncio.to_thread(inspect_trial, Path(trial.output))
                if latest.receipt != resume or (resume.task_id, resume.trial_id) != (trial.task_id, trial.trial_id):
                    run.changed = True
                    return
            if prompt:
                await asyncio.to_thread(
                    atomic_write_owner_only_bytes, Path(trial.task), prompt.encode(), create_only=True
                )
                run.unsaved_prompt = ""
            result = await run_trial(trial.arguments(resume), run.stop)
            # A rejected command must never replace an existing trial's settings.
            saved = await asyncio.to_thread(inspect_trial, Path(trial.output))
            receipt = saved.receipt
            if not receipt or not run.matches(receipt):
                return
            if result.code and receipt == resume:
                return
            try:
                await asyncio.to_thread(_remember, trial)
            except OSError:
                run.save_failed = True
        except OSError, ValueError:
            run.save_failed = True
        except Exception:
            logger.exception("Long-horizon run failed")
        finally:
            run.result = result
            finished()

    async def shutdown(self) -> None:
        if self.current is not None and self._task is not None:
            self.current.stop.set()
            await self._task
