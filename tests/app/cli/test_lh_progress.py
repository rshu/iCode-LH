# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline ``icode lh status --progress`` reads role session metadata only."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from chrys.app import lh_progress
from chrys.app.cli import app, long_horizon
from chrys.app.tui.support import lh_monitor
from chrys.app.tui.support.lh_monitor import Receipt, TrialSnapshot, inspect_trial
from chrys.foundation.platform import get_platform
from tests.support.secure_files import plant_owner_only_bytes
from tests.support.symlinks import symlink_or_skip

_FLAT_FIELDS = tuple(
    sorted(
        (
            "task_id",
            "trial_id",
            "work_id",
            "revision",
            "status",
            "stop_reason",
            "verification",
            "internal_accepted",
            "delivered",
        )
    )
)
_POSIX = pytest.mark.skipif(get_platform().is_windows, reason="The controller only creates sessions on POSIX.")
_SCHEMA = "chrys-acp-pact/benchmark-result/v1"


def _record(output: Path, **fields: object) -> None:
    output.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": _SCHEMA,
        "task_id": "demo-task",
        "trial_id": "trial-1",
        "work_id": "work-7",
        "revision": 7,
        "status": "active",
        "stop_reason": "max_turns",
        "internal_accepted": False,
        "delivered": False,
        "public_verification": {"status": "passed", "stdout_tail": "do not display"},
        **fields,
    }
    plant_owner_only_bytes(output / "selection.json", json.dumps(data).encode())


def _session(output: Path, role: str, name: str, *, mtime: int) -> Path:
    folder = output / "chrys-sessions" / role / "sessions" / name
    folder.mkdir(parents=True, exist_ok=True)
    os.utime(folder, (mtime, mtime))
    return folder


def _status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], output: Path, *extra: str
) -> tuple[int, dict[str, object] | None, str]:
    monkeypatch.setattr(sys, "argv", ["icode", "lh", "status", "--output", str(output), *extra])
    code = app.main()
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if captured.out.strip() else None), captured.out


def _progress(worker_calls: int, reviewer_calls: int, latest_role: str) -> dict[str, object]:
    return {"progress": {"worker_calls": worker_calls, "reviewer_calls": reviewer_calls, "latest_role": latest_role}}


def test_progress_flag_is_parsed_for_status_only() -> None:
    parser = long_horizon.build_parser()
    assert parser.parse_args(["status", "--output", "results", "--progress"]).progress is True
    assert parser.parse_args(["status", "--output", "results"]).progress is False
    for action in ("doctor", "run"):
        with pytest.raises(SystemExit) as error:
            parser.parse_args([action, "--progress"])
        assert error.value.code == 2


