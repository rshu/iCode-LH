# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Long-horizon trial editor and monitor messages."""

from __future__ import annotations

from chrys.foundation.i18n import msg

TITLE = msg("tui.lh.title", fallback="Long-horizon tasks")
NAVIGATION = msg("tui.lh.navigation", fallback="Esc for chat · /lh to return")
RECENT = msg("tui.lh.recent", fallback="Open a recent trial…")
PROMPT = msg("tui.lh.prompt", fallback="Task")
TASK = msg("tui.lh.task", fallback="Task file")
TASK_HINT = msg("tui.lh.task_hint", fallback="Use a UTF-8 file instead of typing a task above")
MODEL = msg("tui.lh.model", fallback="Model")
MODEL_HINT = msg("tui.lh.model_hint", fallback="Local profile ID or name · F4 in chat to configure")
WORKDIR = msg("tui.lh.workdir", fallback="Project")
OUTPUT = msg("tui.lh.output", fallback="Output")
VERIFY = msg("tui.lh.verify", fallback="Verification")
OPTIONAL = msg("tui.lh.optional", fallback="Optional")
LIMITS = msg("tui.lh.limits", fallback="Trial settings · blank limits use controller defaults")
TASK_ID = msg("tui.lh.task_id", fallback="Task ID")
TRIAL_ID = msg("tui.lh.trial_id", fallback="Trial ID")
WORKFLOW = msg("tui.lh.workflow", fallback="Workflow")
CONTROL_PROFILE = msg("tui.lh.control_profile", fallback="Control profile")
BUDGET_SECONDS = msg("tui.lh.budget_seconds", fallback="Budget (s)")
TURN_TIMEOUT = msg("tui.lh.turn_timeout", fallback="Call timeout (s)")
MAX_TURNS = msg("tui.lh.max_turns", fallback="Max turns")
MAX_ROLE_CALLS = msg("tui.lh.max_role_calls", fallback="Max role calls")
START = msg("tui.lh.start", fallback="Start")
RESUME = msg("tui.lh.resume", fallback="Resume")
LOAD = msg("tui.lh.load", fallback="Load output")
RESET = msg("tui.lh.reset", fallback="New trial")
CLOSE = msg("tui.lh.close", fallback="Chat")
OCCUPIED = msg(
    "tui.lh.occupied",
    fallback="Choose an empty output directory or use Load output to open a saved trial.",
)
HIDE = msg("tui.lh.hide", fallback="Hide")
STOP = msg("tui.lh.stop", fallback="Stop")
STOP_QUESTION = msg("tui.lh.stop_question", fallback="Stop this trial?")
QUIT_QUESTION = msg("tui.lh.quit_question", fallback="Stop the long-horizon trial and quit?")
STOP_BODY = msg(
    "tui.lh.stop_body",
    fallback="The controller will shut down. You can resume only from a saved selection.json. Work since the last saved revision may be lost.",
)
CONSENT = msg("tui.lh.consent", fallback="Allow unattended execution?")
RISK = msg(
    "tui.lh.risk",
    fallback="Both agents can run shell commands and write files without approval. Delivery can change the project directly. Use an isolated, disposable copy.",
)
STORAGE = msg(
    "tui.lh.storage",
    fallback="Trial settings, including the verification command, and typed tasks are saved under ~/.chrys. Keep secrets out of them.",
)
RUNNING = msg("tui.lh.running", fallback="Running · {elapsed}")
STOPPING = msg("tui.lh.stopping", fallback="Stopping…")
BACKGROUND = msg(
    "tui.lh.background",
    fallback="Hide to return to chat. Reopen with /lh. Avoid editing the project until the trial ends.",
)
DONE = msg("tui.lh.done", fallback="Long-horizon trial ended. Open /lh to check delivery.")
CALLS = msg(
    "tui.lh.calls", fallback="Worker calls  {workers}    Reviewer calls  {reviewers}    Latest activity  {role}"
)
RESULT = msg("tui.lh.result", fallback="Saved result · {status} · {reason}")
WORK = msg("tui.lh.work", fallback="Work  {work}    Revision  {revision}")
CHECKS = msg("tui.lh.checks", fallback="Verification  {verification}    Accepted  {accepted}    Delivered  {delivered}")
YES = msg("tui.lh.yes", fallback="Yes")
NO = msg("tui.lh.no", fallback="No")
EXIT = msg("tui.lh.exit", fallback="Controller exited with code {code}")
FAILED = msg(
    "tui.lh.failed",
    fallback="Trial failed (exit {code}). Check the project, model and output, then run icode lh doctor.",
)
STOPPED = msg("tui.lh.stopped", fallback="Stopped")
MISSING = msg(
    "tui.lh.missing", fallback="No saved selection.json in this output directory. Resume requires a saved result."
)
INVALID = msg(
    "tui.lh.invalid",
    fallback="Cannot read a valid selection.json here. Check the output path, ownership and file format.",
)
STALE = msg("tui.lh.stale", fallback="The saved result changed. Load the output again before resuming.")
SAVE_ERROR = msg(
    "tui.lh.save_error", fallback="Could not save the task or recent trial settings. Check access to ~/.chrys."
)
CHOOSE_TASK = msg("tui.lh.choose_task", fallback="Type a task or enter a task file path. Use just one.")
REQUIRED = msg("tui.lh.required", fallback="Fill in the project, output directory and local model.")
BAD_PATH = msg("tui.lh.bad_path", fallback="Check the paths. Use absolute paths or paths relative to the project.")
BAD_ID = msg(
    "tui.lh.bad_id",
    fallback="IDs must start with a letter or digit. Use only A-Z, a-z, 0-9, dots, hyphens and underscores.",
)
BAD_LIMIT = msg(
    "tui.lh.bad_limit", fallback="Use positive seconds for time limits and positive integers for turns and calls."
)
BOUNDED = msg("tui.lh.bounded", fallback="Bounded control requires the suite workflow and a verification command.")
BUSY = msg("tui.lh.busy", fallback="Wait for the active turn or workflow to finish.")
SANDBOX = msg("tui.lh.sandbox", fallback="The external controller cannot enforce the sandbox. Use an isolated host.")
IMPORT_HINT = msg(
    "tui.lh.import_hint", fallback="Supply the original task file, project, model and settings before resuming."
)
