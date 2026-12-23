# Changelog

All notable changes to the NCC Assistant module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option defaults to `1.0.0`, but earlier development
predates changelog tracking; no release history is reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.
- `doc/architecture.md` — internal architecture: Nix wiring, the shared
  `ToolRuntime`, MCP server/client, policy gates, on-disk stores, scheduling,
  harness adapters, surfaces, and the main data-flow paths.
- Voice control as a module feature (`voice/`, option `voice.enable`): wake
  word (openWakeWord) or push-to-talk → VAD → gateway STT → assistant agent
  runtime (harness per `voice.agent.harness`, e.g. `qwen` = Qwen Code) → TTS
  reply. Multi-action commands ("Terminal bitte Sleep 20M und Systemctl
  suspend danach") run exactly like `ncc ai agent run --harness qwen` under
  the host's grant/confirm ceilings — no separate intent engine. Surfaces:
  `ncc ai voice status|say|listen|transcribe`, user service `ncc-voice`,
  tests under `tests/ncc-assistant/voice/`.
- `voice.endpoint` / `voice.apiKeyFile` / `voice.apiHeaderName` — audio
  gateway overrides (default `null` = the assistant's native chain), for
  hosts whose audio gateway differs from the chat one.
- Repo hygiene (Owner rule 2026-12-23): voice docs, option descriptions and
  examples are host-agnostic — private gateway addresses never ship in the
  repo; examples use placeholder domains instead.

### Changed
- GitHub Agent act-safe stubs (`core/workflows/github_agent_stubs.py`): the
  generated impressum/privacy stubs now use the explicit fill-in token
  `[EINZUTRAGEN]` instead of `TODO` placeholders, and the module docstring
  documents why — the stubs stay deliberately incomplete for the operator,
  while the product tree stays free of marker tokens. Previously generated
  stub files are left untouched (stubs are only written when missing).

### Removed
- Standalone module `specialized/voice-control` — folded into this module
  (Owner directive 2026-12-23): voice is a feature of the assistant and the
  agent runtime is the brain. The rule engine (`intents`/`allowlist`/
  `actions`/`duration`) is deleted, not migrated; hosts using
  `systemConfig.modules.specialized.voice-control` must switch to
  `systemConfig.modules.specialized.ncc-assistant.voice` (gateway
  endpoint/key resolve natively from `NCC_ASSISTANT_*` now).