def test_selection_keeps_the_flat_fields_and_adds_only_progress(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _record(tmp_path, credential="do-not-print", transcript="do-not-print")
    code, summary, out = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert code == 0
    assert summary is not None
    assert tuple(sorted(summary)) == tuple(sorted((*_FLAT_FIELDS, "progress")))
    assert summary["verification"] == "passed"
    assert summary["internal_accepted"] is False
    assert summary["delivered"] is False
    assert summary["progress"] == {"worker_calls": 0, "reviewer_calls": 0, "latest_role": ""}
    assert "do-not-print" not in out and "stdout_tail" not in out


def test_existing_verification_acceptance_and_delivery_survive_the_progress_report(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _record(
        tmp_path,
        public_verification={"status": "failed"},
        internal_accepted=True,
        delivered=False,
    )
    summary = _status(monkeypatch, capsys, tmp_path, "--progress")[1]
    assert summary is not None
    # The three separate results keep their own top-level meanings next to progress.
    assert (summary["verification"], summary["internal_accepted"], summary["delivered"]) == ("failed", True, False)


def test_selection_without_progress_is_the_existing_flat_report(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _record(tmp_path)
    code, summary, _ = _status(monkeypatch, capsys, tmp_path)
    assert code == 0
    assert summary is not None
    assert tuple(sorted(summary)) == _FLAT_FIELDS


def test_directory_without_receipt_reports_progress_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "chrys-sessions" / "worker" / "sessions").mkdir(parents=True)
    code, summary, _ = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert code == 0
    assert summary == _progress(0, 0, "")


def test_empty_existing_directory_is_zero_progress(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    code, summary, _ = _status(monkeypatch, capsys, empty, "--progress")
    assert code == 0
    assert summary == _progress(0, 0, "")


def test_directory_without_receipt_still_fails_without_the_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "chrys-sessions" / "worker" / "sessions").mkdir(parents=True)
    code, summary, out = _status(monkeypatch, capsys, tmp_path)
    assert code != 0
    assert summary is None and out == ""


def test_missing_directory_fails_with_empty_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, summary, out = _status(monkeypatch, capsys, tmp_path / "absent", "--progress")
    assert code != 0
    assert summary is None
    assert out == ""
    # The flag is additive: the same directory still fails without it.
    code, summary, out = _status(monkeypatch, capsys, tmp_path / "absent")
    assert code != 0
    assert summary is None and out == ""


def test_non_directory_output_fails_with_or_without_progress(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    regular = tmp_path / "file.txt"
    regular.write_text("not a directory", encoding="utf-8")
    code, summary, out = _status(monkeypatch, capsys, regular, "--progress")
    assert code != 0
    assert summary is None and out == ""
    code, summary, out = _status(monkeypatch, capsys, regular)
    assert code != 0
    assert summary is None and out == ""


@pytest.mark.parametrize("payload", [b"", b"{", b"[]", b'{"schema": "wrong"}', b"\xff"])
def test_malformed_or_wrong_schema_receipt_fails_with_empty_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, payload: bytes
) -> None:
    plant_owner_only_bytes(tmp_path / "selection.json", payload)
    code, summary, out = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert code != 0
    assert summary is None and out == ""


def test_symlink_and_directory_receipts_fail_with_empty_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    real = tmp_path / "real"
    _record(real)
    output = tmp_path / "trial"
    output.mkdir()
    symlink_or_skip(output / "selection.json", real / "selection.json")
    code, summary, out = _status(monkeypatch, capsys, output, "--progress")
    assert code != 0
    assert summary is None and out == ""

    # A directory named selection.json is present evidence too: a regular file
    # is required, so it must not degrade into a progress-only success.
    directory_receipt = tmp_path / "trial-2"
    (directory_receipt / "selection.json" / "child").mkdir(parents=True)
    code, summary, out = _status(monkeypatch, capsys, directory_receipt, "--progress")
    assert code != 0
    assert summary is None and out == ""


def test_dangling_symlink_receipt_fails_with_empty_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    output = tmp_path / "trial"
    output.mkdir()
    symlink_or_skip(output / "selection.json", tmp_path / "missing.json")
    code, summary, out = _status(monkeypatch, capsys, output, "--progress")
    assert code != 0
    assert summary is None and out == ""


@_POSIX
def test_progress_counts_valid_role_directories_and_the_newest_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    _session(tmp_path, "worker", "123456abcdef", mtime=100)
    _session(tmp_path, "worker", "123456abcdee", mtime=200)
    _session(tmp_path, "reviewer", "123456abcded", mtime=300)
    reviewer = tmp_path / "chrys-sessions" / "reviewer" / "sessions"
    (reviewer / ".locks").mkdir()
    (reviewer / "unrelated").mkdir()
    (reviewer / "0123456789ab").touch()
    code, summary, _ = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert code == 0 and summary is not None
    assert summary["progress"] == {"worker_calls": 2, "reviewer_calls": 1, "latest_role": "reviewer"}
    os.utime(tmp_path / "chrys-sessions" / "worker" / "sessions" / "123456abcdee", (400, 400))
    _code, summary, _ = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert summary is not None
    assert summary["progress"] == {"worker_calls": 2, "reviewer_calls": 1, "latest_role": "worker"}
    os.utime(tmp_path / "chrys-sessions" / "worker" / "sessions" / "123456abcdee", (300, 300))
    _code, summary, _ = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert summary is not None
    assert summary["progress"] == {"worker_calls": 2, "reviewer_calls": 1, "latest_role": ""}


@_POSIX
def test_zero_mtime_is_distinct_from_an_absent_session(tmp_path: Path) -> None:
    _session(tmp_path, "worker", "123456ABCDEF", mtime=0)
    _session(tmp_path, "reviewer", "123456abcdeg", mtime=100)
    _session(tmp_path, "reviewer", "123456abcdef" * 2 + "12345678", mtime=200)
    assert lh_progress.read_progress(tmp_path) == lh_progress.TrialProgress(1, 0, "worker")
    _session(tmp_path, "reviewer", "123456abcdef", mtime=0)
    assert lh_progress.read_progress(tmp_path) == lh_progress.TrialProgress(1, 1, "")


@_POSIX
def test_links_at_role_and_session_levels_are_never_followed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    external = tmp_path / "external"
    worker = _session(external, "worker", "123456abcdef", mtime=100)
    reviewer = _session(external, "reviewer", "123456abcdef", mtime=200)
    output = tmp_path / "trial"
    (output / "chrys-sessions" / "worker" / "sessions").mkdir(parents=True)
    (output / "chrys-sessions" / "reviewer").mkdir(parents=True)
    symlink_or_skip(output / "chrys-sessions" / "reviewer" / "sessions", reviewer.parent, target_is_directory=True)
    symlink_or_skip(
        output / "chrys-sessions" / "worker" / "sessions" / "123456abcdef",
        worker,
        target_is_directory=True,
    )
    code, summary, _ = _status(monkeypatch, capsys, output, "--progress")
    assert code == 0 and summary is not None
    assert summary["progress"] == {"worker_calls": 0, "reviewer_calls": 0, "latest_role": ""}


@_POSIX
def test_scan_skips_symlinks_above_the_trial_and_at_the_sessions_root(tmp_path: Path) -> None:
    trial = tmp_path / "physical" / "trial"
    _session(trial, "worker", "123456abcdef", mtime=200)
    alias = tmp_path / "alias"
    symlink_or_skip(alias, trial.parent, target_is_directory=True)
    other = tmp_path / "other"
    other.mkdir()
    symlink_or_skip(other / "chrys-sessions", trial / "chrys-sessions", target_is_directory=True)
    assert lh_progress.read_progress(trial) == lh_progress.TrialProgress(1, 0, "worker")
    assert lh_progress.read_progress(alias / "trial") == lh_progress.TrialProgress()
    assert lh_progress.read_progress(other) == lh_progress.TrialProgress()


@_POSIX
def test_progress_scan_is_capped_per_role(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for index in range(3):
        _session(tmp_path, "worker", f"{index:012x}", mtime=100 + index)
        _session(tmp_path, "reviewer", f"{index:012x}", mtime=200 + index)
    monkeypatch.setattr(lh_progress, "MAX_ENTRIES_PER_ROLE", 2)
    code, summary, _ = _status(monkeypatch, capsys, tmp_path, "--progress")
    assert code == 0 and summary is not None
    assert summary["progress"] == {"worker_calls": 2, "reviewer_calls": 2, "latest_role": "reviewer"}
    assert lh_progress.read_progress(tmp_path, limit=3) == lh_progress.TrialProgress(2, 2, "reviewer")


def test_windows_scan_counts_nothing_even_where_sessions_exist(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The POSIX controller is the only creator of role sessions, so a Windows
    # scan reports empty counts without walking the directory tree.
    _session(tmp_path, "worker", "123456abcdef", mtime=100)
    _session(tmp_path, "reviewer", "123456abcdef", mtime=200)
    monkeypatch.setattr(lh_progress, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(lh_progress, "os", SimpleNamespace())
    assert lh_progress.read_progress(tmp_path) == lh_progress.TrialProgress()
    assert inspect_trial(tmp_path) == TrialSnapshot()


def test_shared_progress_module_has_no_tui_dependency() -> None:
    source = Path(lh_progress.__file__).read_text(encoding="utf-8")
    assert "textual" not in source.lower()
    assert "chrys.app.tui" not in source


@_POSIX
def test_cli_and_tui_agree_on_the_shared_scan(tmp_path: Path) -> None:
    _record(tmp_path)
    _session(tmp_path, "worker", "123456abcdef", mtime=100)
    _session(tmp_path, "reviewer", "123456abcded", mtime=200)
    progress = lh_progress.read_progress(tmp_path)
    assert (progress.worker_calls, progress.reviewer_calls, progress.latest_role) == (1, 1, "reviewer")
    assert inspect_trial(tmp_path) == TrialSnapshot(
        1,
        1,
        "reviewer",
        Receipt("demo-task", "trial-1", "work-7", 7, "active", "max_turns", "passed", False, False),
    )


@_POSIX
def test_tui_override_of_the_entry_cap_stays_effective(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lh_monitor, "_MAX_ENTRIES_PER_ROLE", 1)
    _session(tmp_path, "worker", "000000000001", mtime=100)
    _session(tmp_path, "worker", "000000000002", mtime=200)
    assert inspect_trial(tmp_path) == TrialSnapshot(1, 0, "worker")
