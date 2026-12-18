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


def executable(machine=0x8664):
    data = bytearray(256)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 68, machine)
    return bytes(data)


class PackagePluginTests(unittest.TestCase):
    def test_a_package_has_display_metadata_and_only_the_fixed_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "调用 路径.exe"
            launcher.write_bytes(executable())
            output = root / "putty.pipit-plugin"
            package_plugin.build_package("putty", "1.2.3-rc.1+tag", "x86_64", launcher, output)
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
                self.assertEqual(archive.read("pipit-putty.exe"), executable())
            checksum = output.with_name(output.name + ".sha256").read_text(encoding="ascii")
            self.assertEqual(
                checksum,
                f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n",
            )
            self.assertFalse(output.with_name(output.name + ".test-public-key.txt").exists())

    def test_builder_rejects_invalid_versions_and_architecture_mismatches(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            launcher = root / "launcher.exe"
            output = root / "plugin.pipit-plugin"
            for version in ("1.2", "01.2.3", "1.2.3-01", "1.2.3-alpha..1", "1.2.3+", "a" * 65):
                with self.subTest(version=version):
                    launcher.write_bytes(executable())
                    with self.assertRaises(ValueError):
                        package_plugin.build_package("putty", version, "x86_64", launcher, output)
                    self.assertFalse(output.exists())
            for data in (b"not a PE", executable(0xAA64)):
                launcher.write_bytes(data)
                with self.assertRaises(ValueError):
                    package_plugin.build_package("putty", "1.0.0", "x86_64", launcher, output)
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
