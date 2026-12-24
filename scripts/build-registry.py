#!/usr/bin/env python3
"""Build the static online plugin registry (registry.json) from GitHub Releases.

Uses only the Python 3 standard library so CI requires no extra pip packages.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import total_ordering
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SCHEMA_VERSION = 1
DEFAULT_REPO = "WoChen5770/Pipit-Term-plugins"
DEFAULT_USER_AGENT = "pipit-term-plugins-registry-builder"
UINT64_MAX = (1 << 64) - 1

TOOL_ORDER = ("xshell", "putty", "winscp", "filezilla", "xftp", "securecrt")
VALID_PURPOSES = ("ssh", "sftp")
ARCH_MAP = {
    "x86_64": "x86_64",
    "arm64": "aarch64",
    "aarch64": "aarch64",
}

NUMBER = r"(?:0|[1-9][0-9]*)"
PRERELEASE_PART = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
PRERELEASE = rf"{PRERELEASE_PART}(?:\.{PRERELEASE_PART})*"
BUILD = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
SEMVER_RE = re.compile(rf"({NUMBER})\.({NUMBER})\.({NUMBER})(?:-({PRERELEASE}))?(?:\+({BUILD}))?")

TOOL_ALT = "|".join(TOOL_ORDER)
TAG_RE = re.compile(rf"^plugin-({TOOL_ALT})-v(.+)$")
ASSET_RE = re.compile(rf"^pipit-({TOOL_ALT})-(.+)-(windows|macos)-(x86_64|arm64|aarch64)\.pipit-plugin$")
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})[ \t]+\*?(.+)$")
LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@total_ordering
@dataclass(frozen=True)
class SemVer:
    raw: str
    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...]
    build: str | None

    @classmethod
    def parse(cls, value: str) -> SemVer | None:
        if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 64:
            return None
        match = SEMVER_RE.fullmatch(value)
        if not match:
            return None
        major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
        if any(part > UINT64_MAX for part in (major, minor, patch)):
            return None
        pre_raw = match.group(4)
        prerelease = tuple(pre_raw.split(".")) if pre_raw is not None else ()
        return cls(
            raw=value,
            major=major,
            minor=minor,
            patch=patch,
            prerelease=prerelease,
            build=match.group(5),
        )

    def _compare_precedence(self, other: SemVer) -> int:
        core_self = (self.major, self.minor, self.patch)
        core_other = (other.major, other.minor, other.patch)
        if core_self != core_other:
            return -1 if core_self < core_other else 1

        if not self.prerelease and not other.prerelease:
            return 0
        if not self.prerelease:
            return 1
        if not other.prerelease:
            return -1

        for left, right in zip(self.prerelease, other.prerelease):
            if left == right:
                continue
            left_num = left.isdigit()
            right_num = right.isdigit()
            if left_num and right_num:
                return -1 if int(left) < int(right) else 1
            if left_num != right_num:
                return -1 if left_num else 1
            return -1 if left < right else 1

        if len(self.prerelease) == len(other.prerelease):
            return 0
        return -1 if len(self.prerelease) < len(other.prerelease) else 1

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare_precedence(other) == 0

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare_precedence(other) < 0


def parse_sha256_text(text: str, expected_filename: str) -> str:
    """Parse a .sha256 checksum file and validate it matches expected_filename."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError(f"Expected exactly 1 checksum line for {expected_filename}, found {len(lines)}.")
    match = SHA256_LINE_RE.fullmatch(lines[0])
    if not match:
        raise ValueError(f"Invalid SHA-256 line format for {expected_filename}: {lines[0]!r}")
    digest = match.group(1).lower()
    filename = match.group(2).strip()
    if filename.startswith("./"):
        filename = filename[2:]
    if filename != expected_filename:
        raise ValueError(
            f"Checksum filename mismatch: expected {expected_filename!r}, got {filename!r}."
        )
    return digest


