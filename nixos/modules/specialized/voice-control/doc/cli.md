# voice-control — CLI

**Status:** `compliant`

`ncc voice` — Voice-Steuerung (Manager-Registrierung über cli-registry,
Script: `ncc-voice`-Wrapper aus `package.nix`).

## Verbs

| Verb | Bedeutung |
|---|---|
| `ncc voice status` | Service-Status, Engine, Socket, Gateway (Key maskiert), STT/TTS-Konfig, Allowlist-Übersicht |
| `ncc voice say TEXT` | Text direkt per TTS vorlesen (Gateway + lokaler Abspieler) |
| `ncc voice listen [--no-exec]` | Ein Voice-Turn: Aufnahme → STT → Intent → Aktion → TTS-Antwort. `--no-exec`: ohne Aktion |
| `ncc voice transcribe` | Wie `listen`, erzwingt ohne Aktion (nur Transkript) |

## Verhalten

- `listen`/`transcribe` reden zuerst mit dem laufenden Daemon (Unix-Socket
  `$XDG_RUNTIME_DIR/ncc-voice.sock`). Läuft kein Daemon, wird der Turn
  **lokal** als Einshot ausgeführt (braucht dann die Audio-Abhängigkeiten im
  CLI-Kontext — sonst klare Fehlermeldung).
- Exit-Codes: `0` ok · `1` Turn/Aktion/TTS fehlgeschlagen · `2` Konfiguration
  ungültig.
- Konfiguration kommt aus `NCC_VOICE_*`-Env, die der Wrapper aus dem
  systemConfig-Leaf baked (Endpoint/Key erben von ncc-assistant, sofern hier
  nicht überschrieben).

## Surface Ownership

- CLI: dieses Modul (`commands.nix` → `ncc voice`).
- Daemon: User-Service `ncc-voice` (`config.nix`), Logs:
  `journalctl --user -u ncc-voice`.
- Kein TUI, kein GUI-Panel in v1 (No-GUI-contract dieser Welle — bei Bedarf
  separat).