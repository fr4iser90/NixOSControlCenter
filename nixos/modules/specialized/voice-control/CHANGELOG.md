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
- `voice/wakeword.py` (openWakeWord-Engine): der Detection-Pfad rief
  `model.reset_buffers()` auf — diese Methode existiert in openwakeword
  0.6.0 nicht (echte API: `Model.reset()`), jede Wake-Word-Detection crashte
  den Daemon mit `AttributeError` (Gaming-Live-Smoke 2026-12-23: nach dem
  Shape-Fix lief der Daemon 81 s stabil, dann schlug „Hey Jarvis" an →
  Crash). Fix: `model.reset()`. Regression-Witness in
  `tests/voice-control/test_wakeword.py` — Fake-`Model` spiegelt die echte
  0.6.0-API (`predict()` + `reset()`, nichts weiter), dazu Live-Smoke mit
  dem Daemon-Interpreter: `reset()` OK, `predict()` nach Reset weiter lauffähig.
- `voice/wakeword.py` (openWakeWord-Engine): `stream.read()` liefert
  `(Frames, Kanäle)` — der 2D-Array ging unverändert an `Model.predict()`,
  das flache 16-kHz-Samples erwartet; onnxruntime crashte mit
  `Invalid input shape` bei jedem Frame und der Daemon lief in eine
  Restart-Loop (Live-Smoke `engine = "openwakeword"` auf Gaming 2026-12-23,
  zweiter Fehler nach dem Feature-Modell-Bake). Fix: `.flatten()` vor
  `predict()`; verifiziert per 8-s-Loop mit Shape-Spy: Predict erhält
  `(1280,)`, kein Crash.
- `package.nix` (openwakewordPkg): ONNX-Feature-Modelle fehlten im Paket —
  `AudioFeatures(onnx)` löst `melspectrogram.onnx` + `embedding_model.onnx`
  paket-relativ auf, doch weder GitHub-Tarball noch PyPI-Wheel (60 KB) shippen
  sie, und der Store ist read-only (Laufzeit-`download_models()` kann dort
  nicht helfen). Der Daemon crashte beim ersten Start mit
  `wakeWord.engine = "openwakeword"` in einer Restart-Loop (onnxruntime
  `NoSuchFile`; gefunden im Gaming-Live-Smoke 2026-12-23). Fix:
  `fetchurl` der offiziellen Release-v0.5.1-Assets (hash-gepinnt) +
  `postInstall` kopiert sie ins `site-packages` (das Wheel trägt nur `.py`-
  Dateien — ein `postPatch`-Kopien in den Source-Baum verpufft). Verifiziert:
  `Model(...)`-Init + `predict()` mit eingebackenem Layout grün. Wake-Word-
  Modelle kommen weiterhin per `wakeWord.modelFile` oder Runtime-Download in
  den User-Cache.
- `voice/audio.py`: VAD-Frame-Größe war 10× zu groß — `// 100` statt
  `// 1000` ergab 4800 Samples (300 ms) statt 480 Samples (30 ms); webrtcvad
  lehnt das mit „Error while processing frame" ab, jeder
  `ncc voice listen`/`transcribe`-Turn scheiterte sofort. Gefunden im ersten
  Live-Smoke auf Gaming (2026-12-23); der Recording-Pfad hatte bis dahin
  keine Unit-Tests — Regression witnesses in
  `tests/voice-control/test_audio.py` (Frame-Mathematik + webrtcvad
  `valid_rate_and_frame_length`, live verifiziert: RECORD OK).
- `systemd.user.services.ncc-voice`: `Description` → `description` — NixOS
  user services nehmen die Kleinschreib-Option (Großschreibung war Unit-File-
  Syntax und crashte die Host-Eval mit „option does not exist"). Gefunden durch
  die volle Host-Eval (`toplevel.drvPath`), nicht durch den Modul-Harness —
  Harness stubt die systemd-Optionen.