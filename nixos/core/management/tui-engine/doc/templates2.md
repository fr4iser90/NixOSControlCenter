> **Historische Design-Notiz (Entwicklungszeit, 27. Dezember 2025) — keine
> aktuelle Doku.** Katalog von 12 Layout-Varianten (Mockups) plus lipgloss-
> Bausteine — reines Layout-Exploration aus der Responsive-Layout-Phase des
> TUI-Engine-Moduls; historisiert 2026-12-17 (Welle 18). Erstellt in
> `b2d28b88` (2025-12-27, „Enhance TUI Engine with Responsive Layout and
> Viewport Management"); die letzte Berührung `5920933a` (2026-08-27) war ein
> reiner Umzug nach `doc/` — inhaltlich unverändert seit der Erstellung.
>
> **Warum die Aussagen überholt sind:**
> - Der 12-Varianten-Katalog wurde nie als Engine-Feature umgesetzt. Seit dem
>   Design-Pivot `fddff333` (2026-02-28) gibt es in der Engine keine
>   gemeinsame Layout-/Template-Bibliothek mehr; jedes Modul implementiert
>   sein Layout in den eigenen `ui/tui/*.go`. Die Engine reicht höchstens
>   `NCC_TUI_LAYOUT` durch — z. B. nutzt ssh-manager `layout = "fzf"`
>   (FZF-Stil seit `749be9e2`, 2026-02-28).
> - Die lipgloss-Bausteine (`JoinHorizontal`/`JoinVertical`) bleiben gültige
>   Go-Idiome, sind heute aber modul-lokal und keine Engine-Infrastruktur.
>
> **Aktuelle Dokus:** [explan.md](./explan.md) (Architektur im Überblick),
> [api.md](./api.md), [usage.md](./usage.md),
> [architecture.md](./architecture.md),
> [implementation.md](./implementation.md) (historischer Plan + Status),
> [CHANGELOG.md](../CHANGELOG.md) (vollständige Historie).

## **🎨 TUI Layout Templates - Visuelle Übersicht**

### **1. KLASSISCHE DESKTOP-APP (Links-Sidebar)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │ ← Header
├─────────┬───────────────────────────────────────┤
│         │                                       │
│  📋     │            📦                         │
│  MENU   │          CONTENT                      │
│         │                                       │
│         │                                       │
│         │                                       │
├─────────┴───────────────────────────────────────┤
│ ↑/↓ Navigate • / Search • e Enable • q Quit    │ ← Footer
└─────────────────────────────────────────────────┘
```

### **2. MODERNE APP (Rechts-Sidebar)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├───────────────────────────────────────┬─────────┤
│                                       │         │
│            📦                        │  🔍     │
│          CONTENT                     │ FILTER   │
│                                       │         │
│                                       │  ℹ️      │
│                                       │  INFO    │
├───────────────────────────────────────┴─────────┤
│ Status: Ready • 42 modules loaded              │
└─────────────────────────────────────────────────┘
```

### **3. DASHBOARD-GRID (3x3)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────┬─────────────┬─────────┤
│  📋     │   📦        │  🔍     │
│  MENU   │  CONTENT    │ FILTER  │
│         │             │         │
├─────────┼─────────────┼─────────┤
│  📊     │   ℹ️        │  📈     │
│ STATS   │   INFO      │  CHART  │
│         │             │         │
├─────────┴─────────────┴─────────┤
│ Footer mit Shortcuts                      │
└─────────────────────────────────────────────────┘
```

### **4. SPLIT-VIEW (Links + Rechts Sidebars)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────┬─────────────────────────────┬─────┤
│     │                             │     │
│ 📋  │          📦                  │ ℹ️  │
│MENU │        CONTENT              │INFO │
│     │                             │     │
│     │                             │     │
│ 📊  │                             │ 📈  │
│STATS│                             │CHART│
├─────┴─────────────────────────────┴─────┤
│ Footer                                  │
└─────────────────────────────────────────────────┘
```

### **5. VERTIKALE STACKS (2 Spalten)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────┬────────────────┤
│                 │                │
│      📋         │     📦         │
│     MENU        │   CONTENT      │
│                 │                │
│                 │                │
│─────────────────┼────────────────┤
│      📊         │     ℹ️         │
│    STATS        │    INFO        │
│                 │                │
├─────────────────┴────────────────┤
│ Footer mit Navigation                   │
└─────────────────────────────────────────────────┘
```

### **6. MASTER-DETAIL (oben/unten)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────────────────────────────────────┤
│                                                 │
│              📋 MENU                            │ ← Master
│                                                 │
├─────────────────────────────────────────────────┤
│                                                 │
│            📦 CONTENT DETAIL                    │ ← Detail  
│                                                 │
│                                                 │
└─────────────────────────────────────────────────┘
```

### **7. TAB-INTERFACE (Tabs oben)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────┬─────┬─────┬─────┬─────┬─────┬─────┤
│ 📋  │ 📦  │ 🔍  │ ℹ️  │ 📊  │ 📈  │ ⚙️  │ ← Tabs
├─────┴─────┴─────┴─────┴─────┴─────┴─────┤
│                                             │
│          ACTIVE TAB CONTENT                 │
│                                             │
│                                             │
│                                             │
└─────────────────────────────────────────────────┘
```

### **8. MODAL OVERLAY (Popup)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────────────────────────────────────┤
│                                                 │
│         ┌─────────────────────────┐             │
│         │        MODAL            │             │
│         │                         │             │
│         │    ⚠️  CONFIRMATION     │             │
│         │                         │             │
│         │   [OK]     [Cancel]      │            │
│         └─────────────────────────┘             │
│                                                 │
└─────────────────────────────────────────────────┘
```

### **9. WIZARD/STEPS (Stepper oben)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────────────────────────────────────┤
│ 1️⃣  →  2️⃣  →  3️⃣  →  4️⃣  →  5️⃣     │ ← Stepper
├─────────────────────────────────────────────────┤
│                                                 │
│            STEP CONTENT                         │
│                                                 │
│                                                 │
├─────────────────────────────────────────────────┤
│               [Back]          [Next]           │ ← Actions
└─────────────────────────────────────────────────┘
```

### **10. CONSOLE-APP (Terminal-Style)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────────────────────────────────────┤
│ $ command output                                │
│ > user input here...                            │
│                                                 │
│ Status: Connected to 5 modules                  │
│                                                 │
│ ┌─────────────────────────────────────────┐     │
│ │ 📋 MENU                              │     │
│ │ 📦 CONTENT                           │     │
│ │ 🔍 FILTER                            │     │
│ └─────────────────────────────────────────┘     │
└─────────────────────────────────────────────────┘
```

### **11. MOBILE-STYLE (Stack)**

```
┌─────────────────┐
│📦Module Manager│ ← Narrow Header
├─────────────────┤
│                 │
│   📋 MENU       │
│                 │
├─────────────────┤
│                 │
│  📦 CONTENT     │
│                 │
├─────────────────┤
│  ℹ️ INFO        │
├─────────────────┤
│📊STATS│🔍FILTER│ ← Bottom Bar
└─────────────────┘
```

### **12. GALLERY/CARDS (Grid)**

```
┌─────────────────────────────────────────────────┐
│ 📦 Module Manager                              │
├─────────────────────────────────────────────────┤
│ ┌─────────┐ ┌─────────┐ ┌─────────┐            │
│ │  📋     │ │  📦     │ │  🔍     │            │
│ │ MENU    │ │CONTENT  │ │ FILTER  │            │
│ │         │ │         │ │         │            │
│ └─────────┘ └─────────┘ └─────────┘            │
│                                                 │
│ ┌─────────┐ ┌─────────┐ ┌─────────┐            │
│ │  📊     │ │  ℹ️     │ │  📈     │            │
│ │ STATS   │ │ INFO    │ │ CHART   │            │
│ │         │ │         │ │         │            │
│ └─────────┘ └─────────┘ └─────────┘            │
└─────────────────────────────────────────────────┘
```

## **Layout-Algorithmen:**

### **Horizontal Stack:**
```go
body := lipgloss.JoinHorizontal(lipgloss.Top, panel1, panel2, panel3)
```

### **Vertical Stack:**  
```go
body := lipgloss.JoinVertical(lipgloss.Left, panel1, panel2, panel3)
```

### **Grid (2x2):**
```go
row1 := lipgloss.JoinHorizontal(lipgloss.Top, p1, p2)
row2 := lipgloss.JoinHorizontal(lipgloss.Top, p3, p4)
body := lipgloss.JoinVertical(lipgloss.Left, row1, row2)
```

### **Sidebar Links:**
```go
sidebar := renderSidebar()
main := renderMainContent() 
body := lipgloss.JoinHorizontal(lipgloss.Top, sidebar, main)
```

**Das sind die grundlegenden Bausteine für jede TUI-App!** 🎨

**Welches Layout möchtest du zuerst implementieren?** 🚀

**Oder sollen wir ein bestimmtes Design als Basis nehmen?** 🤔