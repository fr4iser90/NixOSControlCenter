#!/usr/bin/env python3
"""Swappable harness: resolve + qwen stream mapping (no network)."""

from __future__ import annotations

import ast
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / "nixos/modules/specialized/ncc-assistant"
sys.path.insert(0, str(ROOT))

from harness import qwen as qwen_mod  # noqa: E402
from harness.qwen import (  # noqa: E402
    TOOL_ECHO_MARKERS,
    QwenHarness,
    map_qwen_line,
    tool_echo_in_text,
    tool_echo_notice,
)
from harness.resolve import (  # noqa: E402
    CODING_TAGS,
    looks_like_coding_goal,
    resolve_harness_name,
)
from harness.types import HarnessInfo  # noqa: E402


class HarnessResolveTests(unittest.TestCase):
    def test_force_wins(self) -> None:
        self.assertEqual(
            resolve_harness_name(force="dsh", template_harness="qwen", tags=["git"]),
            "dsh",
        )

    def test_template_harness(self) -> None:
        self.assertEqual(
            resolve_harness_name(template_harness="qwen", tags=[]),
            "qwen",
        )

    def test_coding_tags_use_coding_harness(self) -> None:
        with patch.dict(
            os.environ,
            {"NCC_ASSISTANT_CODING_HARNESS": "dsh", "NCC_ASSISTANT_HARNESS": "native"},
            clear=False,
        ):
            self.assertEqual(resolve_harness_name(tags=["git"]), "dsh")

    def test_looks_like_coding_goal(self) -> None:
        self.assertTrue(looks_like_coding_goal("Please review this pull request"))
        self.assertFalse(looks_like_coding_goal("What is disk usage?"))

    def test_coding_tags_nonempty(self) -> None:
        self.assertIn("git", CODING_TAGS)


class QwenMapTests(unittest.TestCase):
    def test_thinking_delta(self) -> None:
        evs = map_qwen_line(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "thinking_delta", "thinking": "hmm"},
                },
            }
        )
        self.assertEqual(evs[0]["kind"], "thinking_delta")
        self.assertIn("hmm", evs[0]["text"])

    def test_assistant_text(self) -> None:
        evs = map_qwen_line(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "hi"}]},
            }
        )
        kinds = [e["kind"] for e in evs]
        self.assertIn("assistant_delta", kinds)


# Shape captured from a real scheduled run: the model wrote its call into the
# reply text, so the harness got no structured tool_use and Companion painted
# markup instead of a tool card. Built from the production markers so the guard
# and the fixture can never drift apart.
TOOL_FN = "<" + "function=run_shell_command>"
TOOL_PARAM = (
    "<"
    + 'parameter name="command"'
    + ">date '+%A'"
    + "<"
    + "/parameter"
    + ">"
)
ECHO_TEXT = (
    TOOL_ECHO_MARKERS[0] + "\n" + TOOL_FN + "\n" + TOOL_PARAM + "\n" + TOOL_ECHO_MARKERS[1] + "\n"
) * 2


class _FakeProc:
    def __init__(self, lines: list[str]) -> None:
        self.stdout = iter(lines)
        self.stderr = io.StringIO("")

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return 0

    def terminate(self) -> None:
        return None

    def kill(self) -> None:
        return None


def _drive_qwen(objs: list[dict]) -> list[dict]:
    """Feed canned stream-json objects through ``QwenHarness.send`` (no binary)."""
    lines = [json.dumps(obj) + "\n" for obj in objs]
    info = HarnessInfo(name="qwen", label="Qwen Code", available=True, detail="test")
    with (
        patch.object(QwenHarness, "probe", lambda self: info),
        patch(
            "harness.mcp_inject.ensure_qwen_ncc_mcp",
            lambda: {"status": "unchanged", "detail": ""},
        ),
        patch.object(qwen_mod.subprocess, "Popen", lambda *a, **kw: _FakeProc(lines)),
    ):
        return list(QwenHarness().send("goal"))


