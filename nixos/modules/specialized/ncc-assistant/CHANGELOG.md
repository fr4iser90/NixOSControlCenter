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
- `ncc ai voice enable | disable | set-gateway` — management commands that
  write the `voice` submodule into the host monolith (timestamped backup +
  sudo), run `ncc system update --local`, and start/stop the `ncc-voice` user
  service. Voice can be activated and the audio gateway changed without ever
  hand-editing `systemConfig.nix`. The Nix surgery is pure and
  string/comment-aware (`voice/hostconfig.py`); covered by
  `tests/ncc-assistant/voice/test_hostconfig.py` and `test_cli_management.py`.
- `ncc ai voice set-wake-word NAME` — change only the spoken keyword
  (`voice.wakeWord.model`) without touching endpoint/key/tts/harness. Unlike
  `enable --wake-word-model` (which rewrites the whole voice block and would
  drop the siblings if not re-passed), this patches the single nested field via
  the new `hostconfig.set_voice_subfield` (string/comment-aware, creates the
  `wakeWord` sub-block or field when absent) and rebuilds. `voice status` now
  also prints the active wake-word model when the engine is `openwakeword`.
- `voice.confirm` — an editable confirmation popup (Qt/PySide6,
  `voice/confirm.py`) shown after STT and before the agent: the transcript is
  displayed with a countdown (default 3 s) and sent automatically on expiry;
  **Enter** sends, **Esc**/Cancel discards the turn, and edited text reaches
  the harness verbatim. Motivated by a live turn where the gateway STT
  mis-heard a command into garbage that then reached the agent unchanged (it
  even logged that it has "keinen Rückfrage-Kanal" — this popup is that
  channel). Fail-open: when the daemon cannot reach a display the transcript is
  sent directly, so the voice flow never blocks on a missing GUI. Options
  `enable` (default true) / `timeoutSeconds` (3) / `onTimeout` (send); the
  daemon service inherits the session display env and PySide6 is baked into its
  environment. `voice status` reports the active confirm state. Covered by
  `tests/ncc-assistant/voice/test_confirm.py` (popup contract + run_turn
  integration) and `test_config.py` (env parsing).
- `ncc ai voice set-tts MODEL [VOICE]` — change only the TTS voice
  (`voice.tts.model` + `voice.tts.voice`), surgical like `set-wake-word`;
  `VOICE` defaults to `MODEL` because Piper-backed gateways use the voice
  name as the model ID. Covered by `tests/ncc-assistant/voice/test_cli_management.py`.
- Per-stage turn timings in the `ncc-voice` log: every turn now prints
  `Zeiten: aufnahme … · stt … · confirm … · agent … · tts … · gesamt …`
  (`PipelineResult.timings`), so a slow turn says at a glance whether mic,
  gateway, popup or harness ate the time. Covered by
  `tests/ncc-assistant/voice/test_daemon_timing.py`.
- `voice.agent.responseLanguage` (default `"de"`, `null` = no directive) —
  voice reply governance: the daemon wrapper exports
  `NCC_VOICE_AGENT_RESPONSE_LANGUAGE` and the qwen harness weaves it into the
  prompt as a directive: reply ONLY in that language, 1–3 short plain
  sentences, because the reply is read aloud via TTS. Prompt chrome only —
  the transcript still reaches the harness verbatim (owner witness).
  Daemon-only like `approvalMode`. Covered by
  `tests/ncc-assistant/test_harness_v1.py` (QwenInvocationTests).
