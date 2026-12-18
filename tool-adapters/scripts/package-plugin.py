#!/usr/bin/env python3
"""Build one independent, unsigned .pipit-plugin package.

The package is a simple ZIP container with display metadata and one fixed-name
adapter executable. Release transport integrity is provided by the adjacent
.sha256 checksum.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zipfile

TOOLS = {
    "xshell": "ssh",
    "putty": "ssh",
    "winscp": "sftp",
    "filezilla": "sftp",
    "xftp": "sftp",
}
NUMBER = r"(?:0|[1-9][0-9]*)"
PRERELEASE_PART = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
PRERELEASE = rf"{PRERELEASE_PART}(?:\.{PRERELEASE_PART})*"
BUILD = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-{PRERELEASE})?(?:\+{BUILD})?")
MAX_EXECUTABLE = 32 * 1024 * 1024


def valid_version(value: str) -> bool:
    return bool(VERSION.fullmatch(value) and len(value.encode("utf-8")) <= 64)


def check_executable(executable: bytes, architecture: str) -> None:
    if not 64 <= len(executable) <= MAX_EXECUTABLE or executable[:2] != b"MZ":
        raise ValueError("A native Windows launcher of at most 32 MiB is required.")
    pe_at = struct.unpack_from("<I", executable, 60)[0]
    if pe_at + 6 > len(executable) or executable[pe_at:pe_at + 4] != b"PE\0\0":
        raise ValueError("The launcher PE header is invalid.")
    machine = struct.unpack_from("<H", executable, pe_at + 4)[0]
    expected = {"x86_64": 0x8664, "aarch64": 0xAA64}[architecture]
    if machine != expected:
        raise ValueError("The launcher architecture does not match the package target.")


def build_package(
    tool: str,
    version: str,
    architecture: str,
    executable_path: Path,
    output: Path,
) -> None:
    if tool not in TOOLS or not valid_version(version):
        raise ValueError("The tool id or semantic version is invalid.")
    executable = executable_path.read_bytes()
    check_executable(executable, architecture)
    manifest = {
        "format_version": 1,
        "tool_id": tool,
        "version": version,
        "purpose": TOOLS[tool],
        "executable": f"pipit-{tool}.exe",
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as package:
            for name, payload in [("manifest.json", manifest_bytes), (manifest["executable"], executable)]:
                entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100600 << 16
                package.writestr(entry, payload)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n", encoding="ascii")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", required=True, choices=TOOLS)
    parser.add_argument("--version", required=True)
    parser.add_argument("--architecture", choices=["x86_64", "aarch64"], default="x86_64")
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        build_package(args.tool, args.version, args.architecture, args.executable, args.output)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        print(f"Plugin package could not be built: {error}", file=sys.stderr)
        return 1
    print(f"Created plugin package: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
