#!/usr/bin/env python3
"""Rewrite dotted Nix option names and _version strings in systemConfig files.

Used by module-migration / update-modules. Tests import this module from tests/.
Never walks a live tree unless --root is passed (or NCC_SYSTEMCONFIG_ROOT).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path


def apply_rename(text: str, old: str, new: str) -> tuple[str, int]:
    if not old or old == new:
        return text, 0
    count = 0
    if old in text:
        n = text.count(old)
        text = text.replace(old, new)
        count += n
    old_last = old.split(".")[-1]
    new_last = new.split(".")[-1]
    if old_last and old_last != new_last:
        pattern = re.compile(
            r"^(\s*)" + re.escape(old_last) + r"(\s*=)",
            re.MULTILINE,
        )
        text, n = pattern.subn(rf"\1{new_last}\2", text)
        count += n
    return text, count


def apply_version(text: str, from_ver: str, to_ver: str) -> tuple[str, int]:
    if not from_ver or from_ver == to_ver:
        return text, 0
    count = 0
    for pat, repl in (
        (
            rf'(_version\s*=\s*"){re.escape(from_ver)}(")',
            rf"\g<1>{to_ver}\2",
        ),
        (
            rf'(version\s*=\s*"){re.escape(from_ver)}(")',
            rf"\g<1>{to_ver}\2",
        ),
    ):
        text, n = re.subn(pat, repl, text)
        count += n
    return text, count


def iter_nix_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.nix") if p.is_file())


def rewrite_file(path: Path, transform) -> int:
    original = path.read_text(encoding="utf-8")
    updated, n = transform(original)
    if n and updated != original:
        path.write_text(updated, encoding="utf-8")
    return n


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=os.environ.get("NCC_SYSTEMCONFIG_ROOT", ""),
        help="systemConfig directory (or NCC_SYSTEMCONFIG_ROOT)",
    )
    parser.add_argument("--old", help="dotted old option path")
    parser.add_argument("--new", help="dotted new option path")
    parser.add_argument("--from-version", dest="from_version")
    parser.add_argument("--to-version", dest="to_version")
    parser.add_argument("--file", help="single nix file instead of walking --root")
    args = parser.parse_args(argv)

    targets: list[Path] = []
    if args.file:
        targets = [Path(args.file)]
    elif args.root:
        targets = iter_nix_files(Path(args.root))
    else:
        print("rename-nix-options: need --root or --file", file=sys.stderr)
        return 2

    total = 0
    for path in targets:
        if not path.is_file():
            continue
        if args.old and args.new:
            total += rewrite_file(
                path, lambda t, o=args.old, n=args.new: apply_rename(t, o, n)
            )
        if args.from_version and args.to_version:
            total += rewrite_file(
                path,
                lambda t, f=args.from_version, v=args.to_version: apply_version(
                    t, f, v
                ),
            )
    print(f"updated {total} occurrence(s) in {len(targets)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
