# Autonomous Build Loop — Wave Orchestration Protocol

Goal: continuously improve NCC end-user-friendliness (GUI / TUI / CLI / docs /
tests) **without human goal input**. Work is discovered by measurement
(`tests/audit/`), executed by a **wave of parallel workers**, integrated by a
**supervisor**. The owner intervenes only via `STOP`, the worker count in
`loop-config.json`, owner questions in `deferred.md`, and the manual test of
the integrated branch.

## Control files

| File | Role | Tracked |
|------|------|---------|
| `docs/roadmap/README.md` | **Control Panel** — menschlicher Einstieg: Agent-Index, Modi, Datei-Landkarte | ja |
| `docs/roadmap/loop-config.json` | `parallel_workers` = Worker pro Welle (Owner-Einstellung) | ja |
| `docs/roadmap/backlog.md` | generiert vom Audit — nie von Hand pflegen | ja |
| `docs/roadmap/deferred.md` | geparkte Item-IDs mit Grund/Frage | ja |
| `docs/roadmap/rounds.md` | Runden-/Wellen-Log (append, neueste zuerst) | ja |
| `docs/roadmap/module-ideas.md` | **Ideensammlung** — alle gemessenen Modul-/Feature-Ideen an einem Ort (Beleg + Owner-Entscheidung); Owner-Greenlight holt sich von hier. Sauber getrennt von `backlog.md` (generierte Arbeitsliste). Hand-Pflege (Supervisor) | ja |
| `docs/roadmap/STOP` | pausiert: keine neue Welle | nein (Runtime) |
| `docs/roadmap/wave-state.json` | lebender Wellen-Zustand (siehe Supervisor) | nein (Runtime) |

## Rhythmus — On-Demand, kein Cron

