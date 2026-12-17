# CLI Formatter - API Reference

## Overview

cli-formatter is a library of Nix functions that **generate bash script
fragments** (strings). Nothing here is a runtime object or a Nix value you
print — every function returns the text of `printf`/`echo`/`read` lines that
you embed into a `pkgs.writeShellScript*` template:

```nix
ui = getModuleApi "cli-formatter";
pkgs.writeShellScriptBin "ncc-demo" ''
  #!${pkgs.bash}/bin/bash
  ${ui.messages.error "Error message"}
  ${ui.text.section "Options"}
  ${ui.lists.bulletList [ "alpha" "beta" ]}
''
```

Real consumer pattern: `nixos/core/base/desktop/scripts/desktop-set.nix:4,17`;
100 `.nix` files use `getModuleApi "cli-formatter"` (grep, 2026-12).

Every example in this reference was verified against the real code with a
per-function `nix-instantiate --eval --strict` run (2026-12-17, re-verified
after the eval-bug fixes the same day). The 13 latent eval bugs measured
2026-12-17 are fixed except the `tui.list/form/status` cluster, which is
**parked** (fix requires a design decision — see **Known broken / parked**
below). The gates only check syntax, so eval bugs of this class are found by
real eval, not by the gates.

## Accessing the API

```nix
# Discovery only — never hardcode config paths (AGENTS.md laws 1/2)
ui = getModuleApi "cli-formatter";
```

`getModuleApi` resolves the module through discovery and imports its
`api.nix`, then adds the two generic injections every module receives:
`metadata` and `fromConfig`
(`nixos/core/management/module-manager/lib/module-config.nix:92-110`).

Note: the module's `config.nix` additionally sets an internal
`${configPath}.api` facet that is *narrower* than `api.nix` (it omits
`fzf`, `menus`, `tui`). The sanctioned access path is `getModuleApi` — this
reference documents exactly that surface.

## Top-level surface (14 attrs)

| Attr | Source file | Contents |
|------|-------------|----------|
| `colors` | `colors.nix` | Attrset of ANSI escape **strings** (not functions): `red` `green` `yellow` `blue` `magenta` `cyan`, `light*` variants, `bold` `dim` `underline`, `reset` |
| `text` | `core/text.nix` | Line generators: `header` `subHeader` `section` `subsection` `paragraph` `indented` `highlight` `info` `codeBlock` `keyValue` `separator` `normal` `newline` `error` (+ nested `tables.keyValue`) |
| `layout` | `core/layout.nix` | `indent` `newline` `frame` `group` `section.main` `section.sub` `spacing.*` `separator` `container.simple` `container.titled` |
| `lists` | `components/lists.nix` | `listItems` `bulletList` `unordered` `numberList` `checkList` |
| `tables` | `components/tables.nix` | `keyValue` `compact` `simple` `fancy` |
| `progress` | `components/progress.nix` | `spinner` `progress` `progressBar.simple` `progressBar.detailed` |
| `boxes` | `components/boxes.nix` | `box` `mainContainer` `categoryBox` `infoBox` `searchField` `actionBar` `moduleDetailBox` |
| `prompts` | `interactive/prompts.nix` | `yesNo` `select` `input` `text` `prompt` `confirm` |
| `spinners` | `interactive/spinners.nix` | `basic` `dots` `braille` `line` `withText` |
| `fzf` | `interactive/fzf.nix` | `withPreview` `searchInterface` `multiSelect` `singleSelect` |
| `menus` | `interactive/menus.nix` | `mainMenuTemplate` `withInfoBox` `statusOverviewTemplate` `navigationBar` `baseTemplate` `fzfInterfaceTemplate` |
| `tui` | `interactive/tui/api.nix` | `helpers.createModuleList` `helpers.createConfirmDialog` work; `list.*` `form.*` `status.*` **parked — broken** (unbound `pkgs`, see Known broken) |
| `messages` | `status/messages.nix` | `success` `error` `warning` `info` `loading` `detailLevel` |
| `badges` | `status/badges.nix` | `badge` `success` `error` `warning` `info` `debug` |

## colors

Escape-code strings, interpolated by the other generators (or by your script
text directly):

```nix
colors.red     # "\\e[31m"
colors.reset   # "\\e[0m"
colors.bold    # "\\e[1m"
```

Manual coloring pattern: `printf '%b\n' "${colors.red}text${colors.reset}"`.
There is **no** `colors.<name>` function — these are bare strings.

## messages (status/messages.nix)

Colored single-line `printf` generators — the real equivalents of colored
text output:

| Function | Signature | Output |
|----------|-----------|--------|
| `success` | `text: String → String` | green line |
| `error` | `text: String → String` | red line |
| `warning` | `text: String → String` | yellow line |
| `info` | `text: String → String` | blue line |
| `loading` | `text: String → String` | cyan line |
| `detailLevel` | `level: String → text: String → String` | dim `[level] text` |