def load_catalog_meta(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("catalog-meta.json must contain a top-level JSON object.")
    validated: dict[str, dict[str, Any]] = {}
    for tool_id in TOOL_ORDER:
        if tool_id not in data:
            raise ValueError(f"catalog-meta.json is missing required tool {tool_id!r}.")
        entry = data[tool_id]
        if not isinstance(entry, dict):
            raise ValueError(f"catalog-meta.json entry for {tool_id!r} must be an object.")
        kind = entry.get("kind")
        purpose = entry.get("purpose")
        if kind != "tool-adapter":
            raise ValueError(f"catalog-meta.json entry for {tool_id!r} must have kind 'tool-adapter'.")
        if purpose not in VALID_PURPOSES:
            raise ValueError(f"catalog-meta.json entry for {tool_id!r} has invalid purpose {purpose!r}.")
        for field in ("name", "summary"):
            localized = entry.get(field)
            if not isinstance(localized, dict):
                raise ValueError(f"catalog-meta.json entry {tool_id!r}.{field} must be an object.")
            for lang in ("en", "zh"):
                value = localized.get(lang)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(
                        f"catalog-meta.json entry {tool_id!r}.{field}.{lang} must be a non-empty string."
                    )
        validated[tool_id] = {
            "kind": kind,
            "purpose": purpose,
            "name": {"en": entry["name"]["en"].strip(), "zh": entry["name"]["zh"].strip()},
            "summary": {"en": entry["summary"]["en"].strip(), "zh": entry["summary"]["zh"].strip()},
        }
    return validated


def _is_github_api_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.netloc == "api.github.com"


def _http_get_bytes(url: str, *, headers: dict[str, str], timeout: int = 30) -> tuple[bytes, dict[str, str]]:
    req = Request(url, headers=headers)
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return raw, resp_headers


def fetch_github_releases(repo: str, token: str | None = None, timeout: int = 30) -> list[dict[str, Any]]:
    if not REPO_RE.fullmatch(repo):
        raise ValueError(f"Invalid GitHub repository identifier: {repo!r}")
    url: str | None = f"https://api.github.com/repos/{repo}/releases?per_page=100"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": DEFAULT_USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    releases: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    while url:
        if url in seen_urls:
            break
        seen_urls.add(url)
        raw, resp_headers = _http_get_bytes(url, headers=headers, timeout=timeout)
        page = json.loads(raw.decode("utf-8"))
        if not isinstance(page, list):
            raise ValueError(f"Unexpected GitHub releases API payload from {url}")
        releases.extend(item for item in page if isinstance(item, dict))
        link = resp_headers.get("link", "")
        match = LINK_NEXT_RE.search(link)
        url = match.group(1) if match else None
    return releases


def fetch_sha256_text(sha_asset: dict[str, Any], token: str | None = None, timeout: int = 30) -> str:
    api_url = sha_asset.get("url")
    browser_url = sha_asset.get("browser_download_url")
    if token and isinstance(api_url, str) and _is_github_api_url(api_url):
        headers = {
            "Accept": "application/octet-stream",
            "User-Agent": DEFAULT_USER_AGENT,
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        raw, _ = _http_get_bytes(api_url, headers=headers, timeout=timeout)
        return raw.decode("utf-8")
    if isinstance(browser_url, str) and urlparse(browser_url).scheme == "https":
        raw, _ = _http_get_bytes(browser_url, headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=timeout)
        return raw.decode("utf-8")
    raise ValueError(f"Checksum asset {sha_asset.get('name')!r} has no valid HTTPS download URL.")


def _extract_release_targets(
    release: dict[str, Any],
    tool: str,
    version: str,
    sha256_reader: Any,
) -> dict[str, dict[str, Any]]:
    raw_assets = release.get("assets")
    if not isinstance(raw_assets, list):
        return {}

    assets_by_name: dict[str, dict[str, Any]] = {}
    for asset in raw_assets:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str):
            assets_by_name[asset["name"]] = asset

    targets: dict[str, dict[str, Any]] = {}
    for name in sorted(assets_by_name):
        match = ASSET_RE.fullmatch(name)
        if not match:
            continue
        asset_tool, asset_version, platform, arch_label = match.groups()
        if asset_tool != tool or asset_version != version:
            continue

        asset = assets_by_name[name]
        sha_asset = assets_by_name.get(f"{name}.sha256")
        if sha_asset is None:
            print(f"Skipping {name}: missing adjacent .sha256 asset.", file=sys.stderr)
            continue

        size = asset.get("size")
        url = asset.get("browser_download_url")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            print(f"Skipping {name}: invalid asset size {size!r}.", file=sys.stderr)
            continue
        if not isinstance(url, str) or urlparse(url).scheme != "https":
            print(f"Skipping {name}: invalid asset URL {url!r}.", file=sys.stderr)
            continue

        try:
            sha_text = sha256_reader(sha_asset)
            digest = parse_sha256_text(sha_text, name)
        except (ValueError, OSError, HTTPError, URLError, UnicodeDecodeError) as error:
            print(f"Skipping {name}: failed to validate .sha256 ({error}).", file=sys.stderr)
            continue

        target_key = f"{platform}-{ARCH_MAP[arch_label]}"
        if target_key in targets:
            print(
                f"Skipping duplicate target {target_key} from asset {name}.",
                file=sys.stderr,
            )
            continue
        targets[target_key] = {
            "url": url,
            "sha256": digest,
            "size": size,
        }

    return {key: targets[key] for key in sorted(targets)}


def build_registry(
    releases: list[dict[str, Any]],
    catalog_meta: dict[str, dict[str, Any]],
    sha256_reader: Any,
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    candidates: dict[str, list[tuple[SemVer, str, dict[str, Any]]]] = {tool: [] for tool in TOOL_ORDER}

    for release in releases:
        if not isinstance(release, dict):
            continue
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        match = TAG_RE.fullmatch(tag)
        if not match:
            continue
        tool, version_str = match.groups()
        version = SemVer.parse(version_str)
        if version is None:
            print(f"Skipping release {tag!r}: invalid SemVer version.", file=sys.stderr)
            continue
        candidates[tool].append((version, tag, release))

    plugins: list[dict[str, Any]] = []
    for tool in TOOL_ORDER:
        tool_candidates = sorted(
            candidates[tool],
            key=lambda item: (item[0], item[2].get("published_at") or "", item[1]),
            reverse=True,
        )
        for version, tag, release in tool_candidates:
            targets = _extract_release_targets(release, tool, version.raw, sha256_reader)
            if not targets:
                print(
                    f"Skipping release {tag!r}: no complete .pipit-plugin + .sha256 assets found.",
                    file=sys.stderr,
                )
                continue
            meta = catalog_meta[tool]
            published_at = release.get("published_at") or release.get("created_at") or ""
            plugins.append(
                {
                    "id": tool,
                    "kind": meta["kind"],
                    "purpose": meta["purpose"],
                    "name": meta["name"],
                    "summary": meta["summary"],
                    "version": version.raw,
                    "release_tag": tag,
                    "published_at": published_at,
                    "targets": targets,
                }
            )
            break

    timestamp = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": timestamp,
        "plugins": plugins,
    }


def _make_local_sha256_reader(sha256_map: dict[str, str]) -> Any:
    def reader(sha_asset: dict[str, Any]) -> str:
        name = sha_asset.get("name", "")
        url = sha_asset.get("browser_download_url", "")
        plugin_name = name[:-7] if name.endswith(".sha256") else ""
        for key in (name, url, plugin_name):
            if key and key in sha256_map:
                return sha256_map[key]
        raise ValueError(f"No entry found in --sha256-map for {name!r}")

    return reader


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    try:
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO,
        help="GitHub repository in owner/name format.",
    )
    parser.add_argument(
        "--meta",
        type=Path,
        default=repo_root / "catalog-meta.json",
        help="Path to catalog-meta.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "registry.json",
        help="Output path for generated registry.json.",
    )
    parser.add_argument(
        "--releases-json",
        type=Path,
        help="Read releases JSON array from a local file instead of the GitHub API.",
    )
    parser.add_argument(
        "--sha256-map",
        type=Path,
        help="Optional JSON object mapping .sha256 asset name/URL to file contents (for testing).",
    )
    parser.add_argument(
        "--generated-at",
        help="Override generated_at timestamp (ISO-8601 UTC string) for deterministic output.",
    )
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN") or None
    try:
        catalog_meta = load_catalog_meta(args.meta)
        if args.releases_json:
            releases = json.loads(args.releases_json.read_text(encoding="utf-8"))
            if not isinstance(releases, list):
                raise ValueError("--releases-json must contain a top-level JSON array.")
        else:
            releases = fetch_github_releases(args.repo, token=token)

        if args.sha256_map:
            raw_map = json.loads(args.sha256_map.read_text(encoding="utf-8"))
            if not isinstance(raw_map, dict):
                raise ValueError("--sha256-map must contain a top-level JSON object.")
            sha256_reader = _make_local_sha256_reader(
                {str(k): str(v) for k, v in raw_map.items()}
            )
        else:
            sha256_reader = lambda asset: fetch_sha256_text(asset, token=token)

        registry = build_registry(
            releases,
            catalog_meta,
            sha256_reader,
            generated_at=args.generated_at,
        )
        write_json_atomic(args.output, registry)
    except (ValueError, OSError, HTTPError, URLError, json.JSONDecodeError) as error:
        print(f"Failed to build registry.json: {error}", file=sys.stderr)
        return 1

    print(f"Generated {args.output} with {len(registry['plugins'])} plugin(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
