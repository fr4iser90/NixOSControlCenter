"""Unit tests for voice-control config resolution (env chain, actions JSON)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "nixos/modules/specialized/voice-control"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice.config import (  # noqa: E402
    VoiceConfig,
    load_actions,
    mask_key,
    normalize_endpoint,
)


class EndpointTests(unittest.TestCase):
    def test_host_only_gets_v1(self):
        self.assertEqual(
            normalize_endpoint("https://ai.fr4iser.com"), "https://ai.fr4iser.com/v1"
        )

    def test_v1_untouched(self):
        self.assertEqual(
            normalize_endpoint("https://ai.fr4iser.com/v1"),
            "https://ai.fr4iser.com/v1",
        )

    def test_trailing_slash(self):
        self.assertEqual(
            normalize_endpoint("http://localhost:11434/"), "http://localhost:11434/v1"
        )

    def test_subpath_kept(self):
        self.assertEqual(
            normalize_endpoint("https://example.com/gateway"),
            "https://example.com/gateway",
        )


class MaskTests(unittest.TestCase):
    def test_long_key_masked(self):
        self.assertEqual(mask_key("gw_YX5D1234567890fmp4"), "gw_YX5…fmp4")

    def test_short_key(self):
        self.assertEqual(mask_key("abc"), "…")

    def test_none(self):
        self.assertEqual(mask_key(None), "(kein Key gesetzt)")


class FromEnvTests(unittest.TestCase):
    def test_defaults(self):
        cfg = VoiceConfig.from_env({})
        self.assertEqual(cfg.endpoint, "http://localhost:11434/v1")
        self.assertEqual(cfg.language, "de")
        self.assertEqual(cfg.wake_word_engine, "ptt")
        self.assertEqual(cfg.stt_url, "http://localhost:11434/v1/audio/transcriptions")
        self.assertEqual(cfg.tts_url, "http://localhost:11434/v1/audio/speech")
        self.assertEqual(cfg.actions, [])

    def test_key_chain_priority(self):
        cfg = VoiceConfig.from_env(
            {
                "NCC_VOICE_API_KEY": "voice-key",
                "NCC_ASSISTANT_API_KEY": "assistant-key",
                "OPENAI_API_KEY": "openai-key",
            }
        )
        self.assertEqual(cfg.api_key, "voice-key")

    def test_key_chain_assistant_fallback(self):
        cfg = VoiceConfig.from_env(
            {"NCC_ASSISTANT_API_KEY": "assistant-key", "OPENAI_API_KEY": "openai-key"}
        )
        self.assertEqual(cfg.api_key, "assistant-key")

    def test_key_chain_openai_fallback(self):
        cfg = VoiceConfig.from_env({"OPENAI_API_KEY": "openai-key"})
        self.assertEqual(cfg.api_key, "openai-key")

    def test_key_file_fallback(self):
        with tempfile.NamedTemporaryFile("w", suffix=".key", delete=False) as handle:
            handle.write("file-key\n")
            path = handle.name
        try:
            cfg = VoiceConfig.from_env({"NCC_ASSISTANT_API_KEY_FILE": path})
            self.assertEqual(cfg.api_key, "file-key")
        finally:
            os.unlink(path)

    def test_auth_headers_bearer_default(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_API_KEY": "k"})
        self.assertEqual(cfg.auth_headers(), {"Authorization": "Bearer k"})

    def test_auth_headers_custom(self):
        cfg = VoiceConfig.from_env(
            {"NCC_VOICE_API_KEY": "k", "NCC_VOICE_API_HEADER_NAME": "X-API-KEY"}
        )
        self.assertEqual(cfg.auth_headers(), {"X-API-KEY": "k"})

    def test_auth_headers_no_key(self):
        cfg = VoiceConfig.from_env({})
        self.assertEqual(cfg.auth_headers(), {})

    def test_invalid_engine_rejected(self):
        with self.assertRaises(ValueError):
            VoiceConfig.from_env({"NCC_VOICE_WAKEWORD_ENGINE": "magic"})

    def test_header_falls_back_to_assistant(self):
        cfg = VoiceConfig.from_env({"NCC_ASSISTANT_API_HEADER_NAME": "X-Gateway-Key"})
        self.assertEqual(cfg.api_header_name, "X-Gateway-Key")


class ActionsFileTests(unittest.TestCase):
    def _write(self, payload) -> str:
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False
        )
        if isinstance(payload, str):
            handle.write(payload)
        else:
            json.dump(payload, handle)
        handle.close()
        return handle.name

    def test_load_valid(self):
        path = self._write(
            [{"name": "wow", "phrases": ["wow"], "argv": ["steam", "x"], "description": ""}]
        )
        try:
            actions = load_actions(path)
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0].name, "wow")
            self.assertEqual(actions[0].argv, ["steam", "x"])
        finally:
            os.unlink(path)

    def test_missing_file_is_empty(self):
        self.assertEqual(load_actions("/nonexistent/ncc-voice-actions.json"), [])

    def test_invalid_json_rejected(self):
        path = self._write("{not json")
        try:
            with self.assertRaises(ValueError):
                load_actions(path)
        finally:
            os.unlink(path)

    def test_non_list_rejected(self):
        path = self._write({"name": "wow"})
        try:
            with self.assertRaises(ValueError):
                load_actions(path)
        finally:
            os.unlink(path)

    def test_incomplete_action_rejected(self):
        path = self._write([{"name": "x", "phrases": [], "argv": ["y"]}])
        try:
            with self.assertRaises(ValueError):
                load_actions(path)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()