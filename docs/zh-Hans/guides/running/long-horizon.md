# 使用 icode lh 运行长程任务

用 `icode`、`uv run icode` 或 `icode serve` 启动新会话后，长程任务面板会自动打开。可以填写新任务或打开最近的试跑。只有选择 **启动** 或 **恢复** 并确认允许无人值守执行后，Worker 和 Reviewer 才会开始工作。

按 **Esc** 或选择 **对话** 进入普通对话，输入 `/lh` 可重新打开面板。要直接进入对话，在终端运行 `icode --chat`，浏览器版用 `icode serve --chat`。指定 `-s` 或 `--session` 时照常恢复已有会话。独立命令 `icode run` 和 `icode lh` 的用法不变。

## 准备控制器和模型

长程任务支持 macOS 和 Linux，需要单独安装获授权的私有控制器。普通对话无需控制器。

请使用虚拟机等隔离环境。外部控制器无法执行 iCode 的沙箱限制，因此启用 iCode 沙箱时，`doctor` 和 `run` 都会拒绝运行。

在单独的目录中准备一份来源可信、已获授权的私有控制器副本。先确认工作区干净。将下方示例路径换成你的控制器目录，然后切换至指定提交，让 HEAD 处于分离状态，并为控制器安装独立的运行环境。

```shell
export ICODE_LH_CONTROLLER=/path/to/controller
(
  cd "$ICODE_LH_CONTROLLER" || exit 1
  git switch --detach 7998b701d5b76c47a3cd1139e5aafc3709d44777 || exit 1
  uv sync --locked --extra chrys --python 3.12
)
```

保持控制器工作区干净，HEAD 处于分离状态。默认路径为 `~/.local/share/icode-lh/controller`。也可以在 `icode lh doctor` 或 `icode lh run` 后加 `--controller DIR`，只为本次命令指定目录。

在 iCode-LH 源码根目录运行后续命令。如需[配置模型](../configuration/models.md)，运行 `uv run icode --chat` 后按 **F4**。将 `my-model` 换成已保存的本地模型 ID 或唯一名称。只检查安装情况时，可以省略 `doctor` 的 `-m` 参数。

```shell
uv sync --locked
uv run icode lh doctor -m my-model
```

## 启动并监控试跑

> **两个角色都跳过审批。** Worker 和 Reviewer 都可以执行 Shell 命令并写入文件。交付成功时，控制器可能直接修改目标项目中的文件。请使用可丢弃的可信 Git 项目副本，清除文件和环境变量中的敏感信息。临时主目录中只配置所选模型和两个角色，无法限制它们访问宿主系统。

1. 运行 `uv run icode`。在面板的“任务描述”中填写需求，或在“任务文件”中输入 UTF-8 文件的路径，两者只填一项。
2. 核对项目目录和本地模型，默认沿用当前会话的选择。可在终端用 `icode -m my-model -C /work/project` 同时指定模型和目录，也可以用 `--workspace NAME` 代替 `-C` 来选择工作区的主目录。面板会生成任务 ID 和试跑 ID，默认输出目录为 `~/icode-lh-runs/<trial>`。可按需填写验证命令。限制项留空时使用控制器默认值。
3. 选择“启动”并确认允许无人值守执行。监控面板会显示已用时间、各角色的调用次数和最近的活动。选择“隐藏”可以返回对话，试跑会在后台继续。输入 `/lh` 可重新打开面板。试跑结束前请避免同时修改项目。

选择“停止”或退出 iCode 时，控制器会尝试保存检查点并退出。大型项目最多可等待 5 分钟，终端界面另留 15 秒完成清理。显示“正在停止”时，请保持终端开启。如果停止超时（退出码 124），结果文件可能缺失或仍是旧版本。请先用 `icode lh status --output DIR` 核对已保存的修订号。上次保存之后的进度可能丢失。

如需恢复，请从下拉菜单中选择最近的试跑。如果试跑来自命令行，请填写原来的输出目录，选择“读取结果”，并提供原始任务文件、项目、模型和设置。查看验证和交付结果后，选择“恢复”，再次确认允许无人值守执行。面板会从有效的 `selection.json` 自动读取工作 ID 和修订号。缺少有效记录时，可以选择“新试跑”重置表单并重新开始。

如果控制器无法启动负责制定目标约定的 Reviewer，iCode-LH 每次运行最多会自动恢复同一 `suite` 试跑一次。只有检查点匹配、试跑仍处于活动状态且时间和角色调用预算均有剩余时，才会重新启动 ACP 进程。原有的截止时间、已用调用次数和验证要求均保持不变。如果自动恢复失败，请先检查保存的结果，再决定是否手动恢复。

直接输入的任务保存在 `~/.chrys/lh-tasks/`，最近 12 次试跑的设置（包括验证命令）保存在 `~/.chrys/lh-trials.json`。请勿在任务或设置中写入密钥。

