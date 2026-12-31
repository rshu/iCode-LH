# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise iCode-LH without requiring the separately installed controller or a provider."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import create_autospec

import pytest

from chrys import __version__
from chrys.app.cli import app, lh_runtime, long_horizon
from chrys.foundation.config.settings import Settings
from chrys.foundation.config.settings_store import LoadedSettings
from chrys.foundation.platform import get_platform
from chrys.foundation.platform.files import atomic_write_owner_only_text
from chrys.orchestration.startup import RuntimeBootstrap
from chrys.service.profiles.models.schema import ModelProfile
from chrys.service.profiles.models.serializer import save_profile
from tests.support.secure_files import plant_owner_only_bytes
from tests.support.symlinks import symlink_or_skip


@pytest.fixture
def launch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    if get_platform().is_windows:
        pytest.skip("The external controller needs POSIX process groups.")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("UNRELATED_TOKEN", "unrelated-secret")
    bootstrap = RuntimeBootstrap(loaded=LoadedSettings(settings=Settings(), provenance={}))
    monkeypatch.setattr(
        long_horizon, "bootstrap_runtime", create_autospec(long_horizon.bootstrap_runtime, return_value=bootstrap)
    )
    controller = lh_runtime.Controller(tmp_path / "runtime", Path(sys.executable), tmp_path / "bin" / "icode")
    monkeypatch.setattr(
        lh_runtime.Controller, "locate", create_autospec(lh_runtime.Controller.locate, return_value=controller)
    )
    save_profile(ModelProfile(id="demo", name="Local model", model_id="model", api_key="private-key"))
    target = tmp_path / "project with spaces"
    target.mkdir()
    task = tmp_path / "task.md"
    task.write_text("Check this project.", encoding="utf-8")
    return [
        "run",
        "--task",
        str(task),
        "-C",
        str(target),
        "--output",
        str(tmp_path / "evidence"),
        "--task-id",
        "demo-task",
        "--trial-id",
        "trial-1",
        "-m",
        "Local model",
        "--allow-unattended",
    ]


def _record(output: Path, **fields: object) -> None:
    output.mkdir(exist_ok=True)
    selection = {
        "schema": "chrys-acp-pact/benchmark-result/v1",
        "work_id": "work-7",
        "task_id": "demo-task",
        "trial_id": "trial-1",
        "revision": 7,
        "internal_accepted": False,
        "delivered": False,
        "stop_reason": "max_turns",
        "public_verification": {"status": "failed", "private": "sensitive"},
        **fields,
    }
    plant_owner_only_bytes(output / "selection.json", json.dumps(selection).encode())


def test_status_is_offline_and_separates_verification_from_delivery(monkeypatch, tmp_path, capsys) -> None:
    _record(tmp_path)
    monkeypatch.setattr(sys, "argv", ["icode", "lh", "status", "--output", str(tmp_path)])
    assert app.main() == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["revision"] == 7
    assert summary["status"] is None
    assert summary["verification"] == "failed"
    assert summary["delivered"] is False
    assert "sensitive" not in str(summary)
    (tmp_path / "selection.json").write_text("{}", encoding="utf-8")
    assert app.main() == 1
    assert "Unrecognized" in capsys.readouterr().err


