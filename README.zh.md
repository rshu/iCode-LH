# iCode-LH

简体中文 · [English](README.md) · [长程任务指南](docs/zh-Hans/guides/running/long-horizon.md)

iCode-LH 让你在终端里启动、跟踪和恢复长程编程任务。你写明需求和验证方法，Worker 负责修改代码，Reviewer 独立检查结果。控制器根据反馈安排后续修复并保存进度。你可以使用任务面板，也可以在脚本里调用 `icode lh`。

iCode-LH 是基于 [openJiuwen-ai/iCode](https://github.com/openJiuwen-ai/iCode) 开发的独立项目。感谢 iCode 的维护者和所有贡献者提供终端界面、智能体运行环境、工具和 Agent Client Protocol 支持。

## 从源码运行

先安装 Git 和 [uv](https://docs.astral.sh/uv/)。仓库指定的 Python 版本为 3.14.10，uv 会按需安装。

```shell
git clone https://github.com/rshu/iCode-LH.git
cd iCode-LH
uv sync --locked
uv run icode
```

用 `icode` 或 `icode serve` 启动新会话时，默认打开**长程任务面板**。你可以填写新任务，也可以打开最近的试跑。只有选择 **启动** 或 **恢复** 并确认后，任务才会执行。

按 **Esc** 或选择 **对话** 进入普通对话。在对话中，按 **F4** [配置本地模型](docs/zh-Hans/guides/configuration/models.md)，按 **F8** 查看帮助，输入 `/lh` 重新打开任务面板。普通对话无需控制器。

要直接进入对话，可运行 `uv run icode --chat`，浏览器版用 `icode serve --chat`。指定 `-s` 或 `--session` 时，iCode 会照常恢复指定会话。

### 准备长程任务

长程任务支持 macOS 和 Linux，需要单独安装获授权的私有控制器。请按[控制器配置指南](docs/zh-Hans/guides/running/long-horizon.md#准备控制器和模型)准备运行环境。回到 iCode-LH 根目录，将 `my-model` 换成已保存的模型 ID 或唯一名称，检查配置。

```shell
uv run icode lh doctor -m my-model
```

> **请在虚拟机等隔离环境中使用可信项目的可丢弃副本。** Worker 和 Reviewer 都能跳过审批执行 Shell 命令、写入文件，交付时可能直接修改项目。外部控制器无法执行 iCode 的沙箱限制，启用该沙箱时无法启动长程任务。每次新试跑都应在项目之外使用新的输出目录或空目录。

## 用任务面板修复一个 Python 问题

假设你的 Python 项目位于 `/work/sample`。`slugify` 把连续的空格转换成了多个连字符，你希望它只保留一个。

1. 运行 `uv run icode`，在任务面板中将“项目目录”设为 `/work/sample`，核对模型和输出目录。
2. 在“任务描述”中输入下面的需求。也可以把需求写入 UTF-8 文件，改填“任务文件”。两项只填一项。

   > 修复 `slug.py` 中的 `slugify`。保留 ASCII 字母和数字，将字母转为小写，把连续的其他字符合并为一个连字符，并去掉首尾的连字符。例如，`slugify("Hello   World!")` 应返回 `hello-world`。如果结果为空，返回 `untitled`。请保留原有测试，不要修改测试文件。

3. 在“验证命令”中输入 `python3 -B -m unittest -q`。在“试跑设置”中将总预算设为 `1200` 秒。选择 **启动**，核对参数并确认允许无人值守执行。
4. 面板会显示已用时间、两个角色的调用次数和最近活动。选择 **隐藏** 返回对话，试跑会继续。再次输入 `/lh` 即可查看进度。试跑期间请避免同时修改该项目。
5. 结束后查看验证、接受和交付状态，再到项目目录运行 `git status` 和 `git diff`，检查改动和新增文件。

### 停止与恢复

选择 **停止** 或退出 iCode 会关闭控制器，上次保存之后的进度可能丢失。只有输出目录中存在有效的 `selection.json` 时才能恢复。

在任务面板的“打开最近的试跑…”中选择记录，核对原有设置和交付情况，选择 **恢复** 并再次确认。面板会自动读取工作 ID 和修订号，已用预算继续累计。

## 从命令行运行

将上面的需求保存为 `/work/task.md`。在 iCode-LH 根目录启动一次新试跑。

```shell
uv run icode lh run --task /work/task.md -C /work/sample \
  --output /work/results/slug-01 --task-id slugify --trial-id slug-01 \
  -m my-model --budget-seconds 1200 \
  --verify 'python3 -B -m unittest -q' --allow-unattended

uv run icode lh status --output /work/results/slug-01
```

试跑期间，可在另一个终端给 `status` 命令加上 `--progress`。即使尚未保存第一次结果，也能查看 Worker 和 Reviewer 的会话数。

`run` 返回退出码 `0` 只表示已有候选结果。查看 `status` 输出中的 `verification`、`internal_accepted` 和 `delivered`，分别确认验证、接受和交付情况。

要在对话中接着处理这次试跑，请打开 `/lh`，将“输出目录”设为 `/work/results/slug-01`，选择 **读取结果**（Load output），再补齐原始任务文件、项目、模型和设置。更多选项见[长程任务指南](docs/zh-Hans/guides/running/long-horizon.md)。

## 数据与隐私

模型请求可能将任务内容、源码和工具输出发送给你配置的模型服务商。直接输入的任务保存在 `~/.chrys/lh-tasks/`，最近 12 次试跑的设置和验证命令保存在 `~/.chrys/lh-trials.json`。控制器还会在项目的 `.pact` 目录中保存状态。请限制本地记录和输出目录的访问权限，避免在任务或命令中写入敏感信息。

## 项目来源与许可

iCode-LH 基于 [openJiuwen-ai/iCode 的提交 `9ad99384`](https://github.com/openJiuwen-ai/iCode/commit/9ad993845920ccfad14d1409acf50f2cf89defc8)，沿用 [Apache License 2.0](LICENSE)。第三方组件的版权和许可声明见 [NOTICE](NOTICE)。