- `voice.agent.model` (default `null` = qwen's configured default) +
  `ncc ai voice set-model NAME` — speed lever for voice turns: the name is
  exported as `NCC_VOICE_AGENT_MODEL` (daemon wrapper only) and the qwen
  harness passes it as `-m`, selecting a provider entry that runs WITHOUT
  thinking. Measured 2026-12-23 A/B, same trivial turn: 24.5 s wall / 1634
  output tokens (thinking on) vs 6.5 s / 51 (thinking off) — thinking tokens
  are the per-round cost driver (~8-20 s per tool round) and a voice turn runs
  several rounds (one measured turn spent 141.1 s of 154.8 s in the agent
  stage). The no-thinking provider entry itself lives in the host's qwen
  settings, outside this repo. Covered by `tests/ncc-assistant/
  test_harness_v1.py` (QwenInvocationTests) and `test_cli_management.py`
  (SetModelCommandTests).
- `voice.busyPolicy` (default `"queue"`) + `ncc ai voice set-busy POLICY` —
  what a wake word does while a turn is running. `"queue"`: the daemon now
  runs detection in its own thread and captures the command AT DETECTION
  TIME, processing it FIFO after the current turn with a journal line
  (`Busy — Befehl eingereiht (Position n)`); the queued turn logs a `warte`
  stage. `"feedback"`: speak „Ich bin beschäftigt" and drop; `"drop"`: log
  only. Measured 2026-12-23 without it: the turn ran synchronously inside
  the mic loop, so every wake word during a running turn was silently
  swallowed — two attempts left no trace at all. Pipeline mechanics only:
  a queued command reaches the harness verbatim like any other turn (no
  intent/rule engine). Covered by
  `tests/ncc-assistant/voice/test_daemon_busy.py` (BusyActionTests +
  WakeWordModeQueueTests) and `test_config.py` (BusyPolicyTests).
- Pre-roll buffer in the wake-word loop (~1.5 s ring, `wakeword.py`):
  detection fires mid/after „Hey Jarvis", and a capture starting at the
  first voice-like frame cut the utterance beginning — a 0.9 s capture made
  the STT hallucinate „Vielen Dank." (measured 2026-12-23).
  `record_until_silence` prepends the ring snapshot and counts it as
  speech, so a wake-word-only utterance yields honest audio (the wake word
  itself) instead of near-silence; the confirm popup stays the human gate.
  Covered by `tests/ncc-assistant/voice/test_audio.py`
  (RecordUntilSilenceTests) and `test_wakeword.py` (pre-roll snapshot).
- Confirm popup: **editing pauses the auto-send countdown** (owner,
  2027-01-01) — the first keystroke (or a dictation result) stops the timer
  and the popup stays until Enter/Esc, so correcting a transcript no longer
  races the countdown. Plus a **Mikrofon button** re-dictates the field:
  record → STT runs in a QThread (the popup stays responsive), the text
  replaces the transcript, and closing the dialog stops the recording via
  the new `stop_event` in `audio.record_until_silence`.
- `voice.tts.enable` (default `true`) + `ncc ai voice set-reply tts|notification`
  — reply-channel switch (owner, 2027-01-01): `false` mutes speech
  synthesis and the agent's reply arrives as a small always-on-top
  notification window instead (`confirm.show_notification`, auto-closes
  after 15 s, fail-open like the confirm popup). Busy feedback stays
  journal-only when speech is off — Qt lives on the main thread and the
  detection thread must not open windows. Covered by
  `tests/ncc-assistant/voice/test_confirm.py` (ShowNotificationTests +
  SpeakChannelTests), `test_config.py` (TtsEnableTests) and
  `test_cli_management.py` (SetReplyCommandTests).
- History-Quell-Reiter **NCC** / **Qwen Code** (`SessionSidebar`): eigene
  Assistant-Chats und importierte fremde Sessions sind jetzt strikt getrennt,
  damit ein Verwechseln ausgeschlossen ist. `list_sessions(source=…)` filtert,
  importierte Zeilen nennen ihre Quelle statt „— · —", und der Hinweis unter der
  Liste erklärt auf dem Qwen-Reiter, dass Qwen's eigene Dateien unangetastet
  bleiben. Beim Öffnen/Importieren springt die Sidebar auf den Reiter, der die
  Session besitzt; „New" kehrt zu **NCC** zurück.
- Qwen-Code-Session-Import (`window/qwen_import.py` + „+" in der History):
  eine bestehende Qwen-Code-Session lässt sich als Verlauf in den Assistant
  übernehmen und dort fortsetzen — inklusive des Workspace-Wissens aus dem
  Transcript. Der Import listet `~/.qwen/projects/*/chats/*.jsonl` (Titel aus
  `<id>.title.json`, Startzeit, cwd) und wandelt user/assistant-Text in die
  Assistant-Nachrichtenform um. Reiner Lesepfad: es wird nichts an Qwen
  geschrieben; die importierte Session trägt die Quelle als
  `qwen_session_id` mit sich.

### Changed
- GitHub Agent act-safe stubs (`core/workflows/github_agent_stubs.py`): the
  generated impressum/privacy stubs now use the explicit fill-in token
  `[EINZUTRAGEN]` instead of `TODO` placeholders, and the module docstring
  documents why — the stubs stay deliberately incomplete for the operator,
  while the product tree stays free of marker tokens. Previously generated
  stub files are left untouched (stubs are only written when missing).
- `voice.confirm.timeoutSeconds` default 3 → 5 (owner, 2026-12-23): the 3 s
  countdown auto-sent around a cancel-click, so the popup left no margin to
  read and correct the transcript. Env default in `voice/config.py` follows.
- Confirm-Popup-Transkriptfeld ist jetzt **mehrzeilig und wächst automatisch
  mit dem Text** (Owner, 2027-01-01): statt des einzeiligen `QLineEdit` (das
  lange Befehle horizontal scrollen ließ) ein `QTextEdit` mit Word-Wrap —
  Mindesthöhe 2 Zeilen, ab ~8 Zeilen scrollbar. **Enter** sendet weiterhin
  (Event-Filter `_EnterSends` leitet es um, denn `QTextEdit` würde es sonst
  als Zeilenumbruch fressen — gemessen 2027-01-01); das Diktat fügt sich
  weiter an der Cursor-Position ein (`insertPlainText` nach Selektions-
  Kollaps). Abdeckung: `tests/gui/test_voice_dictation_threading.py`
  (Höhen-Wachstum + Enter-Vertrag).
- `ncc ai` (gui) öffnet den Assistant jetzt **direkt**, ohne den
  Startup-Session-Chooser ("Continue a previous chat or start a new one")
  (Owner, 2027-01-01). Chats auswählen/fortsetzen/löschen lives im Assistant
  (History-Sidebar); ein Direkt-Launch startet eine frische Session. Der
  einbettbare Pfad (`create_assistant_panel`) war schon vorher picker-frei,
  `SessionPicker`/`load_session` bleiben dort erhalten.
- Assistant-Theme „A · Kontrast Pro" (Owner, 2027-01-01): globale
  Hochkontrast-QPalette (gestaffelte dunkle Flächen, heller Text, sichtbare
  Rahmen über `Mid`, blauer Akzent) + app-QSS mit klaren Button-Rahmen
  (Send/Retry/Stop/Toolbar) und gefülltem Akzent-Send (`#nccSend`). Die
  Toolbar läuft in einen horizontalen Scrollbereich, damit sie bei kleinerem
  Fenster nicht überlappt/abschneidet (Buttons behalten ihr sizeHint).

### Removed
- Standalone module `specialized/voice-control` — folded into this module
  (Owner directive 2026-12-23): voice is a feature of the assistant and the
  agent runtime is the brain. The rule engine (`intents`/`allowlist`/
  `actions`/`duration`) is deleted, not migrated; hosts using
  `systemConfig.modules.specialized.voice-control` must switch to
  `systemConfig.modules.specialized.ncc-assistant.voice` (gateway
  endpoint/key resolve natively from `NCC_ASSISTANT_*` now).

### Fixed
- `ncc ai` re-exec'te sich nicht mehr endlos (Owner, 2027-01-01). Der
  geteilte Generation-Watcher (`ncc_gui.reload`) hard-restartet jeden NCC-Qt-
  Prozess, der als "stale" gilt; für den Assistant gilt das dauerhaft, weil
  seine eigenen Pakete nie unter den `ncc-gui`-Wrapper-Pfaden gelistet sind
  (`process_gui_stale()` findet sie nicht → immer stale → Re-Loop). Vorher
  starb der Re-Exec am alten, nicht-ausführbaren Store-Pfad (`Permission
  denied`) und unterbrach den Loop versehentlich; nach dem Deploy lief er und
  das Fenster startete endlos neu. Fix: `run_gui` setzt
  `NCC_GUI_NO_GENERATION_WATCHER=1` (On-Demand-App braucht keinen Auto-Reload);
  `install_generation_watcher` respektiert das Opt-out.
- **Der Ursprung einer Session überlebte das nächste Speichern nicht.** Jede
  Oberfläche schreibt eine Session durch ein frisch gebautes Dict
  (`ChatSession.persist` und Mitläufer), daher fiel `source` bzw.
  `qwen_session_id` beim ersten Senden stillschweigend verloren — eine
  importierte Qwen-Session war danach von den eigenen nicht mehr zu
  unterscheiden. `save_session()` trägt den Ursprung jetzt aus der gespeicherten
  Datei nach, egal welcher Aufrufer schreibt. Abgedeckt durch
  `tests/ncc-assistant/test_history_source_v1.py` (5) und
  `tests/gui/test_session_source_tabs.py` (4).
- Confirm-Popup: **Esc verwirft den Turn jetzt wirklich** (Owner, 2027-01-01,
  beim Mehrzeilen-Feld gefunden). `QDialog` fängt Esc intern per
  `keyPressEvent → reject()` und umging damit die `do_cancel`-Buchhaltung
  (`outcome["ok"]=False`); `_qt_confirm` hat den `exec()`-Result-Code aber
  ignoriert — gemessen 2027-01-01: Esc ließ `ok=True` und der verworfene
  Turn wurde trotzdem an den Agenten gesendet. Nur `Accepted`
  (Senden-Knopf/Enter) zählt jetzt als Senden; Esc, Abbrechen und
  Fensterschließen verwerfen den Turn. Regressionstest
  `tests/gui/test_voice_dictation_threading.py` (Esc-Pfad — gegen die alte
  Verdrahtung rot, per temporärem Weglassen der Result-Code-Prüfung
  verifiziert).
- Confirm-Popup-Diktat überarbeitet (Owner, 2027-01-01, Live-Test): das
  Diktat **ersetzt** das Transkript nicht mehr, sondern fügt sich an der
  Cursor-Position ein (`QLineEdit.insert` nach Selektions-Kollaps — beim
  Öffnen ist per `selectAll` alles markiert; am Textende ein Leerzeichen
  davor, damit Wortfetzen nicht verkleben) — der alte Text bleibt immer
  stehen. Der Mikro-Button kennt jetzt zwei Modi: **Klick** = wie bisher
  bis zur Stille aufnehmen, **Gedrückt-Halten** = Loslassen beendet die
  Aufnahme (Push-to-Talk, Schwelle 0.4 s); dafür zwei Stop-Events pro
  Diktat (`finish` = Aufnahme beenden via Loslassen oder Dialog-Zu,
  `discard` = Ton verwerfen via Dialog-Zu). Der Button bleibt während des
  Diktats aktiv (er muss das Loslassen empfangen können); ein zweiter Press
  während eines laufenden Diktats wird ignoriert. Abdeckung:
  `tests/gui/test_voice_dictation_threading.py` (Klick- + Hold-to-Talk-Pfad,
  Append-Verhalten, Thread-Garantien).
- Dictation-SIGSEGV + eingefrorenes Popup: der Diktat-Thread läuft jetzt
  über eine `QThread`-Subklasse (`_DictationThread`, `run()`-Override) und
  liefert Ergebnisse über einen Haupt-Thread-Empfänger (`_DictationSink`)
  an das GUI. Das vorherige `moveToThread`-Worker- + `started.connect`-
  Closure-Muster war in PySide6 6.12 doppelt kaputt — gemessen 2027-01-01
  (30/30 deterministisch + Offscreen-Repros): Plain-Funktions-Slots laufen
  im **Sender-Thread**, daher liefen Aufnahme + STT im Haupt-Thread (das
  Popup fror für die ganze Diktatdauer ein) und `worker.done` an eine
  Plain-Closure wurde im QThread zugestellt → `setText` außerhalb des
  GUI-Threads → Heap-Korruption → SIGSEGV in `QLineEdit::paintEvent` /
  `QFontEngineFT::loadGlyphSet` (Owner-Live-Daemon, Coredump 688858;
  Offscreen-Repro mit bit-identischem Backtrace, in Sekunden
  reproduzierbar). Regressionstest
  `tests/gui/test_voice_dictation_threading.py` (im GUI-Gate registriert;
  gegen die alte Verdrahtung rot — per Stash verifiziert — und prüft beide
  Thread-Garantien: Aufnahme off-main, `setText` main-only).
- The `ncc-assistant` wrapper now bakes in the `voice` front-end env lines.
  `ncc ai voice …` is dispatched through this wrapper (cli-registry `ai` →
  `ncc-assistant`), but it only carried `envExports` (assistant env) — not
  `voiceEnvLines` — so `ncc ai voice status` fell back to env defaults
  (`ptt`/`native`/`tts`/no key) while the `ncc-voice` daemon (its own wrapper,
  with `voiceEnvLines`) correctly ran `openwakeword`/`qwen`. Status, `say`,
  `listen` and `transcribe` now see the same voice config as the daemon.
- `template-config.nix` now carries the `voice` submodule defaults.
  `getModuleConfig` merges the template under the host config — it does *not*
  apply the `mkOption` defaults from `options.nix` — and `package.nix` reads
  `voice.language` / `stt.*` / `vad.*` / `extraPackages` unguarded, so a host
  with `voice.enable = true` failed to build with `attribute 'language'
  missing`. The gates stayed green because the test stubs keep voice disabled
  (lazy evaluation never forced the voice wrappers); a host-side deploy did.
- The qwen harness now passes `--approval-mode` (`NCC_ASSISTANT_QWEN_APPROVAL_MODE`,
  from `voice.agent.approvalMode`, default `"yolo"`, exported by the **daemon
  wrapper only**). Headless `qwen -p` cannot prompt, so without it every tool
  call was declined and voice commands could only be talked about — measured
  live 2026-12-23: „Öffne Firefox" ended in „kein Kommando-Ausführungswerkzeug"
  plus a permission-declined wall of text. Tighten with `"auto"` / `"auto-edit"`
  / `"default"`; `null` omits the flag (old behaviour). The transcript
  confirmation popup stays the human gate; `ncc ai agent run --harness qwen`
  keeps its own grant/confirm semantics.
- The daemon PATH now includes `/run/current-system/sw/bin`. User units carry
  a minimal PATH: the qwen agent's shell tool failed with `spawn bash ENOENT`
  on every invocation (measured 2026-12-23 — the agent investigated 359
  Firefox crash reports from files but could not run a single command) and
  voice commands could not reach `firefox` & co.
- TTS playback no longer uses a hard 120 s pw-play timeout — a verbose reply
  died mid-sentence (measured 2026-12-23: tts stage 145.7 s → „timed out
  after 120 seconds"). The cap scales with the audio length (16 kHz mono
  16-bit ≈ 32000 bytes/s, +60 s margin, 120 s floor). Covered by
  `tests/ncc-assistant/voice/test_stt_tts.py` (PlayTimeoutTests).
- `ncc ai voice` management commands no longer run `systemctl --user enable
  ncc-voice`. Empirically verified 2026-12-23: enable re-creates
  `~/.config/systemd/user/ncc-voice.service` (+ `default.target.wants/`)
  pinned to the unit of that moment, and the user dir wins over
  `/etc/systemd/user/` in systemd's search order — so the NEXT deploy's fresh
  unit got shadowed and the daemon kept running old code/env (bit twice the
  same day: confirm-popup and responseLanguage deploys). Boot enablement is
  already NixOS's job: `voice.nix`'s `wantedBy` creates the system-side wants
  symlink. `_start_voice_service` now only daemon-reloads + restarts.
- `ncc ai voice …` management commands no longer fail writing the root-owned
  host monolith with `sudo: /run/current-system/sw/bin/sudo must be owned by
  uid 0 and have the setuid bit set`. The voice env lines also ride in the
  `ncc-assistant` wrapper (every `ncc ai …` command), and its PATH line put
  `/run/current-system/sw/bin` ahead of the inherited PATH — shadowing
  `/run/wrappers/bin`, where the setuid sudo lives (the NixOS store sudo
  binary is mode 555 by design). Measured 2026-12-23: `set-model` failed
  twice while a direct shell `sudo` worked (the shell PATH resolves the
  wrappers first). sw/bin is now exported by the **daemon wrapper only** —
  where the minimal-PATH problem (`spawn bash ENOENT`) actually is.
- The qwen harness no longer waits for the qwen process to exit after its
  `result` event — it terminates it instead. Measured 2026-12-23: qwen
  delivered a voice turn's answer, then hung in teardown (epoll spin, stdout
  never closed) for 460+ s; the daemon blocked on that read, so the turn sat
  at `agent 465.2s` and every later wake word was swallowed for ~8 minutes —
  the answer had been ready long before, only the process exit was awaited.
  Healthy teardowns still cost 2-11 s per turn, so this also shaves that off.
  Trade-off: the session file may not flush fully; voice turns are one-shot
  (no --resume). Covered by `tests/ncc-assistant/test_harness_v1.py`
  (QwenTeardownTests).
- The turn journal is now unambiguous about cancellations: a turn cancelled
  in the confirm popup logs `Abbruch: vom Nutzer verworfen — kein
  Agent-Aufruf, keine TTS.` instead of a bare `Antwort: keine` (which on
  2026-12-23 was read as „he answered although I clicked cancel" — the
  answer had come from a DIFFERENT, later wake word). Covered by
  `tests/ncc-assistant/voice/test_daemon_busy.py`
  (TurnFromWavTimingTests).
- `hostconfig.set_voice_subfield` no longer loses indentation on its
  replace path: it computed the sub-block indent from `m.start()` — which
  the `^` anchor puts at the line start, so the slice was always "" and
  replaced lines landed at column 2 instead of the block indent. Cosmetic
  only (Nix parses either way); found while adding `set-reply`. Covered by
  `tests/ncc-assistant/voice/test_hostconfig.py`
  (test_replace_keeps_subblock_indentation).