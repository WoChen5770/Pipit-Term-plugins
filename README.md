# Pipit Term 插件 / Plugin Management

本仓库保存 Pipit Term 的外部工具适配器、独立构建/发布脚本与工作流。主程序仓库位于 https://github.com/WoChen5770/Pipit-Term 。

用户可以在堡垒机中保留原有的 SSH 或 SFTP 客户端类型，只把客户端程序路径改为 Pipit Term 的对应插件，并在“设置 → 插件管理”中统一导入和管理。五款轻量适配器（Xshell、PuTTY、WinSCP、FileZilla、Xftp）独立下载、导入和按工具发布；Pipit Term 的安装包、便携包与主程序更新包不包含任何适配器可执行文件或 `.pipit-plugin` 包。

Plugins are optional adapters that translate a bounded subset of a bastion client's command line into one Pipit Term connection request. Each tool is built, versioned and released independently; application installers, portable packages and updates never bundle adapters or plugin packages. Plugin Management is available on Windows and macOS, using the platform plugin directory described below.

## 插件目录与插件包

插件按平台保存到固定目录：

```text
Windows: <Pipit Term 安装目录>\plugins\<tool>\pipit-<tool>.exe
macOS:   ~/Library/Application Support/PipitTTY/plugins/<tool>/pipit-<tool>
```

`<tool>` 为 `xshell`、`putty`、`winscp`、`filezilla` 或 `xftp`。Windows 安装版与便携版使用同一安装目录规则，可执行文件名为 `pipit-<tool>.exe`；macOS 使用应用数据目录，可执行文件名为 `pipit-<tool>`（与 `cargo build` 的默认产物名一致）。Pipit Term 不再使用旧的 `%LOCALAPPDATA%\Pipit Term\plugins`，也不会自动迁移旧目录、创建 `binding.json`、保存安装 ID 或改写堡垒机配置。

`.pipit-plugin` 是一个简单 ZIP 容器，只包含：

- `manifest.json`：用于界面显示的 `tool_id`、版本、用途与固定可执行文件名。
- `pipit-<tool>.exe`（macOS 为 `pipit-<tool>`）：对应工具的适配器可执行文件。

旧包中可能存在的 `manifest.sig` 以及旧清单里的平台、架构、摘要、主程序版本范围或通信版本字段可以被读取但会被忽略，不参与导入判断。导入仍会拒绝损坏包、路径穿越、绝对路径或 ADS 名称、重复或未知条目、链接、目录、非普通 EXE 条目、超限条目和压缩炸弹。导入流程只显示工具、版本、用途和安装路径，用户确认后才会替换文件；新导入默认启用。

## 下载与导入

1. 打开 **设置 → 智能与系统 → 插件管理**（Settings → AI & System → Plugin Management）。
2. 在本仓库的 GitHub Releases 中选择所需工具的 `plugin-<tool>-v<version>` Release 下载 `.pipit-plugin` 和 `.sha256`。每个 Release 只包含该工具的插件包和文件传输校验值，不会构建或发布 Pipit Term 主程序，也不会更新其他工具；Release 明确不使用 Latest。
3. 下载后不要解压或直接运行包内文件。可以在联网电脑下载后复制到离线电脑。
4. 在插件管理中点击 **导入插件**（已启用的插件也可点击 **升级**），选择 `.pipit-plugin` 文件。核对确认区显示的待安装工具、版本、用途和安装路径，再点击确认。升级会保留原启用状态与固定路径；写入失败或中断时保留可恢复的旧版本。
5. 导入成功后，对应工具才会出现在 SSH 或 SFTP 分组中（未导入的工具不显示；尚无任何插件时页面显示空状态）。可使用 **复制路径** 或 **定位文件**，把界面显示的插件路径（Windows 为 `<安装目录>\plugins\<tool>\pipit-<tool>.exe`，macOS 为 `~/Library/Application Support/PipitTTY/plugins/<tool>/pipit-<tool>`）填入堡垒机对应客户端的程序路径字段。保留原客户端类型，不要改选其他协议或工具。
6. 插件目录不可写（例如 Windows 上无权限写入的 `Program Files` 目录，或 macOS 上当前用户无法写入应用数据目录）时，界面会明确提示权限不足，不会静默回退到其他目录。此时请调整权限、改用可写位置，或由有权限的管理员完成导入。

Windows 便携版连同 `plugins` 目录移动到新位置后，插件会自动从新安装目录相对定位同一套 `pipit-term.exe`，无需重新绑定。但堡垒机中保存的是旧绝对路径，不会自动改写；请在插件管理中使用 **复制路径** 更新堡垒机配置。

