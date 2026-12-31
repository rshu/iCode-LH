# Run long-horizon tasks with icode lh

On a fresh launch, `icode`, `uv run icode` and `icode serve` open the
long-horizon task panel after startup. Enter a task or open a recent
trial. The Worker and Reviewer start only after you select **Start** or
**Resume** and confirm unattended execution.

Press **Esc** or choose **Chat** for regular chat. Enter `/lh` to reopen
the panel. To start directly in chat, run `icode --chat` in the terminal
or `icode serve --chat` for the browser. Use `-s` / `--session` to restore
a saved session. The standalone `icode run` and `icode lh` commands work
as before.

## Prepare the controller and model

Long-horizon runs require macOS or Linux and separate access to the
private controller. Regular chat works without it.
Use an isolated host such as a VM. If the iCode sandbox is enabled,
`doctor` and `run` refuse to proceed because the external controller
cannot enforce those restrictions.

Use a trusted, authorized copy of the private controller in a separate
directory. Start with a clean checkout. The following commands pin it to
the required commit in detached HEAD mode and install its own environment.
Replace the example path with your controller directory.

```shell
export ICODE_LH_CONTROLLER=/path/to/controller
(
  cd "$ICODE_LH_CONTROLLER" || exit 1
  git switch --detach 7998b701d5b76c47a3cd1139e5aafc3709d44777 || exit 1
  uv sync --locked --extra chrys --python 3.12
)
```

Keep the checkout clean and detached. The default location is
`~/.local/share/icode-lh/controller`. You can also pass `--controller DIR`
after `icode lh doctor` or `icode lh run` to select it for one command.

Run the remaining commands from the iCode-LH source directory. If you need
to [configure a model](../configuration/models.md), start `uv run icode --chat`
and press **F4**. Replace `my-model` with a saved local model ID or unique
name. Omit `-m` from `doctor` to check the installation alone.

```shell
uv sync --locked
uv run icode lh doctor -m my-model
```

## Start and monitor a trial

> **Both roles bypass approval.** The Worker and Reviewer can run shell
> commands and write files. Successful delivery can change files directly
> in the target project. Use a disposable copy of a trusted Git project
> and keep secrets out of its files and environment. A temporary home holds
> the selected model and the two role profiles. It does not restrict access
> to the host.

1. Start `uv run icode`. In the panel, type the requirements in **Task** or
   enter a UTF-8 file path in **Task file**. Use only one.
2. Check the project and local model. The panel uses the current session's
   defaults. At the terminal, use `icode -m my-model -C /work/project` to
   set both, or use `--workspace NAME` in place of `-C` to use a workspace's
   primary folder. The panel generates task and trial IDs and suggests
   `~/icode-lh-runs/<trial>` for output. Add a verification command if needed.
   Leave limits blank to use the controller's defaults.
3. Select **Start** and confirm unattended execution. The monitor shows
   elapsed time, call counts for each role and the most recent activity.
   **Hide** returns to chat while the trial runs. Use `/lh` to reopen it.
   Avoid editing the project until the trial ends.

**Stop** or quitting iCode asks the controller to save a checkpoint and shut
down. Allow up to five minutes for large projects, plus up to 15 seconds for
the TUI to finish cleanup. Leave the terminal open while it says **Stopping**.
If the stop times out (exit 124), the receipt may be missing or stale. Check
the saved revision with `icode lh status --output DIR` before continuing.
Work since the last saved revision may be lost.

To resume, open a recent trial from the dropdown.
For a CLI trial, enter its **Output** directory, choose **Load output** and
supply the original task file, project, model and settings. Review the
verification and delivery results before selecting **Resume** and confirming
unattended execution again. The panel reads the work ID and revision from
a valid `selection.json`. Without it, you can start fresh with **New trial**.

If the controller cannot start the Reviewer to define the goal contract,
iCode-LH can resume the same suite trial automatically once per invocation.
It starts fresh ACP processes only for a matching, active checkpoint with
time and role calls remaining. The controller keeps the original deadline,
call count and verification requirements. If recovery fails, check the
saved result before deciding whether to resume manually.

iCode saves typed tasks under `~/.chrys/lh-tasks/` and the 12 most recent
trial settings, including verification commands, in `~/.chrys/lh-trials.json`.
Keep secrets out of both.

## Run a trial