```nix
ui.messages.error "Error message"
ui.messages.detailLevel "debug" "trace line"
```

## badges (status/badges.nix)

Bracketed status badges:

- `badge type text` — `type` ∈ `ok` `error` `warn` `info` `debug` →
  `[ OK ] text`, `[ERROR] text`, …
- Shortcuts: `success` `error` `warning` `info` `debug` (all `text → String`).

```nix
ui.badges.error "ssh daemon not running"
ui.badges.info "3 modules active"
```

## text (core/text.nix)

All take the shown arguments and return bash `printf` lines:

| Function | Signature | Notes |
|----------|-----------|-------|
| `header` | `text: String → String` | `\n=== text ===` blue |
| `subHeader` | `text: String → String` | `\n--- text ---` cyan |
| `section` | `text: String → String` | `=== text ===` cyan — **one argument**, no item list |
| `subsection` | `text: String → String` | `\ntext:` |
| `paragraph` | `text: String → String` | `\ntext\n` |
| `highlight` | `text: String → String` | bold text — the real "style bold" |
| `info` | `text: String → String` | cyan text |
| `codeBlock` | `text: String → String` | dim ``` fences around text |
| `keyValue` | `key: String → value: String → String` | `key: value` |
| `separator` | `width: Int → String` | width dashes |
| `normal` | `text: String → String` | reset-wrapped text |
| `newline` | String (not a function) | `printf '\n'` |
| `error` | `text: String → String` | red text |
| `tables.keyValue` | `key: String → value: String → String` | indented cyan-key variant |
| `indented` | `level: Int → text: String → String` | `level`×2-space prefix (via `replicate`) |

```nix
ui.text.section "Options"
ui.text.highlight "Important text"
```

## layout (core/layout.nix)

| Function | Signature | Notes |
|----------|-----------|-------|
| `indent` | `level: Int → text: String → String` | level spaces prefix |
| `newline` | String | `printf '\n'` |
| `frame` | `text: String → String` | 3-line ┌─┐ box around text |
| `group` | `title: String → content: String → String` | cyan header + content |
| `section.main` | `title: String → String` | bold title + underline |
| `section.sub` | `title: String → String` | cyan `title:` |
| `spacing.small/medium/large` | Strings | 1/2/3 newlines |
| `separator` | `char: String → width: Int → String` | width copies of char |
| `container.simple` | `content: String → String` | fixed ┌─┐ box |
| `container.titled` | `title: String → content: String → String` | fixed titled box |

```nix
ui.layout.frame "Status"
ui.layout.container.titled "Status" "System is running"
```

## lists (components/lists.nix)

| Function | Signature | Status |
|----------|-----------|--------|
| `listItems` | `color: String → items: [String] → String` | colored `  - item` lines |
| `bulletList` | `items: [String] → String` | `  • item` lines |
| `unordered` | `color: String → items: [String] → String` | colored `  • item` lines |
| `numberList` | `items: [String] → String` | `  1. item` lines (local `elemIndex` helper — nixpkgs lib has none) |
| `checkList` | `items: [String] → checked: [Int] → String` | `☒`/`☐` marks at the indices in `checked` |

```nix
ui.lists.bulletList [ "alpha" "beta" ]
ui.lists.listItems ui.colors.green [ "alpha" "beta" ]
```

## tables (components/tables.nix)

| Function | Signature | Status |
|----------|-----------|--------|
| `keyValue` | `key: String → value: String → String` | bold `key: value` |
| `compact` | `headers: [String] → rows: [[String]] → String` | space-joined rows, bold header |
| `simple` | `headers: [String] → rows: [[String]] → String` | width-padded `│`-separated rows + rule |
| `fancy` | `headers: [String] → rows: [[String]] → String` | framed (`┌┬┐`) cyan/dim variant |

```nix
ui.tables.keyValue "Path" "/etc/nixos"
ui.tables.compact [ "Name" "Value" ] [ [ "Item" "Value" ] ]
```

## progress (components/progress.nix)

| Function | Signature | Status |
|----------|-----------|--------|
| `spinner` | `phase: Int → String` | braille frame via `printf '\r%b'` |
| `progress` | `current: Int → total: Int → String` | `[###---] 30%` (30 wide, `replicate`-based) |
| `progressBar.simple` | `progress: Int → total: Int → String` | 50-wide `printf '\r%b'` bar |
| `progressBar.detailed` | `progress: Int → total: Int → text: String → String` | text + 30-wide bar + `x/y` counts |

Note: the top-level `progress` attr is an attrset, not a function — call
`progress.progress` / `progress.progressBar.*` / `progress.spinner`.

```nix
ui.progress.spinner 3
```

## boxes (components/boxes.nix)

`echo -e`-based framed output (distinct from the `printf` generators above):

| Function | Signature | Notes |
|----------|-----------|-------|
| `box` | `text: String → String` | fixed 60-wide box, **one argument** (no title) |
| `mainContainer` | `{ title, content, sidebar } → String` | split layout; `sidebar` nullable (`{ title, content }`) |
| `categoryBox` | `{ title, modules, activeCount, totalCount } → String` | `modules`: list of `{ name, enabled?, description? }` |
| `infoBox` | `{ title, content, width } → String` | `content`: String or [String] — the real title+content box |
| `searchField` | `{ query, placeholder } → String` | search line with query (or `_` placeholders) |
| `actionBar` | `{ primary, secondary } → String` | button lines, each [String] |
| `moduleDetailBox` | `module: attrset → String` | `infoBox` with Name/Category/Status/Version/Path lines |

```nix
ui.boxes.box "System is running"
ui.boxes.infoBox { title = "Status"; content = "System is running"; width = 40; }
```

## prompts (interactive/prompts.nix)

| Function | Signature | Notes |
|----------|-----------|-------|
| `yesNo` | `question: String → String` | `read` with `(j/N)`, exit-code style (return 0/1) |
| `select` | `options: [String] → prompt: String → String` | bash `select` loop over `$options` array |
| `input` | `prompt: String → String` | `read -p "prompt: "` then echo — the real input prompt |
| `text` | `prompt: String → String` | label only: `"prompt: "` (no `read`) |
| `prompt` | `text: String → String` | label only: `"text: "` (no `read`) |
| `confirm` | `question: String → defaultYes: Bool → String` | `[Y/n]` / `[y/N]` with default |

`prompts.input` appends `": "` itself — pass the message without a trailing
colon.

```nix
ui.prompts.input "Enter value"
ui.prompts.confirm "Proceed?" true
```

## spinners (interactive/spinners.nix)

Frame generators (`printf '\r%b'`, single frame per call):

- `basic` `dots` `braille` `line` — `phase: Int → String` (frame = phase mod len)
- `withText` — `type: String → text: String → phase: Int → String`,
  `type` ∈ `basic` `dots` `braille` `line`

```nix
ui.spinners.dots 1
ui.spinners.withText "dots" "Working..." 2
```

## fzf (interactive/fzf.nix)

| Function | Signature | Status |
|----------|-----------|--------|
| `withPreview` | `{ mainContent, previewContent, layout } → String` | pipes mainContent into fzf with preview |
| `searchInterface` | `{ placeholder, items, preview } → String` | fzf list over `items`, optional preview |
| `multiSelect` | `{ title, items, prompt, preview } → String` | info badge/prompt lines + `fzf --multi` |
| `singleSelect` | `{ title, items, prompt, preview } → String` | info badge line + `fzf` single pick |

`items` is a newline-separated String. `preview` is nullable.

```nix
ui.fzf.searchInterface { placeholder = "Search"; items = "alpha\nbeta"; preview = null; }
```

## menus (interactive/menus.nix)

Script-template generators (larger bash blocks):

| Function | Signature | Status |
|----------|-----------|--------|
| `mainMenuTemplate` | `{ title, items, searchEnabled } → String` | while/read loop; `items`: list of `{ key, name, description?, action? }` |
| `withInfoBox` | `{ mainContent, infoContent } → String` | mainContainer wrapper titled "Module Management" |
| `statusOverviewTemplate` | `modules: [attrset] → String` | category boxes per `m.category` + totals |
| `navigationBar` | `{ back, actions } → String` | nav line; `back` nullable |
| `baseTemplate` | `{ title, content, actions, navigation } → String` | `clear` + content + `case`-dispatch on `actions` keys |
| `fzfInterfaceTemplate` | `{ title, items, multi, preview } → String` | via `fzf.multiSelect`/`singleSelect` |

```nix
ui.menus.mainMenuTemplate {
  title = "Select Option";
  items = [
    { key = "1"; name = "Option 1"; description = ""; action = "echo one"; }
    { key = "2"; name = "Option 2"; description = ""; action = "echo two"; }
  ];
  searchEnabled = false;
}
```

## tui (interactive/tui/api.nix)

Bubble Tea / Go template helpers:

| Function | Signature | Status |
|----------|-----------|--------|
| `helpers.createModuleList` | `modules: [attrset] → String` | Go `Module` struct + slice literal; modules need `id` `name` `description` `category` `status` |
| `helpers.createConfirmDialog` | `{ title, message, onYes, onNo } → String` | Go confirmation snippet |
| `list.new` / `list.withItems` | `config: attrset → …` | **parked — broken** — unbound `pkgs`, see Known broken |
| `form.new` / `form.withFields` | `config: attrset → …` | **parked — broken** — same |
| `status.new` / `status.withSections` | `config: attrset → …` | **parked — broken** — same |

```nix
ui.tui.helpers.createModuleList [
  { id = "demo"; name = "Demo"; description = "d"; category = "core"; status = "on"; }
]
```

## Known broken / parked

### Parked (eval fails; fix needs an owner decision)

| Function | File:line | Error | Why parked |
|----------|-----------|-------|------------|
| `tui.list.*` / `tui.form.*` / `tui.status.*` | `tui/components/{list,form,status}.nix:225/200/227` | `undefined variable 'pkgs'` — the components end in `pkgs.writeText "*.go" …` but `tui/api.nix` imports them with `{ lib }` only | 0 consumers repo-wide (grep 2026-12-17). `pkgs` is unreachable on the live path: `getModuleApi` injects only `lib`/`metadata`/`getModuleMetadata`/`getModuleApi` (`module-manager/lib/module-config.nix:97-101`). A real fix is a design choice: (a) return the Go source **string** like `tui.helpers` (then `withItems`' `//` merge needs redesign), (b) delete the unwired draft cluster (`tui/default.nix` + `main.nix` + `components/` — no module imports `tui/default.nix`; the CHANGELOG calls it a draft), or (c) thread `pkgs` through `getModuleApi` (module-manager scope). Same latent bug in `tui/components/templates.nix:731` (`pkgs.writeText` under `{ lib }:`) — same cluster, same decision. |

### Fixed 2026-12-17 (were measured broken, now eval-green per function)

All 12 remaining rows of the 2026-12-17 "Known broken" table are fixed and
re-verified with `nix-instantiate --eval --strict` (one process per function,
documented args):

| Function | Was | Fix |
|----------|-----|-----|
| `text.indented` | `"  " * level` — string × int invalid | `concatStrings (replicate level "  ")` (`core/text.nix`) |
| `lists.numberList` / `lists.checkList` | `lib.elemIndex` does not exist (`hasAttr "elemIndex" lib` = false) | local `elemIndex` helper in `components/lists.nix` |
| `tables.simple` / `tables.fancy` | unbound `makeString` (+ unbound `column`, `foldl` accumulator shadowed `max` and was applied as a function) | shared `columnWidthsOf` + `padCell` (`replicate`/`concatStrings`) in `components/tables.nix` |
| `progress.progress` / `progressBar.simple` / `progressBar.detailed` | `"#" * filled` — string × int invalid | local `bar` helper (`lib.replicate` + `lib.concatStrings`) in `components/progress.nix` |
| `boxes.moduleDetailBox` | `undefined variable 'infoBox'` — attrset values cannot see sibling attrs (non-recursive set; the error label was verified exact, `infoBox` itself was always fine) | returned set is now `rec` (`components/boxes.nix`) |
| `fzf.multiSelect` / `fzf.singleSelect` | `${../status/badges.nix {…}}` — a path called as a function | `badges`/`messages` bound via real imports in the `let` block (`interactive/fzf.nix`) |
| `menus.baseTemplate` | `attribute 'clear' missing` — `core/text.nix` has no `clear` | bare bash `clear` (same as `mainMenuTemplate` already uses; no new public API) (`interactive/menus.nix`) |
| `menus.fzfInterfaceTemplate` | failed via `fzf.multiSelect` | fixed transitively by the fzf fix |

## Removed doc names (2026-12-17 rewrite)

The previous version of this file documented names that never existed as
top-level attrs. Mapping to the real surface:

| Old (phantom) | Real counterpart |
|---------------|------------------|
| `ui.color "red" "…"` | `messages.error "…"` (red+reset) — or manual `${colors.red}…${colors.reset}` |
| `ui.style "bold" "…"` | `text.highlight "…"` (bold+reset) — or manual `${colors.bold}…${colors.reset}` |
| `ui.box "Title" "Content"` | `boxes.box "Content"` (one arg) — title+content: `boxes.infoBox { title; content; width; }` |
| `ui.section "Title" [items]` | `text.section "Title"` (header only) + `lists.bulletList items` |
| `ui.menu { title, items }` | `menus.mainMenuTemplate { title; items; searchEnabled; }` — items are `{ key, name, … }` records |
| `ui.prompt "…"` | `prompts.input "…"` (read) — labels: `prompts.text` / `prompts.prompt` |
| `ui.progress 50 100` | `progress.progress 50 100` (fixed 2026-12-17) — or `progress.spinner` |
| `ui.table headers rows` | `tables.compact headers rows` — or `tables.simple`/`fancy` (fixed 2026-12-17) |

## See Also

- [Architecture](./architecture.md) - System architecture
- [Usage Guide](./usage.md) - Usage examples
- [README.md](../README.md) - Module overview