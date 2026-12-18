# Pipit-Term-plugins

Pipit Term 的独立插件仓库。主程序仓库：<https://github.com/WoChen5770/Pipit-Term>。

## 目录

- `tool-adapters/`：Xshell、PuTTY、WinSCP、FileZilla、Xftp 适配器

后续插件按名称放入独立子目录，不放在仓库根目录。

## 构建与发布

```bash
cargo test --manifest-path tool-adapters/Cargo.toml --locked --lib
cargo build --manifest-path tool-adapters/Cargo.toml --release --bins
```

推送 `plugin-<tool>-v<version>` 标签触发 `.github/workflows/plugin-release.yml`；CI 见 `.github/workflows/plugin-ci.yml`。
