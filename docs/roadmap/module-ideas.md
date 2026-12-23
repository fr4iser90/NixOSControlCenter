# Modul- & Feature-Ideen — Ideensammlung des autonomen Loops

<!-- Diese Datei pflegt der Supervisor von Hand. Sie ist DER einzige Ort für alle
     gesammelten Ideen — sauber getrennt von:
       - `backlog.md`  = audit-generierte Arbeitsliste (Maschine, nie von Hand pflegen)
       - `rounds.md`   = Runden-/Wellen-Log (Historie)
       - `deferred.md` = geparkte Owner-Entscheidungen
     Ablauf: Scout misst → Idee landet hier (mit Beleg) → Owner greenlightet von hier
     → Builder-/Worker-Welle.
     Eine Idee in dieser Datei ist NICHT beauftragt — gebaut wird erst nach explizitem
     Owner-Greenlight (Vertrag: `autonomous-loop.md`, Scout-Zeile „Harte Grenze"). -->

**Stand:** 2026-12-23 (Voice in ncc-assistant integriert) · **10 Ideen — 1 gebaut (in ncc-assistant), 9 offen** · Greenlight für die übrigen steht aus

## Owner-Entscheidungen

| Idee | Entscheidung | Datum |
|---|---|---|
| voice-control | Owner-Wunsch 2026-12-22 → Greenlight „bau voice-control" → **gebaut** → Owner-Direktive 2026-12-23: in ncc-assistant integriert (Agent-Hirn statt Allowlist), Modul entfernt | 2026-12-23 |
| bluetooth | **eigenes Modul** | 2026-12-18 |
| firmware-manager | **eigenes Modul** | 2026-12-18 |
| printing | **offen** — keine Bau-Entscheidung („nichts bauen!!!") | 2026-12-18 |
| power-manager | offen — konsolidieren mit features.md „[~] Deeper CPU power" oder separat? | — |
| Greenlight (gesamt) | steht aus — Owner entscheidet, welche Ideen zu Wellen werden | — |

## A) Neue Module (7) — gemessen von Scout 1, `check_use_case_coverage`

Backlog-Item-IDs stehen in `backlog.md` (audit-generiert). Alle Belege wurden vom
Supervisor einzeln nachgemessen (Keyword-0-Treffer in `nixos/`, Datei-Exists-Check).

### 1. backup-manager — Score 8
- **Lücke:** Kein Modulteil verdrahtet User-Data-Backup (borg/restic).
- **Beleg:** borgmatic/restic/borgbackup = 0 Modultreffer; einziger Borg-Stack = `custom/example_borg_backup.nix` (manuell kopieren); install-wizard verspricht „backup tools" (Server-Basis, `SETUP_FEATURES`), `install-bases/server.nix` hat aber `packageModules=[]`.
- **Aktion (Builder):** neues opt-in Modul (`enable=false`) — Backup-Jobs deklarieren (Quellen, Ziel lokal/NAS, Zeitplan, Encryption) + `ncc backup run|status|restore`.
- **Backlog-ID:** `backup-manager/use-case-gap/backup-user-data` · **Status:** open, nicht grünlicht

### 2. vpn-manager — Score 7
- **Lücke:** kein VPN — das network-Modul deckt nur NM/WiFi/Firewall/DNS/hostname.
- **Beleg:** wireguard/tailscale = 0 Treffer in `nixos/`.
- **Aktion (Builder):** opt-in VPN-Modul — WireGuard (Schlüsselgenerierung, Peer-Verwaltung, Firewall-Integration über network-API) und/oder Tailscale; `ncc vpn status|peer …`.
- **Backlog-ID:** `vpn-manager/use-case-gap/vpn-remote-access` · **Status:** open, nicht grünlicht

### 3. storage-manager — Score 6
- **Lücke:** kein Filesharing/NAS (samba/cifs/nfs), keine Mount-Verwaltung nach der Installation.
- **Beleg:** samba/cifs/nfs/autofs = 0 Modultreffer; `fileSystems` nur in install-wizard (Install-Partitionierung) + nixify-ISO; `custom/example_borg_backup.nix:28-33` mountet das NAS per Hand (cifs).
- **Aktion (Builder):** opt-in storage-Modul — Mounts deklarieren (Device/UUID, fsType, automount) + optional Samba-Shares; `ncc storage mounts|shares`.
- **Backlog-ID:** `storage-manager/use-case-gap/file-sharing-nas` · **Status:** open, nicht grünlicht

### 4. power-manager — Score 5
- **Lücke:** keine Power-Verwaltung (TLP/power-profiles-daemon/auto-cpufreq, Suspend/Lid).
- **Beleg:** tlp/auto-cpufreq/power-profiles-daemon = 0 Treffer.
- **Aktion (Builder):** klein, opt-in — Power-Profile, Suspend-bei-Lid, Battery-Schwellen; detektionsgetrieben (Laptop vs. Desktop).
- **Offene Owner-Frage:** konsolidieren mit features.md „[~] Deeper CPU power / frequency UX" oder separat?
- **Backlog-ID:** `power-manager/use-case-gap/laptop-power` · **Status:** open, nicht grünlicht

### 5. printing — Score 5
- **Lücke:** kein Drucken/CUPS — null Konfiguration; install-wizard-Text behauptet „printer support" für die desktop-Basis.
- **Beleg:** cups/cupsd/services.printing = 0 Treffer in `nixos/`.
- **Aktion (Builder):** klein, opt-in — `services.printing` + Treiber-Pakete + Status-Fläche.
- **Owner:** Platzierung offen (eigenes Modul vs. packages-Set + desktop-Komponente) — zurückgestellt („nichts bauen").
- **Backlog-ID:** `printing/use-case-gap/printing` · **Status:** open, nicht grünlicht

### 6. bluetooth — Score 4
- **Lücke:** kein Bluetooth-Stack/-Gerätemanagement (bluez) — nur eine Firmware-Kommentar-Erwähnung im hardware-Modul.
- **Beleg:** bluez/hardware.bluetooth = 0 Code-Treffer (`hardware/default.nix:27` „Bluetooth" ist Kommentar — scan-gestrippt). Gaming-Use-Case: BT-Kopfhörer/Controller.
- **Aktion (Builder):** `services.bluetooth` + Pairing-/Geräte-Fläche + `ncc bluetooth …`.
- **Owner:** **eigenes Modul** (2026-12-18).
- **Backlog-ID:** `bluetooth/use-case-gap/bluetooth-devices` · **Status:** open, Platzierung entschieden, nicht grünlicht

### 7. firmware-manager — Score 4
- **Lücke:** keine Firmware-Updates (fwupd/LVFS) — das hardware-Modul macht nur Erkennung/Treiber-Konfig.
- **Beleg:** fwupd/lvfs = 0 Treffer in `nixos/`.
- **Aktion (Builder):** klein, opt-in — `services.fwupd` + Update-Prüf-Fläche (könnte auf system-manager-Update-Tooling aufsetzen).
- **Owner:** **eigenes Modul** (2026-12-18).
- **Backlog-ID:** `firmware-manager/use-case-gap/firmware-updates` · **Status:** open, Platzierung entschieden, nicht grünlicht

## B) Feature-Ideen für bestehende Module (2) — gemessen von Scout 2, Report-Ebene (noch kein Audit-Check)

### 8. ai-workspace — echte lokale-LLM-Fähigkeit freischalten (Builder-Scale-Erweiterung)
- **Lücke:** genau **eine** User-Option (`enable`; `_version`/`_dependencies`/`_conflicts` sind internal). Ein einziger Bool gated den ganzen Stack all-or-nothing: ollama + open-webui, milvus + etcd + minio + postgres (`containers/databases/`), FastAPI-REST `ai-api` + `ai-service`-User, Training-Container mit `ai-train`-CLI (`containers/training/`). Keine CLI/GUI/TUI-Fläche (no-CLI dokumentiert).
- **Beleg (alles nachgemessen):** `options.nix` (1 User-Option); `default.nix:9-13` (Stack-Gate); AMD-only-Hardcode `/dev/dri/card1` (`containers/ollama/default.nix:19,23,31`), `HSA_OVERRIDE_GFX_VERSION=10.3.0` + `ROCR_VISIBLE_DEVICES=0` (`ollama/default.nix:26,27` + 3 aktive Training-Container).
- **Security-Befund (hardcodierte Credentials):** `OPENAI_API_KEY="sk-123456789"` (`containers/ollama/default.nix:43`); `minioadmin/minioadmin` (`containers/databases/vector/default.nix:25-26,42-43`); **Supervisor-Zusatzfund:** `chronicle/cloud/s3.nix:61-62` exportiert dieselbe `minioadmin`-Credential-Klasse.
- **Aktion (bei Greenlight):** Secrets-Fix zuerst, dann Per-Komponenten-Booleans (`ollama`, `webui`, `vectorDb`, `training`, `api`) + GPU-Device-Option. Keine Monolith-Fläche bauen.
- **Status:** Report-Ebene — kein Audit-Check, nicht grünlicht

### 9. audio — Install-Wizard-Audio-Auswahl ist tot; kein NCC-Konfigpfad (kleiner Worker-Fix)
- **Lücke:** `config-writer.nix` `write_audio_config` schreibt den Key `audio` nach `core/base/audio` — das audio-Modul deklariert aber `system` (enum `pipewire`/`pulseaudio`/`alsa`/`none`, default `pipewire`, `options.nix`) und hat keine `audio`-Option → der Key wird nicht konsumiert, PipeWire gewinnt immer. (`write_desktop_config` schreibt similarly `audio` nach `core/base/desktop` — verifiziert: `desktop/options.nix` hat 0 audio-Optionen.)
- **Folge:** Wer PulseAudio/ALSA will, hat keinen funktionierenden NCC-Pfad (Wizard-Auswahl wirkungslos, keine audio-CLI/GUI).
- **Aktion (Worker):** statt `audio` den Key `system` schreiben (oder `audio`-Alias ergänzen); optional audio-Picker im Wizard zeigen. Audio ist „config-only by design" → volle Fläche = Bloat.
- **Status:** Report-Ebene — kein Audit-Check, nicht grünlicht

## C) Owner-Wunsch (2026-12-22, kein Scout-Score) — voice-control

### 10. voice-control — Sprachsteuerung des PCs (Wake-Word → STT → Aktion → TTS)
- **Herkunft:** Owner hat das Feature am 2026-12-22 direkt gewünscht (opt-in, Sprache
  einstellbar, Default `de`): „Jarvis, bitte starte WoW forever", „Jarvis, stell ein
  Timer für 1 Stunde" — und per Sprache antworten lassen.
- **Lücke:** kein Voice-Pfad im Repo. `ncc-assistant` hat zwar einen MCP-Server, aber
  rein config-skopiert (`core/runtime/mcp_server.py`: apply/validate/preflight/memory/
  knowledge — **kein Shell-Tool**); „Computer Use" gibt es nur über Agent-Harnesse
  (`nixos/custom/example_*_harness.nix`).
- **Beleg (gemessen 2026-12-22):** piper/openwakeword/porcupine/webrtcvad/silero =
  0 Datei-Treffer in `nixos/`; `whisper` = 1 Treffer, aber nur Doku
  (`stack-manager/doc/setup-flow.md:76`, compute-llm-x86-Tabellenzeile). Einzige
  Voice-Spur bisher: `chronicle/doc/roadmap.md:667-669` („Voice control" als
  Phase-9+-Idee 2027-2028). **Backend existiert bereits out-of-band:** Owner-AI-Layer
  auf Jarvis betreibt `stt` (whisper.cpp) + `tts` (piper), beide ok (Owner-Live-Status
  2026-12-22) — es fehlt nur der Client/Orchestrator auf dem PC.
- **Aktion (Builder, bei Greenlight):** opt-in Modul (oder ncc-assistant-Erweiterung):
  - **Trigger:** Wake-Word **einstellbar + trainierbar** (Owner-Wunsch) —
    openWakeWord (eigene Modelle trainierbar) oder Porcupine als Kandidaten;
    Fallback/ergänzend Push-to-Talk-Hotkey (Wayland-tauglich).
  - **Pipeline:** VAD (silero/webrtcvad) → Aufnahme → STT via Jarvis-whisper.cpp-HTTP
    (`voice.language`) → Intent-Mapping via LLM-Tool-Calling → **Action-Allowlist** →
    TTS-Antwort via Jarvis-piper → lokale Wiedergabe (pw-play).
  - **Allowlist-Beispiele:** App-Start (`steam steam://run/<appid>`, Non-Steam-Shortcuts;
    GW2 = AppID 1284210), Timer (`systemd-run --user` + `notify-send`),
    Volume/Media-Keys.
  - **Config:** `voice.enable=false` (opt-in), `voice.language="de"`, `voice.wakeWord`,
    `voice.allowlist`; destruktive Aktionen immer mit Confirm.
- **Security:** Voice darf **nie** freien Shell-Zugang bekommen — nur Allowlist, sonst ist
  „Jarvis, lösche …" ein Sicherheitsloch.
- **Status:** **gebaut → integriert** — 2026-12-22 als eigenes Modul
  `specialized/voice-control` gebaut; Owner-Direktive 2026-12-23: „kein eigenes
  Modul, in ncc-assistant, Qwen Code als Harness". Kernänderung: die
  Regel-Engine (Allowlist/Intents) **fällt zugunsten des Agent-Hirns** —
  der Transkript-String geht 1:1 an `voice.agent.harness` (qwen = Qwen Code)
  bzw. den Assistant-Agenten; Multi-Aktionen wie „Terminal Sleep 20M +
  suspend danach" funktionieren. Sicherheit: die Agent-Laufzeit gilt
  unverändert (Grant-/Confirm-Decken der Hosts — keine Umgehung über Voice).
  Modul `voice-control` entfernt; das Feature lebt als `ncc-assistant.voice`
  (Optionen + `ncc ai voice` + Service `ncc-voice`). Details:
  `ncc-assistant/CHANGELOG.md` + `rounds.md` (Wellen 2026-12-22/23).

## D) Geprüft & verworfen (keine Lücke — nicht erneut aufführen)

Aus der breiten Messung von Scout 2 (bottom-up über alle 26 Module):
- **boot / localization:** config-only **by design** — keine Lücke.
- **vm „no create verb":** Creation ist **deklarativ** über `machines/` (`usage.md:131`) — by design.
- **packages gaming set** (steam/lutris/heroic/mangohud/wow-guided): adequat für den GW2/Proton-Use-Case des Owners.
- **system-manager collectors (4/10), lock-manager/chronicle dead options, TUI-Parität über 9 Module:** bereits deferred/tracked in `deferred.md` — nicht erneut gesammelt.

## Querverweise

- **Arbeitsliste (8 open Items):** `backlog.md` (audit-generiert; 7 Modul-Ideen + 1 Cleanup-Item `install-wizard/wizard-dead-write` — das ist ein Bugfix, keine Idee).
- **Komplette Scout-Reports:** `rounds.md`-Eintrag „2026-12-18 17:26 UTC".
- **Protokoll:** `autonomous-loop.md` — „Rollen & Dispatch" (Scout = sammeln + dokumentieren, kein Bau; Owner-Greenlight).