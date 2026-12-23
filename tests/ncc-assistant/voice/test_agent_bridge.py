"""Unit tests for the voice → agent bridge (fake harness/runtime, no network).

The bridge is the only path between the transcript and the assistant agent
runtime: harness routing (``voice.agent.harness``), the event protocol (last
assistant event wins, error events kept beside it) and failure containment (one
bad turn must not kill the daemon). ``core.*``/``harness`` are injected as
fakes via sys.modules — the gate interpreter is stdlib-only, and the bridge
imports them function-locally so the fakes are picked up at call time.

Owner witness (2026-12-23 directive): the transcript reaches the harness
verbatim — there is no intent/rule engine in between, so multi-action commands
like "machen Terminal bitte Sleep 20M und Systemctl suspend danach" are the
agent's job, exactly like ``ncc ai agent run --harness qwen``.
"""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
MODULE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "nixos/modules/specialized/ncc-assistant"
)
if str(MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE_ROOT))

from voice import agent_bridge  # noqa: E402

_FAKE_NAMES = (
    "core",
    "core.policy",
    "core.policy.auth",
    "core.runtime",
    "core.runtime.agent",
    "core.runtime.capacity",
    "core.store",
    "core.store.config",
    "harness",
)

OWNER_COMMAND = "machen Terminal bitte Sleep 20M und Systemctl suspend danach"


class _Slot:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


class _FakeHarness:
    script: list = []
    sent: list = []
    raise_exc: Exception | None = None

    def send(self, text, **kwargs):
        _FakeHarness.sent.append(text)
        if _FakeHarness.raise_exc is not None:
            raise _FakeHarness.raise_exc
        return list(_FakeHarness.script)

    def probe(self):
        return types.SimpleNamespace(name="qwen", available=True, detail="fake")


class CapacityError(Exception):
    pass


def _install_fakes(resolve_result: str = "native"):
    """Replace core.*/harness with fakes; returns (saved, calls, capacity class)."""
    calls: dict = {"run_agent": [], "capacity": [], "resolve": 0}

    core = types.ModuleType("core")
    policy = types.ModuleType("core.policy")
    auth = types.ModuleType("core.policy.auth")
    auth.with_cached_credentials = lambda settings: settings
    runtime = types.ModuleType("core.runtime")
    agent_mod = types.ModuleType("core.runtime.agent")

    def _run_agent(goal, settings, **kwargs):
        calls["run_agent"].append((goal, settings))
        return [{"kind": "assistant", "text": "native-antwort"}]

    agent_mod.run_agent = _run_agent

    capacity = types.ModuleType("core.runtime.capacity")
    capacity.CapacityError = CapacityError
    capacity.capacity_slot = lambda name: (
        calls["capacity"].append(name),
        _Slot(),
    )[1]

    store = types.ModuleType("core.store")
    config_mod = types.ModuleType("core.store.config")

    class Settings:
        @classmethod
        def from_env(cls, **kwargs):
            return ("settings", kwargs)

    config_mod.Settings = Settings

    harness = types.ModuleType("harness")

    def _resolve():
        calls["resolve"] += 1
        return resolve_result

    harness.resolve_harness_name = _resolve
    harness.get_harness = lambda name: _FakeHarness()

    core.policy = policy
    core.runtime = runtime
    core.store = store
    policy.auth = auth
    runtime.agent = agent_mod
    runtime.capacity = capacity
    store.config = config_mod

    modules = {
        "core": core,
        "core.policy": policy,
        "core.policy.auth": auth,
        "core.runtime": runtime,
        "core.runtime.agent": agent_mod,
        "core.runtime.capacity": capacity,
        "core.store": store,
        "core.store.config": config_mod,
        "harness": harness,
    }
    saved = {name: sys.modules.get(name) for name in _FAKE_NAMES}
    sys.modules.update(modules)
    return saved, calls


