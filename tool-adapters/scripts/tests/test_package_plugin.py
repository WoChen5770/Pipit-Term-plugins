import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

SOURCE = Path(__file__).resolve().parents[1] / "package-plugin.py"
SPEC = importlib.util.spec_from_file_location("package_plugin", SOURCE)
package_plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package_plugin)


def pe_executable(machine=0x8664):
    data = bytearray(256)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 68, machine)
    return bytes(data)


def macho_executable(cpu_type=0x0100000C, file_type=2, magic=b"\xcf\xfa\xed\xfe"):
    data = bytearray(256)
    data[:4] = magic
    endian = ">" if magic == b"\xfe\xed\xfa\xcf" else "<"
    struct.pack_into(f"{endian}I", data, 4, cpu_type)
    struct.pack_into(f"{endian}I", data, 12, file_type)
    return bytes(data)


class PackagePluginTests(unittest.TestCase):
    def test_windows_package_has_display_metadata_and_only_the_fixed_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "调用 路径.exe"
            launcher.write_bytes(pe_executable())
            output = root / "putty.pipit-plugin"
            package_plugin.build_package(
                "putty", "1.2.3-rc.1+tag", "x86_64", launcher, output, platform="windows"
            )
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), ["manifest.json", "pipit-putty.exe"])
                self.assertNotIn("manifest.sig", archive.namelist())
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(
                    manifest,
                    {
                        "format_version": 1,
                        "tool_id": "putty",
                        "version": "1.2.3-rc.1+tag",
                        "purpose": "ssh",
                        "executable": "pipit-putty.exe",
                    },
                )
                self.assertEqual(archive.read("pipit-putty.exe"), pe_executable())
            checksum = output.with_name(output.name + ".sha256").read_text(encoding="ascii")
            self.assertEqual(
                checksum,
                f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n",
            )
            self.assertFalse(output.with_name(output.name + ".test-public-key.txt").exists())

    def test_macos_package_uses_a_macho_executable_without_an_extension(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "pipit-putty"
            launcher.write_bytes(macho_executable())
            output = root / "putty-macos.pipit-plugin"
            package_plugin.build_package(
                "putty", "1.2.3", "aarch64", launcher, output, platform="macos"
            )
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), ["manifest.json", "pipit-putty"])
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["executable"], "pipit-putty")
                self.assertEqual(archive.read("pipit-putty"), macho_executable())
                self.assertEqual(archive.getinfo("pipit-putty").external_attr >> 16, 0o100755)
                self.assertEqual(archive.getinfo("manifest.json").external_attr >> 16, 0o100600)
            checksum = output.with_name(output.name + ".sha256").read_text(encoding="ascii")
            self.assertEqual(
                checksum,
                f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n",
            )

    def test_builder_rejects_invalid_versions_for_both_platforms(self):
        fixtures = {
            "windows": pe_executable(),
            "macos": macho_executable(),
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "launcher"
            output = root / "plugin.pipit-plugin"
            for platform, executable in fixtures.items():
                launcher.write_bytes(executable)
                for version in ("1.2", "01.2.3", "1.2.3-01", "1.2.3-alpha..1", "1.2.3+", "a" * 65):
                    with self.subTest(platform=platform, version=version):
                        with self.assertRaises(ValueError):
                            package_plugin.build_package(
                                "putty", version, "x86_64", launcher, output, platform=platform
                            )
                        self.assertFalse(output.exists())

    def test_builder_rejects_wrong_platform_architecture_and_file_types(self):
        invalid = {
            "windows": (
                b"not a PE",
                pe_executable(0xAA64),
            ),
            "macos": (
                b"not a Mach-O",
                macho_executable(0x01000007),
                macho_executable(file_type=6),
                macho_executable()[:32],
            ),
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "launcher"
            output = root / "plugin.pipit-plugin"
            architectures = {"windows": "x86_64", "macos": "aarch64"}
            for platform, payloads in invalid.items():
                for data in payloads:
                    with self.subTest(platform=platform, size=len(data)):
                        launcher.write_bytes(data)
                        with self.assertRaises(ValueError):
                            package_plugin.build_package(
                                "putty",
                                "1.0.0",
                                architectures[platform],
                                launcher,
                                output,
                                platform=platform,
                            )
                        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
