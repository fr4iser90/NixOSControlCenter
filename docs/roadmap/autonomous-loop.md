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
| `docs/roadmap/loop-config.json` | `parallel_workers` = Worker pro Welle (Owner-Einstellung) | ja |
| `docs/roadmap/backlog.md` | generiert vom Audit — nie von Hand pflegen | ja |
| `docs/roadmap/deferred.md` | geparkte Item-IDs mit Grund/Frage | ja |
| `docs/roadmap/rounds.md` | Runden-/Wellen-Log (append, neueste zuerst) | ja |
| `docs/roadmap/STOP` | pausiert: keine neue Welle | nein (Runtime) |
| `docs/roadmap/wave-state.json` | lebender Wellen-Zustand (siehe Supervisor) | nein (Runtime) |

## Rhythmus — selbstgetaktet, nicht cron-Getaktet

- Eine Welle = bis zu `parallel_workers` Hintergrund-Agenten, je einer in
  einem isolierten Git-Worktree (`isolation: "worktree"`), mit **disjunkten
  Schreib-Scoopes** (verschiedene Module).
- Worker-Fertigmeldung kommt als Completion-Notification → Supervisor
  integriert **sofort** und startet **sofort** die nächste Welle (kein Warten
  auf einen Cron-Tick).
- Der Cron-Heartbeat (`7,37 * * * *`) ist nur ein **Stall-Guard**: er prüft,
  ob eine Welle läuft; wenn idle und kein STOP → neue Welle starten. Er ist
  nicht der Taktgeber.
- Ehrliche Slot-Rechnung: `parallel_workers` Worker belegen bis zu N Slots
  **während ihrer Inferenz-Bursts**; Gate-Läufe sind lokal (0 Slots); zwischen
  den Wellen 0 Slots. Keine künstliche Auslastung — der Server soll Arbeit
  machen, nicht Kunstlast.

## Supervisor-Prozedur (bei jedem Heartbeat und bei Worker-Fertigmeldung)

1. **STOP-Check:** `docs/roadmap/STOP` existiert → nichts tun, beenden.
2. `docs/roadmap/wave-state.json` lesen:
   - `status: running` und Notifications noch nicht alle da → **nichts tun**
     (laufende Agenten niemals neu starten — `list_agents` prüfen).
   - `status: running` und alle Worker gemeldet → **Integrieren** (Schritt 4),
     dann nächste Welle starten (Schritt 3), außer STOP.
   - `status: idle` oder Datei fehlt, und keine laufenden Agenten → Welle
     starten (Schritt 3).
3. **Welle starten:**
   a. `bash tests/audit/run-audit.sh` auf `agent/auto-improve` (frischer Backlog).
   b. Bis zu `parallel_workers` Items wählen: Top-Score zuerst, **unterschiedliche
      Module** (disjunkte Write-Scope), deferred-IDs überspringen. Mehrere Items
      desselben Moduls gehören an einen Worker.
   c. Agenten in **einer Nachricht** starten (parallel), je einer mit:
      `subagent_type: general-purpose` (oder fork mit knappem Fenster, wenn
      Kontext nötig), `isolation: "worktree"`, `run_in_background: true`,
      Worker-Prompt (siehe contracts unten).
   d. `wave-state.json` schreiben: `{status: running, wave: n, started, workers:
      [{slot, item_ids, scope, agent_description}]}`.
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
   g. Backlog leer → Audit-Erweiterungsrunde statt Weglassen: neue Checks, die
      echte Lücken messen (Use-Case-Abdeckung, Defaults, Wizard-Tiefe). Nie
      Arbeit erfinden, die keine Messung trägt.

## Worker-Vertrag (Prompt-Inhalt je Worker)

Jeder Worker-Prompt ist selbständig (Subagents kennen diese Konversation nicht)
und enthält: Wellen-/Slot-Nummer, zugewiesene Item(s) mit ID + Befund + Aktion,
den Schreib-Scope (nur dieses Modul — Rest read-only), schon gewusstes Context-
Wissen, und:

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