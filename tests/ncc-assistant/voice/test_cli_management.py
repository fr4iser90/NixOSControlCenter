"""Unit tests for the `ncc ai voice enable|disable|set-gateway` management commands.

Side effects are neutralised: the host config is a writable temp file (so
``write_config`` takes the direct-write branch, no sudo) and the rebuild /
service helpers are replaced by call-recording stubs. Nothing here rebuilds a
system, talks to systemd, or touches /etc/nixos.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3] / "nixos/modules/specialized/ncc-assistant"
)
sys.path.insert(0, str(MODULE_ROOT))

from voice import cli  # noqa: E402

MONOLITH = """{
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


class ManagementTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.host = str(Path(self._tmp.name) / "systemConfig.nix")
        Path(self.host).write_text(MONOLITH, encoding="utf-8")
        self._saved_env = os.environ.get("NCC_VOICE_HOST_CONFIG")
        os.environ["NCC_VOICE_HOST_CONFIG"] = self.host
        # neutralise side effects
        self.calls: list[str] = []
        self._orig = (cli._run_rebuild, cli._start_voice_service, cli._stop_voice_service)
        cli._run_rebuild = lambda: (self.calls.append("rebuild"), 0)[1]
        cli._start_voice_service = lambda: self.calls.append("svc-start")
        cli._stop_voice_service = lambda: self.calls.append("svc-stop")

    def tearDown(self):
        cli._run_rebuild, cli._start_voice_service, cli._stop_voice_service = self._orig
        if self._saved_env is None:
            os.environ.pop("NCC_VOICE_HOST_CONFIG", None)
        else:
            os.environ["NCC_VOICE_HOST_CONFIG"] = self._saved_env
        self._tmp.cleanup()

    def read(self):
        return Path(self.host).read_text(encoding="utf-8")


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.p = cli.build_parser()

    def test_enable_flags(self):
        a = self.p.parse_args(
            [
                "enable",
                "--endpoint", "https://ai.example.com",
                "--engine", "openwakeword",
                "--wake-word-model", "hey_jarvis",
                "--harness", "qwen",
                "--tts-model", "de_DE-kerstin-low",
                "--tts-voice", "de_DE-kerstin-low",
                "--api-key-file", "/home/x/.config/ncc/voice-api-key",
                "--api-header-name", "X-API-KEY",
            ]
        )
        self.assertEqual(a.command, "enable")
        self.assertEqual(a.engine, "openwakeword")
        self.assertEqual(a.harness, "qwen")
        self.assertEqual(a.tts_model, "de_DE-kerstin-low")

    def test_enable_minimal(self):
        a = self.p.parse_args(["enable"])
        self.assertTrue(a.command == "enable")
        self.assertIsNone(a.endpoint)
        self.assertIsNone(a.engine)

    def test_set_gateway_url_and_reset(self):
        self.assertEqual(self.p.parse_args(["set-gateway", "https://x.example.com"]).url,
                         "https://x.example.com")
        self.assertTrue(self.p.parse_args(["set-gateway", "--reset"]).reset)

    def test_set_wake_word(self):
        a = self.p.parse_args(["set-wake-word", "alexa"])
        self.assertEqual(a.command, "set-wake-word")
        self.assertEqual(a.model, "alexa")
        # model is optional so a bare invocation can report the usage error
        self.assertIsNone(self.p.parse_args(["set-wake-word"]).model)

    def test_set_tts(self):
        a = self.p.parse_args(["set-tts", "de_DE-thorsten-high"])
        self.assertEqual(a.command, "set-tts")
        self.assertEqual(a.model, "de_DE-thorsten-high")
        self.assertIsNone(a.voice)
        # voice is optional (defaults to model); model optional for the usage error
        self.assertIsNone(self.p.parse_args(["set-tts", "x"]).voice)
        self.assertIsNone(self.p.parse_args(["set-tts"]).model)

    def test_set_model(self):
        a = self.p.parse_args(["set-model", "voice"])
        self.assertEqual(a.command, "set-model")
        self.assertEqual(a.model, "voice")
        # model is optional so a bare invocation can report the usage error
        self.assertIsNone(self.p.parse_args(["set-model"]).model)

    def test_set_busy(self):
        a = self.p.parse_args(["set-busy", "feedback"])
        self.assertEqual(a.command, "set-busy")
        self.assertEqual(a.policy, "feedback")
        # policy is optional so a bare invocation can report the usage error
        self.assertIsNone(self.p.parse_args(["set-busy"]).policy)
        # argparse rejects anything outside queue | feedback | drop
        with self.assertRaises(SystemExit):
            self.p.parse_args(["set-busy", "retry-later"])

    def test_set_reply(self):
        a = self.p.parse_args(["set-reply", "notification"])
        self.assertEqual(a.command, "set-reply")
        self.assertEqual(a.channel, "notification")
        # channel is optional so a bare invocation can report the usage error
        self.assertIsNone(self.p.parse_args(["set-reply"]).channel)
        # argparse rejects anything outside tts | notification
        with self.assertRaises(SystemExit):
            self.p.parse_args(["set-reply", "email"])

    def test_disable(self):
        self.assertEqual(self.p.parse_args(["disable"]).command, "disable")

    def test_runtime_commands_still_parse(self):
        self.assertEqual(self.p.parse_args(["status"]).command, "status")
        self.assertEqual(self.p.parse_args(["say", "hi", "there"]).text, ["hi", "there"])


class EnableCommandTests(ManagementTestCase):
    def test_enable_writes_block_and_activates(self):
        args = cli.build_parser().parse_args(
            ["enable", "--endpoint", "https://ai.example.com",
             "--engine", "openwakeword", "--harness", "qwen"]
        )
        rc = cli.cmd_enable(args)
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn("voice = {", text)
        self.assertIn("enable = true;", text)
        self.assertIn('endpoint = "https://ai.example.com";', text)
        self.assertIn("engine = \"openwakeword\";", text)
        self.assertIn('harness = "qwen";', text)
        # nixify untouched
        self.assertIn("nixify", text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_enable_backup_created(self):
        args = cli.build_parser().parse_args(["enable"])
        cli.cmd_enable(args)
        backups = list(Path(self.host).parent.glob("*.bak-*-voice-cmd"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), MONOLITH)

    def test_enable_missing_module_raises_clean(self):
        Path(self.host).write_text("{ modules = { specialized = { }; }; }", encoding="utf-8")
        args = cli.build_parser().parse_args(["enable"])
        self.assertEqual(cli.cmd_enable(args), 1)

    def test_enable_rebuild_failure_propagates(self):
        cli._run_rebuild = lambda: 7
        args = cli.build_parser().parse_args(["enable"])
        self.assertEqual(cli.cmd_enable(args), 7)
        # config was still written even though the rebuild failed
        self.assertIn("voice = {", self.read())


class SetGatewayCommandTests(ManagementTestCase):
    def test_set_gateway_updates_endpoint(self):
        # voice block must exist first
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        self.calls.clear()
        rc = cli.cmd_set_gateway(cli.build_parser().parse_args(
            ["set-gateway", "https://gw.example.com"]))
        self.assertEqual(rc, 0)
        self.assertIn('endpoint = "https://gw.example.com";', self.read())
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_gateway_reset(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable", "--endpoint", "https://a.example.com"]))
        rc = cli.cmd_set_gateway(cli.build_parser().parse_args(["set-gateway", "--reset"]))
        self.assertEqual(rc, 0)
        self.assertIn("endpoint = null;", self.read())

    def test_set_gateway_without_voice_block_fails(self):
        rc = cli.cmd_set_gateway(cli.build_parser().parse_args(
            ["set-gateway", "https://x.example.com"]))
        self.assertEqual(rc, 1)

    def test_set_gateway_needs_url_or_reset(self):
        rc = cli.cmd_set_gateway(cli.build_parser().parse_args(["set-gateway"]))
        self.assertEqual(rc, 2)


class SetWakeWordCommandTests(ManagementTestCase):
    def test_set_wake_word_updates_model_only(self):
        # enable first so the voice block + wakeWord sub-block exist
        cli.cmd_enable(cli.build_parser().parse_args(
            ["enable", "--engine", "openwakeword", "--wake-word-model", "hey_jarvis",
             "--endpoint", "https://ai.example.com"]))
        self.calls.clear()
        rc = cli.cmd_set_wake_word(cli.build_parser().parse_args(["set-wake-word", "alexa"]))
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn('model = "alexa";', text)
        self.assertNotIn("hey_jarvis", text)
        # siblings inside and outside the wakeWord sub-block are preserved
        self.assertIn('engine = "openwakeword";', text)
        self.assertIn('endpoint = "https://ai.example.com";', text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_wake_word_needs_model(self):
        rc = cli.cmd_set_wake_word(cli.build_parser().parse_args(["set-wake-word"]))
        self.assertEqual(rc, 2)

    def test_set_wake_word_without_voice_block_fails(self):
        # MONOLITH has no voice block yet → set_voice_subfield raises → rc 1
        rc = cli.cmd_set_wake_word(cli.build_parser().parse_args(["set-wake-word", "alexa"]))
        self.assertEqual(rc, 1)


class SetTtsCommandTests(ManagementTestCase):
    def test_set_tts_updates_model_and_voice(self):
        # enable first so the voice block + tts sub-block exist
        cli.cmd_enable(cli.build_parser().parse_args(
            ["enable", "--endpoint", "https://ai.example.com",
             "--tts-model", "de_DE-kerstin-low", "--tts-voice", "de_DE-kerstin-low"]))
        self.calls.clear()
        rc = cli.cmd_set_tts(cli.build_parser().parse_args(["set-tts", "de_DE-thorsten-high"]))
        self.assertEqual(rc, 0)
        text = self.read()
        # voice defaults to model (piper gateways use the voice name as model ID)
        self.assertIn('model = "de_DE-thorsten-high";', text)
        self.assertIn('voice = "de_DE-thorsten-high";', text)
        self.assertNotIn("kerstin", text)
        # siblings outside the tts sub-block are preserved
        self.assertIn('endpoint = "https://ai.example.com";', text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_tts_explicit_voice(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable", "--tts-model", "a-low"]))
        rc = cli.cmd_set_tts(cli.build_parser().parse_args(["set-tts", "b-high", "b-voice"]))
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn('model = "b-high";', text)
        self.assertIn('voice = "b-voice";', text)

    def test_set_tts_needs_model(self):
        rc = cli.cmd_set_tts(cli.build_parser().parse_args(["set-tts"]))
        self.assertEqual(rc, 2)

    def test_set_tts_without_voice_block_fails(self):
        # MONOLITH has no voice block yet → set_voice_subfield raises → rc 1
        rc = cli.cmd_set_tts(cli.build_parser().parse_args(["set-tts", "de_DE-thorsten-high"]))
        self.assertEqual(rc, 1)


class SetModelCommandTests(ManagementTestCase):
    def test_set_model_updates_agent_model(self):
        # enable first so the voice block exists; --harness creates the agent sub-block
        cli.cmd_enable(cli.build_parser().parse_args(
            ["enable", "--endpoint", "https://ai.example.com", "--harness", "qwen"]))
        self.calls.clear()
        rc = cli.cmd_set_model(cli.build_parser().parse_args(["set-model", "voice"]))
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn('model = "voice";', text)
        # siblings are preserved
        self.assertIn('harness = "qwen";', text)
        self.assertIn('endpoint = "https://ai.example.com";', text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_model_creates_agent_subblock_when_absent(self):
        # enable without --harness → no agent sub-block; set-model must create it
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        rc = cli.cmd_set_model(cli.build_parser().parse_args(["set-model", "voice"]))
        self.assertEqual(rc, 0)
        self.assertIn('model = "voice";', self.read())

    def test_set_model_needs_model(self):
        rc = cli.cmd_set_model(cli.build_parser().parse_args(["set-model"]))
        self.assertEqual(rc, 2)

    def test_set_model_without_voice_block_fails(self):
        # MONOLITH has no voice block yet → set_voice_subfield raises → rc 1
        rc = cli.cmd_set_model(cli.build_parser().parse_args(["set-model", "voice"]))
        self.assertEqual(rc, 1)


class SetBusyCommandTests(ManagementTestCase):
    def test_set_busy_updates_field_and_keeps_siblings(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        self.calls.clear()
        rc = cli.cmd_set_busy(cli.build_parser().parse_args(["set-busy", "feedback"]))
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn('busyPolicy = "feedback";', text)
        # sibling is preserved
        self.assertIn('endpoint = "https://ai.example.com";', text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_busy_replaces_existing_field(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        cli.cmd_set_busy(cli.build_parser().parse_args(["set-busy", "feedback"]))
        rc = cli.cmd_set_busy(cli.build_parser().parse_args(["set-busy", "drop"]))
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn('busyPolicy = "drop";', text)
        self.assertNotIn("feedback", text)
        self.assertEqual(text.count("busyPolicy"), 1)  # kein Duplikat

    def test_set_busy_needs_policy(self):
        rc = cli.cmd_set_busy(cli.build_parser().parse_args(["set-busy"]))
        self.assertEqual(rc, 2)

    def test_set_busy_without_voice_block_fails(self):
        # MONOLITH has no voice block yet → set_voice_field raises → rc 1
        rc = cli.cmd_set_busy(cli.build_parser().parse_args(["set-busy", "queue"]))
        self.assertEqual(rc, 1)


class SetReplyCommandTests(ManagementTestCase):
    """set-reply patcht voice.tts.enable — der Kanal-Schalter Antwort
    Sprachausgabe ↔ Notification-Fenster (owner 2027-01-01)."""

    @staticmethod
    def _tts_block(text: str) -> str:
        m = re.search(r"tts\s*=\s*\{(.*?)\};", text, re.DOTALL)
        return m.group(1) if m else ""

    def test_set_reply_notification_creates_enable_false(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        self.calls.clear()
        rc = cli.cmd_set_reply(
            cli.build_parser().parse_args(["set-reply", "notification"])
        )
        self.assertEqual(rc, 0)
        text = self.read()
        self.assertIn("enable = false;", self._tts_block(text))
        # voice.enable bleibt true — Kanal-Schalter ist KEIN Disable
        self.assertIn("enable = true;", text)
        self.assertEqual(self.calls, ["rebuild", "svc-start"])

    def test_set_reply_tts_switches_back(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        cli.cmd_set_reply(cli.build_parser().parse_args(["set-reply", "notification"]))
        rc = cli.cmd_set_reply(cli.build_parser().parse_args(["set-reply", "tts"]))
        self.assertEqual(rc, 0)
        text = self.read()
        tts_block = self._tts_block(text)
        self.assertIn("enable = true;", tts_block)
        # Auf den tts-Block begrenzt: das MONOLITH-Fixtur enthält selbst
        # `nixify = { enable = false; };` — ein globales assertNotIn trifft es.
        self.assertNotIn("enable = false;", tts_block)
        self.assertEqual(text.count("tts = {"), 1)  # kein Duplikat

    def test_set_reply_needs_channel(self):
        rc = cli.cmd_set_reply(cli.build_parser().parse_args(["set-reply"]))
        self.assertEqual(rc, 2)

    def test_set_reply_without_voice_block_fails(self):
        # MONOLITH has no voice block yet → set_voice_subfield raises → rc 1
        rc = cli.cmd_set_reply(cli.build_parser().parse_args(["set-reply", "tts"]))
        self.assertEqual(rc, 1)


class DisableCommandTests(ManagementTestCase):
    def test_disable_sets_false_and_stops(self):
        cli.cmd_enable(cli.build_parser().parse_args(["enable"]))
        self.calls.clear()
        rc = cli.cmd_disable(cli.build_parser().parse_args(["disable"]))
        self.assertEqual(rc, 0)
        self.assertIn("enable = false;", self.read())
        self.assertEqual(self.calls, ["svc-stop", "rebuild"])

    def test_disable_without_block_is_noop(self):
        rc = cli.cmd_disable(cli.build_parser().parse_args(["disable"]))
        self.assertEqual(rc, 0)
        self.assertNotIn("voice = {", self.read())
        self.assertEqual(self.calls, [])  # nothing written, no rebuild


if __name__ == "__main__":
    unittest.main()