# Pipit-Term-plugins

Pipit Term 的独立插件仓库。主程序仓库：<https://github.com/WoChen5770/Pipit-Term>。

## 目录

- `tool-adapters/`：Xshell、PuTTY、SecureCRT、WinSCP、FileZilla、Xftp 适配器（Windows x86_64 / macOS arm64）
- `catalog-meta.json`：五款适配器的静态展示元数据（中英文名称、简介、协议分类与插件类型）
- `scripts/build-registry.py`：仅依赖 Python 3 标准库的在线索引生成脚本（扫描正式 `plugin-<tool>-v<version>` Release 并生成 `registry.json`）

后续插件按名称放入独立子目录，不放在仓库根目录。

## 构建与发布

macOS 本地构建：

```bash
bash tool-adapters/scripts/package-plugin.sh --tool putty --version 1.2.3
```

产物位于 `tool-adapters/dist/plugins/`。推送 `plugin-<tool>-v<version>` 标签触发发布；手动触发只构建 Artifact。CI 见 `.github/workflows/plugin-ci.yml`。

每款插件独立维护版本，发布时从对应标签读取版本，不使用 `tool-adapters/Cargo.toml` 的包版本统一替代。例如 `plugin-xshell-v0.0.1` 与 `plugin-xftp-v0.0.2` 可以同时存在。

macOS CI 和发布构建使用 `macos-15-intel` runner，通过显式 Rust target 构建 arm64（`aarch64-apple-darwin`）和 x86_64（`x86_64-apple-darwin`）产物，避免依赖容量受限的托管 ARM runner。普通 CI 验证 arm64，发布任务构建两个架构。

若旧标签的任务因 runner 容量不足失败，可在原运行页面选择 **Re-run failed jobs**，保持该插件原有版本。重跑仍使用原提交的 workflow；上述 runner 调整仅对包含修复的新提交生效。

## 在线插件索引（`registry.json`）

仓库通过固定非 Latest GitHub Release（标签 `registry`）托管静态索引文件：

- 官方地址：`https://github.com/WoChen5770/Pipit-Term-plugins/releases/download/registry/registry.json`
- 自动重建：每次发布任意 `plugin-<tool>-v<version>` Release 后，`plugin-release.yml` 中的 `publish-registry` 任务会全量扫描所有非草稿、非预发布的插件 Release，按工具各自选取最高 SemVer 版本，结合 `catalog-meta.json` 与对应 `.sha256` 校验值重新生成并覆盖上传 `registry.json`。
- 文案更新与手动重建：推送 `main` 分支修改 `catalog-meta.json` 或 `scripts/build-registry.py` 会触发 `.github/workflows/plugin-registry.yml` 仅刷新索引（不重编译二进制）。如需回退某个有问题的插件版本，先在 GitHub Releases 删除对应的 `plugin-<tool>-v<version>` Release，再手动触发 `Plugin registry` workflow，`registry.json` 会自动回退到上一最高正式版本。
- 并发安全：`plugin-release.yml` 与 `plugin-registry.yml` 共享 `concurrency: { group: plugin-registry, cancel-in-progress: false }`，确保索引发布串行执行。

本地预览或测试索引生成：

```bash
python3 -m unittest discover -s scripts/tests -p "test_*.py" -v
python3 scripts/build-registry.py --meta catalog-meta.json --output registry.json
```

## 许可协议

本项目基于 MIT License 开源，详见 [`LICENSE`](LICENSE)。
