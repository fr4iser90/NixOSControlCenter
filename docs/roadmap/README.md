# NCC Autonomer Loop — Control Panel

> Menschlicher Einstieg in den autonomen Weiterbau-Loop. Detail-Protokoll: [autonomous-loop.md](autonomous-loop.md).

## Mentales Modell — warum es keine „Agents zum Starten" gibt

Es gibt **keine Agents, die du wie Apps startest**. Es gibt **Rollen-Verträge** und
**einen Orchestrator** (= **Supervisor**, KI), der den Loop fährt und die Rollen bei
Bedarf als Subagent-Bursts ausstößt. Du bist der **Owner**: Du startest keine Agents,
du orderst **Modi** (Richtung: Ideen sammeln / X bauen / autonom / STOP). Das echte
„Menü" sind die Modi, die du vom Supervisor orderst.

**Saubere Trennung:** Modi (was du ordernst) → Rollen (wer arbeitet) → Dateien (wo es landet).

## Agents (10)

### Orchestrierung (fährt den Loop)

| Agent | Auftrag | Startet |
|---|---|---|
| **Supervisor** (KI) | Orchestrierung, Merge-Verifikation, `rounds.md`, Plateau-Meldung. **Nie Modul-Code.** | immer (Loop) |

### Discovery & Messung — sammeln + dokumentieren, bauen nichts

| Agent | Auftrag | Messung | Startet |
|---|---|---|---|
| **Scout** | Erzeugt Arbeitspunkte **ausschließlich aus Messung**; erweitert `tests/audit/` um Messklassen | Use-Case-Abdeckung, Doku-Drift, Option-Wiring | Plateau / auf Zuruf |
| **Security-Agent** | Scannt `nixos/` auf hardcodierte Secrets/Credentials | Secret-Patterns (Keys, Passwörter, Tokens) → 0-Treffer-Ziel | auf Zuruf / Scout-Runde |
| **Dependency-/Pin-Agent** | Beobachtet nixpkgs-Pins, Flake-Inputs, CVEs | Pin-Drift gegen Upstream | auf Zuruf / periodisch |
| **Hardware-Coverage-Agent** | Misst Hardware-Klassen-Abdeckung (**repo-basiert**, Law 4) | Options-Scan: GPU / Bluetooth / Firmware / Input / WiFi | auf Zuruf |
| **Build-/Repro-Agent** | Evaluiert/baut Config über alle Presets + Blueprints | `nix eval`/`build`-Matrix je Preset | auf Zuruf |
| **Doku/UX-Konsistenz** | Reviewt Endnutzer-Hilfe + Surface-Konsistenz (agent-gestützt) | Substanz-Guard (`thin-doc-usage`) + Urteil-Review: Hilfstext, GUI/TUI/CLI-Konsistenz, Doku↔Code-Drift | auf Zuruf |

*Gemeinsame harte Grenze (Owner-Regel 2026-12-18): Diese Agents **bauen nichts** — sie
messen, finden Lücken, dokumentieren. Gebaut wird ausschließlich über Builder-/Worker-
Wellen nach deinem Greenlight.*

### Bau — nur nach Owner-Greenlight

| Agent | Auftrag | Startet |
|---|---|---|
| **Builder** | Baut **neue** Module/Features aus Build-Items | dein Greenlight |
| **Worker** | Verbessert **bestehende** Module (GUI/TUI/CLI-Addenda) | Backlog-Item |

### Owner (du)

| Agent | Auftrag |
|---|---|
| **Owner** | STOP, Greenlight, deferred-Antworten, `parallel_workers`/`scouts_on_plateau`, manueller Test |

## Modi — wie du steuerst

| Modus (dein Zuruf) | Was der Supervisor tut | Rollen | Landet in |
|---|---|---|---|
| **„Sammle nur Ideen"** | Scout-Runde: messen, sammeln + dokumentieren — **baut nichts** | Scout (+ Spezialisten) | `module-ideas.md` + `backlog.md` |
| **„Bau ⟨Idee⟩"** (Greenlight) | Builder-/Worker-Welle für dieses Item → Gates → Merge | Builder / Worker | Modul-Baum + `rounds.md` |
| **„Autonom weiterbauen"** (AUTO) | voller Loop: messen → nach Regeln dispatchen → integrieren → bis STOP/Plateau | alle, nach Bedarf | alles, automatisch |
| **„⟨Agent⟩ scannen"** („security scannen" usw.) | diesen Spezialisten-Messungs-Agenten starten | Security / Dependency / Hardware / Build / Doku | `backlog.md` + `rounds.md` |
| **„STOP"** | Pause: keine neue Welle | — | `STOP`-Datei |
| **„Fragen beantworten"** | du klärst geparkte `deferred.md`-Fragen | — | `deferred.md` |

**Kein Cron — On-Demand + granular.** Der Loop läuft über **keinen** Scheduler. Du
sagst, was laufen soll („lass 3 Agents auf X/Y/Z laufen" / „autonom weiterbauen"),
ich stoße die Hintergrund-Agents an; sie arbeiten **ohne Downtime**, bis Du sie
stoppst. **Stop ist granular:** „stoppe Agent 2" / „stoppe alle" (ich beende sie per
`task_stop`), „was läuft?" listet die laufenden Agenten + IDs. Die `STOP`-Datei ist
nur der **globale Notaus**, nicht die Feinsteuerung.

## Datei-Landkarte (`docs/roadmap/`)

| Datei | Was | Wer pflegt |
|---|---|---|
| **README.md** (diese Datei) | Control Panel — menschlicher Einstieg | Supervisor (Hand) |
| [autonomous-loop.md](autonomous-loop.md) | Protokoll: Rollen, Dispatch, Prozedur, Regeln | Supervisor (Hand) |
| [module-ideas.md](module-ideas.md) | **Ideensammlung** (gemessene Modul-/Feature-Ideen) — Greenlight von hier | Supervisor (Hand) |
| [backlog.md](backlog.md) | generierte Arbeitsliste (Audit) | **Maschine** (nie Hand) |
| [deferred.md](deferred.md) | geparkte Owner-Fragen/Entscheidungen | Supervisor (Hand) |
| [rounds.md](rounds.md) | Runden-/Wellen-Log (neueste zuerst) | Supervisor (append) |
| [loop-config.json](loop-config.json) | `parallel_workers`, `scouts_on_plateau` | **Owner** |
| `wave-state.json` | Runtime: lebender Wellen-Zustand | Supervisor (Runtime) |
| `STOP` | Runtime: Pause | Owner |

## Skills (was die Rollen lesen — keine eigenen Agents)

| Skill | Wofür |
|---|---|
| [ncc-module-work](../../.agents/skills/ncc-module-work/SKILL.md) | Module editieren/anlegen (Discovery-Helfer, Docs, Migrationen) |
| [ncc-gui-python](../../.agents/skills/ncc-gui-python/SKILL.md) | GUI-Domain-Pages + gui-engine Python |
| [ncc-hard-gates](../../.agents/skills/ncc-hard-gates/SKILL.md) | Hard-Gates vor `nixos/`-Änderungen fahren |
| [ncc-hyprland-rices](../../.agents/skills/ncc-hyprland-rices/SKILL.md) | Hyprland-Rice-Katalog/Collection |

## Aktuelle Ideenlage

**9 Ideen** in [module-ideas.md](module-ideas.md) (7 neue Module + 2 Feature-Ideen),
**nichts gebaut** — Greenlight steht aus. Generierte Arbeitsliste: [backlog.md](backlog.md)
(8 open Items).