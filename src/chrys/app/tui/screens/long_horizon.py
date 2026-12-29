# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Start, observe and resume long-horizon trials at launch or from chat."""

from __future__ import annotations

import asyncio
import math
import re
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.widgets import Button, Static, TextArea

from chrys.app.tui import lh_text as t
from chrys.app.tui.binding_display import CLOSE_BINDING, localized_binding
from chrys.app.tui.i18n import render_str, widget_localizer
from chrys.app.tui.screens.dialogs.base import BaseDialog
from chrys.app.tui.screens.dialogs.confirm import ConfirmDialog
from chrys.app.tui.support.lh_monitor import TrialSnapshot, inspect_trial
from chrys.app.tui.support.lh_session import LongHorizonSession, Trial, TrialRun, recent_trials
from chrys.app.tui.widgets import DialogButtonRow, DialogButtonSpec, EnhancedInput
from chrys.app.tui.widgets.select import Select
from chrys.foundation import guard
from chrys.foundation.i18n.formatting import sanitize_legacy_scalar
from chrys.foundation.platform import get_platform

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import ComposeResult
    from textual.timer import Timer

    from chrys.app.tui.i18n import LocaleController
    from chrys.foundation.config.settings_store import SettingsHandle
    from chrys.foundation.i18n import MessageDef, MessageRef


_FIELDS = {
    "task": t.TASK,
    "workdir": t.WORKDIR,
    "model": t.MODEL,
    "output": t.OUTPUT,
    "verify": t.VERIFY,
    "task_id": t.TASK_ID,
    "trial_id": t.TRIAL_ID,
    "workflow": t.WORKFLOW,
    "control_profile": t.CONTROL_PROFILE,
    "budget_seconds": t.BUDGET_SECONDS,
    "turn_timeout": t.TURN_TIMEOUT,
    "max_turns": t.MAX_TURNS,
    "max_role_calls": t.MAX_ROLE_CALLS,
}
_CHOICES = {"workflow": ("suite", "benchmark"), "control_profile": ("legacy", "bounded")}
_HINTS = {"task": t.TASK_HINT, "model": t.MODEL_HINT, "verify": t.OPTIONAL}


def confirm_stop(locale: LocaleController | None, *, exiting: bool = False) -> ConfirmDialog:
    return ConfirmDialog(
        title=(t.QUIT_QUESTION if exiting else t.STOP_QUESTION).bind(),
        message=t.STOP_BODY.bind(),
        confirm_label=t.STOP.bind(),
        confirm_variant="error",
        default_cancel=True,
        locale_controller=locale,
    )


def _fresh(workdir: Path, model: str) -> Trial:
    token = uuid.uuid4().hex[:8]
    trial_id = f"trial-{token}"
    return Trial("", str(workdir), str(Path.home() / "icode-lh-runs" / trial_id), f"task-{token}", trial_id, model)


def _output_path(path: Path) -> Path:
    # Match the CLI's canonical directory, including macOS /tmp and /var aliases.
    # A link at the output itself remains invalid.
    if path.is_symlink():
        raise ValueError("Linked output directory")
    return path.resolve()


def _occupied(output: Path) -> bool:
    return output.exists() and (not output.is_dir() or any(output.iterdir()))


def _validate(trial: Trial, prompt: str) -> MessageDef | None:
    if bool(trial.task) == bool(prompt.strip()):
        return t.CHOOSE_TASK
    if not (trial.output and trial.workdir and trial.model):
        return t.REQUIRED
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,254}", v) for v in (trial.task_id, trial.trial_id)):
        return t.BAD_ID
    if trial.control_profile == "bounded" and (trial.workflow != "suite" or not trial.verify):
        return t.BOUNDED
    try:
        for value in (trial.budget_seconds, trial.turn_timeout):
            if value and not 0 < float(value) < math.inf:
                return t.BAD_LIMIT
        for value in (trial.max_turns, trial.max_role_calls):
            if value and int(value) <= 0:
                return t.BAD_LIMIT
    except ValueError:
        return t.BAD_LIMIT
    return None


