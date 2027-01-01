"""Unit tests for the host-config surgery behind `ncc ai voice enable|disable|set-gateway`.

Pure functions are tested directly; ``write_config`` is exercised against a writable
temp file (the direct-write branch — no sudo), so the suite never touches /etc/nixos.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3] / "nixos/modules/specialized/ncc-assistant"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import hostconfig as hc  # noqa: E402

# A realistically formatted monolith: the module block is line-anchored, exactly
# like /etc/nixos/systemConfig.nix. `ncc-assistant` has no voice block yet.
MONOLITH = """{
  core = { base = { }; };
  modules = {
    specialized = {
      "ncc-assistant" = {
        allowRebuild = true;
        enable = true;
        endpoint = "https://ai.example.com";
      };
      nixify = {
        enable = false;
      };
    };
  };
}
"""


class FindModuleBlockTests(unittest.TestCase):
    def test_finds_line_anchored_block(self):
        ls, open_idx, close_idx, indent = hc.find_module_block(MONOLITH, "ncc-assistant")
        self.assertEqual(indent, "      ")
        self.assertEqual(MONOLITH[open_idx], "{")
        self.assertEqual(MONOLITH[close_idx], "}")

    def test_missing_module_raises(self):
        with self.assertRaises(ValueError):
            hc.find_module_block(MONOLITH, "does-not-exist")

    def test_close_brace_is_module_own(self):
        # the matched close brace must be the ncc-assistant one, not nixify's
        _ls, _o, close_idx, _ind = hc.find_module_block(MONOLITH, "ncc-assistant")
        tail = MONOLITH[close_idx:]
        self.assertIn("nixify", tail)  # nixify comes after ncc-assistant closes


class MatchBraceTests(unittest.TestCase):
    def test_brace_inside_double_string(self):
        text = 'x = { a = "}{ not a close"; };'
        open_idx = text.index("{")
        close = hc.match_brace(text, open_idx)
        self.assertEqual(text[close], "}")
        self.assertEqual(text[close + 1], ";")

    def test_brace_inside_comment(self):
        text = "x = { # a } comment\n};\n"
        close = hc.match_brace(text, text.index("{"))
        self.assertEqual(text[close], "}")

    def test_interpolation_with_brace(self):
        text = 'x = { a = "${ { nested }.nested }"; };'
        close = hc.match_brace(text, text.index("{"))
        self.assertEqual(text[close], "}")

    def test_escaped_quote_in_string(self):
        text = 'x = { a = "say \\"hi\\" {"; };'
        close = hc.match_brace(text, text.index("{"))
        self.assertEqual(text[close], "}")


class RenderVoiceBlockTests(unittest.TestCase):
    def test_scalars_and_nesting(self):
        block = hc.render_voice_block(
            {
                "enable": True,
                "endpoint": "https://ai.example.com",
                "missing": None,
                "wakeWord": {"engine": "openwakeword", "sensitivity": 0.5},
                "extraPackages": [],
            },
            "        ",
        )
        self.assertIn("        voice = {", block)
        self.assertIn("          enable = true;", block)
        self.assertIn('          endpoint = "https://ai.example.com";', block)
        self.assertIn("          missing = null;", block)
        self.assertIn("          wakeWord = {", block)
        self.assertIn("            engine = \"openwakeword\";", block)
        self.assertIn("          extraPackages = [  ];", block)
        self.assertTrue(block.endswith("        };"))

    def test_string_escaping(self):
        block = hc.render_voice_block({"endpoint": 'a"b\\c'}, "  ")
        self.assertIn(r'endpoint = "a\"b\\c";', block)


class SetVoiceBlockTests(unittest.TestCase):
    def test_insert_when_absent(self):
        block = hc.render_voice_block({"enable": True}, "        ")
        new = hc.set_voice_block(MONOLITH, "ncc-assistant", block)
        self.assertIn("voice = {", new)
        self.assertIn("enable = true;", new)
        # nixify block untouched, still present and after
        self.assertLess(new.index("voice = {"), new.index("nixify"))
        # module closing brace still there
        self.assertIn("};\n      nixify", new.replace("        };\n", "};\n      "))

    def test_replace_when_present(self):
        with_block = hc.set_voice_block(
            MONOLITH, "ncc-assistant", hc.render_voice_block({"enable": True}, "        ")
        )
        replaced = hc.set_voice_block(
            with_block, "ncc-assistant", hc.render_voice_block({"enable": False}, "        ")
        )
        self.assertIn("enable = false;", replaced)
        # exactly one voice block
        self.assertEqual(replaced.count("voice = {"), 1)

    def test_missing_module_raises(self):
        with self.assertRaises(ValueError):
            hc.set_voice_block(MONOLITH, "nope", "voice = { };")


class SetVoiceFieldTests(unittest.TestCase):
    def _with_voice(self):
        return hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block(
                {"enable": True, "endpoint": "https://old.example.com"}, "        "
            ),
        )

    def test_replace_existing_field(self):
        new, created = hc.set_voice_field(
            self._with_voice(), "ncc-assistant", "endpoint", '"https://new.example.com"'
        )
        self.assertFalse(created)
        self.assertIn('endpoint = "https://new.example.com";', new)
        self.assertNotIn("old.example.com", new)

    def test_insert_missing_field(self):
        text = hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block({"enable": True}, "        "),
        )
        new, created = hc.set_voice_field(text, "ncc-assistant", "endpoint", '"https://x.example.com"')
        self.assertTrue(created)
        self.assertIn('endpoint = "https://x.example.com";', new)

    def test_no_voice_block_raises(self):
        with self.assertRaises(ValueError):
            hc.set_voice_field(MONOLITH, "ncc-assistant", "endpoint", '"https://x"')

    def test_does_not_touch_module_level_endpoint(self):
        # the module block has its own top-level `endpoint`; voice patching must
        # not rewrite it
        new, _ = hc.set_voice_field(
            self._with_voice(), "ncc-assistant", "endpoint", '"https://new.example.com"'
        )
        self.assertIn('endpoint = "https://ai.example.com";', new)  # module level kept
        self.assertIn('endpoint = "https://new.example.com";', new)  # voice level set


class SetVoiceSubfieldTests(unittest.TestCase):
    def _with_wake(self):
        # voice block with a wakeWord sub-block plus siblings that must survive
        return hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block(
                {
                    "enable": True,
                    "endpoint": "https://ai.example.com",
                    "wakeWord": {"engine": "openwakeword", "model": "hey_jarvis"},
                    "tts": {"model": "de_DE-kerstin-low", "voice": "de_DE-kerstin-low"},
                },
                "        ",
            ),
        )

    def test_replace_existing_nested_field(self):
        new, created = hc.set_voice_subfield(
            self._with_wake(), "ncc-assistant", "wakeWord", "model", '"alexa"'
        )
        self.assertFalse(created)
        self.assertIn('model = "alexa";', new)
        self.assertNotIn("hey_jarvis", new)
        # engine is a sibling inside the same sub-block — preserved
        self.assertIn('engine = "openwakeword";', new)

    def test_other_subblocks_and_siblings_untouched(self):
        new, _ = hc.set_voice_subfield(
            self._with_wake(), "ncc-assistant", "wakeWord", "model", '"alexa"'
        )
        self.assertIn('endpoint = "https://ai.example.com";', new)  # voice.endpoint
        self.assertIn('model = "de_DE-kerstin-low";', new)  # tts.model untouched
        self.assertIn('voice = "de_DE-kerstin-low";', new)  # tts.voice untouched

    def test_replace_keeps_subblock_indentation(self):
        # Regressionszeuge: der Ersetzungs-Pfad berechnete die Einrückung
        # aus ``m.start()`` — das steht wegen des ``^``-Ankers auf
        # Zeilenanfang, der Slice lieferte immer "" → ersetzte Zeilen
        # verloren ihre Einrückung ("  enable = true;" in Spalte 2).
        new, _ = hc.set_voice_subfield(
            self._with_wake(), "ncc-assistant", "wakeWord", "model", '"alexa"'
        )
        wake_line = next(
            ln for ln in new.splitlines() if 'model = "alexa";' in ln
        )
        engine_line = next(
            ln for ln in new.splitlines() if 'engine = "openwakeword";' in ln
        )
        # Die ersetzte Zeile behält die Einrückung ihrer Block-Geschwister.
        self.assertEqual(
            len(wake_line) - len(wake_line.lstrip()),
            len(engine_line) - len(engine_line.lstrip()),
        )

    def test_insert_missing_field_into_existing_subblock(self):
        text = hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block(
                {"enable": True, "wakeWord": {"engine": "ptt"}}, "        "
            ),
        )
        new, created = hc.set_voice_subfield(
            text, "ncc-assistant", "wakeWord", "model", '"hey_jarvis"'
        )
        self.assertTrue(created)
        self.assertIn('model = "hey_jarvis";', new)
        self.assertIn('engine = "ptt";', new)

    def test_create_missing_subblock(self):
        text = hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block({"enable": True}, "        "),
        )
        new, created = hc.set_voice_subfield(
            text, "ncc-assistant", "wakeWord", "model", '"hey_jarvis"'
        )
        self.assertTrue(created)
        self.assertIn("wakeWord = {", new)
        self.assertIn('model = "hey_jarvis";', new)
        self.assertIn("enable = true;", new)  # untouched

    def test_no_voice_block_raises(self):
        with self.assertRaises(ValueError):
            hc.set_voice_subfield(MONOLITH, "ncc-assistant", "wakeWord", "model", '"x"')

    def test_does_not_touch_module_level_endpoint(self):
        new, _ = hc.set_voice_subfield(
            self._with_wake(), "ncc-assistant", "wakeWord", "model", '"alexa"'
        )
        # the module block's own top-level endpoint stays; only wakeWord.model changed
        self.assertEqual(new.count('endpoint = "https://ai.example.com";'), 2)


class DisableVoiceBlockTests(unittest.TestCase):
    def test_sets_enable_false(self):
        with_block = hc.set_voice_block(
            MONOLITH,
            "ncc-assistant",
            hc.render_voice_block({"enable": True}, "        "),
        )
        new, note = hc.disable_voice_block(with_block, "ncc-assistant")
        self.assertIn("enable = false;", new)
        self.assertEqual(note, "voice.enable = false")

    def test_no_block_is_noop(self):
        new, note = hc.disable_voice_block(MONOLITH, "ncc-assistant")
        self.assertEqual(new, MONOLITH)
        self.assertIn("no voice block", note)


class WriteConfigTests(unittest.TestCase):
    def test_backup_and_write_writable_path(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "systemConfig.nix"
            p.write_text("original", encoding="utf-8")
            backup = hc.write_config("new text", str(p))
            self.assertEqual(p.read_text(encoding="utf-8"), "new text")
            self.assertTrue(Path(backup).is_file())
            self.assertEqual(Path(backup).read_text(encoding="utf-8"), "original")
            self.assertIn("voice-cmd", backup)


if __name__ == "__main__":
    unittest.main()