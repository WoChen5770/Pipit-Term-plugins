"""Contract tests for the independent Pipit-Term-plugins repository."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import textwrap
import unittest
import zipfile

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PLUGIN_ROOT.parent
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
PLUGIN_WORKFLOW = (REPO_ROOT / ".github/workflows/plugin-release.yml").read_text(encoding="utf-8-sig")
PLUGIN_CI = (REPO_ROOT / ".github/workflows/plugin-ci.yml").read_text(encoding="utf-8-sig")
PACKAGE_PLUGIN = (PLUGIN_ROOT / "scripts/package-plugin.ps1").read_text(encoding="utf-8-sig")
PACKAGE_PLUGIN_SH = (PLUGIN_ROOT / "scripts/package-plugin.sh").read_text(encoding="utf-8-sig")
PACKAGE_PLUGIN_PY = (PLUGIN_ROOT / "scripts/package-plugin.py").read_text(encoding="utf-8-sig")
CARGO = (PLUGIN_ROOT / "Cargo.toml").read_text(encoding="utf-8-sig")
TOOLS = ("xshell", "putty", "winscp", "filezilla", "xftp", "securecrt")
SPEC = importlib.util.spec_from_file_location("plugin_package", PLUGIN_ROOT / "scripts/package-plugin.py")
package_plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package_plugin)


def step_run(source: str, name: str) -> str:
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "- name: " + name)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("- name:")), len(lines))
    run = next(i for i in range(start + 1, end) if lines[i].strip() == "run: |")
    indentation = len(lines[run]) - len(lines[run].lstrip())
    body = []
    for line in lines[run + 1:end]:
        if line.strip() and len(line) - len(line.lstrip()) <= indentation:
            break
        body.append(line)
    return textwrap.dedent("\n".join(body))


def powershell_script(script: str, environment: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        cwd=REPO_ROOT,
        env={**os.environ, **(environment or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )


def read_output(path: Path) -> dict[str, str]:
    data = path.read_bytes()
    text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def native_fixture() -> bytes:
    data = bytearray(256)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 68, 0x8664)
    return bytes(data)


def macos_fixture() -> bytes:
    data = bytearray(256)
    data[:4] = b"\xcf\xfa\xed\xfe"
    struct.pack_into("<I", data, 4, 0x0100000C)
    struct.pack_into("<I", data, 12, 2)
    return bytes(data)


class PluginDistributionContracts(unittest.TestCase):
    def test_release_workflow_has_no_signing_and_manual_dispatch_is_artifact_only(self):
        on_block = PLUGIN_WORKFLOW.split("permissions:", 1)[0]
        for tool in TOOLS:
            self.assertIn(f"- 'plugin-{tool}-v*'", on_block)
        self.assertIn("workflow_dispatch:", on_block)
        self.assertRegex(on_block, r"type:\s*choice")
        self.assertRegex(on_block, r"description:.*artifact only")
        self.assertRegex(PLUGIN_WORKFLOW, r"(?m)^\s*environment:\s*plugin-release\s*$")
        self.assertRegex(PLUGIN_WORKFLOW, r"(?m)^\s*make_latest:\s*['\"]false['\"]\s*$")
        self.assertIn("if: github.event_name == 'push'", PLUGIN_WORKFLOW)
        self.assertIn("actions/upload-artifact@v4", PLUGIN_WORKFLOW)
        self.assertIn("PIPIT_PLUGIN_VERSION: ${{ needs.resolve.outputs.version }}", PLUGIN_WORKFLOW)
        self.assertIn("cargo test --locked --manifest-path tool-adapters/Cargo.toml --lib", PLUGIN_WORKFLOW)
        self.assertIn("--target-dir tool-adapters/target", PLUGIN_WORKFLOW)
        self.assertIn("./tool-adapters/scripts/package-plugin.ps1", PLUGIN_WORKFLOW)
        self.assertIn("tool-adapters/scripts/package-plugin.sh", PLUGIN_WORKFLOW)
        self.assertEqual(PLUGIN_WORKFLOW.count("os: macos-15-intel"), 2)
        self.assertNotRegex(PLUGIN_WORKFLOW, r"(?m)^\s*os: macos-15\s*$")
        self.assertIn("aarch64-apple-darwin", PLUGIN_WORKFLOW)
        self.assertIn("x86_64-apple-darwin", PLUGIN_WORKFLOW)
        self.assertIn("actions/download-artifact@v4", PLUGIN_WORKFLOW)
        self.assertIn("tool-adapters/dist/plugins/", PLUGIN_WORKFLOW)
        self.assertIn(".pipit-plugin", PLUGIN_WORKFLOW)
        self.assertNotIn("PIPIT_PLUGIN_SIGNING_KEY", PLUGIN_WORKFLOW)
        self.assertNotIn("PIPIT_PLUGIN_ED25519_KEY", PLUGIN_WORKFLOW)
        self.assertNotIn("secrets.", PLUGIN_WORKFLOW)
        self.assertNotIn("cryptography", PLUGIN_WORKFLOW)
        self.assertNotIn("update.json", PLUGIN_WORKFLOW)
        self.assertNotIn("PIPIT_UPDATE_", PLUGIN_WORKFLOW)
        self.assertIn("Plugin Management", PLUGIN_WORKFLOW)
        self.assertNotIn("External tool compatibility", PLUGIN_WORKFLOW)

    def test_plugin_ci_builds_all_adapters_from_the_plugin_subdirectory(self):
        for path in ("tool-adapters/**", ".github/workflows/**"):
            self.assertGreaterEqual(PLUGIN_CI.count(path), 2, path)
        self.assertIn("cargo test --locked --manifest-path tool-adapters/Cargo.toml --lib", PLUGIN_CI)
        self.assertIn("--bins", PLUGIN_CI)
        self.assertIn("PIPIT_PLUGIN_VERSION: 0.0.0-ci", PLUGIN_CI)
        self.assertIn("os: macos-15-intel", PLUGIN_CI)
        self.assertNotRegex(PLUGIN_CI, r"(?m)^\s*os: macos-15\s*$")
        self.assertIn("aarch64-apple-darwin", PLUGIN_CI)
        self.assertIn("bash tool-adapters/scripts/package-plugin.sh", PLUGIN_CI)
        for tool in TOOLS:
            self.assertIn(tool, PLUGIN_CI)
        self.assertIn("./tool-adapters/scripts/package-plugin.ps1 -Tool $pluginTool -Version '0.0.0-ci'", PLUGIN_CI)
        self.assertIn("tool-adapters/scripts/tests", PLUGIN_CI)

    @unittest.skipUnless(POWERSHELL, "PowerShell is required to execute the production tag resolver")
    def test_actual_resolver_emits_exactly_one_tool_and_semantic_version(self):
        resolver = step_run(PLUGIN_WORKFLOW, "Resolve one tool and independent version")
        valid_tags = [(tool, "1.2.3") for tool in TOOLS] + [("putty", "1.2.3-alpha.1"), ("xftp", "1.2.3+build.4")]
        with tempfile.TemporaryDirectory(prefix="pipit distribution ") as temporary:
            output = Path(temporary) / "github-output.txt"
            for tool, version in valid_tags:
                with self.subTest(tool=tool, version=version):
                    output.unlink(missing_ok=True)
                    result = powershell_script(
                        resolver,
                        {
                            "PLUGIN_EVENT": "push",
                            "PLUGIN_TAG": f"plugin-{tool}-v{version}",
                            "GITHUB_OUTPUT": str(output),
                        },
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(read_output(output), {"tool": tool, "version": version})
            for tool, version, input_version in [("putty", "1.2.3", "1.2.3"), ("xftp", "2.0.0-rc.1", "v2.0.0-rc.1")]:
                with self.subTest(dispatch_tool=tool, dispatch_version=version):
                    output.unlink(missing_ok=True)
                    result = powershell_script(
                        resolver,
                        {
                            "PLUGIN_EVENT": "workflow_dispatch",
                            "PLUGIN_TAG": "",
                            "INPUT_TOOL": tool,
                            "INPUT_VERSION": input_version,
                            "GITHUB_OUTPUT": str(output),
                        },
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(read_output(output), {"tool": tool, "version": version})

    @unittest.skipUnless(POWERSHELL, "PowerShell is required to execute the production tag resolver")
    def test_actual_resolver_rejects_invalid_tags_and_manual_inputs(self):
        resolver = step_run(PLUGIN_WORKFLOW, "Resolve one tool and independent version")
        invalid_tags = ("v1.2.3", "plugin-unknown-v1.2.3", "plugin-putty-v1x2x3", "plugin-putty-v01.2.3", "plugin-putty-v1.2.3-01", "plugin-putty-v1.2.3-alpha..1", "plugin-putty-v1.2.3+build.", "plugin-putty-v1.2.3;echo injected", "plugin-putty-v" + "1" * 65)
        invalid_dispatches = (("unknown", "1.2.3"), ("putty", ""), ("putty", "1.2"), ("putty", "v1.2.3-01"), ("putty", "1.2.3;echo injected"))
        with tempfile.TemporaryDirectory(prefix="pipit distribution ") as temporary:
            output = Path(temporary) / "github-output.txt"
            for tag in invalid_tags:
                with self.subTest(tag=tag):
                    output.unlink(missing_ok=True)
                    result = powershell_script(
                        resolver,
                        {"PLUGIN_EVENT": "push", "PLUGIN_TAG": tag, "GITHUB_OUTPUT": str(output)},
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(output.exists())
            for tool, version in invalid_dispatches:
                with self.subTest(tool=tool, version=version):
                    output.unlink(missing_ok=True)
                    result = powershell_script(
                        resolver,
                        {
                            "PLUGIN_EVENT": "workflow_dispatch",
                            "PLUGIN_TAG": "",
                            "INPUT_TOOL": tool,
                            "INPUT_VERSION": version,
                            "GITHUB_OUTPUT": str(output),
                        },
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(output.exists())

    def test_plugin_version_metadata_is_injected_from_the_tag_not_hardcoded_resources(self):
        resources = sorted((PLUGIN_ROOT / "resources").glob("*.rc"))
        self.assertEqual({path.stem for path in resources}, set(TOOLS))
        for path in resources:
            text = path.read_text(encoding="utf-8-sig")
            self.assertNotRegex(text, r"FILEVERSION\s+\d")
            self.assertNotRegex(text, r"PRODUCTVERSION\s+\d")
            self.assertNotRegex(text, r'VALUE "FileVersion", "\d')
            self.assertNotRegex(text, r'VALUE "ProductVersion", "\d')
            self.assertIn("@FILEVERSION@", text)
            self.assertIn("@FILEVERSION_STRING@", text)
            self.assertIn("@PRODUCTVERSION@", text)
        build = (PLUGIN_ROOT / "build.rs").read_text(encoding="utf-8-sig")
        self.assertIn('const VERSION_ENV: &str = "PIPIT_PLUGIN_VERSION";', build)
        self.assertIn(".replace(\"@FILEVERSION@\", &numeric)", build)
        self.assertIn(".replace(\"@PRODUCTVERSION@\", &version)", build)
        for tool in TOOLS:
            self.assertIn(f'("pipit-{tool}", "{tool}")', build)
        self.assertIn("$env:PIPIT_PLUGIN_VERSION = $Version", PACKAGE_PLUGIN)
        self.assertIn(".VersionInfo.ProductVersion", PACKAGE_PLUGIN)
        self.assertIn("$pluginManifest = Join-Path $pluginRepoRoot 'Cargo.toml'", PACKAGE_PLUGIN)
        self.assertIn("--platform macos", PACKAGE_PLUGIN_SH)
        self.assertIn('TARGET="${ARCHITECTURE}-apple-darwin"', PACKAGE_PLUGIN_SH)
        self.assertIn("PLATFORMS = (\"windows\", \"macos\")", PACKAGE_PLUGIN_PY)
        self.assertNotIn("PIPIT_PLUGIN_SIGNING_KEY", PACKAGE_PLUGIN)
        self.assertNotIn("PIPIT_PLUGIN_ED25519_KEY", PACKAGE_PLUGIN)
        self.assertNotIn("TestKey", PACKAGE_PLUGIN)
        self.assertNotIn("AppVersionRange", PACKAGE_PLUGIN)
        self.assertNotIn("cryptography", PACKAGE_PLUGIN_PY)
        self.assertNotIn("base64", PACKAGE_PLUGIN_PY)
        self.assertNotIn("ed25519", PACKAGE_PLUGIN_PY.lower())

    def test_plugin_lives_in_its_own_subdirectory_and_uses_shared_main_repo_protocol(self):
        self.assertFalse((REPO_ROOT / "Cargo.toml").exists())
        self.assertIn("[workspace]", CARGO)
        self.assertIn('pipit-core = { git = "https://github.com/WoChen5770/Pipit-Term", branch = "main" }', CARGO)
        self.assertIn('pipit-plugin-ipc = { git = "https://github.com/WoChen5770/Pipit-Term", branch = "main" }', CARGO)
        for tool in TOOLS:
            self.assertIn(f'name = "pipit-{tool}"', CARGO)
            source = (PLUGIN_ROOT / "src/bin" / f"{tool}.rs").read_text(encoding="utf-8-sig")
            self.assertIn('#![cfg_attr(windows, windows_subsystem = "windows")]', source)

    def test_generated_manifest_fields_and_package_layout(self):
        fields = {"format_version", "tool_id", "version", "purpose", "executable"}
        with tempfile.TemporaryDirectory(prefix="pipit distribution ") as temporary:
            root = Path(temporary)
            executable = root / "fixture.exe"
            executable.write_bytes(native_fixture())
            for tool in TOOLS:
                output = root / f"{tool}.pipit-plugin"
                package_plugin.build_package(tool, "1.2.3", "x86_64", executable, output)
                with zipfile.ZipFile(output) as archive:
                    self.assertEqual(archive.namelist(), ["manifest.json", f"pipit-{tool}.exe"])
                    manifest = json.loads(archive.read("manifest.json"))
                    self.assertEqual(set(manifest), fields)
                    self.assertEqual(manifest["tool_id"], tool)
                    self.assertEqual(manifest["purpose"], "ssh" if tool in ("xshell", "putty", "securecrt") else "sftp")
                    self.assertEqual(manifest["executable"], f"pipit-{tool}.exe")
                self.assertTrue(output.with_name(output.name + ".sha256").exists())

    def test_macos_manifest_and_package_layout(self):
        with tempfile.TemporaryDirectory(prefix="pipit distribution ") as temporary:
            root = Path(temporary)
            executable = root / "pipit-putty"
            executable.write_bytes(macos_fixture())
            output = root / "putty.pipit-plugin"
            package_plugin.build_package(
                "putty", "1.2.3", "aarch64", executable, output, platform="macos"
            )
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), ["manifest.json", "pipit-putty"])
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["tool_id"], "putty")
                self.assertEqual(manifest["executable"], "pipit-putty")
                self.assertEqual(archive.getinfo("pipit-putty").external_attr >> 16, 0o100755)
            self.assertTrue(output.with_name(output.name + ".sha256").exists())


if __name__ == "__main__":
    unittest.main()
