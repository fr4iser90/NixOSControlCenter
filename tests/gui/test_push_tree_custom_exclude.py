"""Remote install must never stage or apply Host custom/ on Target."""

from __future__ import annotations

import unittest

from ncc_gui.push_tree import _APPLY_SH, _RSYNC_PUSH_EXCLUDES


class PushTreeCustomExcludeTest(unittest.TestCase):
    def test_rsync_push_excludes_custom(self) -> None:
        self.assertIn("custom", _RSYNC_PUSH_EXCLUDES)

    def test_apply_script_never_seeds_custom(self) -> None:
        self.assertNotIn("Seeding custom", _APPLY_SH)
        self.assertNotIn("$SRC/custom", _APPLY_SH)
        self.assertNotIn('cp -a "$SRC/custom"', _APPLY_SH)


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=2))