## 开始试跑

要从命令行启动无人值守试跑，请使用 `icode lh run`。
将需求写入 UTF-8 文本文件。指定一个新目录或空目录来保存输出。项目、输出目录、控制器和 `~/.chrys` 应相互独立。日志和对话记录可能包含源码和任务细节，请限制输出目录的访问权限。控制器会把运行状态写到项目的 `.pact` 目录中，并在 `~/.chrys/lh-worktrees` 下创建 Git 工作树。

下例给本次试跑分配一小时，并使用项目自带的检查命令。请替换路径、模型和检查命令。

```shell
uv run icode lh run --task /work/task.md -C /work/project \
  --output /work/results/trial-01 --task-id fix-tests --trial-id trial-01 \
  -m my-model --allow-unattended --budget-seconds 3600 \
  --control-profile bounded --verify 'make test'
```

- `-C` 默认使用当前目录。任务 ID 和试跑 ID 都必填，每个最多 255 个 ASCII 字符。须以字母或数字开头，只能使用字母、数字、点、连字符和下划线。
- 默认工作流为 `--workflow suite`，可用 `--workflow benchmark` 选择旧版工作流。默认控制策略为 `legacy`。选择 `--control-profile bounded` 时须使用 `suite` 并通过 `--verify` 提供检查命令。
- 可用 `--max-turns 5` 限制实现轮数，用 `--max-role-calls 32` 限制角色调用次数，用 `--turn-timeout 600` 将单次调用的超时设为 600 秒。未指定的限制沿用控制器默认值。
- 在 `suite` 工作流中，通过面板或 `--max-role-calls` 设置角色调用上限后，控制器会跳过验收后的可选复查，避免复查耗尽最后的调用次数。控制器仍会审核候选结果、运行指定的验证命令并负责交付。将角色调用上限留空即可沿用控制器的默认复查策略。

## 检查结果与恢复任务

控制器向标准输出写入 JSON 摘要。稍后可用以下命令读取已保存的 `selection.json`，无需控制器或模型。

```shell
uv run icode lh status --output /work/results/trial-01
```

输出的 JSON 包含停止原因（`stop_reason`）、验证结果（`verification`）、控制器是否接受候选结果（`internal_accepted`）以及是否完成交付（`delivered`）。请查看目标项目中的 Git 差异并检查新增文件。

如果之前的试跑显示 `accepted_fallback_retained` 且未交付，说明已验收的补丁仅完成了导出。恢复任务不会重置已用预算。请在 `selection.json` 中查看 `export_patch` 路径，应用补丁前先对照原工作区检查内容。

| 控制器退出码 | 含义 |
| --- | --- |
| 0 | 有候选结果。仍需确认是否通过验证并完成交付。 |
| 1 | 没有选择结果或命令出错 |
| 3 | 内部错误 |
| 4 | 没有可用的候选结果 |

如需恢复，请保留项目、任务文件和输出目录。使用原来的参数再次运行命令，同时加上 `--work-id WORK_ID --expected-revision REVISION`。从最新的 `icode lh status` 输出中读取 `work_id` 和 `revision`，分别填入这两个参数。控制器会拒绝过期的修订号，恢复后继续累计已用预算。

### 查看运行中的试跑进度

在另一个终端运行以下命令即可离线查看当前进度。命令只读取输出目录，不会启动模型或控制器。

```shell
uv run icode lh status --output /work/results/trial-01 --progress
```

第一次生成 `selection.json` 前，命令以退出码 0 结束，只输出 `progress`。如果输出目录为空，两个计数均为零，`latest_role` 为空字符串。不带 `--progress` 时，必须已有结果文件。

```json
{
  "progress": {
    "worker_calls": 2,
    "reviewer_calls": 1,
    "latest_role": "reviewer"
  }
}
```

生成结果文件后，命令会在原有字段之外输出 `progress`。恢复试跑时，会话数可能持续增加，而修订号和结果仍来自上一次保存的记录。请查看 `delivered` 确认是否已交付。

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

命令行和终端面板都统计 `chrys-sessions/<role>/sessions` 下具有有效 12 位 ID 的会话目录。每个角色最多扫描 4,096 个目录项，不跟随符号链接，也不读取对话记录。`latest_role` 依据目录最后修改时间判断。两个角色的最新时间相同或均无会话时，其值为 `""`。计数包含已中断的调用，不能用来推算完成比例。Windows 上两个计数均为零，最近角色为空字符串。

请使用不含符号链接的实际输出路径。目录缺失或无法访问、结果文件不安全或格式错误时，无论是否带 `--progress`，命令都会以非零退出码结束，标准输出为空。结果文件必须是当前用户拥有的普通文件，大小不超过 4 MiB，且符合支持的格式和字段类型。macOS 和 Linux 上还要求同组用户和其他用户均无写入权限。
