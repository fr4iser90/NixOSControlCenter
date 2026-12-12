#!/usr/bin/env python3
"""See whether GitHub has a newer NixOS stable branch than nixos/flake.nix.

Used by .github/workflows/nixos-release-check.yml. Rewrites only the stable
pin in that flake (nixpkgs URL, home-manager URL, nixosRelease). stateVersion
follows nixosRelease in the flake, so it moves with the same assignment.

Does not touch live-host stateVersion policy: hosts that must stay put use
``ncc system update-channels --bump-to`` (inputs only).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PIN_RE = re.compile(
    r'nixpkgs-stable\.url\s*=\s*"[^"]*nixos-(\d+\.\d+)"'
)
VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")


def version_key(pin: str) -> tuple[int, int]:
    match = VERSION_RE.fullmatch(pin.strip())
    if not match:
        raise ValueError(f"not a NixOS YY.MM pin: {pin!r}")
    return int(match.group(1)), int(match.group(2))


def is_newer(latest: str, current: str) -> bool:
    return version_key(latest) > version_key(current)


def parse_pin(flake_text: str) -> str | None:
    match = PIN_RE.search(flake_text)
    return match.group(1) if match else None


def latest_stable(names: list[str]) -> str | None:
    """Newest YY.MM from branch names. Ignores nixos-unstable and similar."""
    pins: list[str] = []
    for name in names:
        leaf = name.split("/")[-1]
        for prefix in ("nixos-", "release-"):
            if leaf.startswith(prefix):
                leaf = leaf[len(prefix) :]
                break
        if VERSION_RE.fullmatch(leaf):
            pins.append(leaf)
    if not pins:
        return None
    return max(pins, key=version_key)


def bump_flake(text: str, current: str, latest: str) -> str:
    """Replace the stable pin. Leaves comments and unstable URLs alone."""
    if not VERSION_RE.fullmatch(current) or not VERSION_RE.fullmatch(latest):
        raise ValueError("current and latest must be YY.MM")
    current_re = re.escape(current)
    text = re.sub(rf"nixos-{current_re}(?!\d)", f"nixos-{latest}", text)
    text = re.sub(rf"release-{current_re}(?!\d)", f"release-{latest}", text)
    text = re.sub(
        rf'(nixosRelease\s*=\s*"){current_re}(")',
        rf"\g<1>{latest}\2",
        text,
    )
    return text


def _github_json(url: str) -> list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ncc-nixos-release-check",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    found: list = []
    next_url: str | None = url
    while next_url:
        req = urllib.request.Request(next_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            chunk = json.loads(resp.read().decode("utf-8"))
            if isinstance(chunk, list):
                found.extend(chunk)
            link = resp.headers.get("Link") or ""
        next_url = None
        for part in link.split(","):
            if 'rel="next"' in part:
                next_url = part.split(";")[0].strip().strip("<>")
                break
    return found


def matching_branches(owner: str, repo: str, prefix: str) -> list[str]:
    url = (
        f"https://api.github.com/repos/{owner}/{repo}/git/matching-refs/heads/{prefix}"
    )
    refs = _github_json(url)
    names: list[str] = []
    for item in refs:
        ref = item.get("ref") if isinstance(item, dict) else None
        if isinstance(ref, str) and ref.startswith("refs/heads/"):
            names.append(ref.removeprefix("refs/heads/"))
    return names


def _output(name: str, value: str) -> None:
    print(f"{name}={value}")
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{name}={value}\n")


def _summary(text: str) -> None:
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--flake",
        default="nixos/flake.nix",
        help="Path to the NCC flake that pins nixos-YY.MM",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Rewrite the flake when a newer stable pin exists",
    )
    args = parser.parse_args(argv)

    flake_path = Path(args.flake)
    text = flake_path.read_text(encoding="utf-8")
    current = parse_pin(text)
    if not current:
        print("Could not find nixpkgs-stable nixos-YY.MM pin", file=sys.stderr)
        return 1

    try:
        nixos_branches = matching_branches("NixOS", "nixpkgs", "nixos-")
        latest = latest_stable(nixos_branches)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"GitHub nixpkgs lookup failed: {exc}", file=sys.stderr)
        return 1

    if not latest:
        print("No nixos-YY.MM branches returned", file=sys.stderr)
        return 1

    _output("current", current)
    _output("latest", latest)

    if not is_newer(latest, current):
        _output("update", "false")
        _output("reason", "current")
        _summary(
            f"NixOS stable pin nixos-{current} is already current (latest nixos-{latest})."
        )
        return 0

    try:
        hm_branches = matching_branches("nix-community", "home-manager", "release-")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"GitHub home-manager lookup failed: {exc}", file=sys.stderr)
        return 1

    hm_latest = latest_stable(hm_branches)
    if hm_latest is None or version_key(hm_latest) < version_key(latest):
        _output("update", "false")
        _output("reason", "home-manager-missing")
        _summary(
            f"nixos-{latest} exists, but home-manager has no release-{latest} yet. "
            "No flake change."
        )
        return 0

    _output("update", "true")
    _output("reason", "newer-stable")
    _summary(
        f"Newer NixOS stable: nixos-{current} → nixos-{latest} "
        f"(home-manager release-{latest} exists)."
    )
    if args.write:
        flake_path.write_text(bump_flake(text, current, latest), encoding="utf-8")
        print(f"Updated {flake_path} to {latest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
