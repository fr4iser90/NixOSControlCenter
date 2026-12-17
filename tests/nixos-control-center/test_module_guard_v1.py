#!/usr/bin/env python3
"""Guard tests for the nixos-control-center root module.

Deliberately small (tests/TESTING.md — shared gates first, domain extras only
for real risk). Two invariants of the module as documented in its doc/cli.md:

1. The dead demo ``commands.nix`` stays deleted. It only looked up the
   internal ``api`` facade without using it and installed an ``ncc-hello``
   stub into ``environment.systemPackages``. The module's documented design
   is that it registers **no** ``ncc`` commands of its own — the root ``ncc``
   CLI is assembled by cli-registry from the domain modules.
2. Every relative ``./`` file reference in ``default.nix`` (``imports``
   entries and ``import ./…``) resolves to an existing path. A broken
   relative import is a known corrupt-deploy class (tests/TESTING.md).

Run: python3 -m unittest discover -s tests/nixos-control-center -p "test_*.py"
(wired into tests/run-gates.sh as the "nixos-control-center" gate).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODULE = REPO / "nixos" / "core" / "management" / "nixos-control-center"

# Matches ./options.nix, ./scripts/privileged-helper.nix, ./., …
REL_REF_RE = re.compile(r"\./[A-Za-z0-9_./-]+")


class DemoCommandsNixStaysDeletedTests(unittest.TestCase):
    def test_demo_commands_nix_is_gone(self) -> None:
        stale = MODULE / "commands.nix"
        self.assertFalse(
            stale.exists(),
            "commands.nix reappeared under nixos-control-center. The demo was "
            "removed because it registered nothing and shipped the ncc-hello "
            "stub; the module's deliberate no-command design is documented in "
            "doc/cli.md. If this module genuinely needs commands now, register "
            "them via cli-registry, document them in doc/cli.md, and update "
            "this guard in the same change.",
        )


class DefaultNixImportsResolveTests(unittest.TestCase):
    def test_relative_references_exist(self) -> None:
        default = MODULE / "default.nix"
        self.assertTrue(default.is_file(), f"missing module entry point: {default}")
        text = default.read_text(encoding="utf-8")
        # Nix comments (# …) are prose, not references — strip them first.
        code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        refs = sorted(set(REL_REF_RE.findall(code)))
        self.assertTrue(
            refs,
            "no relative ./ references found in default.nix — the module "
            "changed shape; review this guard instead of trusting its silence",
        )
        for ref in refs:
            target = (MODULE / ref).resolve()
            self.assertTrue(
                target.exists(),
                f"default.nix references {ref} but {target} does not exist "
                "(broken relative import — corrupt-deploy class)",
            )


if __name__ == "__main__":
    unittest.main()