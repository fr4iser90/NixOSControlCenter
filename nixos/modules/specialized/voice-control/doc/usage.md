# voice-control — Nutzung

Sprachsteuerung des PCs: **Trigger → Aufnahme → STT → Intent → Aktion →
TTS-Antwort**, über das OpenAI-kompatible Gateway (Modelle `stt`/`tts`,
z. B. ai.fr4iser.com). Opt-in — nichts läuft, bis `enable = true` gesetzt ist.

## Aktivieren

```nix
# systemConfig/modules/specialized/voice-control/config.nix (Leaf)
{
  enable = true;
  language = "de";

  # Gateway: endpoint/apiKeyFile/apiHeaderName = null → ncc-assistant-Werte.
  # Wer das Gateway einmal im Assistant konfiguriert hat, muss hier nichts setzen.

  actions = [
    {
      name = "gw2";
      phrases = [ "guild wars" "gw2" ];
      argv = [ "steam" "steam://run/1284210" ];
    }
    {
      name = "firefox";
      phrases = [ "firefox" ];
      argv = [ "firefox" ];
    }
  ];
}
```

Danach wie immer: `ncc system-update --local …/nixos`. Der Daemon läuft als
User-Service `ncc-voice` (`systemctl --user status ncc-voice`).

## Bedienen

### Push-to-Talk (Default-Engine)

Der Daemon lauscht auf einen Unix-Socket (`$XDG_RUNTIME_DIR/ncc-voice.sock`).
Jede Aktion startet mit:

```bash
ncc voice listen            # aufnehmen → transkribieren → Aktion → TTS-Antwort
ncc voice listen --no-exec  # nur Transkript, keine Aktion
ncc voice transcribe        # nur Transkript
```

Bequem: beliebigen Compositor-Hotkey darauf binden (Hyprland:
`bind = CTRL, V, exec, ncc voice listen`). Halten ≠ Press — getriggert wird
pro Aufruf; die Aufnahme endet von selbst bei Stille (`vad.silenceMs`).

### Wake-Word „Jarvis" (openWakeWord)

```nix
wakeWord = {
  engine = "openwakeword";
  model = "hey_jarvis";        # vortrainiertes Modell (erster Lauf: Cache-Download)
  # modelFile = "/pfad/zum/eigenen.modell.onnx";  # eigenes trainiertes Modell
  sensitivity = 0.5;
};
```

Dauerlauschen am Mikrofon; bei Detektion läuft automatisch dieselbe Pipeline.
Modelle sind **nicht** Teil des Nix-Builds (upstream liefert keine):

- **Vortrainiert:** beim ersten Start lädt der Daemon `hey_jarvis` (ONNX) nach
  `~/.cache/ncc-voice/models/` (Netzwerk nötig, nur einmalig).
- **Eigens trainiert:** openWakeWord-Training (Repo `dscripka/openWakeWord`,
  Notebook `training/openwakeword_training.ipynb`) → `.onnx`-Datei per
  `wakeWord.modelFile` setzen. Das ist der Weg für jeden eigenen Begriff.

Ohne Modell und ohne Netz: der Service startet nicht und sagt im Journal, was
zu tun ist (`journalctl --user -u ncc-voice`).

### Antworten hören / Testen

```bash
ncc voice say "Hallo Test"   # TTS direkt gegen das Gateway
ncc voice status             # Service, Engine, Gateway (Key maskiert), Aktionen
```

## Was der Daemon versteht (regelbasiert, DE+EN)

| Sagst du … | Passiert … |
|---|---|
| „Jarvis, starte wow forever" | Allowlist-Match (Phrase) → deren `argv` |
| „Jarvis, stell einen Timer für 1 Stunde" | `systemd-run --user --on-active=3600` + Benachrichtigung |
| „Jarvis, Timer abbrechen" | transienten Timer-Unit stoppen |
| „Jarvis, lauter / leiser" | `wpctl set-volume` ±5 % |
| „Jarvis, stumm / Ton an" | `wpctl set-mute` toggle |
| Unbekanntes | TTS: „Befehl nicht verstanden." |

Dauer-Wörterbuch: Ziffern, deutsche + englische Zahlwörter, `halbe stunde`
(=1800), `1,5 stunden`, `1 hour 30 minutes` (Summe). Cap: 30 Tage.

## Security-Modell (bewusst eng)

- **Allowlist ist die einzige Tür:** Aktionen sind deklarative Nix-Optionen
  (`name`/`phrases`/`argv`). Voice-Text wird nur gematcht, **nie** in `argv`
  interpoliert. Einzige Ausnahme: `{{seconds}}` — ersetzt durch den geparsten
  **Integer** (Timer); ohne gültige Sekunde matcht die Aktion nicht.
- **Kein Shell-Zugang:** Ausführung immer `subprocess.run(argv)` ohne Shell —
  „Jarvis, lösche …" ist strukturell unmöglich, außer du legst die Aktion
  selbst in die Allowlist.
- **Key bleibt lokal:** API-Key kommt aus Env/Key-File (wie beim Assistant),
  `ncc voice status` maskiert ihn.
- **PTT-Default:** die Standard-Engine lauscht nie dauerhaft am Mikrofon.

## Fehlersuche

| Symptom | Ursache / Fix |
|---|---|
| `ncc voice listen`: „Voice-Turn fehlgeschlagen" | Mikrofon? `pactl/wpctl`-Default-Source? STT erreichbar? |
| STT HTTP 401/403 | Gateway-Key — `ncc ai`-Endpoint/Key konfigurieren oder hier überschreiben |
| openwakeword: Modell-Fehler | `wakeWord.modelFile` setzen oder Netz für Cache-Download erlauben |
| Keine TTS-Antwort | `ncc voice say "test"` — Abspieler `pw-play` (PipeWire) vorhanden? |
| Aktion fehlt | Phrase zu spezifisch? `ncc voice status` listet die Allowlist |

## Grenzen (bewusst nicht in v1)

- Kein LLM-Intent-Fallback (deterministisch statt probabilistisch) — Welle 2.
- Kein GUI-Panel — nur CLI + Service.
- Kein Runtime-Confirm-Dialog (die Allowlist ist die Vorab-Freigabe).
- Ein Timer-Slot (`ncc-voice-timer`), kein Wecker-Weck-Verhalten über Reboot
  hinaus (transiente Unit).