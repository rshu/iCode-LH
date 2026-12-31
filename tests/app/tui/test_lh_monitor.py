# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""The long-horizon screen reads progress without opening role transcripts."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from chrys.app.tui.support import lh_monitor
from chrys.app.tui.support.lh_monitor import Receipt, TrialSnapshot, inspect_trial
from chrys.foundation.platform import get_platform
from tests.support.secure_files import plant_owner_only_bytes
from tests.support.symlinks import symlink_or_skip

_POSIX = pytest.mark.skipif(get_platform().is_windows, reason="The controller only creates sessions on POSIX.")


def _record(output: Path, **fields: object) -> None:
    data = {
        "schema": "chrys-acp-pact/benchmark-result/v1",
        "task_id": "build-docs",
        "trial_id": "trial_1",
        "work_id": "work.7",
        "revision": 7,
        **fields,
    }
    plant_owner_only_bytes(output / "selection.json", json.dumps(data).encode())


def test_missing_evidence_is_normal_during_launch(tmp_path: Path) -> None:
    output = tmp_path / "pending"
    assert inspect_trial(output) == TrialSnapshot()
    assert not output.exists()
    assert inspect_trial(tmp_path) == TrialSnapshot()


def test_invalid_output_entry_never_breaks_polling(tmp_path: Path) -> None:
    assert inspect_trial(tmp_path / "bad\x00path") == TrialSnapshot(malformed=True)


@_POSIX
def test_recent_role_and_counts_use_only_session_directories(tmp_path: Path) -> None:
    sessions = tmp_path / "chrys-sessions"
    worker = sessions / "worker" / "sessions"
    reviewer = sessions / "reviewer" / "sessions"
    first = worker / "123456abcdef"
    second = worker / "123456abcdee"
    last = reviewer / "123456abcded"
    for path in (first, second, last):
        path.mkdir(parents=True)
    plant_owner_only_bytes(first / "session.json", b"not a transcript")
    (reviewer / ".locks").mkdir()
    (reviewer / "0123456789ab").touch()
    (reviewer / "unrelated").mkdir()
    for index, path in enumerate((first, second, last), start=1):
        os.utime(path, (100 * index, 100 * index))
    assert inspect_trial(tmp_path) == TrialSnapshot(2, 1, "reviewer")
    os.utime(second, (400, 400))
    assert inspect_trial(tmp_path) == TrialSnapshot(2, 1, "worker")


@_POSIX
def test_links_at_role_and_session_levels_are_ignored(tmp_path: Path) -> None:
    sessions = tmp_path / "chrys-sessions"
    (sessions / "worker" / "sessions").mkdir(parents=True)
    target = tmp_path / "external"
    folder = target / "sessions" / "123456abcdef"
    folder.mkdir(parents=True)
    symlink_or_skip(sessions / "reviewer", target, target_is_directory=True)
    symlink_or_skip(sessions / "worker" / "sessions" / folder.name, folder, target_is_directory=True)
    assert inspect_trial(tmp_path) == TrialSnapshot()


@_POSIX
def test_scan_caps_entries_per_role(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lh_monitor, "_MAX_ENTRIES_PER_ROLE", 2)
    for index in range(3):
        (tmp_path / "chrys-sessions" / "worker" / "sessions" / f"{index:012x}").mkdir(parents=True)
    assert inspect_trial(tmp_path) == TrialSnapshot(2, 0, "worker")


def test_receipt_separates_verification_acceptance_and_delivery(tmp_path: Path) -> None:
    _record(
        tmp_path,
        status="active",
        stop_reason="max_turns",
        public_verification={"status": "passed", "stdout_tail": "do not display"},
        internal_accepted=True,
        delivered=False,
        unrelated="[b]private[/b]",
    )
    assert inspect_trial(tmp_path) == TrialSnapshot(
        receipt=Receipt("build-docs", "trial_1", "work.7", 7, "active", "max_turns", "passed", True, False)
    )


def test_optional_receipt_fields_can_be_absent(tmp_path: Path) -> None:
    _record(tmp_path, revision=0, public_verification=None, stop_reason=None)
    assert inspect_trial(tmp_path) == TrialSnapshot(
        receipt=Receipt("build-docs", "trial_1", "work.7", 0, "", "", "", False, False)
    )


@pytest.mark.parametrize(
    "change",
    [
        {"schema": "wrong"},
        {"task_id": "../file"},
        {"trial_id": "-flag"},
        {"work_id": None},
        {"revision": -1},
        {"revision": True},
        {"revision": "2"},
        {"internal_accepted": "false"},
        {"delivered": 1},
        {"status": "[bold]"},
        {"stop_reason": "x\x1b[2J"},
        {"public_verification": {"status": ["passed"]}},
        {"public_verification": "passed"},
    ],
)
def test_bad_identifiers_and_untrusted_display_text_fail_closed(tmp_path: Path, change: dict[str, object]) -> None:
    _record(tmp_path, **change)
    assert inspect_trial(tmp_path) == TrialSnapshot(malformed=True)


@pytest.mark.parametrize("payload", [b"", b"{", b"\xff", b"[]", b"[" * 2000 + b"]" * 2000])
def test_partial_or_invalid_receipt_is_not_a_missing_trial(tmp_path: Path, payload: bytes) -> None:
    plant_owner_only_bytes(tmp_path / "selection.json", payload)
    assert inspect_trial(tmp_path) == TrialSnapshot(malformed=True)


def test_oversize_receipt_is_rejected(tmp_path: Path) -> None:
    _record(tmp_path, unrelated="a" * (4 * 1024 * 1024))
    assert inspect_trial(tmp_path) == TrialSnapshot(malformed=True)


@_POSIX
@pytest.mark.parametrize("mode", [0o620, 0o666])
def test_untrusted_receipts_keep_progress_but_never_supply_resume_data(tmp_path: Path, mode: int) -> None:
    _record(tmp_path)
    (tmp_path / "selection.json").chmod(mode)
    (tmp_path / "chrys-sessions" / "worker" / "sessions" / "123456abcdef").mkdir(parents=True)
    assert inspect_trial(tmp_path) == TrialSnapshot(1, 0, "worker", malformed=True)


def test_fifo_receipt_is_invalid_even_without_a_writer(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("Requires POSIX FIFOs")
    os.mkfifo(tmp_path / "selection.json", 0o600)
    assert inspect_trial(tmp_path) == TrialSnapshot(malformed=True)


def test_symlinked_receipt_and_parent_are_rejected(tmp_path: Path) -> None:
    output = tmp_path / "actual"
    output.mkdir()
    _record(output)
    (output / "chrys-sessions" / "worker" / "sessions" / "123456abcdef").mkdir(parents=True)
    alias = tmp_path / "alias"
    symlink_or_skip(alias, output, target_is_directory=True)
    symlink_or_skip(tmp_path / "selection.json", output / "selection.json")
    assert inspect_trial(tmp_path) == TrialSnapshot(malformed=True)
    assert inspect_trial(alias) == TrialSnapshot(malformed=True)
