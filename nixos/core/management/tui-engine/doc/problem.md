> **Historische Debug-Notiz (Entwicklungszeit, Februar 2026) — keine aktuelle
> Doku.** Chat-artiger Notiz-Block aus der Layout-Entwicklungsphase des
> TUI-Engine-Moduls; historisiert 2026-12-17 (Welle 18). Erstellt in `53289660`
> (2026-02-01, „feat(tui): implement responsive layout system with multiple
> templates"); die letzte Berührung `5920933a` (2026-08-27) war ein reiner
> Umzug nach `doc/` — inhaltlich unverändert seit der Erstellung.
>
> **Warum die Präsens-Aussagen überholt sind:**
> - Das beschriebene Border-/Overflow-Problem („Panels gehen über den rechten
>   Rand") wurde vom Responsive-Layout-System adressiert (`53289660`,
>   präzise Dimensions-Behandlung in `553d8584`, 2026-02-03) und in den
>   modularen TUIs ausgeliefert (`fddff333`, 2026-02-28).
> - Die diagnostizierte Funktion `GetContentDimensions()` existiert im heutigen
>   Baum nirgends mehr (repo-weit gemessen kommt sie nur noch in dieser Notiz
>   vor).
> - Der gemeinsame Engine-Code (`src/tui/`), auf den sich die Notiz bezieht,
>   wurde mit dem Design-Pivot `fddff333` entfernt: die Engine baut heute pro
>   Modul ein Binary aus ihrem eigenen `main.go` plus den `ui/tui/*.go` des
>   Moduls (`createTuiBinary`, `config.nix`). Das beschriebene
>   `/tmp/tui-debug.log`-Logging lebt heute nur noch in modul-lokalen
>   `ui/tui/view.go`-Dateien (z. B. ssh-manager, module-manager).
>
> **Aktuelle Dokus:** [explan.md](./explan.md) (Architektur im Überblick),
> [api.md](./api.md), [usage.md](./usage.md),
> [architecture.md](./architecture.md),
> [implementation.md](./implementation.md) (historischer Plan + Status),
> [CHANGELOG.md](../CHANGELOG.md) (vollständige Historie).

## **🎯 CORE PROBLEM - KLAR ZUSAMMENGEFASST:**

### **🎯 DEIN ZIEL:**
Ein **perfektes TUI** mit:
- ✅ **Vollständige globale Border** um ALLES
- ✅ **Panels mit eigenen Borders**  
- ✅ **Nichts geht über die Ränder hinaus**
- ✅ **Responsive Layout** für alle Terminal-Größen
- ✅ **Korrekte Dimensionen** ohne Overflow

### **🐛 AKTUELLES PROBLEM:**
```
Layout sieht so aus:
│  Panel Content...                    ← Linke Border OK
│                                      ← Panels gehen über rechten Rand!
└────────────────────────────────────  ← Untere Border OK
                                       ← KEINE rechte/oben Border!
```

**Die Panels sind BREITER als der verfügbare Platz!**

### **🔍 TECHNISCHE URSACHE:**
`GetContentDimensions()` berechnet falsch:
- Gibt zu viel Breite zurück
- Border-Overheads werden nicht korrekt abgezogen
- `DistributeWidths()` teilt zu viel Platz auf

### **🎯 DIE LÖSUNG (die du wolltest):**
**Korrigiere `GetContentDimensions()`** mit **exakten lipgloss Overhead-Werten**:

```go
// Border(RoundedBorder) + Padding(1,2) = 6 Breite, 4 Höhe
// + Header + Footer = 2 Höhe
contentWidth = terminalWidth - 6
contentHeight = terminalHeight - 6
```
[2 tools called]

## **🎯 LOGGING SYSTEM - WO GEHEN DIE LOGS HIN?**

### **📁 Logs gehen nach:** `/tmp/tui-debug.log`

### **🔧 Logs aktivieren:**
```go
func init() {
    logFile, err := os.OpenFile("/tmp/tui-debug.log", os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0666)
    if err == nil {
        log.SetOutput(logFile)
        log.Printf("🎯 TUI DEBUG LOGS AKTIVIERT")
    }
}
```

### **📊 Was wird geloggt:**
- `GetContentDimensions()`: Terminal → Content Größen
- `DistributeWidths()`: Panel-Breiten-Verteilung
- Template-Auswahl
- Layout-Rendering