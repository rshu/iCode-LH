# iCode-LH

English · [简体中文](README.zh.md) · [Long-horizon guide](docs/en/guides/running/long-horizon.md)

iCode-LH is a terminal coding assistant for tasks that take several rounds of
implementation and review. Give it a Git checkout, a task, and a command that
checks the result. A **Worker** makes the change. A **Reviewer** checks it
independently. You can follow both roles in the task panel, stop a run, and resume from
a saved revision after restarting the app.

This independent project builds on [iCode](https://github.com/openJiuwen-ai/iCode)
by the openJiuwen community. iCode-LH adds the long-horizon controller integration,
the interactive task monitor, and the `icode lh` commands.

## Run from source

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
The checkout pins Python 3.14.10. Run these commands to start the terminal UI.

```sh
git clone https://github.com/rshu/iCode-LH.git
cd iCode-LH
uv sync --locked
uv run icode
```

On a fresh launch, `icode` and `icode serve` open the **long-horizon task panel**.
Enter a new task or open a recent trial. Nothing runs until you choose **Start**
or **Resume** and confirm.

Press **Esc** or choose **Chat** to enter regular chat. From chat, press **F4**
to [add a model profile](docs/en/guides/configuration/models.md), **F8** for
help, or enter `/lh` to reopen the panel. Chat works without the controller.

To go straight to chat, use `uv run icode --chat` in the terminal or
`icode serve --chat` for browser sessions. With `-s` / `--session`, iCode
restores the requested session.

**Long-horizon runs require macOS or Linux and separate access to the private
controller.** Follow the [controller setup guide](docs/en/guides/running/long-horizon.md#prepare-the-controller-and-model).
Then check your installation from the iCode-LH directory. Replace `my-model`
with the saved profile ID or its unique name. This check makes no model request.

```sh
uv run icode lh doctor -m my-model
```

## Try a task

> **Use a disposable Git checkout on an isolated host.** After you confirm a
> run, both roles can write files and execute shell commands without asking
> again. Delivery can change the target checkout directly. The external
> controller cannot enforce the iCode sandbox, so runs are blocked when it is enabled.

Start `uv run icode`. In the task panel, try this example for a Python
project with a failing URL slug test.

> Fix `slugify` in `slug.py`. Keep ASCII letters and digits, lowercase the
> letters, collapse runs of separators into one hyphen, and trim edge hyphens.
> For example, `slugify("Hello   World!")` should return `hello-world`.
> Return `untitled` for an empty result. Leave the tests unchanged.

Set **Project** to the disposable checkout and **Verification** to
`python3 -B -m unittest -q`. Choose a new or empty **Output** directory outside
the checkout. Set the budget to 1,200 seconds, then choose **Start** and review
the settings.

| Action | How it works |
| --- | --- |
| Monitor progress | Follow elapsed time, Worker and Reviewer call counts, and the most recent activity. |
| Return to chat | Choose **Hide**. The run continues while the app stays open. Enter `/lh` to return. Avoid editing the same checkout during the run. |
| Stop | Choose **Stop** and confirm. Work since the last saved revision may be lost. |
| Resume | Open a recent trial, check the saved work ID and revision, then choose **Resume**. |
| Inspect delivery | Check verification, acceptance, and delivery separately. Review the target checkout with `git status` and `git diff`. |

Resume requires a valid `selection.json`. Keep the original project, task file,
and output directory intact. For a trial started from the CLI, enter its
**Output** directory, choose **Load output**, and supply the original settings.

## Run the same task from a script

Save the task as a UTF-8 file and substitute your own paths and model profile.
The example sets a 20-minute budget.

```sh
uv run icode lh run \
  --task /work/task.md -C /work/sample \
  --output /work/results/slug-01 \
  --task-id slugify --trial-id slug-01 \
  -m my-model --budget-seconds 1200 \
  --verify 'python3 -B -m unittest -q' --allow-unattended

uv run icode lh status --output /work/results/slug-01
```

While the run is active, add `--progress` to the status command in another
terminal. It reports Worker and Reviewer session counts even before the
first saved result.

Exit code `0` from `lh run` means the controller found a candidate. Check `verification`,
`internal_accepted`, and `delivered` in the saved result. The
[CLI guide](docs/en/guides/running/long-horizon.md#check-the-result-and-resume)
explains how to resume with the saved work ID and revision.

## Privacy

Your configured model provider receives the task and relevant project context.
Keep secrets out of prompts, verification commands, and the sample checkout.
Treat the output directory as private because it can contain code and transcripts.
The TUI saves typed tasks in `~/.chrys/lh-tasks/` and recent trial settings in
`~/.chrys/lh-trials.json`. The controller keeps project state in `.pact/`.

## Credits and license

Thank you to the authors and contributors of
[openJiuwen-ai/iCode](https://github.com/openJiuwen-ai/iCode) for the terminal
UI, agent runtime, tools, and Agent Client Protocol support. This repository
starts from [iCode revision `9ad99384`](https://github.com/openJiuwen-ai/iCode/commit/9ad993845920ccfad14d1409acf50f2cf89defc8).
The original project maintains the development history of that code.

iCode-LH is distributed under the [Apache License 2.0](LICENSE). See
[NOTICE](NOTICE) for the original copyright and third-party attributions.
