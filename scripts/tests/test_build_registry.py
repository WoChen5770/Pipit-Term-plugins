"""Unit tests for scripts/build-registry.py and catalog-meta.json."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "build-registry.py"
META_PATH = REPO_ROOT / "catalog-meta.json"

SPEC = importlib.util.spec_from_file_location("build_registry", SCRIPT_PATH)
build_registry = importlib.util.module_from_spec(SPEC)
import sys

sys.modules["build_registry"] = build_registry
SPEC.loader.exec_module(build_registry)


def make_digest(char: str) -> str:
    return char * 64


def make_release(
    tool: str,
    version: str,
    *,
    draft: bool = False,
    prerelease: bool = False,
    published_at: str = "2026-12-21T10:00:00Z",
    targets: tuple[tuple[str, str, int, str], ...] = (
        ("windows", "x86_64", 475249, make_digest("a")),
        ("macos", "arm64", 460111, make_digest("b")),
    ),
    include_sha_asset: bool = True,
    tag_override: str | None = None,
) -> tuple[dict, dict[str, str]]:
    tag = tag_override or f"plugin-{tool}-v{version}"
    base = f"https://github.com/WoChen5770/Pipit-Term-plugins/releases/download/{tag}"
    assets = []
    sha_map: dict[str, str] = {}
    for platform, arch_label, size, digest in targets:
        filename = f"pipit-{tool}-{version}-{platform}-{arch_label}.pipit-plugin"
        assets.append(
            {
                "name": filename,
                "size": size,
                "browser_download_url": f"{base}/{filename}",
            }
        )
        if include_sha_asset:
            sha_name = f"{filename}.sha256"
            assets.append(
                {
                    "name": sha_name,
                    "size": 120,
                    "browser_download_url": f"{base}/{sha_name}",
                }
            )
            sha_map[sha_name] = f"{digest}  {filename}\n"
    release = {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": published_at,
        "assets": assets,
    }
    return release, sha_map


class BuildRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.meta = build_registry.load_catalog_meta(META_PATH)

    def test_repo_catalog_meta_contains_all_five_tools(self) -> None:
        self.assertEqual(set(self.meta.keys()), set(build_registry.TOOL_ORDER))
        for tool in ("xshell", "putty"):
            self.assertEqual(self.meta[tool]["purpose"], "ssh")
            self.assertEqual(self.meta[tool]["kind"], "tool-adapter")
        for tool in ("winscp", "filezilla", "xftp"):
            self.assertEqual(self.meta[tool]["purpose"], "sftp")
            self.assertEqual(self.meta[tool]["kind"], "tool-adapter")

    def test_semver_precedence_and_validation(self) -> None:
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.2.0",
            "1.10.0",
            "2.0.0",
        ]
        parsed = [build_registry.SemVer.parse(v) for v in ordered]
        self.assertTrue(all(v is not None for v in parsed))
        for i in range(len(parsed) - 1):
            self.assertLess(parsed[i], parsed[i + 1], f"{ordered[i]} < {ordered[i + 1]}")

        # Build metadata ignored for precedence
        self.assertEqual(
            build_registry.SemVer.parse("1.2.3+build.1"),
            build_registry.SemVer.parse("1.2.3+build.2"),
        )

        for bad in ("", "1.2", "01.2.3", "1.2.3-01", "1.2.3-alpha..1", "1.2.3+", "1" * 65):
            self.assertIsNone(build_registry.SemVer.parse(bad), bad)

    def test_independent_versions_and_highest_semver_selection(self) -> None:
        r_putty, s_putty = make_release(
            "putty",
            "1.0.0",
            published_at="2026-12-20T08:00:00Z",
            targets=(
                ("windows", "x86_64", 475249, make_digest("1")),
                ("macos", "arm64", 460000, make_digest("2")),
            ),
        )
        r_xshell_1, s_xshell_1 = make_release(
            "xshell",
            "1.0.0",
            published_at="2026-12-20T09:00:00Z",
            targets=(("windows", "x86_64", 470000, make_digest("3")),),
        )
        r_xshell_2, s_xshell_2 = make_release(
            "xshell",
            "2.0.0",
            published_at="2026-12-21T09:00:00Z",
            targets=(
                ("windows", "x86_64", 480000, make_digest("4")),
                ("macos", "arm64", 490000, make_digest("5")),
            ),
        )
        # Ensure 1.10.0 beats 1.2.0 even if published earlier
        r_winscp_2, s_winscp_2 = make_release(
            "winscp",
            "1.2.0",
            published_at="2026-12-21T12:00:00Z",
            targets=(("windows", "x86_64", 500000, make_digest("6")),),
        )
        r_winscp_10, s_winscp_10 = make_release(
            "winscp",
            "1.10.0",
            published_at="2026-12-21T10:00:00Z",
            targets=(("windows", "x86_64", 510000, make_digest("7")),),
        )
        sha_map = {**s_putty, **s_xshell_1, **s_xshell_2, **s_winscp_2, **s_winscp_10}
        registry = build_registry.build_registry(
            [r_putty, r_xshell_1, r_xshell_2, r_winscp_2, r_winscp_10],
            self.meta,
            build_registry._make_local_sha256_reader(sha_map),
            generated_at="2026-12-21T11:00:00Z",
        )

        self.assertEqual(registry["schema_version"], 1)
        self.assertEqual(registry["generated_at"], "2026-12-21T11:00:00Z")
        by_id = {p["id"]: p for p in registry["plugins"]}
        self.assertEqual(list(by_id.keys()), ["xshell", "putty", "winscp"])
        self.assertEqual(by_id["putty"]["version"], "1.0.0")
        self.assertEqual(by_id["xshell"]["version"], "2.0.0")
        self.assertEqual(by_id["xshell"]["release_tag"], "plugin-xshell-v2.0.0")
        self.assertEqual(by_id["winscp"]["version"], "1.10.0")

        # arm64 mapped to aarch64
        self.assertEqual(sorted(by_id["putty"]["targets"].keys()), ["macos-aarch64", "windows-x86_64"])
        self.assertEqual(by_id["putty"]["targets"]["macos-aarch64"]["sha256"], make_digest("2"))
        self.assertEqual(by_id["putty"]["targets"]["macos-aarch64"]["size"], 460000)
        self.assertTrue(
            by_id["putty"]["targets"]["macos-aarch64"]["url"].endswith(
                "pipit-putty-1.0.0-macos-arm64.pipit-plugin"
            )
        )

    def test_rollback_when_faulty_release_removed(self) -> None:
        r_100, s_100 = make_release("putty", "1.0.0", targets=(("windows", "x86_64", 100, make_digest("a")),))
        r_110, s_110 = make_release("putty", "1.1.0", targets=(("windows", "x86_64", 200, make_digest("b")),))
        r_xshell, s_xshell = make_release("xshell", "1.0.0", targets=(("windows", "x86_64", 300, make_digest("c")),))
        reader = build_registry._make_local_sha256_reader({**s_100, **s_110, **s_xshell})

        before = build_registry.build_registry([r_100, r_110, r_xshell], self.meta, reader, generated_at="t1")
        after = build_registry.build_registry([r_100, r_xshell], self.meta, reader, generated_at="t2")

        before_map = {p["id"]: p for p in before["plugins"]}
        after_map = {p["id"]: p for p in after["plugins"]}
        self.assertEqual(before_map["putty"]["version"], "1.1.0")
        self.assertEqual(after_map["putty"]["version"], "1.0.0")
        self.assertEqual(after_map["putty"]["targets"]["windows-x86_64"]["sha256"], make_digest("a"))
        self.assertEqual(after_map["xshell"], before_map["xshell"])

    def test_mixed_patch_versions_remain_independent_for_all_tools(self) -> None:
        versions = {
            "xshell": "0.0.1",
            "putty": "0.0.1",
            "winscp": "0.0.2",
            "filezilla": "0.0.2",
            "xftp": "0.0.2",
            "securecrt": "0.0.1",
        }
        releases = []
        sha_map = {}
        for tool, version in versions.items():
            for patch_version in range(1, int(version.rsplit(".", 1)[1]) + 1):
                release, checksums = make_release(
                    tool,
                    f"0.0.{patch_version}",
                    targets=(
                        ("windows", "x86_64", 1000, make_digest("a")),
                        ("macos", "arm64", 1000, make_digest("b")),
                        ("macos", "x86_64", 1000, make_digest("c")),
                    ),
                )
                releases.append(release)
                sha_map.update(checksums)

        registry = build_registry.build_registry(
            releases,
            self.meta,
            build_registry._make_local_sha256_reader(sha_map),
            generated_at="2026-12-24T13:00:00Z",
        )

        self.assertEqual(
            {plugin["id"]: plugin["version"] for plugin in registry["plugins"]},
            versions,
        )
        for plugin in registry["plugins"]:
            with self.subTest(tool=plugin["id"]):
                tag = f"plugin-{plugin['id']}-v{versions[plugin['id']]}"
                self.assertEqual(plugin["release_tag"], tag)
                self.assertEqual(
                    set(plugin["targets"]),
                    {"windows-x86_64", "macos-aarch64", "macos-x86_64"},
                )
                for target in plugin["targets"].values():
                    self.assertIn(f"/releases/download/{tag}/", target["url"])

    def test_ignores_drafts_prereleases_non_plugin_tags_and_incomplete_assets(self) -> None:
        r_valid, s_valid = make_release(
            "putty",
            "1.0.0",
            targets=(("windows", "x86_64", 1000, make_digest("a")),),
        )
        r_draft, s_draft = make_release("putty", "2.0.0", draft=True)
        r_pre, s_pre = make_release("putty", "3.0.0", prerelease=True)
        r_pre_semver, s_pre_semver = make_release("xshell", "1.0.0-rc.1", prerelease=True)
        r_registry_tag, _ = make_release("putty", "9.0.0", tag_override="registry")
        r_bad_tag, _ = make_release("putty", "9.0.0", tag_override="v9.0.0")
        r_unknown_tool, _ = make_release("putty", "9.0.0", tag_override="plugin-other-v1.0.0")
        r_bad_semver, _ = make_release("putty", "9.0.0", tag_override="plugin-putty-v01.2.3")
        # Higher version missing .sha256 -> ignored, falls back to 1.0.0
        r_no_sha, _ = make_release("putty", "1.5.0", include_sha_asset=False)
        # Higher version with mismatched .sha256 filename -> ignored
        r_bad_sha, _ = make_release(
            "putty",
            "1.6.0",
            targets=(("windows", "x86_64", 1000, make_digest("d")),),
        )
        bad_sha_map = {
            "pipit-putty-1.6.0-windows-x86_64.pipit-plugin.sha256": (
                f"{make_digest('d')}  pipit-other-1.6.0-windows-x86_64.pipit-plugin\n"
            )
        }
        # Release with one valid target and one target missing .sha256
        r_partial, s_partial = make_release(
            "xftp",
            "1.0.0",
            targets=(("windows", "x86_64", 1234, make_digest("e")),),
        )
        r_partial["assets"].append(
            {
                "name": "pipit-xftp-1.0.0-macos-arm64.pipit-plugin",
                "size": 1234,
                "browser_download_url": "https://github.com/WoChen5770/Pipit-Term-plugins/releases/download/plugin-xftp-v1.0.0/pipit-xftp-1.0.0-macos-arm64.pipit-plugin",
            }
        )

        sha_map = {**s_valid, **s_draft, **s_pre, **s_pre_semver, **bad_sha_map, **s_partial}
        registry = build_registry.build_registry(
            [
                r_valid,
                r_draft,
                r_pre,
                r_pre_semver,
                r_registry_tag,
                r_bad_tag,
                r_unknown_tool,
                r_bad_semver,
                r_no_sha,
                r_bad_sha,
                r_partial,
            ],
            self.meta,
            build_registry._make_local_sha256_reader(sha_map),
            generated_at="2026-12-21T11:00:00Z",
        )
        by_id = {p["id"]: p for p in registry["plugins"]}
        self.assertEqual(set(by_id.keys()), {"putty", "xftp"})
        self.assertEqual(by_id["putty"]["version"], "1.0.0")
        self.assertEqual(list(by_id["xftp"]["targets"].keys()), ["windows-x86_64"])

    def test_sha256_parsing_normalizes_case_and_rejects_invalid(self) -> None:
        upper = "A" * 64
        self.assertEqual(
            build_registry.parse_sha256_text(f"{upper}  pipit-putty-1.0.0-windows-x86_64.pipit-plugin\n", "pipit-putty-1.0.0-windows-x86_64.pipit-plugin"),
            "a" * 64,
        )
        self.assertEqual(
            build_registry.parse_sha256_text(f"{upper} *./pipit-putty-1.0.0-windows-x86_64.pipit-plugin\n", "pipit-putty-1.0.0-windows-x86_64.pipit-plugin"),
            "a" * 64,
        )
        for bad in (
            "",
            f"{'a' * 63}  foo.pipit-plugin",
            f"{'g' * 64}  foo.pipit-plugin",
            f"{'a' * 64}  bar.pipit-plugin",
            f"{'a' * 64}  foo.pipit-plugin\n{'b' * 64}  foo.pipit-plugin",
        ):
            with self.assertRaises(ValueError):
                build_registry.parse_sha256_text(bad, "foo.pipit-plugin")

    def test_metadata_update_preserves_binary_urls_and_hashes(self) -> None:
        r_putty, s_putty = make_release("putty", "1.0.0")
        reader = build_registry._make_local_sha256_reader(s_putty)
        before = build_registry.build_registry([r_putty], self.meta, reader, generated_at="t1")

        updated_meta = copy.deepcopy(self.meta)
        updated_meta["putty"]["summary"]["zh"] = "更新后的 PuTTY 中文简介。"
        after = build_registry.build_registry([r_putty], updated_meta, reader, generated_at="t2")

        p_before = before["plugins"][0]
        p_after = after["plugins"][0]
        self.assertEqual(p_after["summary"]["zh"], "更新后的 PuTTY 中文简介。")
        self.assertEqual(p_after["version"], p_before["version"])
        self.assertEqual(p_after["release_tag"], p_before["release_tag"])
        self.assertEqual(p_after["targets"], p_before["targets"])

    def test_cli_with_local_fixtures_and_pagination(self) -> None:
        r1, s1 = make_release("putty", "1.0.0", targets=(("windows", "x86_64", 42, make_digest("f")),))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            releases_file = root / "releases.json"
            sha_file = root / "sha.json"
            output_file = root / "registry.json"
            releases_file.write_text(json.dumps([r1]), encoding="utf-8")
            sha_file.write_text(json.dumps(s1), encoding="utf-8")

            rc = build_registry.main(
                [
                    "--meta",
                    str(META_PATH),
                    "--releases-json",
                    str(releases_file),
                    "--sha256-map",
                    str(sha_file),
                    "--output",
                    str(output_file),
                    "--generated-at",
                    "2026-12-21T11:30:00Z",
                ]
            )
            self.assertEqual(rc, 0)
            data = json.loads(output_file.read_text(encoding="utf-8"))
            self.assertEqual(data["plugins"][0]["id"], "putty")
            self.assertEqual(data["plugins"][0]["targets"]["windows-x86_64"]["sha256"], make_digest("f"))

        # Verify GitHub API pagination follows Link: rel="next" and attaches token header
        page1 = [r1]
        r2, _ = make_release("filezilla", "1.0.0")
        page2 = [r2]
        calls: list[tuple[str, dict[str, str]]] = []

        def fake_get(url: str, *, headers: dict[str, str], timeout: int = 30):
            calls.append((url, headers))
            if url.endswith("page=2"):
                return json.dumps(page2).encode("utf-8"), {}
            return (
                json.dumps(page1).encode("utf-8"),
                {"link": '<https://api.github.com/repos/WoChen5770/Pipit-Term-plugins/releases?per_page=100&page=2>; rel="next"'},
            )

        with patch.object(build_registry, "_http_get_bytes", side_effect=fake_get):
            fetched = build_registry.fetch_github_releases("WoChen5770/Pipit-Term-plugins", token="tok")
        self.assertEqual(len(fetched), 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["Authorization"], "Bearer tok")


if __name__ == "__main__":
    unittest.main()