The `.sha256` file only verifies download transport integrity; it is not a plugin signature. Moving a portable installation changes the absolute path shown by Plugin Management, so update the bastion's configured program path; the application never rewrites external client settings.

## 启用、停用、升级与删除

每款插件独立保存启用状态。页面只显示已导入的插件及其已启用、已停用、文件缺失、使用中状态；未导入任何插件时显示空状态，不预列未导入工具。

- **启用 / 停用**：新导入默认启用。停用只修改状态文件，保留插件文件、版本和绝对路径，并阻止后续新请求；停用期间适配器会在连接或冷启动主程序前失败，不进入确认队列。已建立的 SSH / SFTP 会话继续运行到正常结束。重新启用后继续使用原路径，无需重新配置堡垒机。
- **复制路径 / 定位文件**：已安装且文件完整时可用，包括已停用的插件。文件缺失或使用中时禁用复制、定位和替换等不适用操作。
- **升级**：导入同工具的新包会替换版本与文件，但保留停用或启用状态，固定路径保持不变。主程序升级也保留整个 `plugins` 目录及其状态。
- **删除**：先确认移除。插件正在使用时拒绝删除并保留文件；没有活动会话时只移除该插件已知的清单、状态与 EXE，不递归删除其他文件，不影响其他插件。
- **完整卸载**：Windows 交互式完整卸载会清理应用管理的 `<安装目录>\plugins` 目录，主程序自动升级期间的静默卸载会保留它；macOS 的插件保存在应用数据目录，删除 `.app` 不会自动清理该目录，请在插件管理中移除或手动清理。移除插件或卸载前，请先在堡垒机中恢复原客户端路径并验证可连接；程序不会修改系统默认应用、卸载原厂客户端或改写已有 URL 注册。

状态文件缺失或无法解析时不会被当作启用：界面显示“文件缺失，请重新导入”，适配器与工作台都拒绝新请求。重新导入有效包可修复同一固定路径。异常中断后的更新事务会按完整阶段文件恢复新版本，或恢复完整旧版本；无法自动恢复时保留现有文件并在关闭占用程序后重试。安装、升级、删除和状态切换失败不会向日志或界面输出凭据。

## 已声明的参数子集

| 插件 | 用途 | 脱敏示例 |
| --- | --- | --- |
| Xshell (`xshell`) | 临时 SSH 终端 | `-newtab demo -url ssh://ops@gw.example:2222` |
| PuTTY (`putty`) | 临时 SSH 终端 | `-ssh ops@gw.example -P 2222`；`-l ops`；可选一次性 `-pw` |
| WinSCP (`winscp`) | 独立 SFTP 文件工作区 | `sftp://ops@gw.example:2222/` |
| FileZilla (`filezilla`) | 独立 SFTP 文件工作区 | `sftp://ops@gw.example:2222/` |
| Xftp (`xftp`) | 独立 SFTP 文件工作区 | `-newwin sftp://ops@gw.example:2222/` |

缺省端口为 22，IPv6 使用方括号，例如 `ssh://ops@[2001:db8::7]:2222`。显示标签不会用于查找已保存主机。只在工具入口接受已声明形式中的一次性认证值，且只解码一次；普通浏览器 `ssh://`、`pipit://` 入口继续拒绝密码。

未知或重复选项、冲突的用户或端口、远程命令、脚本、站点库、私有会话文件、跳过主机指纹验证、FTP/FTPS、自动上传/下载目标和自动传输均被拒绝，不会回退到其他连接方式。工具名称相同不代表兼容所有客户端或堡垒机版本。

## 确认、会话与临时凭据边界

已启用插件的每次调用都会交给同一 Windows 登录会话中同一次安装的工作台。工作台按登录用户、登录会话和规范化的 `pipit-term.exe` 路径确定本地端点，并再次检查该工具的启用状态；不核验插件 EXE 路径、签名、摘要、绑定或安装注册。同一用户会话中的任何程序都可以提交结构有效的请求，但请求仍受消息大小、字段校验、请求 ID、有效期、去重、队列容量和停用检查约束。

工作台锁定时只提示解锁；解锁后仍需逐项确认工具、协议、网关、端口和用户。明确确认前不会解析 DNS、拨号或创建会话。SSH 继续校验主机指纹；SFTP 使用独立双栏文件工作区，不申请 PTY、Shell 或执行探测命令，也不自动传输。

等待确认最多 120 秒，若请求授权更早到期则使用更早期限。取消、过期、队列满、调用方断开、工作台退出、认证失败或无法安全交接都会向对应启动器返回非零结果；正常关闭返回零，其他会话不受影响。