class QwenToolEchoGuardTests(unittest.TestCase):
    def test_helper_flags_only_tool_syntax(self) -> None:
        self.assertTrue(tool_echo_in_text(ECHO_TEXT))
        self.assertFalse(tool_echo_in_text("AGENTS.md needs the schedule section."))

    def test_notice_names_count_and_intent(self) -> None:
        notice = tool_echo_notice(ECHO_TEXT)
        self.assertIn("2 tool calls echoed as text", notice)
        self.assertIn("nothing was executed", notice)
        self.assertIn("run_shell_command", notice)

    def test_echoed_calls_never_reach_the_reply(self) -> None:
        events = _drive_qwen(
            [
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": ECHO_TEXT}]},
                },
                {"type": "result", "result": ECHO_TEXT},
            ]
        )
        kinds = [e["kind"] for e in events]
        self.assertNotIn("assistant_delta", kinds)
        self.assertNotIn("assistant", kinds)
        self.assertEqual(kinds.count("protocol_error"), 1)
        guard = events[kinds.index("protocol_error")]
        self.assertTrue(guard["drop_live_reply"])
        self.assertIn("nothing was executed", guard["text"])
        self.assertEqual(kinds[-1], "done")

    def test_plain_reply_is_delivered_exactly_once(self) -> None:
        events = _drive_qwen(
            [
                {"type": "system", "subtype": "init"},
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "All done."}]},
                },
                {"type": "result", "result": "All done."},
            ]
        )
        finals = [e for e in events if e["kind"] == "assistant"]
        self.assertEqual([f["text"] for f in finals], ["All done."])
        self.assertNotIn("protocol_error", [e["kind"] for e in events])

    def test_structured_tool_round_is_untouched(self) -> None:
        events = _drive_qwen(
            [
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "tool_use", "name": "read_file", "input": {"p": "x"}}
                        ]
                    },
                },
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {"type": "tool_result", "tool_use_id": "t1", "content": "42 lines"}
                        ]
                    },
                },
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "42 lines."}]},
                },
                {"type": "result", "result": "42 lines."},
            ]
        )
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds.count("tool"), 1)
        self.assertEqual(kinds.count("tool_result"), 1)
        self.assertEqual(kinds.count("assistant"), 1)
        self.assertNotIn("protocol_error", kinds)


class QwenInvocationTests(unittest.TestCase):
    """What send() assembles for the qwen binary: the approval flag and the
    voice reply directive (language + TTS brevity) — both env-driven, both
    daemon-scoped in production (voice.agent.approvalMode / .responseLanguage /
    .model).
    """

    def _capture(self, env: dict) -> tuple[list, str]:
        info = HarnessInfo(name="qwen", label="Qwen Code", available=True, detail="test")
        captured: dict = {}

        def _popen(cmd, *a, **kw):
            captured["cmd"] = cmd
            captured["prompt"] = cmd[cmd.index("-p") + 1]
            return _FakeProc([json.dumps({"type": "result", "result": "ok"}) + "\n"])

        # "" means "unset" for every env reader in qwen.py
        base = {
            "NCC_VOICE_AGENT_RESPONSE_LANGUAGE": "",
            "NCC_ASSISTANT_QWEN_APPROVAL_MODE": "",
            "NCC_VOICE_AGENT_MODEL": "",
        }
        base.update(env)
        with (
            patch.object(QwenHarness, "probe", lambda self: info),
            patch(
                "harness.mcp_inject.ensure_qwen_ncc_mcp",
                lambda: {"status": "unchanged", "detail": ""},
            ),
            patch.object(qwen_mod.subprocess, "Popen", _popen),
            patch.dict(os.environ, base, clear=False),
        ):
            list(QwenHarness().send("goal"))
        return captured["cmd"], captured["prompt"]

    def test_approval_mode_flag_only_when_env_set(self) -> None:
        cmd, _ = self._capture({"NCC_ASSISTANT_QWEN_APPROVAL_MODE": "yolo"})
        self.assertIn("--approval-mode", cmd)
        self.assertEqual(cmd[cmd.index("--approval-mode") + 1], "yolo")
        cmd, _ = self._capture({})
        self.assertNotIn("--approval-mode", cmd)

    def test_response_language_adds_directive_and_keeps_task_verbatim(self) -> None:
        _, prompt = self._capture({"NCC_VOICE_AGENT_RESPONSE_LANGUAGE": "de"})
        self.assertIn("respond ONLY in 'de'", prompt)
        self.assertIn("read aloud via TTS", prompt)
        # The directive is prompt chrome — the task itself still arrives verbatim
        # (owner witness: no rule engine between transcript and harness).
        self.assertTrue(prompt.endswith("Current task:\ngoal"))

    def test_no_response_language_no_directive(self) -> None:
        _, prompt = self._capture({})
        self.assertNotIn("Voice turn:", prompt)
        self.assertNotIn("read aloud via TTS", prompt)

    def test_voice_model_flag_only_when_env_set(self) -> None:
        cmd, _ = self._capture({"NCC_VOICE_AGENT_MODEL": "voice"})
        self.assertIn("-m", cmd)
        self.assertEqual(cmd[cmd.index("-m") + 1], "voice")
        cmd, _ = self._capture({})
        self.assertNotIn("-m", cmd)


