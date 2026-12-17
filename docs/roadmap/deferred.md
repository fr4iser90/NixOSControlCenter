# Deferred Items

Format: one line per item — `- `<item-id>` — reason or question for the owner.`
The audit keeps backticked IDs out of the top ranking (section "Deferred").
An item returns to the ranking only if the underlying state changes.

- `ncc-assistant/tui-parity-missing/ncc-assistant-gui-fl-che-ohne-tui-parit-t` — Wave-2-Worker vertagt (Scope-Guard): Peer-TUIs sind ~1683 Zeilen Go; ein domainTui-Wrapper ergäbe nur ein fast-leeres Command-Menü (`ncc ai` ist der einzige registrierte Command); das Modul hat mit `ncc ai chat` bereits ein Terminal-Surface. **Owner-Frage:** (a) `ncc ai chat`/CLI als Terminal-Story akzeptieren und Item exempten, (b) volle Bubbletea-Fläche beauftragen (Feature-Scale + UX-Entscheidungen), (c) domainTui-Command-Menü trotzdem bauen?
- `install-wizard/tui-parity-missing/install-wizard-gui-fl-che-ohne-tui-parit-t` — install-wizard hat bewusst kein Go-TUI: der CLI-Einstieg weist `--tui` zurück ("use --gui or fzf via nix-shell") und `scripts/ui/prompts/setup-mode.nix` fixiert den Vertrag: Terminal-Pfad ist fzf. Ein Stub würde diesem Design widersprechen; ein echtes Install-TUI wäre Feature-Scale (GUI-Äquivalent: 3420 Zeilen Python) mit Produkt-/UX-Entscheidungen. **Owner-Frage:** als bewusstes No-TUI-Design exempten oder ein TUI-Design beauftragen?