**首次命令行的暴露边界：** 堡垒机若在最初命令行中提供密码或票据，该值可能被 Windows 进程检查工具或上游日志看到，适配器无法消除上游已发生的暴露。优先使用短期票据。Pipit Term 不会把原始参数或临时值写入派生进程命令行、日志、诊断、历史、同步数据、保管库或可复用主机；本次认证结束后释放临时值，不自动重连。重新连接需要新的授权。不要在故障报告中粘贴原始调用命令。

## 独立构建与发布规则

本仓库按插件划分子目录；当前五款适配器位于 `tool-adapters/` 的独立 Cargo 工程中，通过 Cargo git 依赖引用主仓库 `Pipit-Term` 的 `pipit-core` 与 `pipit-plugin-ipc` 共享请求和通信协议。主程序 Release 构建不会生成或打包任何适配器。主程序安装包、便携 ZIP 和更新包还由主仓库的 `scripts/check-main-package-contents.ps1` 检查，确保不含适配器 EXE 或 `.pipit-plugin`。

每款工具使用独立 SemVer，发布标签为 `plugin-<tool>-v<version>`。标签版本是唯一对外版本来源，会在一次构建中统一注入：

- 适配器 EXE 的 Windows 版本资源（`FILEVERSION` / `ProductVersion`）；
- 包内 `manifest.json` 的 `version`；
- 产物名 `pipit-<tool>-<version>-windows-<arch>.pipit-plugin`。

资源模板不写死版本号；`tool-adapters/scripts/package-plugin.ps1 -Tool putty -Version 1.2.3` 会设置 `PIPIT_PLUGIN_VERSION` 再编译单个工具，并在 Windows 上核对 EXE 的版本资源。`tool-adapters/scripts/package-plugin.py` 不使用签名密钥或密码学依赖，只生成包含 `manifest.json`、固定名称 EXE 的无签名包以及相邻 `.sha256`。

本地构建示例：

```bash
cargo test --manifest-path tool-adapters/Cargo.toml --locked --lib
cargo build --manifest-path tool-adapters/Cargo.toml --release --bin pipit-putty
```

本仓库中的工作流：

- `.github/workflows/plugin-ci.yml`：当 `tool-adapters/` 或工作流变化时，测试适配器库、构建五款 EXE 并打包五款无签名插件，不创建 Release。
- `.github/workflows/plugin-release.yml`：`plugin-<tool>-v<version>` 标签只测试并构建指定工具，生成 `.pipit-plugin` 与 `.sha256`，创建明确 `make_latest: false` 的独立 Release；`workflow_dispatch` 手动触发只构建并上传 Artifact，不创建 Release。

插件发布不会触发主仓库 `Pipit-Term` 的发版流程，主程序发布也不包含插件；插件构建和发布不配置任何签名密钥或公钥。

## 验证范围记录

| 调用/平台 | 当前自动检查证据 | 实机验证 |
| --- | --- | --- |
| 五款适配器参数子集与临时凭据边界 | 本仓库 `tool-adapters/` 适配器单元测试与主仓库 `pipit-core` 单元测试 | 尚未记录真实客户端与堡垒机版本 |
| 未签名/旧签名包导入、结构/解压拒绝与启停/升级/删除生命周期 | 主仓库 `pipit-app` 插件管理单元测试；本仓库 `tool-adapters/scripts/tests` 打包与分发契约测试 | 尚未记录 Windows 实机结果 |
| 相对安装目录定位、便携版移动、只读安装目录、跨用户与停用拒绝 | 主仓库 `pipit-plugin-ipc` 布局/状态测试；本仓库适配器状态测试；主仓库工作台交接测试（Windows） | 尚未记录 Windows 实机结果 |
| 主程序包排除插件与卸载/升级边界 | 主仓库 `scripts/tests/test_distribution_contracts.py`（PowerShell/Inno 契约检查） | 尚未记录 Inno/更新器实机结果 |
| macOS 显示插件管理入口并可查看/管理本地插件 | 主仓库 macOS 工作区编译与设置页测试；插件目录测试覆盖 `~/Library/Application Support/PipitTTY/plugins` | macOS 插件编译与人工界面回归待记录 |

以上说明仅表示自动化和样例覆盖范围，不代表已兼容所有厂商客户端或堡垒机版本。Windows 实机验证时应按工具与堡垒机版本记录 Windows 版本/架构、Pipit Term 版本、插件版本、原客户端版本、脱敏参数形状、成功/拒绝结果、原路径恢复结果和日期；仅通过模拟调用方的组合应明确标注为样例。
