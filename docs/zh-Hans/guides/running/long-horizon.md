# 使用 icode lh 运行长程任务

在 macOS 或 Linux 上，用 `icode lh` 将任务文件交给 Worker 实现，再由 Reviewer 独立检查。外部控制器负责安排执行、检查和重试。只有长程任务需要这个控制器。

## 准备控制器和模型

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

在 iCode-LH 源码根目录运行后续命令。如需[配置模型](../configuration/models.md)，运行 `uv run icode` 后按 **F4**。将 `my-model` 换成已保存的本地模型 ID 或唯一名称。只检查安装情况时，可以省略 `doctor` 的 `-m` 参数。

```shell
uv sync --locked
uv run icode lh doctor -m my-model
```

## 开始试跑

> **两个角色都跳过审批。** Worker 和 Reviewer 都可以执行 Shell 命令并写入文件。交付成功时，控制器可能直接修改目标项目中的文件。请使用可丢弃的可信 Git 项目副本，清除文件和环境变量中的敏感信息。临时主目录中只配置所选模型和两个角色，无法限制它们访问宿主系统。

将需求写入 UTF-8 文本文件。指定一个新目录或空目录来保存输出。项目、输出目录、控制器和 `~/.chrys` 应相互独立。日志和对话记录可能包含源码和任务细节，请限制输出目录的访问权限。控制器会把运行状态写到项目的 `.pact` 目录中，并在 `~/.chrys/lh-worktrees` 下创建 Git 工作树。

下例给本次试跑分配一小时，并使用项目自带的检查命令。请替换路径、模型和检查命令。

```shell
uv run icode lh run --task /work/task.md -C /work/project \
  --output /work/results/trial-01 --task-id fix-tests --trial-id trial-01 \
  -m my-model --allow-unattended --budget-seconds 3600 \
  --control-profile bounded --verify 'make test'
```

- `-C` 默认使用当前目录。任务 ID 和试跑 ID 都必填，须以字母或数字开头，只能使用字母、数字、点、连字符和下划线。
- 默认工作流为 `--workflow suite`，可用 `--workflow benchmark` 选择旧版工作流。默认控制策略为 `legacy`。选择 `--control-profile bounded` 时须使用 `suite` 并通过 `--verify` 提供检查命令。
- 可用 `--max-turns 5` 限制实现轮数，用 `--max-role-calls 32` 限制角色调用次数，用 `--turn-timeout 600` 将单次调用的超时设为 600 秒。未指定的限制沿用控制器默认值。

## 检查结果与恢复任务

控制器向标准输出写入 JSON 摘要。稍后可用以下命令读取已保存的 `selection.json`，无需控制器或模型。

```shell
uv run icode lh status --output /work/results/trial-01
```

输出的 JSON 包含停止原因（`stop_reason`）、验证结果（`verification`）、控制器是否接受候选结果（`internal_accepted`）以及是否完成交付（`delivered`）。请查看目标项目中的 Git 差异并检查新增文件。

| 控制器退出码 | 含义 |
| --- | --- |
| 0 | 有候选结果。仍需确认是否通过验证并完成交付。 |
| 1 | 没有选择结果或命令出错 |
| 3 | 内部错误 |
| 4 | 没有可用的候选结果 |

如需恢复，请保留项目、任务文件和输出目录。使用原来的参数再次运行命令，同时加上 `--work-id WORK_ID --expected-revision REVISION`。从最新的 `icode lh status` 输出中读取 `work_id` 和 `revision`，分别填入这两个参数。控制器会拒绝过期的修订号，恢复后继续累计已用预算。
