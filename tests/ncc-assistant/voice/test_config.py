"""Unit tests for voice config resolution (env chain, key fallback, agent harness)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice.config import (  # noqa: E402
    VoiceConfig,
    mask_key,
    normalize_endpoint,
)


class EndpointTests(unittest.TestCase):
    def test_host_only_gets_v1(self):
        self.assertEqual(
            normalize_endpoint("https://ai.example.com"), "https://ai.example.com/v1"
        )

    def test_v1_untouched(self):
        self.assertEqual(
            normalize_endpoint("https://ai.example.com/v1"),
            "https://ai.example.com/v1",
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

    def test_falls_back_to_assistant_endpoint(self):
        cfg = VoiceConfig.from_env({"NCC_ASSISTANT_ENDPOINT": "https://gw.example.com"})
        self.assertEqual(cfg.endpoint, "https://gw.example.com/v1")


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
        self.assertIsNone(cfg.agent_harness)
        self.assertEqual(cfg.stt_url, "http://localhost:11434/v1/audio/transcriptions")
        self.assertEqual(cfg.tts_url, "http://localhost:11434/v1/audio/speech")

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

    def test_agent_harness_env(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_AGENT_HARNESS": "qwen"})
        self.assertEqual(cfg.agent_harness, "qwen")


class ConfirmConfigTests(unittest.TestCase):
    def test_defaults_enabled_send_5s(self):
        cfg = VoiceConfig.from_env({})
        self.assertTrue(cfg.confirm_enabled)
        # Default raised 3 → 5 (owner, 2026-12-23): the 3 s countdown
        # auto-sent around a cancel-click — no margin to read/correct.
        self.assertEqual(cfg.confirm_timeout, 5)
        self.assertEqual(cfg.confirm_on_timeout, "send")

    def test_disable_via_env(self):
        self.assertFalse(
            VoiceConfig.from_env({"NCC_VOICE_CONFIRM_ENABLE": "false"}).confirm_enabled
        )
        self.assertFalse(
            VoiceConfig.from_env({"NCC_VOICE_CONFIRM_ENABLE": "0"}).confirm_enabled
        )

    def test_timeout_and_on_timeout_env(self):
        cfg = VoiceConfig.from_env(
            {
                "NCC_VOICE_CONFIRM_TIMEOUT_SECONDS": "5",
                "NCC_VOICE_CONFIRM_ON_TIMEOUT": "cancel",
            }
        )
        self.assertEqual(cfg.confirm_timeout, 5)
        self.assertEqual(cfg.confirm_on_timeout, "cancel")

    def test_invalid_on_timeout_rejected(self):
        with self.assertRaises(ValueError):
            VoiceConfig.from_env({"NCC_VOICE_CONFIRM_ON_TIMEOUT": "maybe"})


class BusyPolicyTests(unittest.TestCase):
    def test_default_is_queue(self):
        cfg = VoiceConfig.from_env({})
        self.assertEqual(cfg.busy_policy, "queue")

    def test_env_override(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_BUSY_POLICY": "feedback"})
        self.assertEqual(cfg.busy_policy, "feedback")

    def test_case_and_whitespace_normalized(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_BUSY_POLICY": " Queue "})
        self.assertEqual(cfg.busy_policy, "queue")

    def test_invalid_policy_rejected(self):
        with self.assertRaises(ValueError):
            VoiceConfig.from_env({"NCC_VOICE_BUSY_POLICY": "retry-later"})


class TtsEnableTests(unittest.TestCase):
    def test_default_on(self):
        cfg = VoiceConfig.from_env({})
        self.assertTrue(cfg.tts_enable)

    def test_env_false_disables_speech(self):
        # voice.tts.enable = false → Antwort als Notification (owner 2027-01-01)
        cfg = VoiceConfig.from_env({"NCC_VOICE_TTS_ENABLE": "false"})
        self.assertFalse(cfg.tts_enable)

    def test_env_zero_and_no_are_false_too(self):
        for raw in ("0", "no", "FALSE"):
            cfg = VoiceConfig.from_env({"NCC_VOICE_TTS_ENABLE": raw})
            self.assertFalse(cfg.tts_enable, raw)

    def test_env_true_stays_on(self):
        cfg = VoiceConfig.from_env({"NCC_VOICE_TTS_ENABLE": "true"})
        self.assertTrue(cfg.tts_enable)


if __name__ == "__main__":
    unittest.main()