class _TerminateSpyProc:
    """stdout feed + terminate()/wait() spy for the post-result teardown tests."""

    def __init__(self, lines: list[str]) -> None:
        self.stdout = iter(lines)
        self.stderr = io.StringIO("")
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return -15


class QwenTeardownTests(unittest.TestCase):
    """Regression (measured 2026-12-23): qwen delivered its result and then hung
    in teardown — stdout never closed, epoll spin for 460+ s. The voice daemon
    blocked on that read, so every later wake word was swallowed. send() must
    end the turn at the result event and terminate the process instead of
    waiting for a natural exit."""

    def _drive(self, proc: _TerminateSpyProc) -> list[dict]:
        info = HarnessInfo(name="qwen", label="Qwen Code", available=True, detail="test")
        with (
            patch.object(QwenHarness, "probe", lambda self: info),
            patch(
                "harness.mcp_inject.ensure_qwen_ncc_mcp",
                lambda: {"status": "unchanged", "detail": ""},
            ),
            patch.object(qwen_mod.subprocess, "Popen", lambda *a, **kw: proc),
        ):
            return list(QwenHarness().send("goal"))

    def test_result_event_ends_stream_and_terminates_process(self) -> None:
        lines = [
            json.dumps({"type": "system", "subtype": "init"}),
            json.dumps(
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fertig."}]}}
            ),
            json.dumps({"type": "result", "result": "Fertig."}),
            json.dumps(
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "MUST-NOT-APPEAR"}]}}
            ),
        ]
        proc = _TerminateSpyProc(lines)
        events = self._drive(proc)
        self.assertTrue(proc.terminated, "process must be terminated after the result event")
        self.assertEqual(events[-1]["kind"], "done")
        kinds = [e["kind"] for e in events]
        self.assertIn("assistant", kinds)
        texts = [str(e.get("text") or "") for e in events]
        self.assertTrue(any("Fertig." in t for t in texts))
        self.assertFalse(
            any("MUST-NOT-APPEAR" in t for t in texts),
            "events after the result must not be consumed",
        )

    def test_stream_without_result_keeps_wait_for_exit(self) -> None:
        # plain-text fallback (no stream-json result) must keep the old
        # wait-for-exit behaviour — no early terminate
        proc = _TerminateSpyProc(["Fertig.\n"])
        events = self._drive(proc)
        self.assertFalse(proc.terminated, "no result event → no early terminate")
        self.assertEqual(events[-1]["kind"], "done")


class HarnessModuleAstTests(unittest.TestCase):
    def test_package_exports(self) -> None:
        path = ROOT / "harness" / "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        text = path.read_text(encoding="utf-8")
        self.assertIn("get_harness", text)
        self.assertIn("resolve_harness_name", text)
        self.assertIn("looks_like_coding_goal", text)
        self.assertTrue(any(isinstance(n, ast.ImportFrom) for n in tree.body))
        # Regression: cli/companion import from package root, not resolve.py
        from harness import looks_like_coding_goal as exported  # noqa: PLC0415

        self.assertTrue(callable(exported))


if __name__ == "__main__":
    unittest.main()