class LongHorizonScreen(BaseDialog[None]):
    """The main screen owns the process. Only this monitor owns the polling timer."""

    CSS_PATH = "long_horizon.tcss"
    BINDINGS: ClassVar[list] = [localized_binding("escape", "close", CLOSE_BINDING, show=False)]

    def __init__(
        self,
        workdir: Path,
        model: str,
        *,
        session: LongHorizonSession,
        settings_handle: SettingsHandle | None,
        locale_controller: LocaleController | None,
        can_launch: Callable[[], bool],
    ) -> None:
        super().__init__(dismiss_on_backdrop=False)
        self._workdir = workdir
        self._model = model
        self._session = session
        self._settings = settings_handle
        self._locale = locale_controller
        self._can_launch = can_launch
        self._run = session.current
        self._snapshot = TrialSnapshot()
        self._recent: list[Trial] = []
        self._notice: MessageDef | None = None
        self._timer: Timer | None = None

    def _label(self, message: MessageDef) -> str:
        return self._render_message(message.bind())

    def _render_message(self, message: MessageRef) -> str:
        localizer = self._locale.localizer if self._locale else widget_localizer(self)
        return render_str(localizer, message)

    def compose(self) -> ComposeResult:
        with Vertical(id="lh-panel"):
            yield Select([], prompt=self._label(t.RECENT), id="lh-recent")
            with VerticalScroll(id="lh-body"):
                yield Static(id="lh-status", markup=False)
                yield Static(id="lh-progress", markup=False)
                yield Static(id="lh-result", markup=False)
                yield Static(id="lh-summary", markup=False)
                with Vertical(id="lh-form"):
                    with Horizontal(id="lh-editor"):
                        yield Static(id="lh-label-prompt", classes="lh-label")
                        yield TextArea(id="lh-prompt", show_line_numbers=False, highlight_cursor_line=False)
                    for name in _FIELDS:
                        if name == "task_id":
                            yield Static(id="lh-limits")
                        with Horizontal(classes="lh-row"):
                            yield Static(id=f"lh-label-{name}", classes="lh-label")
                            if name in _CHOICES:
                                yield Select([(v, v) for v in _CHOICES[name]], allow_blank=False, id=f"lh-{name}")
                            else:
                                yield EnhancedInput(id=f"lh-{name}")
            yield Static(id="lh-notice", markup=False)
            yield DialogButtonRow(
                DialogButtonSpec("", id="lh-start", variant="success"),
                DialogButtonSpec("", id="lh-load", variant="default"),
                DialogButtonSpec("", id="lh-new", variant="default"),
                DialogButtonSpec("", id="lh-stop", variant="error"),
                DialogButtonSpec("", id="lh-close"),
                id="lh-actions",
            )

    def on_mount(self) -> None:
        if not self._composed_live:
            return
        if self._locale:
            self._locale.register_surface(self)
        self._timer = self.set_interval(1, self._poll, pause=True)
        self.query_one("#lh-recent").display = False
        self._fill(self._run.trial if self._run else _fresh(self._workdir, self._model))
        self.refresh_localization()
        if not self._run:
            self.query_one(TextArea).focus()
        else:
            self.query_one("#lh-close").focus()
        self.call_after_refresh(self._initialize)

    async def _initialize(self) -> None:
        if self._run:
            await self._poll()
        else:
            await self._refresh_history()

    def on_unmount(self) -> None:
        if self._locale:
            self._locale.unregister_surface(self)

    def _input(self, name: str) -> EnhancedInput:
        return self.query_one(f"#lh-{name}", EnhancedInput)

    def _select(self, name: str) -> Select:
        return self.query_one(f"#lh-{name}", Select)

    def _value(self, name: str) -> str:
        return str(self._select(name).value) if name in _CHOICES else self._input(name).value.strip()

    def _fill(self, trial: Trial) -> None:
        self.query_one(TextArea).load_text("")
        for name, value in asdict(trial).items():
            if name in _CHOICES:
                self._select(name).value = value
            else:
                self._input(name).value = sanitize_legacy_scalar(value)
        self.query_one("#lh-body", VerticalScroll).scroll_home(animate=False)

    def refresh_localization(self) -> None:
        if not self._composed_live:
            return
        panel = self.query_one("#lh-panel")
        panel.border_title = Text(self._label(t.TITLE))
        panel.border_subtitle = Text(self._label(t.NAVIGATION))
        self._select("recent").prompt = self._label(t.RECENT)
        for name, label in {"prompt": t.PROMPT, **_FIELDS}.items():
            self.query_one(f"#lh-label-{name}", Static).update(Text(self._label(label)))
        for name, hint in _HINTS.items():
            self._input(name).placeholder = self._label(hint)
        for name, message in (("load", t.LOAD), ("new", t.RESET), ("stop", t.STOP)):
            self.query_one(f"#lh-{name}", Button).label = Text(self._label(message))
        self.query_one("#lh-limits", Static).update(Text(self._label(t.LIMITS)))
        self._paint()

    async def _refresh_history(self) -> None:
        recent = await asyncio.to_thread(recent_trials)
        if not self._composed_live:
            return
        self._recent = recent
        picker = self._select("recent")
        picker.set_options(
            [
                (Content.from_text(f"{item.task_id}  ·  {item.trial_id}  ·  {item.output}", markup=False), n)
                for n, item in enumerate(recent)
            ]
        )
        picker.display = bool(recent) and not self._trial_running

    @property
    def _trial_running(self) -> bool:
        return self._run is not None and self._run.result is None

    def _show(self, name: str, text: str) -> None:
        widget = self.query_one(f"#lh-{name}", Static)
        widget.display = bool(text)
        if text:
            widget.update(Text(text))

    def _warn(self, message: MessageDef | None) -> None:
        self._notice = message
        self._show("notice", self._label(message) if message else "")

    def _summary(self, trial: Trial) -> str:
        return "\n".join(
            f"{self._label(_FIELDS[name])}  {sanitize_legacy_scalar(value)}"
            for name, value in asdict(trial).items()
            if value
        )

    def _status(self, run: TrialRun) -> str:
        result = run.result
        if result is None:
            if run.stop.is_set():
                return self._label(t.STOPPING)
            minutes, seconds = divmod(int(time.monotonic() - run.started), 60)
            return self._render_message(t.RUNNING.bind(elapsed=f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}"))
        if run.changed:
            return self._label(t.STALE)
        if result.stopped:
            return self._label(t.STOPPED)
        if result.code:
            return result.error or self._render_message(t.FAILED.bind(code=result.code))
        return self._render_message(t.EXIT.bind(code=result.code))

    def _saved_result(self) -> str:
        receipt = self._snapshot.receipt
        if not receipt:
            return self._label(t.INVALID if self._snapshot.malformed else t.MISSING)
        return "\n".join(
            (
                self._render_message(t.RESULT.bind(status=receipt.status or "—", reason=receipt.stop_reason or "—")),
                self._render_message(t.WORK.bind(work=receipt.work_id, revision=receipt.revision)),
                self._render_message(
                    t.CHECKS.bind(
                        verification=receipt.verification or "—",
                        accepted=self._label(t.YES if receipt.internal_accepted else t.NO),
                        delivered=self._label(t.YES if receipt.delivered else t.NO),
                    )
                ),
            )
        )

    def _paint(self) -> None:
        run = self._run
        running = self._trial_running
        snap = self._snapshot
        resume = snap.receipt is not None
        self._show("status", self._status(run) if run else "")
        self._show(
            "progress",
            self._render_message(
                t.CALLS.bind(workers=snap.worker_calls, reviewers=snap.reviewer_calls, role=snap.latest_role or "—")
            )
            if run or resume
            else "",
        )
        show_saved = not running and (resume or snap.malformed or (run and not run.changed))
        self._show("result", self._saved_result() if show_saved else "")
        self._show("summary", self._summary(run.trial) if run and running else "")
        self._show(
            "notice", self._label(t.BACKGROUND) if running else self._label(self._notice) if self._notice else ""
        )
        self.query_one("#lh-form").display = not running
        self.query_one("#lh-editor").display = not resume
        self.query_one("#lh-recent").display = bool(self._recent) and not running
        for name in ("task_id", "trial_id", "output"):
            self._input(name).disabled = resume
        for name in ("start", "new", "load"):
            self.query_one(f"#lh-{name}").display = not running
        self.query_one("#lh-stop").display = running
        self.query_one("#lh-stop").disabled = bool(run and run.stop.is_set())
        self.query_one("#lh-start", Button).label = Text(self._label(t.RESUME if resume else t.START))
        self.query_one("#lh-close", Button).label = Text(self._label(t.HIDE if running else t.CLOSE))

    async def _poll(self) -> None:
        run = self._run
        if not run or not self._composed_live:
            return
        finished = run.result is not None
        snap = await asyncio.to_thread(inspect_trial, Path(run.trial.output))
        if not self._composed_live or run is not self._run:
            return
        if not finished and run.result is not None:
            # A final selection may have landed after the scan began.
            await self._poll()
            return
        if finished and snap.receipt and not run.matches(snap.receipt):
            run.changed = True
        self._snapshot = snap if finished and not run.changed else replace(snap, receipt=None, malformed=False)
        if self._timer:
            if finished:
                self._timer.pause()
            else:
                self._timer.resume()
        if run.save_failed:
            self._notice = t.SAVE_ERROR
        if finished and run.unsaved_prompt:
            self._input("task").value = ""
            self.query_one(TextArea).load_text(run.unsaved_prompt)
        self._paint()
        if finished:
            await self._refresh_history()

    def _path(self, value: str, base: Path) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else base / path

    @on(Select.Changed, "#lh-recent")
    async def _chosen(self, event: Select.Changed) -> None:
        if isinstance(event.value, int) and event.value < len(self._recent) and not self._session.running:
            self._select("recent").clear()
            item = self._recent[event.value]
            await self._load(Path(item.output), item)

    async def _load(self, output: Path, trial: Trial | None) -> None:
        snap = await asyncio.to_thread(inspect_trial, output)
        if not self._composed_live:
            return
        if not trial and not snap.receipt:
            self._warn(t.INVALID if snap.malformed else t.MISSING)
            return
        self._run = None
        self._snapshot = snap
        self._notice = None
        if trial:
            self._fill(trial)
        if receipt := snap.receipt:
            if trial and (receipt.task_id, receipt.trial_id) != (trial.task_id, trial.trial_id):
                self._snapshot = TrialSnapshot()
                self._notice = t.STALE
            else:
                self._input("output").value = str(output)
                self._input("task_id").value = receipt.task_id
                self._input("trial_id").value = receipt.trial_id
                self.query_one(TextArea).load_text("")
                if not trial:
                    self._notice = t.IMPORT_HINT
        else:
            self._notice = t.INVALID if snap.malformed else t.MISSING
        self._paint()
        self.query_one("#lh-body", VerticalScroll).scroll_home(animate=False)

    def _blocked(self) -> bool:
        if not self._can_launch() or self._session.running:
            self._warn(t.BUSY)
            return True
        selection = guard.runtime_selection(self._settings.settings.sandbox_selection()) if self._settings else None
        if guard.status().requested or guard.confined() or (selection and (selection.problem or selection.enabled)):
            self._warn(t.SANDBOX)
            return True
        return False

    async def _review(self) -> None:
        if self._blocked():
            return
        trial = Trial(**{name: self._value(name) for name in _FIELDS})
        prompt = self.query_one(TextArea).text
        if problem := _validate(trial, prompt):
            self._warn(problem)
            return
        if trial.task:
            prompt = ""
        try:
            project = self._path(trial.workdir, self._workdir)
            task = (
                self._path(trial.task, project)
                if trial.task
                else get_platform().config_dir / "lh-tasks" / f"{uuid.uuid4().hex}.md"
            )
            output = await asyncio.to_thread(_output_path, self._path(trial.output, project))
            occupied = await asyncio.to_thread(_occupied, output)
            trial = replace(trial, task=str(task), workdir=str(project), output=str(output))
        except OSError, RuntimeError, ValueError:
            self._warn(t.BAD_PATH)
            return
        if not self._composed_live or self.app.screen is not self:
            return
        receipt = self._snapshot.receipt
        if not receipt and occupied:
            self._warn(t.OCCUPIED)
            return
        lines = [self._label(t.RISK), self._summary(trial)]
        if prompt:
            preview = " ".join(prompt.split())
            lines.insert(1, sanitize_legacy_scalar(preview[:240]) + ("…" if len(preview) > 240 else ""))
        if receipt:
            lines.append(self._render_message(t.WORK.bind(work=receipt.work_id, revision=receipt.revision)))
        lines.append(self._label(t.STORAGE))

        def confirmed(accepted: bool | None) -> None:
            if not accepted or not self._composed_live or self.app.screen is not self or self._blocked():
                return
            app = self.app

            def finished() -> None:
                if app.is_running and not isinstance(app.screen, LongHorizonScreen):
                    app.notify(render_str(widget_localizer(app.screen), t.DONE.bind()), markup=False)

            self._notice = None
            self._snapshot = TrialSnapshot()
            self._run = self._session.start(trial, receipt, prompt, finished)
            self._fill(trial)
            self._paint()
            self.query_one("#lh-close").focus()
            if self._timer:
                self._timer.resume()

        self.app.push_screen(
            ConfirmDialog(
                title=t.CONSENT.bind(),
                message=Text("\n\n".join(lines)),
                message_align="left",
                confirm_label=(t.RESUME if receipt else t.START).bind(),
                confirm_variant="warning",
                default_cancel=True,
                locale_controller=self._locale,
            ),
            confirmed,
        )

    @on(Button.Pressed)
    async def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        action = event.button.id
        if action == "lh-close":
            self.action_close()
        elif action == "lh-stop" and (run := self._run) and self._trial_running:

            def stop(approved: bool | None) -> None:
                if approved and run.result is None:
                    run.stop.set()
                    if self._composed_live:
                        self._paint()

            self.app.push_screen(confirm_stop(self._locale), stop)
        elif not self._session.running:
            if action == "lh-start":
                await self._review()
            elif action == "lh-new":
                self._run = None
                self._snapshot = TrialSnapshot()
                self._notice = None
                self._fill(_fresh(self._workdir, self._model))
                self._paint()
                self.query_one(TextArea).focus()
            elif action == "lh-load":
                try:
                    project = self._path(self._value("workdir"), self._workdir)
                    output = await asyncio.to_thread(_output_path, self._path(self._value("output"), project))
                except OSError, RuntimeError, ValueError:
                    self._warn(t.BAD_PATH)
                    return
                item = next((entry for entry in self._recent if entry.output == str(output)), None)
                await self._load(output, item)

    def action_close(self) -> None:
        self.dismiss_when_topmost()
