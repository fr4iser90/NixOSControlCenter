# voice-control — Architektur

```
Trigger                 Capture            Cloud (Gateway)         Local
─────────               ───────            ─────────────────       ─────────────────
PTT: ncc voice listen ─┐
  (Unix-Socket)        ├→ record_until_silence (webrtcvad, 16 kHz)
openWakeWord-Dauerlauf ┘        │ WAV
                                ▼
                      POST {endpoint}/audio/transcriptions   ← STT (whisper, model "stt")
                                │ Transkript
                                ▼
                      intents.parse (regelbasiert, DE+EN)
                       ├─ builtin: timer / timer_cancel / volume / mute
                       │    └→ argv: systemd-run --user --on-active=N … / wpctl …
                       └─ allowlist: phrases-Match → deklaratives argv
                                │ subprocess.run(argv) — KEINE Shell
                                ▼
                      POST {endpoint}/audio/speech            ← TTS (piper-Stimmen)
                                │ Audio
                                ▼
                      pw-play (temp-Datei) → TTS-Antwort
```

## Module

| Datei | Rolle | Dependencies |
|---|---|---|
| `voice/config.py` | Env-Resolution (`NCC_VOICE_*` → Fallback `NCC_ASSISTANT_*`), Actions-JSON, Endpoint-Normalisierung (/v1), Key-Maskierung | nur Stdlib |
| `voice/duration.py` | DE/EN-Dauerparser (Zahlen, Zahlwörter, „halbe", Summen) → Integer-Sekunden, Cap 30 Tage | nur Stdlib |
| `voice/intents.py` | Wake-Word-Stripping + Regel-Intenten (launch/timer/timer_cancel/volume_up/volume_down/mute/unmute) | nur Stdlib |
| `voice/allowlist.py` | Phrase-Matching + `{{seconds}}`-Interpolation (nur positiver Int) — Voice-Text erreicht nie argv | nur Stdlib |
| `voice/stt.py` | Multipart-Build + Response-Parse (JSON `text`/`transcript`/`result` oder Klartext) + urllib-Call | nur Stdlib (urllib) |
| `voice/tts.py` | Payload-Build + urllib-Call + pw-play-Wiedergabe (temp-Datei, argv) | nur Stdlib |
| `voice/actions.py` | Built-in-argv (timer/timer-cancel/volume/mute), `run_plan` (subprocess ohne Shell), TTS-Antworttexte | nur Stdlib |
| `voice/audio.py` | Mikrofon-Aufnahme bis Stille (VAD-Endec) → WAV-Bytes | sounddevice, webrtcvad, numpy (lazy) |
| `voice/wakeword.py` | PTT-Socket-Server/Client; openWakeWord-Stream-Adapter (ONNX), Modell-Cache-Download | Stdlib; openwakeword+sounddevice+numpy (lazy) |
| `voice/daemon.py` | Pipeline-Orchestrierung + Engine-Loop + Fehlerisolation (ein kaputter Turn tötet den Daemon nicht) | intern |
| `voice/cli.py` | `ncc voice status/say/listen/transcribe`; Socket-first, lokaler Einshot-Fallback | intern |

Bewusst: **der Pure-Logik-Kern ist stdlib-only** → unit-testbar ohne
Audio-Hardware, Netz oder venv (`tests/voice-control/`).

## Nix-Wiring

- `package.nix`: `python3.withPackages [sounddevice webrtcvad numpy]` (+
  openwakeword-Paket nur bei `engine = "openwakeword"`); Daemon-Quelle via
  `runCommand` gestaged (`__pycache__`/`*.pyc` werden beim Staging
  entfernt — ein Pfad-Wert kopiert alles, `.gitignore` wird nicht konsultiert);
  `ncc-voice`/`ncc-voice-daemon`-Wrapper baked die komplette Konfig als
  `NCC_VOICE_*`-Env + **absolute Tool-Pfade** (User-Units haben minimales
  PATH) + DBUS-Session-Bus-Fallback.
- `config.nix`: `systemd.user.services.ncc-voice` (Muster ssh-manager:
  `wantedBy = default.target`, `after = graphical-session.target`,
  `Restart = on-failure`).
- Endpoint/Key: `getModuleConfig "ncc-assistant"` (Law 1) — ein Gateway-Setup
  für Assistant und Voice; Overrides bleiben möglich.

## openWakeWord-Packaging (gemessen 2026-12-22)

nixpkgs 26.11 enthält **weder** `openwakeword` **noch** `tflite-runtime`
(`onnxruntime` ✓, `webrtcvad` ✓, `sounddevice` ✓). v0.6.0 baut aus GitHub
(`fetchFromGitHub`, Hash gebannt) mit `postPatch`, das die
`tflite-runtime`-Zeile aus `setup.py` seddet — die ONNX-Inferenz
(`inference_framework="onnx"`) deckt den Betrieb ab, `speexdsp_ns` (URL-Wheel)
ist lazy/optional und wird nicht installiert. Probe-Build: grün
(`pythonImportsCheck` bestanden, Python 3.14).

Modelle shippt upstream nicht mit: `wakeWord.modelFile` (eigenes/trainiertes
`.onnx`) oder First-Run-Download des vortrainierten `hey_jarvis` nach
`~/.cache/ncc-voice/models/` (`download_models(target_directory=…)`).

## Gateway-Annahmen

Das ai.fr4iser.com-Gateway mirrort `/v1/models` (OpenAI-kompatibel) und listet
`stt` + `tts` (Piper-Stimmen `de_DE-*`/`en_US-*`). Daraus abgeleitet:
STT = `POST {base}/audio/transcriptions` (multipart: `file`, `model`,
`language`), TTS = `POST {base}/audio/speech` (JSON: `model`, `input`,
`voice`). Da interne Wrapper abweichen können, sind **Model-ID, Pfade,
Stimme, Response-Format und Timeout alles Optionen** — anpassen ohne
Code-Änderung.

## Bewusste Nicht-Ziele (v1)

Kein LLM-Intent-Fallback, kein GUI/TUI-Panel, kein Runtime-Confirm, kein
Multi-Timer, keine Always-On-Audio-Aufzeichnung ohne explizites
`engine = "openwakeword"`.