For the same unattended execution from the command line, use `icode lh run`.
Put the requirements in a UTF-8 text file. Choose a new or empty output
directory. Keep the project, output, controller and `~/.chrys` directories
separate. Logs and transcripts can include source code and task details,
so keep the output private. The controller saves state under `.pact` in
the project and uses `~/.chrys/lh-worktrees` for Git worktrees.

This example gives the trial one hour and uses the project's own check.
Replace the paths, model and check command with yours.

```shell
uv run icode lh run --task /work/task.md -C /work/project \
  --output /work/results/trial-01 --task-id fix-tests --trial-id trial-01 \
  -m my-model --allow-unattended --budget-seconds 3600 \
  --control-profile bounded --verify 'make test'
```

- `-C` defaults to the current directory. Both IDs are required. Use up to
  255 ASCII letters, digits, dots, hyphens and underscores per ID. Start
  with a letter or digit.
- `--workflow suite` is the default. Use `--workflow benchmark` for the older
  workflow. The default control profile is `legacy`. The `bounded` profile
  requires `suite` and a supplied `--verify` command.
- To limit work, add `--max-turns 5` for implementation turns, `--max-role-calls 32`
  for role calls or `--turn-timeout 600` for seconds per call. Omitted limits
  use the controller's defaults.
- In the suite workflow, setting **Max role calls** or `--max-role-calls`
  skips the optional audit after acceptance. The controller still checks the
  candidate, runs the supplied verification command and handles delivery.
  This keeps a second review from using the last calls after acceptance.
  Leave the role limit blank to use the controller's normal audit policy.

## Check the result and resume

The controller prints a JSON summary to standard output. To inspect the
saved result later, run the following command. It reads `selection.json`
without needing the controller or a model.

```shell
uv run icode lh status --output /work/results/trial-01
```

The JSON shows why the trial stopped (`stop_reason`), the check result
(`verification`), whether the controller accepted the candidate
(`internal_accepted`) and whether it delivered the changes (`delivered`).
Check the target project's Git diff and review any new files.

If an earlier run shows `accepted_fallback_retained` with **Delivered No**,
the accepted patch is still an export. Resuming does not reset the spent
budget. Check the `export_patch` path in `selection.json` and review the
patch against the original checkout before applying it.

| Controller exit code | Meaning |
| --- | --- |
| 0 | A candidate is available. Check whether it passed verification and was delivered. |
| 1 | No selection or a command error |
| 3 | Internal failure |
| 4 | No candidate available |

To resume, keep the project, task file and output directory intact. Repeat
the original command with the same settings and add both
`--work-id WORK_ID --expected-revision REVISION`. Copy the values from
`work_id` and `revision` in the latest `icode lh status` output. A stale revision
is rejected. Resuming keeps the trial's accumulated budget usage.

### Monitor a running trial

Run this command in another terminal for an offline snapshot. It reads the
output directory without starting a model or controller.

```shell
uv run icode lh status --output /work/results/trial-01 --progress
```

Before the first `selection.json` exists, the command returns exit code 0
and prints only `progress`. An empty output directory gives zero counts
and an empty `latest_role`. Without `--progress`, status requires a receipt.

```json
{
  "progress": {
    "worker_calls": 2,
    "reviewer_calls": 1,
    "latest_role": "reviewer"
  }
}
```

Once a receipt exists, the command adds `progress` to the usual status fields.
During Resume, the saved revision and results can stay unchanged while the
session counts increase. Check `delivered` before relying on the changes.

```json
{
  "task_id": "fix-tests",
  "trial_id": "trial-01",
  "work_id": "work-7",
  "revision": 7,
  "status": "active",
  "stop_reason": "max_turns",
  "verification": "passed",
  "internal_accepted": true,
  "delivered": false,
  "progress": {
    "worker_calls": 2,
    "reviewer_calls": 1,
    "latest_role": "reviewer"
  }
}
```

Like the TUI, the CLI counts session directories with valid 12-character
IDs under `chrys-sessions/<role>/sessions`. It scans up to 4,096 entries per
role without following links or reading transcripts. `latest_role` uses the
newest directory modification time. It is `""` for a tie or no sessions.
Counts include interrupted calls and do not measure completion. Windows
reports zero counts and an empty role.

Use the physical output path, with no symbolic links. Both status modes
fail with a nonzero exit code and empty standard output if the directory
is missing or inaccessible, or the receipt is unsafe or malformed. A receipt
must be a regular file owned by the current user, at most 4 MiB, with a
recognized schema and valid field types. On macOS and Linux it must also
deny group and other users write access.
