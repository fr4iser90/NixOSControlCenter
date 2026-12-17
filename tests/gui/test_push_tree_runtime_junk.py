#!/usr/bin/env python3
"""Guard: remote tree push must never stage or apply Python runtime junk.

``push_nixos_tree_to_target`` rsyncs the Host working tree to the Target.
Gitignored ``__pycache__/`` / ``*.pyc`` bytecode riding along would be staged
under /tmp and then synced into the Target's ``/etc/nixos`` tree by the apply
script. The exclude list must cover both junk shapes; the functional check
proves the list actually keeps junk out.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ncc_gui.push_tree import _RSYNC_PUSH_EXCLUDES


class PushTreeRuntimeJunkExcludeTest(unittest.TestCase):
    def test_exclude_list_covers_bytecode(self) -> None:
        self.assertIn("__pycache__", _RSYNC_PUSH_EXCLUDES)
        self.assertIn("*.pyc", _RSYNC_PUSH_EXCLUDES)

    @unittest.skipIf(shutil.which("rsync") is None, "rsync not available")
    def test_push_excludes_keep_junk_out_of_staging(self) -> None:
        """Run rsync with the production exclude list over a junk-laden tree."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "nixos"
            dst = root / "staging"
            (src / "core" / "x").mkdir(parents=True)
            (src / "core" / "x" / "page.py").write_text("print('real')\n", encoding="utf-8")
            # Junk shapes from the audit finding (ncc-assistant / system-manager trees).
            (src / "core" / "x" / "__pycache__").mkdir()
            (src / "core" / "x" / "__pycache__" / "page.cpython-312.pyc").write_bytes(b"\x00 junk")
            (src / "core" / "loose.pyc").write_bytes(b"\x00 junk")
            dst.mkdir()

            argv = ["rsync", "-a"]
            for pat in _RSYNC_PUSH_EXCLUDES:
                argv.extend(["--exclude", pat])
            argv.extend([f"{src}/", f"{dst}/"])
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)

            self.assertTrue((dst / "core" / "x" / "page.py").is_file())
            self.assertEqual(list(dst.rglob("*.pyc")), [])
            self.assertEqual([p for p in dst.rglob("__pycache__") if p.is_dir()], [])


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=2))