def _assert_status_rejected(output: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for flags in ([], ["--progress"]):
        assert long_horizon.main(["status", "--output", str(output), *flags]) != 0
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "sensitive" not in captured.err


@pytest.mark.parametrize(
    "field",
    [
        "task_id",
        "trial_id",
        "work_id",
        "revision",
        "status",
        "stop_reason",
        "internal_accepted",
        "delivered",
        "verification",
    ],
)
def test_status_rejects_nested_data_even_in_display_fields(tmp_path: Path, capsys, field: str) -> None:
    nested = {"private": "sensitive"}
    change = {"public_verification": {"status": nested}} if field == "verification" else {field: nested}
    _record(tmp_path, **change)
    _assert_status_rejected(tmp_path, capsys)


def test_status_handles_excessively_deep_json(tmp_path: Path, capsys) -> None:
    plant_owner_only_bytes(tmp_path / "selection.json", b"[" * 2000 + b"]" * 2000)
    _assert_status_rejected(tmp_path, capsys)


@pytest.mark.parametrize("constant", [float("nan"), float("inf"), -float("inf")])
def test_status_rejects_non_json_constants_in_ignored_fields(tmp_path: Path, capsys, constant: float) -> None:
    _record(tmp_path, unrelated=constant)
    _assert_status_rejected(tmp_path, capsys)


def test_status_enforces_four_mib_receipt_limit(tmp_path: Path, capsys) -> None:
    _record(tmp_path)
    path = tmp_path / "selection.json"
    payload = path.read_bytes().ljust(4 * 1024 * 1024)
    path.write_bytes(payload)
    assert long_horizon.main(["status", "--output", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["revision"] == 7
    path.write_bytes(payload + b" ")
    _assert_status_rejected(tmp_path, capsys)


def test_status_rejects_symlinked_output(tmp_path: Path, capsys) -> None:
    _record(tmp_path / "real")
    alias = tmp_path / "alias"
    symlink_or_skip(alias, tmp_path / "real", target_is_directory=True)
    _assert_status_rejected(alias, capsys)


@pytest.mark.skipif(get_platform().is_windows, reason="Requires POSIX permissions")
@pytest.mark.parametrize("mode", [0o620, 0o602, 0o666])
def test_status_rejects_receipts_writable_by_others(tmp_path: Path, capsys, mode: int) -> None:
    _record(tmp_path)
    (tmp_path / "selection.json").chmod(mode)
    _assert_status_rejected(tmp_path, capsys)


def test_status_rejects_fifo_receipts(tmp_path: Path, capsys) -> None:
    if sys.platform == "win32":
        pytest.skip("Requires POSIX FIFOs")
    os.mkfifo(tmp_path / "selection.json", 0o600)
    _assert_status_rejected(tmp_path, capsys)


def test_unsearchable_output_does_not_count_as_missing_receipt(tmp_path: Path, capsys) -> None:
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("Requires POSIX permissions for a non-root user")
    output = tmp_path / "trial"
    _record(output)
    output.chmod(0)
    try:
        _assert_status_rejected(output, capsys)
    finally:
        output.chmod(0o700)


def test_doctor_reports_missing_install_and_never_downloads(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("ICODE_LH_CONTROLLER", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="checkout missing"):
        lh_runtime.Controller.locate(None)
    assert long_horizon.main([]) == 0
    assert "doctor" in capsys.readouterr().out


def test_controller_rejects_wrong_revision_and_dirty_code(monkeypatch, tmp_path, git_repo_factory) -> None:
    checkout = git_repo_factory(tmp_path / "controller")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    with pytest.raises(ValueError, match="Expected controller revision"):
        lh_runtime.Controller.locate(checkout)
    head = lh_runtime._check(checkout, "git missing", "git", "rev-parse", "HEAD")
    monkeypatch.setattr(lh_runtime, "CONTROLLER_REVISION", head)
    (checkout / "pyproject.toml").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="local changes"):
        lh_runtime.Controller.locate(checkout)


@pytest.mark.parametrize("acknowledgement", [[], ["--allow-unattend"]])
def test_unattended_launch_needs_the_complete_opt_in(launch, acknowledgement, capsys) -> None:
    with pytest.raises(SystemExit) as error:
        long_horizon.main(launch[:-1] + acknowledgement)
    assert error.value.code == 2
    assert "--allow-unattended" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra",
    [
        ["--work-id", "work-7"],
        ["--expected-revision", "7"],
        ["--control-profile", "bounded"],
        ["--workflow", "benchmark", "--control-profile", "bounded", "--verify", "make test"],
    ],
)
def test_bad_recovery_or_verification_arguments_never_launch(launch, tmp_path, extra) -> None:
    assert long_horizon.main([*launch, *extra]) == 1
    assert not (tmp_path / "evidence").exists()


@pytest.mark.parametrize(
    "option,value",
    [
        ("--budget-seconds", "nan"),
        ("--turn-timeout", "inf"),
        ("--max-turns", "0"),
        ("--max-role-calls", "-1"),
        ("--task-id", "../escape"),
        ("--trial-id", "a/b"),
        ("--task-id", "a" * 256),
    ],
)
def test_unsafe_values_rejected_during_parsing(launch, option, value) -> None:
    with pytest.raises(SystemExit) as error:
        long_horizon.main([*launch, option, value])
    assert error.value.code == 2


def test_output_and_configuration_are_not_task_sources(launch, tmp_path, capsys) -> None:
    workspace = tmp_path / "project with spaces"
    for option, path in (
        ("--output", workspace / "results"),
        ("--output", tmp_path),
        ("-C", get_platform().config_dir),
    ):
        assert long_horizon.main([*launch, option, str(path)]) == 1
        assert "separate" in capsys.readouterr().err
    _record(tmp_path / "evidence")
    assert long_horizon.main(launch) == 1
    assert "empty" in capsys.readouterr().err
    assert long_horizon.main([*launch, "--work-id", "wrong", "--expected-revision", "7"]) == 1
    assert "different trial" in capsys.readouterr().err
    assert long_horizon.main([*launch, "--work-id", "work-7", "--expected-revision", "6"]) == 1
    assert "revision changed" in capsys.readouterr().err


@pytest.fixture
def failed_review(launch, tmp_path):
    return {
        "schema": "chrys-acp-pact/benchmark-result/v1",
        "task_id": "demo-task",
        "trial_id": "trial-1",
        "work_id": "work-7",
        "revision": 8,
        "source_workspace": str((tmp_path / "project with spaces").resolve()),
        "original_task_sha256": hashlib.sha256((tmp_path / "task.md").read_bytes()).hexdigest(),
        "budget": {"deadline": time.time() + 600, "role_calls": 5},
        "status": "active",
        "stop_reason": "runtime_error",
        "internal_accepted": False,
        "delivered": False,
        "internal_failure": {
            "type": "SideCallFailure",
            "reason": "runtime_error",
            "detail": "goal-contract ended with spawn_failed",
        },
    }


@pytest.mark.parametrize("resume,repeat", [(False, False), (True, False), (True, True)])
def test_failed_review_restarts_once_with_fresh_home_and_one_result(
    launch, tmp_path, monkeypatch, capfd, failed_review, resume, repeat
) -> None:
    output = tmp_path / "evidence"
    if resume:
        _record(output)
        launch.extend(["--work-id", "work-7", "--expected-revision", "7"])
    launch.extend(["--verify", "make test", "--budget-seconds", "600", "--max-role-calls", "20", "--max-turns", "3"])
    attempts = []

    async def run(self, home, arguments, *, stdout_fd=None):
        assert len(attempts) < 2
        assert (home / ".chrys/models/demo.yaml").is_file()
        if attempts:
            previous_home, _ = attempts[0]
            assert home != previous_home and not previous_home.exists()
        attempts.append((home, arguments))
        failed = len(attempts) == 1 or repeat
        receipt: dict[str, object] = dict(failed_review, revision=7 + len(attempts))
        if not failed:
            receipt.update(status="completed", stop_reason="accepted", delivered=True, internal_accepted=True)
            receipt.pop("internal_failure")
        atomic_write_owner_only_text(output / "selection.json", json.dumps(receipt))
        result = json.dumps({"revision": receipt["revision"], "delivered": receipt["delivered"]})
        os.write(1 if stdout_fd is None else stdout_fd, result.encode())
        return 3 if failed else 0

    monkeypatch.setattr(lh_runtime.Controller, "run", run)
    assert long_horizon.main(launch) == (3 if repeat else 0)
    captured = capfd.readouterr()
    assert json.loads(captured.out) == {"revision": 9, "delivered": not repeat}
    assert captured.err.count("Resuming the saved trial") == 1
    (_, first), (last_home, second) = attempts
    assert not last_home.exists()
    assert ("--expected-revision=7" in first) is resume
    assert {"--verify=make test", "--budget-seconds=600.0", "--max-role-calls=20", "--max-turns=3"} <= set(first)
    original = [arg for arg in first if not arg.startswith(("--work-id=", "--expected-revision="))]
    assert second == [*original, "--work-id=work-7", "--expected-revision=8"]


@pytest.mark.parametrize(
    "change",
    [
        {"task_id": "wrong"},
        {"trial_id": "wrong"},
        {"work_id": "other"},
        {"source_workspace": "/elsewhere"},
        {"original_task_sha256": "changed"},
        {"revision": 7},
        {"revision": True},
        {"delivered": True},
        {"internal_accepted": True},
        {"stop_reason": "invocation_stopped"},
        {"budget": {"role_calls": 5, "deadline": 0}},
        {"budget": {"role_calls": 20, "deadline": 9_999_999_999}},
        {"internal_failure": None},
        None,
    ],
)
def test_invalid_checkpoint_cannot_authorize_review_retry(launch, tmp_path, failed_review, change) -> None:
    launch.extend(["--work-id", "work-7", "--expected-revision", "7", "--max-role-calls", "20"])
    output = tmp_path / "evidence"
    output.mkdir()
    raw = json.dumps(failed_review | change) if change is not None else "{"
    plant_owner_only_bytes(output / "selection.json", raw.encode())
    assert long_horizon._review_checkpoint(long_horizon.build_parser().parse_args(launch)) is None


@pytest.mark.parametrize(
    "workflow,code,other_failure", [("benchmark", 3, False), ("suite", 130, False), ("suite", 3, True)]
)
def test_unrelated_exits_are_forwarded_without_retry(
    launch, tmp_path, monkeypatch, capfd, failed_review, workflow, code, other_failure
) -> None:
    if other_failure:
        failed_review["internal_failure"]["detail"] = "worker ended with spawn_failed"

    async def run(self, home, arguments, *, stdout_fd=None):
        assert "--work-id=work-7" not in arguments
        plant_owner_only_bytes(tmp_path / "evidence/selection.json", json.dumps(failed_review).encode())
        os.write(1 if stdout_fd is None else stdout_fd, b"{}")
        return code

    monkeypatch.setattr(lh_runtime.Controller, "run", run)
    assert long_horizon.main([*launch, "--workflow", workflow]) == code
    assert json.loads(capfd.readouterr().out) == {}


@pytest.mark.parametrize(
    "extra,capped_suite",
    [
        ([], False),
        (["--max-turns", "3", "--budget-seconds", "3600"], False),
        (["--workflow", "benchmark", "--max-role-calls", "30"], False),
        (["--max-role-calls", "30"], True),
        (["--control-profile", "bounded", "--max-role-calls", "30"], True),
    ],
)
@pytest.mark.parametrize("resume", [False, True])
def test_post_acceptance_audit_policy(launch, tmp_path, extra, capped_suite, resume) -> None:
    if resume:
        _record(tmp_path / "evidence")
        launch.extend(["--work-id", "work-7", "--expected-revision", "7"])
    args = long_horizon.build_parser().parse_args([*launch, "--verify", "make test", *extra])
    controller = lh_runtime.Controller.locate(None)
    command = long_horizon._run_arguments(args, "demo", controller)
    audit = [arg for arg in command if arg.startswith("--early-audit-max-rounds")]
    assert audit == (["--early-audit-max-rounds=0"] if capped_suite else [])
    assert ("--max-role-calls=30" in command) == ("--max-role-calls" in extra)
    assert "--verify=make test" in command


@pytest.mark.parametrize("resume", [False, True])
def test_real_child_contract_and_private_home_cleanup(launch, tmp_path, monkeypatch, capfd, resume) -> None:
    # The public test runs a local argv recorder in place of the optional private controller.
    script = tmp_path / "recorder.py"
    script.write_text(
        """import json, os, pathlib, sys
args = sys.argv[1:]
home = pathlib.Path(args[args.index("--chrys-home") + 1])
assert (home / ".chrys/agents/LH-Worker.yaml").is_file()
assert (home / ".chrys/agents/LH-Reviewer.yaml").is_file()
assert (home / ".chrys/models/demo.yaml").is_file()
assert os.environ["HOME"] == os.getcwd() != str(home)
assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
assert "UNRELATED_TOKEN" not in os.environ
assert sys.stdin.read() == ""
print(json.dumps(args))
raise SystemExit(4)
""",
        encoding="utf-8",
    )
    spawn = lh_runtime.managed_subprocess

    def recorder(*argv: str, stdin: int, stdout: int | None, cwd: str, env: dict[str, str]):
        assert stdin == subprocess.DEVNULL
        assert argv[:4] == (sys.executable, "-I", "-m", "long_horizon")
        return spawn(sys.executable, "-I", str(script), *argv[4:], stdin=stdin, stdout=stdout, cwd=cwd, env=env)

    monkeypatch.setattr(lh_runtime, "managed_subprocess", recorder)
    monkeypatch.setenv("TMPDIR", str(tmp_path / "project with spaces"))
    verify = "make test && echo 'ok' > log"
    argv = [*launch, "--verify", verify, "--control-profile", "bounded", "--max-turns", "3", "--budget-seconds", "600"]
    if resume:
        _record(tmp_path / "evidence")
        argv.extend(["--work-id", "work-7", "--expected-revision", "7"])
    assert long_horizon.main(argv) == 4
    captured = capfd.readouterr()
    assert "without approval" in captured.err
    assert "private-key" not in captured.out + captured.err
    args = json.loads(captured.out)
    assert args[:6] == [
        "--backend",
        "chrys-acp",
        "--chrys-bin",
        str(tmp_path / "bin" / "icode"),
        "--allow-chrys-version",
        __version__,
    ]
    home = Path(args[args.index("--chrys-home") + 1])
    assert home.is_relative_to(get_platform().config_dir)
    assert not home.parent.exists()
    assert args[args.index("--workdir") + 1] == str(tmp_path / "project with spaces")
    assert "--model=demo" in args
    assert f"--verify={verify}" in args
    assert "--max-turns=3" in args and "--budget-seconds=600.0" in args
    assert ("--work-id=work-7" in args) is resume
    assert ("--expected-revision=7" in args) is resume
    assert not (tmp_path / "log").exists()