**Kein Scheduler, kein Cron-Heartbeat** (Owner-Regel 2026-12-18: „cront entfernen").
Der Owner startet Arbeit per Zuruf („lass 3 Agents auf X/Y/Z laufen" / „autonom
weiterbauen"); der Supervisor stößt Hintergrund-Agents an, die **ohne Downtime**
arbeiten, bis der Owner sie stoppt.

- Eine Welle = bis zu `parallel_workers` Hintergrund-Agenten, je einer in
  einem isolierten Git-Worktree (`isolation: "worktree"`), mit **disjunkten
  Schreib-Scoopes** (verschiedene Module).
- Worker-Fertigmeldung kommt als Completion-Notification → Supervisor
  integriert **sofort** und startet **sofort** die nächste Welle.
- **Granularer Stop (Owner-Regel):** der Owner nennt einzelne Agenten („stoppe
  Agent 2" / „stoppe alle") → der Supervisor beendet sie per `task_stop`;
  „was läuft?" listet sie (Id + Auftrag). Die `STOP`-Datei ist nur der **globale
  Notaus** (keine neue Welle, keine Integration) — nicht die Hauptsteuerung.
- Ehrliche Slot-Rechnung: `parallel_workers` Worker belegen bis zu N Slots
  **während ihrer Inferenz-Bursts**; Gate-Läufe sind lokal (0 Slots). Keine
  künstliche Auslastung — der Server soll Arbeit machen, nicht Kunstlast.

## Rollen & Dispatch (wer arbeitet wann an was)

Rollen sind **Verträge** (Prompt + Schreib-Scope + Pflicht-Gates), keine
dauerhaften Prozesse — jeder „Agent" ist ein Subagent-Burst des Supervisors.
Die Zuordnung wird pro Item getroffen und im `role`-Feld von `wave-state.json`
sowie in `rounds.md` festgehalten (auditierbar).

| Rolle | Auftrag | Schreib-Scope | Pflicht-Gates |
|---|---|---|---|
| **Supervisor** | Orchestrierung, Merge-Verifikation, `rounds.md`, Plateau-Meldung. Schreibt **nie** Modul-Code. | `docs/roadmap/` + Merge-Commits | volle Suite nach Merges |
| **Scout** | Erzeugt Arbeitspunkte **ausschließlich aus Messung** — nie aus Erfindung. Erweitert `tests/audit/` um Messklassen, misst Use-Case-Abdeckung (Gaming/Desktop/Server/Headless × Module), liefert Items mit Beleg (Messung + `file:line`) oder parke Produkt-Entscheidungen nach `deferred.md`. **Harte Grenze (Owner, 2026-12-18): Der Scout sammelt + dokumentiert Ideen — er baut nichts.** Kein Modul-/Feature-Code, keine Bau-/Platzierungs-Fragen an den Owner; gebaut wird ausschließlich über eine Builder-Welle nach explizitem Owner-Greenlight auf die dokumentierte Idee. | nur `tests/audit/` + `docs/roadmap/` | `bash tests/audit/run-audit.sh` → exit 0 |
| **Builder** | Baut **neue Module/Features** aus Build-Items (Scout- oder Audit-Fund). | neuer Modul-Baum / Feature-Scope | `validate-module-shape` + volle Suite |
| **Worker** | Verbessert **bestehende** Module. Surface-Addendum je Item-Klasse (unten). | ein Modul (disjunkt pro Welle) | je Addendum |
| **Owner** | STOP, deferred-Antworten, `parallel_workers`/`scouts_on_plateau`, **Greenlight für neue Module** (Builder-Wellen), manueller Test. | — | — |

### Spezialisierte Messungs-Agents (Discovery — bauen nichts)

Fünf spezialisierte Messungs-Agents. Sie teilen die harte Grenze des Scouts
(**sammeln + dokumentieren, bauen nichts** — Owner-Regel 2026-12-18) und laufen in
einer Scout-Runde wie dieser (**disjunkte Messklassen**); jeder hat eine eigene
Messklasse + eigene Fokus-Fläche. Der Owner kann einzelne per Modus starten
(„⟨Agent⟩ scannen").

| Agent | Messklasse | Gate | Fund-Landkarte |
|---|---|---|---|
| **Security-Agent** | Secret-/Credential-Pattern in `nixos/` (API-Keys, Passwörter, Tokens, hardcodierte Container-Creds) → 0-Treffer-Ziel | Secret-Scan → 0 Findings (oder dokumentierte Findings) | `backlog.md` (Audit-Check) + `rounds.md`; **akuter Befund (lebende Secrets) → sofortiger Owner-Report** |
| **Dependency-/Pin-Agent** | nixpkgs-Pin-Drift gegen Upstream, Flake-Inputs, bekannte CVEs | Pin-Audit-Report → exit 0 | `backlog.md` + `rounds.md` |
| **Hardware-Coverage-Agent** | Hardware-Options-Abdeckung gegen übliche NixOS-Hardware (GPU/Bluetooth/Firmware/Input/WiFi) — **repo-basiert** (Law 4: kein Live-Host) | Options-Coverage-Scan → exit 0 | `backlog.md`; Modul-Lücken zusätzlich → `module-ideas.md` |
| **Build-/Repro-Agent** | `nix eval`/`build` über alle Presets (desktop/server/jetson/fr4iser-home) + Blueprints | Eval-/Build-Matrix → exit 0 | `backlog.md` (Eval-Fehler) + `rounds.md` |
| **Doku/UX-Konsistenz** | Endnutzer-Freundlichkeit ganzheitlich: Doku-Substanz (Audit-Guard `thin-doc-usage`), Surface-Konsistenz (GUI/TUI/CLI), Doku↔Code-Drift jenseits der strukturellen Sync. Substanz regex-gemessen; Qualität/Konsistenz = **agent-gestützte Urteil-Review** (Messung 2026-12-18: Doku über 26 Module gesund — Median 1805 Z., 0 dünne usage.md → bewusst kein Rauschen-Check) | Audit-Guard → exit 0 + Agent-Review | `backlog.md` + `rounds.md`; UX-Lücken → `module-ideas.md` |

**Gemeinsamer Vertrag** (wie Scout): Schreib-Scope nur `tests/audit/` (Messklassen) +
`docs/roadmap/` (Reports) — nie Modul-Code. Finds werden Audit-Checks → Backlog-Items;
Modul-/Feature-Lücken zusätzlich in `module-ideas.md`. Überlappung mit bestehenden
Audits wird **verfeinert, nicht dupliziert** (Hardware ≈ Systematisierung von
`use-case-gap`; Build ≈ Vervollständigung von `validate-nix-module-eval` zur vollen
Preset-Matrix).

### Surface-Addenda (Worker-Vertrags-Zusätze)

Kein separater Pool — ein Worker-Pool, der pro Item-Klasse das Addendum
bekommt. Grund: Schreib-Scoopes bleiben modul-disjunkt (konfliktfreie Merges),
und die Slots sind knapp; zwei Pools würden Kapazität fragmentieren. Das
Addendum ist **verbindlicher** Teil des Worker-Prompts.

| Addendum | Inhalt | Gate-Nachweis |
|---|---|---|
| **GUI** | `.agents/skills/ncc-gui-python/SKILL.md` lesen; DomainPage-`load`-Protokoll; Catalog-Invariants; neuer Qt-Smoke → Datei unter `tests/gui/` **UND** Eintrag in der `run`-Liste von `tests/gui/validate-gui-python.sh` (sonst läuft er nie); Lauf mit `NCC_GUI_PYTHON=$(nix-build --no-out-link tests/gui/python-env.nix)/bin/python`; keine Live-Catalog-Eval im Hot-Path. | `validate-gui-catalog`, `validate-gui-hotpath`, `gui-python` |
| **TUI** | Go-Framework-Kopien **byte-identisch** (`cmp` gegen das ssh-manager-Set); direkt `createTuiScript` (nicht `createTuiBinary` für Skripte); headless-first (Server-Use-Case); `builtins.pathExists` mit Path-Konkatt (`modulePath + "/ui/tui/model.go"`), **nie** `"${modulePath}/suffix"` (Store-Interferenz → Eval-Fehler). | `validate-gofmt`, volle Suite |
| **CLI/Doku** | `commands.nix` ↔ `doc/cli.md` synchron; Arguments-Hygiene; CHANGELOG-`[Unreleased]`-Bullet bei Modul-Code. | `validate-module-surfaces`, `validate-cli-manager-args` |
| **Builder** | `docs/developing/new-module.md`; `template-config.nix` + `ai/manifest` + `doc/{usage,cli}.md`-Skelett; Migrationen nur bei Host-Cleanup (Law 7); Version-Tracks (`currentVersion`/`configVersion` vs. `_module.metadata.version`) getrennt. | `validate-module-shape`, volle Suite |

### Dispatch-Regeln (für den Supervisor)

1. **Backlog hat Items** → alle Slots an Worker; Item-Klasse entscheidet
   Builder vs. Worker + Addendum. Verschiedene Module pro Welle,
   deferred-IDs überspringen (bestehend).
2. **Backlog leer (Plateau)** → Scout-Runde: bis zu `scouts_on_plateau`
   Scouts mit **disjunkten Messklassen** (z. B. Use-Case-Abdeckung ‖ Doku-Code-
   Drift ‖ Option-Wiring), nie mehr (Ideen-Qualität kollabiert bei Parallelen
   ohne Mess-Klasse). Scout-Items landen als frischer Backlog für die nächste
   Welle. Modul-/Feature-Ideen aggregiert der Supervisor zusätzlich in
   `module-ideas.md` — der einzige Ort für das Owner-Greenlight, sauber getrennt
   vom audit-generierten Backlog.
3. **Scout findet nichts Messbares** → Plateau bestätigt, `status: idle`
   (bestehendes Verhalten — „nie Arbeit erfinden").
4. **Neues Modul aus Scout** nur mit benanntem Use-Case-Loch + Nachweis, dass
   kein bestehendes Modul (von 26) es abdeckt → der Scout **dokumentiert** das
   Item im Backlog (Beleg + Builder-Aktion) — **kein Bau ohne explizites
   Owner-Greenlight** (Owner-Regel 2026-12-18: „Scouts sollen nichts bauen").
   Bau-/Platzierungs-Fragen stellt der Supervisor erst nach dem Greenlight,
   nie in der Scout-Runde. Bloat-Regel: granular, opt-in.

Bewusst **KEINE** Rollen (Vermeidung von Bloat/Koordination): Verifier (→
Supervisor-Verifikation Schritt 4a), Release/Deploy (→ nur Owner, Law 4),
Test-Autor (→ jeder Worker liefert den Regressionstest mit, Law 8), Doku-Autor
(→ gated, reitet am Modul-Worker), Migrations-Autor (→ in Builder, Law 7).

## Modi (Owner-Schnittstelle)

Der Owner startet keine Agents direkt — er orderst **Modi**. Der Supervisor führt sie
aus (dispatcht Rollen) und hält es in `rounds.md` fest. Vollständige Tabelle im
menschlichen [README.md](README.md); Kurzform:

| Modus (Zuruf) | Aktion |
|---|---|
| **„Sammle nur Ideen"** | Scout-Runde (messen, sammeln + dokumentieren — **baut nichts**) → `module-ideas.md` + `backlog.md` |
| **„Bau ⟨Idee⟩"** (Greenlight) | Builder-/Worker-Welle für dieses Item → Gates → Merge |
| **„Autonom weiterbauen"** (AUTO) | voller Loop: messen → nach Regeln dispatchen → integrieren → bis STOP/Plateau |
| **„⟨Agent⟩ scannen"** | diesen Spezialisten-Messungs-Agenten starten (Security/Dependency/Hardware/Build/Doku) |
| **„STOP"** | Pause: keine neue Welle (`STOP`-Datei) |
| **„Fragen beantworten"** | Owner klärt geparkte `deferred.md`-Fragen |

## Supervisor-Prozedur (bei Owner-Anweisung und bei Worker-Fertigmeldung)

1. **STOP-Check:** `docs/roadmap/STOP` existiert → nichts tun, beenden.
2. `docs/roadmap/wave-state.json` lesen:
   - `status: running` und Notifications noch nicht alle da → **nichts tun**
     (laufende Agenten niemals neu starten — `list_agents` prüfen).
   - `status: running` und alle Worker gemeldet → **Integrieren** (Schritt 4),
     dann nächste Welle starten (Schritt 3), außer STOP.
   - `status: idle` oder Datei fehlt, und keine laufenden Agenten → Welle
     starten (Schritt 3).
3. **Welle starten** (Dispatch: „Rollen & Dispatch"):
   a. `bash tests/audit/run-audit.sh` auf `agent/auto-improve` (frischer Backlog).
   b. **Backlog hat Items** → bis zu `parallel_workers` Items wählen: Top-Score
      zuerst, **unterschiedliche Module** (disjunkte Write-Scope), deferred-IDs
      überspringen. Mehrere Items desselben Moduls gehören an einen Worker. Je
      Item die Rolle/Addendum bestimmen: **Builder** bei neuem Modul/Feature,
      **Worker** + Surface-Addendum (GUI/TUI/CLI) sonst.
      **Backlog leer** → **Scout-Runde** (Dispatch-Regel 2): bis zu
      `scouts_on_plateau` Scouts mit disjunkten Messklassen starten; deren Items
      werden (nach Integrieren) frischer Backlog für die nächste Welle.
   c. Agenten in **einer Nachricht** starten (parallel), je einer mit:
      `subagent_type: general-purpose` (oder fork mit knappem Fenster, wenn
      Kontext nötig), `isolation: "worktree"`, `run_in_background: true`,
      Worker-Prompt (siehe contracts unten) **plus das Surface-Addendum der
      Item-Klasse** (GUI/TUI/CLI/Builder — verbindlich).
   d. `wave-state.json` schreiben: `{status: running, wave: n, started, workers:
      [{slot, item_ids, scope, role, agent_description}]}` — `role` ∈
      `scout` \| `security` \| `dependency` \| `hardware` \| `build` \| `builder`
      \| `worker-gui` \| `worker-tui` \| `worker-cli` \| `worker`.
4. **Integrieren** (wenn alle Worker einer Welle gemeldet haben):
   a. Worker-Reports sind **Evidenz, nicht Wahrheit**: Diff jedes Worker-Branches
      selbst prüfen, Akzeptanz des Items nachziehen.
   b. Worker-Branches nacheinander nach `agent/auto-improve` mergen
      (`git merge --no-ff`). Bei Konflikt: nurtriviale Auflösungen; sonst Merge
      abbrechen und Item mit Frage nach `deferred.md`.
   c. Nach allen Merges: `bash tests/run-gates.sh` → exit 0 Pflicht (Merge-Commits
      lösen den Pre-Commit-Hook nicht aus). Rot → verdächtigen Merge reverten,
      Log-Eintrag, Fix in späterer Welle.
   d. Audit neu drehen (Backlog aktuell), `rounds.md`-Eintrag pro Welle (Items,
      Merges, Gate, Manual-Test-Checkliste, Follow-ups), Commit + Push auf
      `agent/auto-improve`. **Nur dieser Branch wird gepusht. Nie main. Nie deployen.**
   e. `wave-state.json` → `{status: idle, wave: n, finished, integrated}`.
      Gemergte Worker-Worktrees/Branches aufräumen.
   f. Sofort nächste Welle (Schritt 3) — außer STOP oder Backlog leer.
   g. Backlog leer → **Scout-Runde** (Dispatch-Regel 2) statt Weglassen: Scouts
      erzeugen neue Messklassen/Checks, die echte Lücken messen (Use-Case-
      Abdeckung, Defaults, Wizard-Tiefe). Nie Arbeit erfinden, die keine Messung
      trägt. Finds nichts Messbares → Plateau bestätigt, `status: idle`.

## Worker-Vertrag (Prompt-Inhalt je Worker)

Jeder Worker-Prompt ist selbständig (Subagents kennen diese Konversation nicht)
und enthält: Wellen-/Slot-Nummer, zugewiesene Item(s) mit ID + Befund + Aktion,
den Schreib-Scope (nur dieses Modul — Rest read-only), schon gewusstes Context-
Wissen, das **Surface-Addendum** der Item-Klasse (GUI/TUI/CLI/Builder — siehe
„Rollen & Dispatch"; verbindlich), und:

1. Erst lesen: `AGENTS.md` (Laws), dieser Protocol (Worker-Regeln),
   `.agents/skills/ncc-module-work/SKILL.md`, `docs/developing/new-module.md`,
   die `doc/` des eigenen Moduls.
2. Arbeiten nur im eigenen isolierten Worktree. Nie main anfassen, nie pushen,
   nie mergen, nie deployen (`ncc system-update`, `/etc/nixos`,
   `/run/current-system` tabu — AGENTS.md Law 4).
3. Keine Check-Umgehung: kein `--no-verify`, kein `SKIP_*`. Gate rot durch
   eigene Änderung → fixen. Gate rot durch fremden Zustand → unver committed
   lassen und melden.
4. Laws 1–9 (Discovery-Helfer, Docs nur in `<module>/doc/`, Tests nur unter
   `tests/`, kein Runtime-Müll unter `nixos/`, CHANGELOG-`[Unreleased]`-Bullet
   bei Modul-Code-Änderung).
5. Fertig = Item erledigt gemäß Audit-Aktion **und** `bash tests/run-gates.sh`
   exit 0 im eigenen Worktree **und** Commit auf dem Worktree-Branch.
6. Owner-Entscheidung nötig (Produktwahl, Exemption, Breaking Change) →
   anhalten, Tree sauber lassen, die konkrete Frage im Report stellen. Nicht
   raten.
7. Report-Format (≤ ~30 Zeilen): Item-IDs, was geändert & warum (Dateien),
   Gate-Ergebnis, Manual-Test-Checkliste für den Owner, Follow-up/neue Items,
   offene Fragen.

## Hard rules (gelten für Supervisor und Worker)

- Branch `agent/auto-improve` ist das Integrations-Repo des Loop. Worker
  arbeiten auf isolierten Branches, die nur der supervisor mergt.
- Deployt wird nie — der Owner testet den Branch (`ncc system-update --local`
  mit dem `nixos/`-Baum des Branches) und entscheidet.
- Ein Item = eine reviewbare Einheit. Kleine und komplette Schlägt große und
  halbe.
- Kein Bloat: Neues bleibt granular und opt-in, wo das Modulschema es so will.
- Keine harten Laufzeit-Limits (Owner-Regel).

## Backlog-Mechanik

- `backlog.md` ist eine Funktion des Repo-Zustands: behobene Items verschwinden.
- `deferred.md`: eine Zeile pro Item — `` - `<item-id>` — Grund oder Owner-Frage ``.
  Der Audit hält deferred-IDs aus dem Top-Ranking; zurück ins Ranking erst, wenn
  sich der Zustand ändert.
- Der Audit selbst darf verbessert werden (neue Checks), aber nie auf Kosten
  eines offenen Moduls-Items.