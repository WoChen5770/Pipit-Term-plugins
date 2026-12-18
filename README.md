# Pipit-Term-plugins

Pipit Term 的独立插件仓库。主程序仓库：<https://github.com/WoChen5770/Pipit-Term>。

## 目录

- `tool-adapters/`：Xshell、PuTTY、WinSCP、FileZilla、Xftp 适配器（Windows x86_64 / macOS arm64）

后续插件按名称放入独立子目录，不放在仓库根目录。

## 构建与发布

macOS 本地构建：

```bash
bash tool-adapters/scripts/package-plugin.sh --tool putty --version 1.2.3
```

产物位于 `tool-adapters/dist/plugins/`。推送 `plugin-<tool>-v<version>` 标签触发发布；手动触发只构建 Artifact。CI 见 `.github/workflows/plugin-ci.yml`。

## 许可协议

本项目基于 MIT License 开源，详见 [`LICENSE`](LICENSE)。
