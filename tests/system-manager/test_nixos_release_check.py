#!/usr/bin/env python3
"""Pin parsing for the NixOS release GitHub Action (no network)."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / ".github" / "scripts" / "nixos_release_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("nixos_release_check", SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NixOSReleaseCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_latest_ignores_unstable(self) -> None:
        latest = self.mod.latest_stable(
            ["nixos-25.05", "nixos-26.05", "nixos-unstable", "nixos-24.11"]
        )
        self.assertEqual(latest, "26.05")

    def test_release_prefix(self) -> None:
        self.assertEqual(
            self.mod.latest_stable(["release-25.11", "release-26.05"]),
            "26.05",
        )

    def test_is_newer(self) -> None:
        self.assertTrue(self.mod.is_newer("26.11", "26.05"))
        self.assertFalse(self.mod.is_newer("25.11", "26.05"))
        self.assertFalse(self.mod.is_newer("26.05", "26.05"))

    def test_parse_and_bump_flake(self) -> None:
        text = """
    nixpkgs-stable.url = "github:NixOS/nixpkgs/nixos-26.05";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    home-manager-stable.url = "github:nix-community/home-manager/release-26.05";
    nixosRelease = "26.05";
    stateVersion = nixosRelease;
"""
        self.assertEqual(self.mod.parse_pin(text), "26.05")
        bumped = self.mod.bump_flake(text, "26.05", "26.11")
        self.assertIn('nixos-26.11"', bumped)
        self.assertIn("release-26.11", bumped)
        self.assertIn('nixosRelease = "26.11"', bumped)
        self.assertIn("nixos-unstable", bumped)
        self.assertNotIn("nixos-26.05", bumped)
        self.assertIn("stateVersion = nixosRelease", bumped)


if __name__ == "__main__":
    unittest.main()
