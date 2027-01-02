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
- **Chat-Feed ist jetzt virtuell** (`window/feed_view.py`, Owner 2027-01-01:
  „dauert ewig lange … wie würden es Profis machen?"). Vorher stand jede
  Nachricht als Live-Widget in einem `QVBoxLayout`: gemessen für die größte
  echte Session (5145 Nachrichten, 15,7 M Zeichen) **58 s bis das Fenster
  stand, 1,4 GB RAM** — ein Lauf mit Profiler endete im OOM-Killer. Der Feed
  instanziiert jetzt nur die Zeilen im Viewport (+ Overscan, gemessen 6
  Widgets statt 10 290); Positionen laufen über eine Präfix-Summe (O(1) bzw.
  O(log n)), Höhen werden geschätzt, im Hintergrund nachgemessen und in
  `~/.config/ncc-assistant/height-cache.json` gecacht. Gleiche Session:
  **0,5 s Fensterbau, 230 MB RAM**. Live-Zeilen (Stream-Blase, Denk-Block,
  laufender Tool-Trace, Frage-Karte) bleiben gepinnt, damit In-place-Updates
  und Klickbarkeit erhalten bleiben.
- Blasen rechnen ihre Höhe wieder bei Breitenwechsel nach: `set_markdown`
  lief beim Bau mit Viewportbreite 0 und fiel auf 480 px zurück — in einer
  936-px-Spalte blieb so unter jedem Block Luft. `QLabel` zentriert zudem
  senkrecht (Default `Left|VCenter`); bei fester Zeilenhöhe wanderte der Text
  in die Mitte der Blase.
- **Scrollen im Chat-Feed ist wieder flüssig** (Owner 2027-01-01: „wenn ich
  chat scrolle, ist das viel zu langsam"). Ursache war nicht der Scroll-Pfad,
  sondern die Hintergrund-Nachmessung: ihr Tick maß 120 Zeilen Markdown
  synchron im GUI-Thread, alle 30 ms — gemessen an der großen Session
  **113 ms pro Wheel-Schritt** (max 349 ms), gegen **2,4 ms** mit fertigem
  Lauf. Der Tick nimmt sich jetzt Zeit statt Zeilen (`MEASURE_BUDGET_MS`),
  und jede Nutzerbewegung pausiert die Nachmessung für
  `MEASURE_SCROLL_REST_MS`. Der Höhen-Cache wächst auf 20 000 Einträge, damit
  eine grosse Session beim Wieder-Öffnen nicht erneut von vorn nachgemessen
  wird.
- **Der Scroll-Pfad selbst wurde nachgemessen und eingebaut** (Owner
  2027-01-01: „analysiere nochmal scrolling"). Eine erste Messung galt als
  bewiesen, war aber ein Artefakt — das synthetische Wheel-Event kam im Feed
  nicht an, gemessen wurde nur `processEvents`. Ehrlich gemessen an der
  14 301-Zeilen-Session kostet ein Schritt **nicht** die Zeilenzahl, sondern
  die Zeilen, die neu ins Bild kommen: 2,1 ms (Band unverändert) bis 57,8 ms
  (400 px) — also ~6,5 ms pro frisch gebauter Zeile. Drei Engstellen, jede
  einzeln gemessen: die Präfix-Summe über alle Zeilen (10,6 → 1,5 ms pro
  Schritt; `accumulate`, und nur noch einmal pro Lauf statt pro
  Layout-Event), die Zeilen Suche im Event-Filter (11,5 → 1,3 ms; die
  Zeilennummer liegt am Widget) und der Widget-Bau. Zeilen, die aus dem Bild
  rutschen, bleiben in einem begrenzten Puff (`_RECYCLE_LIMIT` 120) und
  werden beim Zurückscrollen wieder eingeblendet statt neu gebaut: Median
  **19,7 → 4,9 ms** pro Schritt. Bauen und Umpositionieren haben
  unterschiedliche Auslöser: das Umpositionieren hängt am Scroll-Offset und
  nicht am Zeilenband — bei hohen Zeilen bleibt das Band über mehrere Kerben
  hinweg gleich, und dann stand der Feed still, obwohl gescrollt wurde.
  Abdeckung: `test_widgets_move_even_when_the_band_stays_the_same`,
  `test_every_built_widget_sits_at_its_row_position`,
  `test_scrolling_back_reuses_the_built_widget`,
  `test_the_recycle_pool_stays_bounded`.
- **Während der Bewegung zeigt jede Zeile einen billigen Vertreter** (Owner
  2027-01-01: „scrolling ist immer noch viel zu langsam"). Der Rest war der
  Widget-Bau: ein echtes Zeilen-Widget (Markdown, Denk-Block, Tool-Spur)
  kostet gemessen ~4 ms, ein `QLabel` 0,4 ms. Solange sich der Scrollbalken
  bewegt, bauen hereinkommende Zeilen deshalb einen `QLabel`-Vertretter
  (`FeedView(placeholder=…)`, Text auf `_PLACEHOLDER_CHARS` gekürzt); nach
  `MEASURE_SCROLL_REST_MS` Ruhe werden sie im Bild von vorn stückweise
  scharfgestellt (`UPGRADE_PER_TICK`). Ein Springen nach unten (Senden, Chat
  öffnen, Folgen) gilt als eigene Bewegung und schickt den Feed nicht in
  diesen Modus. Gegenprobe an der 14 301-Zeilen-Session, 100 × 120 px:
  **Median 13,3 → 3,4 ms**, mit Painting 14,0 → 4,2 ms. Abdeckung:
  `test_scrolling_shows_placeholders_before_the_real_widgets`.
- **Der Qwen-Tab liest lebende Sessions, und Weiterschreiben geht an qwen**
  (Owner 2027-01-02: „live lesen, resume über qwen"). Eine Kopie im
  Assistant-Store ist eine Momentaufnahme und altert still: gemessen stand in
  einer 19:49 importierten Session **keine** Denk- oder Tool-Zeile (1 297
  Nachrichten, Schlüssel nur `role`/`content`), obwohl dieselbe Qwen-Datei
  1 499 Denk-Parts trug. Gelesen wird jetzt bei der Quelle — neues Paket
  `harness/transcript/` mit dem Vertrag in `types.py` (`list_sessions`, `load`,
  `cwd_of`, `supports_resume`), `qwen.py` (her aus `window/qwen_import.py`,
  das ein Shim bleibt) und `resolve.py`. Ein lebendes Transkript ist für NCC
  **schreibgeschützt** (`ChatSession.read_only`): ein Turn läuft über
  `qwen --resume <id>` im Ordner der Session — gemessen 2027-01-02 (qwen
  0.30.6) findet qwen die Session von jedem anderen Verzeichnis aus nicht
  („No saved session found with ID …") — und schreibt ihre Datei selbst;
  `QwenHarness` bekommt dafür `resume=` und lässt dem Prozess
  `RESUME_FLUSH_SEC` (10 s) zum Schreiben, bevor er weggenommen wird. Nach dem
  Turn zieht der Feed den Stand nach. `harness/transcript/claude.py` ist Skelett:
  listen ja, deuten verweigert (`NotImplementedError`), bis Sidechains,
  `toolUseResult` und Befehlseingebungen eine Regel haben. Abdeckung:
  `tests/ncc-assistant/test_transcript_adapters_v1.py` (10) sowie
  `test_a_live_qwen_session_is_read_from_the_source`,
  `test_a_live_qwen_session_is_never_written_to_the_store`,
  `test_sending_in_a_live_session_goes_to_the_harness` und
  `test_the_qwen_tab_lists_the_live_sessions`.
- **Follow-up-Vorschläge: das Modell sagt die nächste Nachricht voraus**
  (Owner 2027-01-02, nach den Follow-up Suggestions von Qwen Code). Nach jedem
  fehlerfreien Turn macht ein eigener kleiner LLM-Call (`FollowupWorker`,
  `chat_completion` mit Vorhersage-Prompt) 1–3 Vorschläge, die als Chips
  über dem Composer erscheinen (`FollowupBar`). Ein Klick **füllt den
  Composer** — senden bleibt Nutzerentscheidung. Gilt für eigene wie für
  lebende Qwen-Sessions (nach dem Nachziehen). Qualitätsfilter nach
  dem Vorbild von qwen: 2–12 Wörter, kein Markdown, keine Lobfloskeln, keine
  Slash-/Shell-Befehle — ein Klick kann nichts auto-auslösen. Fehler
  bleiben still leer; ein Turn mit Fehler bekommt keine Chips.
  Settings → 4b: an/aus (standard an) und Anzahl (1–3, standard 2),
  wirken sofort (`preferences.json`: `followup_suggestions`,
  `followup_count`). Abdeckung:
  `test_a_finished_turn_offers_chips_that_fill_the_composer`,
  `test_the_followup_parser_drops_lists_markdown_and_commands`,
  `test_disabling_followups_keeps_the_bar_silent`,
  `test_the_settings_followup_controls_persist`.
- **Der Harness-Wahlfeld im Chat wirkt — qwen bringt seine Tools mit**
  (Owner 2027-01-02: „bei harness qwen sollte das via qwen code tools laufen,
  nur bei nativ Control-Plane only"). Bisher war die Combo in der Chat-
  Toolbar inert (`on_send` fuhr immer die native ChatSession). Jetzt: Harness qwen
  fährt den Turn über `ChatQwenWorker` → `QwenHarness`; qwen's Tool-Runden
  rendern wie im Qwen-Tab. Die erste Antwort trägt qwen's `session_id`
  (neues `qwen_session`-Event aus dem stream-json), die nächste Runde
  läuft per `--resume` in dieselbe Session weiter — im gespeicherten
  `qwen_cwd`, denn qwen findet Sessions nur in ihrem Ordner. Die
  Chat-Historie hält User/Assistant-Text beider Wege. Harness native/auto bleibt
  das Control-Plane-Assistent (eingebaute Tools, Confirm-Dialoge).
  **Approval-Wahlfeld** neben der Harness-Combo (Owner wollte das
  VSCode-Berechtigungssymbol): Ask Approval / Auto Edit / Classifier /
  Full Access (yolo) → `--approval-mode` (`QwenHarness.send(approval_mode=…)`
  schlägt die Env-Variable). Headless kann nicht fragen — ein fragender
  Modus heißt Ablehnung; „Full Access" entspricht VSCode-yolo. Deaktiviert
  (grau) bei native. Persistiert (`chat_approval_mode`, default yolo);
  Qwen-Arbeitsordner in Settings 4b (`chat_qwen_cwd`, leer = Home).
  Gemessen 2027-01-02 (qwen 0.30.6): `run_shell_command` lief mit yolo
  durch, `qwen_session`-Event kam, Antwort = Echo-Output, 13 s.
  Abdeckung: `test_qwen_harness_chat_goes_over_the_harness`,
  `test_the_qwen_chain_resumes_the_same_session`,
  `test_native_harness_stays_control_plane`,
  `test_the_approval_combo_persists_and_gates_on_qwen`.
- **Arbeitsordner pro Chat sichtbar und übernommen** (Owner 2027-01-02:
  „die Arbeitsordner müssen korrekt gesetzt werden — Chats gehören oft zu
  unterschiedlichen Projekten"). Der Ordner-Chip neben dem Approval-Wahlfeld
  zeigt den wirksamen Ordner des Chats (Ordnername, Tooltip = voller Pfad);
  ein Klick öffnet Verlauf + Ordnerdialog (`qwen_cwd_history`, max. 8). Pro
  Chat gemerkt im Session-File (`qwen_cwd`), überlebt Wiederöffnen; lebende
  Qwen-Transkripte zeigen ihren eigenen Ordner. Ein neuer Chat erbt Settings
  4b → zuletzt benutzter Ordner → Ordner der letzten lebenden Qwen-Session
  (Projekt-Übernahme: in dem gerade mit qwen Code gearbeitet wird) → Home,
  aber nie die Kette des alten Chats:
  **New** löscht `qwen_session_id`/`qwen_cwd` (vorher riss „New" die qwen-
  Session und den Projektordner des Vorgängers mit). Grau bei native wie das
  Approval-Wahlfeld.
  Abdeckung: `test_the_cwd_chip_sets_and_shows_the_chat_folder`,
  `test_a_qwen_turn_runs_in_the_chat_folder`,
  `test_a_new_chat_forgets_the_previous_project_chain`,
  `test_a_new_chat_inherits_the_current_qwen_project_folder`,
  `test_the_folder_chip_is_gated_like_the_approval_combo`.
- **Ein Arbeitsgang wird zu einer Zeile** (Owner 2027-01-01: „nach einem
  prompt vieles liest, denkt etc."). Zwischen zwei Antworten stehen Denken und
  Tool-Spuren — in einer langen Session Dutzend hintereinander, und jede für
  sich füllt den Bildschirm mit Kopfzeilen. Ab `GROUP_MIN_ROWS` (3) fasst der
  Feed sie zu einer zugeklappten Zeile zusammen (`StepGroupWidget`,
  `KIND_GROUP`); darunter bleibt jede Zeile für sich. Laufen bleibt der
  Arbeitsgang sichtbar, `done` klappt ihn zusammen (`splice_rows` ersetzt nur
  den betroffenen Bereich, damit Indizes vor ihm — an denen hängen gepinnte
  Karten — bleiben). Aufgeklappt baut die Gruppe ihre Schritte in Brocken
  (3 pro Tick): ein Arbeitsgang mit 50 Tool-Spuren würde sonst auf einen Tick
  den Widget-Bau kosten, den der virtuelle Feed gerade vermieden hat. An der
  grossen Session: 14 301 Zeilen → 7 963, davon 1 352 Arbeitsgänge.
  Abdeckung: `test_a_long_turn_collapses_into_one_step_group`,
  `test_a_replayed_history_groups_the_same_way`,
  `test_expanding_a_group_builds_its_steps`.
- **Scrollgeschwindigkeit einstellbar, Shift + Mausrad springt
  nachrichteweise** (Owner 2027-01-01). Das Feld sitzt in den Settings unter
  „4b · Trace display" (die Chat-Toolbar ist bei 1400 px Breite schon randvoll);
  gespeichert wird `scroll_step` in den Präferenzen, 20–1000 px pro Kerbe,
  Default 120 px — bisher war die Kerbenweite Qt-Festgröße. `Shift + Mausrad`
  über dem Chat springt eine Nachricht weit: eine Nutzer-Blase oder der Block
  dahinter (Denken, Tool-Spuren, Antwort) zählt als eine Nachricht, sonst
  hielt eine Kerbe mittendrin in einem Tool-Lauf. An der grossen Session sind
  das 3 364 Nachrichten unter 14 301 Zeilen. Abdeckung:
  `test_a_wheel_notch_moves_by_the_configured_step`,
  `test_message_anchors_keep_a_turn_together`,
  `test_shift_wheel_jumps_message_by_message`,
  `test_the_settings_scroll_speed_reaches_the_chat_feed`.
- **Ein geöffneter Chat startet bei der letzten Nachricht** (Owner
  2027-01-01: „wenn ich den chat von qwen anklicke, lande ich ganz oben?").
  `_load_session_id` leerte den Feed und spielte den Verlauf ab, sprang
  aber nicht ans Ende. Zusätzlich klebt der Feed jetzt am Boden, während die
  Nachmessung die Transcript-Höhe korrigiert — ein einmaliges Springen
  landete wenige Pixel über dem Ende.
- Der Denk-Block hat jetzt einen **eigenen Akzent** (Owner 2027-01-01:
  „deutlicher markieren"): 3 px violetter Balken links, Titel in Violett
  (anstelle von `palette(mid)`) und ein violetter Rahmen um den aufgeklappten
  Text. Vorher war der zugeklappte Block von Assistant-Output und Tool-Zeilen
  optisch nicht zu unterscheiden.
- **Qwen-Code-Import führt Denken und Tool-Runden getrennt** (Owner
  2027-01-01: „sieht aus als ob beim qwen code ding das thinking nicht
  korrekt erkannt markiert hat"). Qwen trägt den Gedankengang im Part-Flag
  `thought`; der Importer hat alle Parts verkettet, поэтому stood Denken als
  normaler Antworttext im Feed. Er teilt jetzt: `thought` → eigener
  Denk-Block (Schlüssel `thinking`, reine Anzeige — der API-Pfad baut seine
  Nachricht aus `role`/`content`/`tool_calls` neu), `functionCall` →
  `tool_calls`, `tool_result` → Tool-Nachricht. Tool-Ausgaben werden auf
  4 000 Zeichen gekürzt, verwaiste Ergebnisse verworfen. Gemessen über acht
  echte Sessions: 2 847 Denk-Parts, davon **1 514 in Tool-Runden ohne
  Antworttext** — die wären ohne den Tool-Teil weiter verschwunden.
  Abdeckung: `tests/gui/test_qwen_import_feed.py`.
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