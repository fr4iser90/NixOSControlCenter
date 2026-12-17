#!/usr/bin/env python3
"""Guard tests for the nixify specialized module (web service + ISO builder).

Deliberately small (tests/TESTING.md — shared gates first, domain extras only
for real risk). The invariant pinned here is the v1 modular config-path
contract that three implementations currently share only by convention:

1. ``web-service/config-generator/generator.nix`` — the primary generator
   (nix-instantiate + mapping database) writes the keys of its ``configs``
   attrset into ``session-<id>-configs/``.
2. ``web-service/api/main.go`` ``generateBasicConfigs`` — the fallback used
   when the Nix generator is unavailable must write the *same* layout,
   otherwise a migration silently produces different configs depending on
   whether nix-instantiate happened to be available.
3. ``web-service/api/main.go`` ``buildISO`` — the ISO build reads
   ``core/base/desktop/config.nix`` back out of that directory to learn the
   target desktop. If neither generator writes it, every ISO build fails at
   runtime with "Failed to read core/base/desktop/config.nix".

No existing gate covers this: validate-ncc-nix checks the Nix tree, not the
Go service's file contract, and a rename on one side of the contract is
invisible to every other check until an ISO build breaks on a user's host.

Run: python3 -m unittest discover -s tests/nixify -p "test_*.py"
(wired into tests/run-gates.sh as the "nixify" gate).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODULE = REPO / "nixos" / "modules" / "specialized" / "nixify"
GENERATOR_NIX = MODULE / "web-service" / "config-generator" / "generator.nix"
MAIN_GO = MODULE / "web-service" / "api" / "main.go"

# Keys of the `configs = { "<path>.nix" = …; }` attrset in generator.nix.
GENERATOR_CONFIGS_RE = re.compile(r"configs\s*=\s*\{([^}]*)\}", re.S)
GENERATOR_KEY_RE = re.compile(r'"([^"]+\.nix)"\s*=')
# Literal write paths: writeModuleConfigFile(configsDir, "<path>", …).
FALLBACK_WRITE_RE = re.compile(r'writeModuleConfigFile\(configsDir,\s*"([^"]+)"')
# Literal reads: filepath.Join(configsDir, "<path>").
CONFIGS_READ_RE = re.compile(r'filepath\.Join\(configsDir,\s*"([^"]+)"\)')


class ConfigPathContractTests(unittest.TestCase):
    def setUp(self) -> None:
        for path in (GENERATOR_NIX, MAIN_GO):
            self.assertTrue(path.is_file(), f"missing expected file: {path}")
        self.generator_text = GENERATOR_NIX.read_text(encoding="utf-8")
        self.main_go_text = MAIN_GO.read_text(encoding="utf-8")

        gen_block = GENERATOR_CONFIGS_RE.search(self.generator_text)
        self.generator_paths = (
            set(GENERATOR_KEY_RE.findall(gen_block.group(1))) if gen_block else set()
        )
        self.fallback_paths = set(FALLBACK_WRITE_RE.findall(self.main_go_text))
        self.read_paths = {
            p for p in CONFIGS_READ_RE.findall(self.main_go_text) if p.endswith(".nix")
        }

    def test_sources_found(self) -> None:
        # Guard against regex rot: if the shapes change, review this test
        # instead of trusting its silence.
        self.assertTrue(
            self.generator_paths,
            "generator.nix: no configs attrset keys matched — the generator "
            "changed shape; review this guard",
        )
        self.assertTrue(
            self.fallback_paths,
            "main.go: no writeModuleConfigFile(configsDir, \"…\") literals "
            "found — generateBasicConfigs changed shape; review this guard",
        )
        self.assertTrue(
            self.read_paths,
            "main.go: no filepath.Join(configsDir, \"….nix\") reads found — "
            "buildISO changed shape; review this guard",
        )

    def test_generator_and_fallback_write_same_layout(self) -> None:
        self.assertEqual(
            self.generator_paths,
            self.fallback_paths,
            "the Nix generator and the Go fallback write different v1 config "
            "layouts — a migration would silently produce different configs "
            "depending on whether nix-instantiate was available. Keep both "
            "sides in the same change when the layout evolves.\n"
            f"generator: {sorted(self.generator_paths)}\n"
            f"fallback:  {sorted(self.fallback_paths)}",
        )

    def test_iso_build_reads_a_config_that_is_written(self) -> None:
        written = self.generator_paths | self.fallback_paths
        missing = self.read_paths - written
        self.assertFalse(
            missing,
            f"main.go reads config file(s) from the session configs dir that "
            f"neither generator writes: {sorted(missing)}. buildISO would "
            "fail at runtime with 'Failed to read …' for every session.",
        )


if __name__ == "__main__":
    unittest.main()