class AgentBridgeTest(unittest.TestCase):
    def setUp(self):
        _FakeHarness.script = []
        _FakeHarness.sent = []
        _FakeHarness.raise_exc = None
        self.saved, self.calls = _install_fakes()

    def tearDown(self):
        for name in _FAKE_NAMES:
            saved = self.saved[name]
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved

    def test_qwen_harness_receives_owner_command_verbatim(self):
        # Kein Regel-Engine dazwischen: der ganze Transkript-String geht 1:1 an
        # den Harness — Multi-Aktionen ("Terminal sleep + suspend danach") sind
        # Sache des Agenten, nicht eines Allowlists.
        _FakeHarness.script = [
            {"kind": "assistant", "text": "Delta…"},
            {"kind": "assistant", "text": "Terminal geöffnet, Sleep 20min geplant."},
            {"kind": "done"},
        ]
        reply, error = agent_bridge.run_agent_turn(OWNER_COMMAND, harness="qwen")
        self.assertEqual(error, "")
        # Letztes Assistant-Event gewinnt (Deltas + Final).
        self.assertEqual(reply, "Terminal geöffnet, Sleep 20min geplant.")
        self.assertEqual(_FakeHarness.sent, [OWNER_COMMAND])
        self.assertEqual(self.calls["capacity"], ["agent:qwen"])
        self.assertEqual(self.calls["run_agent"], [])

    def test_native_routes_through_run_agent(self):
        reply, error = agent_bridge.run_agent_turn("hallo", harness="native")
        self.assertEqual((reply, error), ("native-antwort", ""))
        goal, settings = self.calls["run_agent"][0]
        self.assertEqual(goal, "hallo")
        self.assertEqual(settings, ("settings", {"client_mode": "chat"}))
        self.assertEqual(self.calls["capacity"], ["agent:native"])
        self.assertEqual(_FakeHarness.sent, [])

    def test_resolve_name_valid_passes_through(self):
        self.assertEqual(agent_bridge.resolve_name("QWEN"), "qwen")
        self.assertEqual(agent_bridge.resolve_name(" dsh "), "dsh")
        self.assertEqual(self.calls["resolve"], 0)

    def test_resolve_name_falls_back_to_assistant_resolution(self):
        self.assertEqual(agent_bridge.resolve_name(None), "native")
        self.assertEqual(self.calls["resolve"], 1)

    def test_error_event_kept_beside_reply(self):
        _FakeHarness.script = [
            {"kind": "assistant", "text": "teilweise"},
            {"kind": "error", "text": "qwen: exit 1"},
        ]
        reply, error = agent_bridge.run_agent_turn("x", harness="qwen")
        self.assertEqual(reply, "teilweise")
        self.assertEqual(error, "qwen: exit 1")

    def test_empty_assistant_text_does_not_replace_reply(self):
        _FakeHarness.script = [
            {"kind": "assistant", "text": "halt"},
            {"kind": "assistant", "text": "   "},
        ]
        reply, _ = agent_bridge.run_agent_turn("x", harness="qwen")
        self.assertEqual(reply, "halt")

    def test_harness_exception_becomes_error_text(self):
        # Ein kaputter Turn darf den Daemon nicht killen — Fehler wird Text.
        _FakeHarness.raise_exc = RuntimeError("boom")
        reply, error = agent_bridge.run_agent_turn("x", harness="qwen")
        self.assertEqual(reply, "")
        self.assertEqual(error, "Agent-Fehler: boom")

    def test_capacity_error_gets_own_prefix(self):
        cap = sys.modules["core.runtime.capacity"]

        def _busy(name):
            raise CapacityError("slot agent:qwen belegt")

        cap.capacity_slot = _busy
        reply, error = agent_bridge.run_agent_turn("x", harness="qwen")
        self.assertEqual(reply, "")
        self.assertTrue(error.startswith("Agent-Auslastung:"))

    def test_harness_status_probes(self):
        name, available, detail = agent_bridge.harness_status("qwen")
        self.assertEqual((name, available, detail), ("qwen", True, "fake"))


if __name__ == "__main__":
    unittest.main()