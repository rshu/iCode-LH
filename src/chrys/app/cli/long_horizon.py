# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Run a long-horizon task with this iCode installation as both ACP agents."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from chrys import __version__
from chrys.app.cli.lh_profiles import prepare_home, select_model
from chrys.app.cli.lh_runtime import CONTROLLER_REVISION, Controller
from chrys.foundation import guard
from chrys.foundation.branding import APP_COMMAND
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.files import secure_open_owner_verified_binary
from chrys.orchestration.startup import bootstrap_runtime

_UNATTENDED = (
    "Both agents can edit files and execute shell commands without approval. "
    "The controller can deliver changes to the target. Use a trusted, disposable workspace."
)


def _identifier(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value):
        raise argparse.ArgumentTypeError("start with a letter or digit and use only letters, digits, _, . and -")
    return value


def _seconds(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected a positive finite duration")
    return number


def _count(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=f"{APP_COMMAND} lh", description="iCode-LH · Long-horizon work over ACP", allow_abbrev=False
    )
    actions = parser.add_subparsers(dest="action", required=True)
    doctor = actions.add_parser("doctor", help="Check the controller and optional model offline", allow_abbrev=False)
    status = actions.add_parser("status", help="Read verification and delivery from a saved trial", allow_abbrev=False)
    status.add_argument("--output", type=Path, required=True, help="Directory containing selection.json")
    run = actions.add_parser("run", help="Start or resume a task", description=_UNATTENDED, allow_abbrev=False)
    for action in (doctor, run):
        action.add_argument(
            "--controller",
            type=Path,
            help="Pinned controller checkout (default $ICODE_LH_CONTROLLER or ~/.local/share/icode-lh/controller)",
        )
        action.add_argument("-m", "--model", required=action is run, help="Local iCode model profile name or ID")
    run.add_argument("--allow-unattended", action="store_true", required=True, help=_UNATTENDED)
    run.add_argument("--task", type=Path, required=True, help="UTF-8 task file")
    run.add_argument(
        "-C", "--workdir", type=Path, default=Path("."), help="Target workspace (default current directory)"
    )
    run.add_argument("--output", type=Path, required=True, help="Separate evidence directory outside the workspace")
    run.add_argument("--task-id", required=True, type=_identifier, help="Stable task identifier")
    run.add_argument("--trial-id", required=True, type=_identifier, help="Unique trial identifier, reused on resume")
    run.add_argument("--workflow", choices=("suite", "benchmark"), default="suite")
    run.add_argument("--control-profile", choices=("legacy", "bounded"), default="legacy")
    run.add_argument("--verify", help="Trusted verification command, required for bounded control")
    run.add_argument("--budget-seconds", type=_seconds, help="Overall time budget, including resumed work")
    run.add_argument("--turn-timeout", type=_seconds, help="Timeout in seconds per role call")
    run.add_argument("--max-turns", type=_count, help="Maximum implementation turns")
    run.add_argument(
        "--max-role-calls",
        type=_count,
        help="Maximum calls across roles. Capped suite runs deliver after acceptance without extra audit rounds.",
    )
    run.add_argument("--work-id", type=_identifier, help="Resume the work ID from selection.json")
    run.add_argument("--expected-revision", type=int, help="Resume only this saved revision")
    return parser


def _selection(output: Path) -> dict[str, object]:
    path = output.expanduser() / "selection.json"
    if not path.is_file() or path.is_symlink():
        raise ValueError("Expected a regular selection.json file under --output.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "chrys-acp-pact/benchmark-result/v1":
        raise ValueError("Unrecognized iCode-LH selection.json.")
    fields = ("task_id", "trial_id", "work_id", "revision", "status", "stop_reason", "internal_accepted", "delivered")
    summary = {key: data.get(key) for key in fields}
    verification = data.get("public_verification")
    summary["verification"] = verification.get("status") if isinstance(verification, dict) else None
    return summary


def _run_arguments(args: argparse.Namespace, model_id: str, controller: Controller) -> list[str]:
    if (args.work_id is None) != (args.expected_revision is None):
        raise ValueError("Resume requires both --work-id and --expected-revision.")
    if args.expected_revision is not None and args.expected_revision < 0:
        raise ValueError("--expected-revision must be nonnegative.")
    if args.control_profile == "bounded" and (args.workflow != "suite" or not (args.verify or "").strip()):
        raise ValueError("Bounded control requires --workflow suite and a nonempty --verify command.")
    task = args.task.expanduser().resolve(strict=True)
    workdir = args.workdir.expanduser().resolve(strict=True)
    output = args.output.expanduser()
    if not workdir.is_dir() or not task.is_file():
        raise ValueError("Supply a directory for --workdir and a regular file for --task.")
    if not task.read_text(encoding="utf-8").strip():
        raise ValueError("The task file is empty.")
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        raise ValueError("--output must be a real directory.")
    output = output.resolve()
    config = get_platform().config_dir
    for root in (controller.root, config):
        if workdir.is_relative_to(root) or root.is_relative_to(workdir):
            raise ValueError("The workspace must be separate from the controller and iCode configuration.")
    for root in (workdir, controller.root, config):
        if output.is_relative_to(root) or root.is_relative_to(output):
            raise ValueError("--output must be separate from the workspace, controller and iCode configuration.")
    if output.exists() and any(output.iterdir()):
        if args.work_id is None:
            raise ValueError("Use a new or empty --output directory for a fresh run.")
        previous = _selection(output)
        if (previous["work_id"], previous["task_id"], previous["trial_id"]) != (
            args.work_id,
            args.task_id,
            args.trial_id,
        ):
            raise ValueError("The output directory belongs to a different trial.")
        if type(previous["revision"]) is not int or previous["revision"] != args.expected_revision:
            raise ValueError("The saved revision changed. Reload the trial before resuming.")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep values as individual arguments, including commands starting with a
    # dash. Only the controller interprets --verify in the candidate workspace.
    result = [
        "--task",
        str(task),
        "--workdir",
        str(workdir),
        "--output",
        str(output),
        "--worktree-root",
        str(config / "lh-worktrees"),
        "--task-id",
        args.task_id,
        "--trial-id",
        args.trial_id,
        f"--model={model_id}",
        "--workflow",
        args.workflow,
        "--control-profile",
        args.control_profile,
    ]
    if args.workflow == "suite" and args.max_role_calls is not None:
        # The optional post-acceptance audit can spend the last role call and
        # retain the accepted export without delivering it. Keep the controller's
        # normal verification, acceptance and workspace checks on the delivery path.
        result.append("--early-audit-max-rounds=0")
    for option, value in (
        ("verify", args.verify),
        ("budget-seconds", args.budget_seconds),
        ("turn-timeout", args.turn_timeout),
        ("max-turns", args.max_turns),
        ("max-role-calls", args.max_role_calls),
        ("work-id", args.work_id),
        ("expected-revision", args.expected_revision),
    ):
        if value is not None:
            result.append(f"--{option}={value}")
    return result


def _review_checkpoint(args: argparse.Namespace) -> tuple[str, int] | None:
    """Only retry a failed goal-contract launch, never a running or completed turn."""
    try:
        path = args.output.expanduser().resolve() / "selection.json"
        with secure_open_owner_verified_binary(path) as stream:
            limit = 4 * 1024 * 1024
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return None
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or data.get("schema") != "chrys-acp-pact/benchmark-result/v1":
            return None
        failure = data.get("internal_failure")
        if not (
            data.get("status") == "active"
            and data.get("stop_reason") == "runtime_error"
            and data.get("delivered") is False
            and data.get("internal_accepted") is False
            and isinstance(failure, dict)
            and failure.get("type") == "SideCallFailure"
            and failure.get("reason") == "runtime_error"
            and failure.get("detail") == "goal-contract ended with spawn_failed"
        ):
            return None
        work_id, revision = data.get("work_id"), data.get("revision")
        if not isinstance(work_id, str) or type(revision) is not int or not 0 <= revision <= sys.maxsize:
            return None
        if args.work_id is not None and (work_id != args.work_id or revision <= args.expected_revision):
            return None
        if (data.get("task_id"), data.get("trial_id")) != (args.task_id, args.trial_id):
            return None
        if data.get("source_workspace") != str(args.workdir.expanduser().resolve(strict=True)):
            return None
        if data.get("original_task_sha256") != hashlib.sha256(args.task.expanduser().read_bytes()).hexdigest():
            return None
        budget = data.get("budget")
        if not isinstance(budget, dict):
            return None
        deadline, calls = budget.get("deadline"), budget.get("role_calls")
        if type(deadline) not in (int, float) or not math.isfinite(deadline) or time.time() >= deadline:
            return None
        if type(calls) is not int or calls < 1 or (args.max_role_calls is not None and calls >= args.max_role_calls):
            return None
        return _identifier(work_id), revision
    except OSError, ValueError, RecursionError, OverflowError, argparse.ArgumentTypeError:
        # A damaged or missing receipt cannot authorize a second invocation.
        return None


def _execute(args: argparse.Namespace) -> int:
    if args.action == "status":
        sys.stdout.write(json.dumps(_selection(args.output), indent=2) + "\n")
        return 0
    platform = get_platform()
    if not (platform.is_macos or platform.is_linux):
        raise ValueError("Long-horizon runs currently support Linux and macOS.")
    bootstrap = bootstrap_runtime(configure_stdio=True, setup_telemetry=False)
    selection = guard.runtime_selection(bootstrap.settings.sandbox_selection())
    if selection.problem or selection.enabled or guard.status().requested:
        raise ValueError("The external controller cannot enforce the selected iCode sandbox. Run in an isolated host.")
    controller = Controller.locate(args.controller)
    if args.action == "doctor":
        if args.model is not None:
            select_model(args.model)
            sys.stdout.write("Local model profile OK\n")
        sys.stdout.write(
            f"iCode {__version__} · {controller.icode}\n"
            f"Controller {CONTROLLER_REVISION} · {controller.root}\n"
            "ACP dependencies OK. No model request was sent.\n"
        )
        return 0
    model = select_model(args.model)
    arguments = _run_arguments(args, model.id, controller)
    sys.stderr.write(f"iCode-LH: {_UNATTENDED}\n")
    # A project-local TMPDIR must never put a model key into the task snapshot.
    retryable = args.workflow == "suite"
    while True:
        with tempfile.TemporaryDirectory(prefix="lh-", dir=platform.config_dir) as directory:
            home = Path(directory) / "roles"
            home.mkdir(mode=0o700)
            prepare_home(home, model)
            if not retryable:
                return asyncio.run(controller.run(home, arguments))
            # Publish one JSON result even if the reviewer connection needs a fresh process.
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8", dir=directory) as output:
                code = asyncio.run(controller.run(home, arguments, stdout_fd=output.fileno()))
                checkpoint = _review_checkpoint(args) if code == 3 else None
                if checkpoint is None:
                    output.seek(0)
                    shutil.copyfileobj(output, sys.stdout)
                    return code
        retryable = False
        args.work_id, args.expected_revision = checkpoint
        arguments = _run_arguments(args, model.id, controller)
        sys.stderr.write("iCode-LH: Reviewer launch failed. Resuming the saved trial once with fresh ACP processes.\n")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    if argv == []:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    try:
        return _execute(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"iCode-LH: {exc}\n")
        return 1
