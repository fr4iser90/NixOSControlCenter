# Changelog

All notable changes to the Voice Control module will be documented in this
file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Initial module `voice-control` (v1.0.0, opt-in `enable = false`): daemon +
  `ncc voice` CLI (status/say/listen/transcribe), Push-to-Talk Unix-socket
  engine (default) and openWakeWord engine (ONNX path, packaged from GitHub
  v0.6.0 — nixpkgs has neither openwakeword nor tflite-runtime), VAD recording
  (webrtcvad), gateway STT/TTS clients (OpenAI-compatible `/audio/transcriptions`
  + `/audio/speech`, urllib), rule-based DE/EN intent parsing (launch/timer/
  timer-cancel/volume/mute), declarative actions allowlist (argv-only, voice
  text never reaches a command line; `{{seconds}}` integer placeholder),
  built-in timer via `systemd-run --user --on-active`, volume/mute via wpctl,
  TTS playback via pw-play. Gateway endpoint/key default to the ncc-assistant
  module values (`getModuleConfig "ncc-assistant"`). systemd user service
  `ncc-voice` with absolute tool paths (user units have a minimal PATH).
- Origin: Owner-Wunsch 2026-12-22, dokumentiert als Idee #10 in
  `docs/roadmap/module-ideas.md`, gebaut nach Owner-Greenlight.

### Fixed
- `systemd.user.services.ncc-voice`: `Description` → `description` — NixOS
  user services nehmen die Kleinschreib-Option (Großschreibung war Unit-File-
  Syntax und crashte die Host-Eval mit „option does not exist"). Gefunden durch
  die volle Host-Eval (`toplevel.drvPath`), nicht durch den Modul-Harness —
  Harness stubt die systemd-Optionen.