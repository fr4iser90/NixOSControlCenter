#!/usr/bin/env python3
"""Guard: `ncc system update` tree sync must never deploy Python runtime junk.

The working tree carries gitignored ``__pycache__/`` / ``*.pyc`` bytecode.
``ncc system-update --local`` copies the tree into ``/etc/nixos`` — junk that
rides along lands in the deployed tree and from there in store copies. These
tests pin the hygiene of every copy primitive in
``handlers/system-update.nix`` (static assertions) and prove the rsync flag
semantics functionally (excludes + ``--delete-excluded`` purge stale target
junk).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HANDLER = (
    REPO
    / "nixos"
    / "core"
    / "management"
    / "system-manager"
    / "handlers"
    / "system-update.nix"
)

# The rsync mirror of update_module_code() — same flags, verified functionally below.
SYNC_RSYNC_FLAGS = [
    "-ai",
    "--delete",
    "--delete-excluded",
    "--exclude=__pycache__/",
    "--exclude=*.pyc",
]


def _handler_lines() -> list[str]:
    return HANDLER.read_text(encoding="utf-8").splitlines()


def _next_effective_line(lines: list[str], idx: int) -> str:
    """First non-empty, non-comment line after *idx* (copy sites prune right after)."""
    for line in lines[idx + 1 :]:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped
    return ""


class UpdateTreeHygieneTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lines = _handler_lines()
        cls.text = "\n".join(cls.lines)

    def test_prune_helper_is_defined(self) -> None:
        self.assertIn("prune_runtime_junk()", self.text)
        # The helper must remove both junk shapes: bytecode dirs and stray .pyc.
        self.assertRegex(self.text, r"find[^\n]*-name '__pycache__'[^\n]*rm -rf")
        self.assertRegex(self.text, r"find[^\n]*-name '\*\.pyc'[^\n]*-delete")

    def test_module_sync_rsync_excludes_runtime_junk(self) -> None:
        rsync_lines = [
            line
            for line in self.lines
            if "rsync " in line and "source_module" in line and "target_module" in line
        ]
        self.assertEqual(len(rsync_lines), 1, "expected exactly one module rsync site")
        line = rsync_lines[0]
        for flag in ("--delete-excluded", "--exclude='__pycache__/'", "--exclude='*.pyc'"):
            self.assertIn(flag, line, f"module sync rsync missing {flag}")

    def test_directory_copy_sites_prune_runtime_junk(self) -> None:
        """Every tree-copy cp site must prune right after — except the backup.

        The backup (``cp -r "$NIXOS_DIR" "$BACKUP_DIR"``) intentionally keeps
        whatever is deployed, junk included; it is a restore point, not a sync.
        A new copy site without a prune fails this test by design.
        """
        checked = 0
        for idx, line in enumerate(self.lines):
            stripped = line.strip()
            if not re.search(r"\bcp -(r|a|rn)\b", stripped):
                continue
            if "BACKUP_DIR" in stripped:
                continue  # safety backup — not a deploy sync
            self.assertRegex(stripped, r"\$SOURCE_DIR|\$source_module")
            follower = _next_effective_line(self.lines, idx)
            self.assertIn(
                "prune_runtime_junk",
                follower,
                f"tree-copy site without prune_runtime_junk: {stripped}",
            )
            checked += 1
        self.assertGreaterEqual(
            checked, 4, "expected the four known tree-copy sites (fallback, new module, custom, generic)"
        )


@unittest.skipIf(shutil.which("rsync") is None, "rsync not available")
class SyncRsyncFlagSemanticsTest(unittest.TestCase):
    """Functional proof of the exact flag set update_module_code() uses."""

    def test_excludes_keep_junk_out_and_purge_stale_target_junk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            dst = root / "dst"
            (src / "sub").mkdir(parents=True)
            (src / "keep.py").write_text("print('kept')\n", encoding="utf-8")
            (src / "sub" / "mod.py").write_text("print('module')\n", encoding="utf-8")
            # Source-side junk (the audit finding: working tree carries it).
            (src / "foo.pyc").write_bytes(b"\x00 junk")
            (src / "sub" / "__pycache__").mkdir()
            (src / "sub" / "__pycache__" / "mod.cpython-312.pyc").write_bytes(b"\x00 junk")
            # Target side: stale junk from an earlier deploy + a removed module.
            (dst / "__pycache__").mkdir(parents=True)
            (dst / "__pycache__" / "old.cpython-312.pyc").write_bytes(b"\x00 stale")
            (dst / "gone_mod.py").write_text("removed upstream\n", encoding="utf-8")

            proc = subprocess.run(
                ["rsync", *SYNC_RSYNC_FLAGS, f"{src}/", f"{dst}/"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

            # Real content synced.
            self.assertTrue((dst / "keep.py").is_file())
            self.assertTrue((dst / "sub" / "mod.py").is_file())
            # No bytecode anywhere — neither from source nor stale on target.
            self.assertEqual(list(dst.rglob("*.pyc")), [])
            self.assertEqual([p for p in dst.rglob("__pycache__") if p.is_dir()], [])
            # --delete still drops files removed in source.
            self.assertFalse((dst / "gone_mod.py").exists())


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=2))