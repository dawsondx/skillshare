# Oil Studio Agent Skill — Language Selection & Boundaries

For English instructions, start at [en/SKILL.en.md](en/SKILL.en.md). For Chinese instructions, start at [SKILL.md](SKILL.md). The app installs both languages together as one Skill; choose one entry based on the user's conversation language and do not run both. Both entries support English and Chinese voice-overs. To override CLI output language without changing app preferences, pass `--lang en` or `--lang zh-Hans`. Speech recognition language is separate: pass `transcribe --locale en-US` or `--locale zh-CN` when needed.

## Data, permissions, and boundaries

Supports macOS (Apple silicon, macOS 15 or later) and Windows (Windows 10/11) with Oil Studio recording projects (`.oilstudio`). An existing MP4/MOV/M4V can be imported as a new project first; quick edits of videos the user doesn't want in Oil Studio don't use this Skill. The agent accesses projects exclusively through `oilstudio` and never reads or writes files inside a `.oilstudio` package directly; existing projects from other recording apps are imported read-only first without altering the original. Chapter progress bars (top or bottom) apply immediately and can be edited or undone in the app.

Recording permissions are granted by the user (Screen Recording and Accessibility in macOS, or the in-app Agent recording consent prompt on Windows; `record precheck / displays / windows / devices` are Windows only), and only capture the window or region specified. On-device Whisper transcription never uploads audio; cloud transcription or text-to-speech providers (such as Alibaba Cloud Bailian or other configured providers in Settings) upload data only when configured and selected. Initial captions are generated and saved via `subtitles generate` (undoable); `transcribe` prepares the transcript cache only. Project settings and presets are managed via `settings` / `preset` commands (`avatar list` is macOS only), fast read-only checks via `audit`, and exports support MP4 (H.264/HEVC/AV1 on macOS; H.264/HEVC/AV1 on Windows when an encoder is available), GIF, and SRT. Editing and zoom proposals await user confirmation in the app by default (when global automatic AI edits are enabled, or on autonomous agent recordings prior to toggling the global switch, changes apply immediately and remain undoable with ⌘Z on macOS or Ctrl+Z on Windows). Optional helper scripts (`record_playbook.py`, `batch_record.py`, `audit_project.py`, `verify_plan.py`) use Python 3 standard library (`python3` on macOS, `py -3` on Windows); web playbooks additionally use Node.js (22+ for `cdp` and Windows managed stage windows), plus `swiftc` for the macOS `stage-window` or Microsoft Edge/Google Chrome for the Windows managed `--app` stage window, while transition contact-strip tiling optionally uses Pillow or `ffmpeg` (falling back to individual PNGs).

---

# Oil Studio Agent Skill：语言选择

中文版入口是 `SKILL.md`，英文版入口是 `en/SKILL.en.md`。App 安装的同一个 Skill 包含两版；Agent 按用户当前对话语言选择入口，用户明确指定时以用户要求为准。两个入口的任务、命令、提案格式、权限边界和确认流程相同，不同时执行两遍。

英文入口加载 `en/references/`，中文入口加载 `references/`。两版都覆盖中文和英文口播；指令语言不等于音频语言。转录默认使用工程的识别语言，需要覆盖时用 `oilstudio transcribe <project> --locale en-US` 或 `--locale zh-CN`。命令行帮助、进度与错误默认跟随 App 的语言，可在任意命令上指定 `--lang en` / `--lang zh-Hans`；这不会更改用户的 App 设置，也不改变 JSON 字段名。

`en/SKILL.en.md` 与中文入口放在同一个包内，作为同一个已安装 Skill 的替代语言入口；它不是第二个需要安装或自动发现的 Skill。两版参考资料分别存放，便于按当前语言读取。

精剪默认检查重说、口误和可切开的犹豫音；句中的“呃、嗯”也会按词义和接缝判断。每个检测候选都有删除、保留或待复核的结论；校验方案合法不代表口头禅已全部处理。包内提供可选的 Python 3 辅助脚本（macOS 用 `python3`，Windows 用 `py -3`：覆盖检查 `verify_plan.py`、网页编排录制 `record_playbook.py`、多镜头流水线 `batch_record.py` 与分层体检连拍 `audit_project.py`），核心仅依赖标准库且不直接修改 `.oilstudio` 包；网页 Playbook 另需 Node.js（`cdp` 宿主与 Windows 托管舞台窗口需 22+），macOS 默认 `stage-window` 需 `swiftc`，Windows 默认使用托管 Edge/Chrome `--app` CDP 舞台窗口；连拍拼图可选 Pillow 或 `ffmpeg`（缺省时自动输出单帧 PNG）。没有这些可选依赖时不影响 `oilstudio` 命令行主流程。

## 安装与配置

macOS 官网版与 Windows 版均在 Oil Studio「设置 › AI Agent」中点“安装”即可安装命令行（Windows 安装至 `%USERPROFILE%\.local\bin\oilstudio.exe`）与 Skill；macOS App Store 版运行 `curl -fsSL https://studio.oiloil.org/agent/install.sh | sh`。装好后运行 `oilstudio status` 检查命令行与 Skill。App 会把两种语言一起分发，无需分别安装。需要更新时重新打开 App；不覆盖用户自行创建的同名 Skill。

在 App 的「设置 › 通用」选择界面语言，重启后生效；CLI 默认读取同一选择。临时覆盖只用 `--lang`，不写偏好。音频语言默认跟随界面语言，也可在生成字幕时单独选择，或给 `transcribe` 指定 `--locale`。

命令行自动识别优先使用所选地域已配置的云端 API Key，其次是已安装的本机 Whisper，再考虑已安装的系统模型；生成字幕需要至少一种可用模型。用 `--engine whisper` 或 `system` 可以明确要求本地处理。API Key 在 App「语音识别」设置中配置，Skill 不接收、存储或回显密钥。

## 数据、权限与边界

适用于 macOS（Apple 芯片，macOS 15 及以上）与 Windows（Windows 10/11）上的 Oil Studio 录屏工程。现成的 MP4/MOV/M4V 可以先导入成新工程再剪；不想放进 Oil Studio 的普通视频快剪不走这个 Skill。Agent 只通过 `oilstudio` 访问工程，不直接读写包内文件；旧录屏工程先只读导入，原件不改动。章节进度支持顶部和底部，AI 写入后直接生效，可在 App 中修改或删除。

录制权限由用户授予（macOS 系统屏幕录制/辅助功能权限，或 Windows 应用内 Agent 录制授权提示；`record precheck / displays / windows / devices` 仅 Windows 支持），只录用户指定的测试或演示窗口。本机识别不上传音频；自动模式选中已配置的百炼或明确指定百炼时，会上传到所选地区。初始字幕由 `subtitles generate` 经 App 生成、保存并可撤销，`transcribe` 仅准备转录缓存。工程配置通过 `settings schema/get/apply` 与 `preset` 操作（`avatar list` 仅 macOS 支持），导出支持 MP4（macOS 与 Windows 均支持 H.264/HEVC/AV1，Windows 需编码器可用）、GIF 与工程已有导出选项。其他修改通过提案提交；默认等待用户确认，开启全局「AI 的修改直接生效」后（或在未切换全局开关前的 Agent 自录工程中）直接生效并可用 ⌘Z / Ctrl+Z 撤销。
