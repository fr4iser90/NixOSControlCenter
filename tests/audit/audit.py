#!/usr/bin/env python3
"""NCC autonomous-build audit — measures repo state, generates the improvement backlog.

This is NOT a gate. Gates (tests/run-gates.sh) verify invariants and block bad
commits; the audit scores *improvement opportunities* so an autonomous agent can
find its own work without human goal input. The backlog is a pure function of
repo state: fixed items disappear on the next run.

Usage:
    python3 tests/audit/audit.py [--repo-root PATH] [--out FILE] [--max-items N]

Output: markdown backlog (default docs/roadmap/backlog.md).
Deferred items: docs/roadmap/deferred.md (one backticked item id per line);
they are listed but not ranked for picking.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

TEXT_SUFFIXES = {".nix", ".py", ".md", ".go", ".json", ".sh", ".toml", ".yaml", ".yml",
                 # Wave-5 nixify follow-up: marker scan missed these text formats
                 # (3 TODOs in iso-builder calamares ui.qml were invisible).
                 ".qml", ".html", ".css", ".conf", ".ps1", ".sql", ".template"}
MAX_FILE_BYTES = 2_000_000

# Pure management engines: infra for the surfaces, not end-user modules.
# Excluded from "no tests" and TUI-parity scoring (low signal, not actionable).
ENGINE_MODULES = {"cli-formatter", "cli-registry", "gui-engine", "tui-engine"}

REQUIRED_FILES = ["default.nix", "options.nix", "commands.nix", "README.md", "CHANGELOG.md"]

TODO_RE = re.compile(r"\b(TODO|FIXME|HACK)\b")

# Doku-Substanz-Guard (Doku/UX-Konsistenz-Spezialist, 2026-12-18): eine usage.md,
# die existiert aber ein Stub ist, irrt früher als fehlt (missing-doc-usage fängt
# die Abwesenheit). Kalibriert über alle 26 Module: Nicht-Engine-usage.md Minimum
# = 555 Nicht-Whitespace-Zeichen (Median ~1800) — Doku ist gesund, daher Schwelle
# unter der realen Untergrenze (Regression-Guard, aktuell 0 Findings).
DOC_SUBSTANCE_MIN_CHARS = 300

# Forbidden-pattern scan runs on CODE files only (no .md — docs explain the rules
# in prose) and skips comment lines. Law 2 is narrowed to the exact banned form:
# reading configPath/dottedPath through systemConfig (dynamic ${var} access with
# dotted attribute names is the repo's idiomatic option scheme, not a violation).
FORBIDDEN_PATTERNS = [
    ("forbidden-config-core-path", re.compile(r"config\.core\."),
     "Hardcodierter config.core.-Pfad — Law 1: nur getModuleConfig/getModuleApi."),
    ("forbidden-dotted-systemconfig", re.compile(r"(?<!options\.)systemConfig\.\$\{(?:configPath|dottedPath)\}"),
     "systemConfig.${configPath}-Lesezugriff — Law 2 verboten (dotted string != nested path); "
     "richtig: lib.attrByPath (lib.splitString \".\" configPath) oder getModuleConfig."),
    ("forbidden-moduleapi-null", re.compile(r"getModuleApi[^)\n]*\?\s*null"),
     "getModuleApi ? null Soft-Wiring verboten (docs/developing/new-module.md). "
     "Wer es braucht, horbt es ab und assertet es hart (install-wizard-Muster)."),
]
# A file containing this assert uses `getModuleApi ? null` as a hard-fail guard,
# not as soft wiring — not a violation.
API_NULL_GUARD = "assert getModuleApi != null"
# Module:check combos where a forbidden pattern hit is a known exception.
# Entries are listed under "Bekannte Ausnahmen" in the backlog — never silently
# dropped. Add only with a reason; removing an entry re-activates the item.
FORBIDDEN_EXEMPT: dict[str, str] = {
    "install-wizard:forbidden-moduleapi-null":
        "Etabliertes Muster in ~36 Script-Dateien (Func-Arg-Default, teils "
        "assert-guarded, teils ungenutzt). Aufräumen ist Aufräumarbeit statt "
        "Bugfix und braucht Owner-Entscheidung.",
}
COMMENT_PREFIXES = {".nix": "#", ".sh": "#", ".py": "#", ".go": "//"}


def code_lines(path: Path, text: str):
    """Yield (line_no, line) for lines that are code, not comments/prose."""
    prefix = COMMENT_PREFIXES.get(path.suffix)
    for i, line in enumerate(text.splitlines(), 1):
        if prefix and line.lstrip().startswith(prefix):
            continue
        yield i, line

DOMAIN_RE = re.compile(
    r'registerGuiDomain\s+"([^"]+)"\s*\{([^}]*(?:\{[^}]*\}[^}]*)*)\}', re.DOTALL
)
PAGE_RE = re.compile(r'registerGuiPage\s+"([^"]+)"')


def read_text(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def iter_module_files(root: Path):
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix in TEXT_SUFFIXES:
                yield p


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]


class Finding:
    def __init__(self, module: str, check: str, weight: int, summary: str,
                 action: str, detail: str = "", path: str = ""):
        self.module = module
        self.check = check
        self.weight = weight
        self.summary = summary
        self.action = action
        self.detail = detail
        self.path = path
        self.id = f"{module}/{check}/{slug(detail or summary)}"

    def __repr__(self):  # pragma: no cover
        return f"Finding({self.id}, w={self.weight})"


def find_modules(nixos: Path) -> list[tuple[str, Path, str]]:
    """(short_name, path, layer) for every dir with template-config.nix."""
    mods = []
    patterns = {"core/base": "*/template-config.nix",
                "core/management": "*/template-config.nix",
                "modules": "*/*/template-config.nix"}
    for rel, pattern in patterns.items():
        base = nixos / rel
        if not base.is_dir():
            continue
        for template in sorted(base.glob(pattern)):
            mods.append((template.parent.name, template.parent, rel))
    return mods


def check_module(mod: str, path: Path, layer: str, findings: list[Finding]) -> None:
    texts = {p: read_text(p) for p in iter_module_files(path)}
    # Registration detection runs on comment-stripped code only — engine docs
    # and prose explain `registerGuiPage` without performing a registration.
    code_joined = "\n".join(
        "\n".join(line for _n, line in code_lines(p, text))
        for p, text in texts.items() if p.suffix in {".nix", ".py", ".go", ".sh"}
    )
    # commands.nix is required unless the module documents a deliberate no-CLI
    # design (doc/cli.md with the _(none)_ marker). Engines are excluded too —
    # they are the API/infra for the surfaces and never register commands.
    cli_doc_path = path / "doc" / "cli.md"
    deliberate_no_cli = cli_doc_path.exists() and bool(
        re.search(r"_\(none\)_|no `ncc ", read_text(cli_doc_path)))
    required = [f for f in REQUIRED_FILES
                if not (f == "commands.nix" and (mod in ENGINE_MODULES or deliberate_no_cli))]

    # --- required files -----------------------------------------------------
    for req in required:
        f = path / req
        if not f.exists():
            findings.append(Finding(
                mod, "missing-required-file", 7,
                f"{mod}: fehlende Pflichtdatei `{req}`",
                f"Anlegen mit kanonischer Form (docs/developing/new-module.md), oder Begründen warum {mod} sie nie braucht.",
                path=str(f.relative_to(path.parent.parent.parent)),
            ))
        elif f.stat().st_size == 0:
            findings.append(Finding(
                mod, "empty-file", 9,
                f"{mod}: `{req}` ist 0 Bytes",
                f"`{req}` befüllen oder, wenn ungenutzt, löschen und die Referenzen aufräumen.",
                path=f"{req}",
            ))

    # --- docs ----------------------------------------------------------------
    doc_dir = path / "doc"
    has_commands = (path / "commands.nix").exists() and (path / "commands.nix").stat().st_size > 0
    if not doc_dir.is_dir():
        findings.append(Finding(
            mod, "missing-doc-dir", 5,
            f"{mod}: kein doc/ — Modul ohne Docs-Heim",
            "doc/ mit usage.md anlegen (docs-conventions: Docs leben nur in <module>/doc/).",
        ))
    else:
        if not (doc_dir / "usage.md").exists():
            findings.append(Finding(
                mod, "missing-doc-usage", 4,
                f"{mod}: doc/usage.md fehlt",
                "usage.md mit Enduser-Perspektive anlegen (was macht das Modul, wie aktiviere ich es).",
            ))
        if has_commands and not (doc_dir / "cli.md").exists():
            findings.append(Finding(
                mod, "missing-doc-cli", 4,
                f"{mod}: commands.nix vorhanden, aber doc/cli.md fehlt",
                "cli.md mit Status-Sektion anlegen (Checkliste new-module.md Punkt 9).",
            ))
        if not (doc_dir / "architecture.md").exists():
            findings.append(Finding(
                mod, "missing-doc-architecture", 2,
                f"{mod}: doc/architecture.md fehlt",
                "architecture.md (handlers/collectors/Datenfluss) anlegen.",
            ))

    # --- CLI registration vs docs --------------------------------------------
    cli_registered = bool(re.search(r"registerCommandsFor\s+\S", code_joined))
    cli_doc = doc_dir / "cli.md"
    if cli_doc.exists() and not cli_registered:
        # cli.md may document a deliberate absence ("_(none)_ — no ncc X CLI",
        # Status: compliant) — that is the documented design, not a gap.
        cli_text = read_text(cli_doc)
        deliberate_none = re.search(r"_\(none\)_|no `ncc ", cli_text)
        if not deliberate_none:
            findings.append(Finding(
                mod, "cli-documented-not-registered", 8,
                f"{mod}: doc/cli.md dokumentiert CLI, aber keine registerCommandsFor im Modul",
                "CLI via cliRegistry.registerCommandsFor registrieren (getModuleApi 'cli-registry') — oder cli.md auf die bewusst-keine-CLI-Form umstellen (_(none)_ + Status).",
            ))
    if has_commands and not cli_registered and "registerGuiDomain" not in code_joined:
        findings.append(Finding(
            mod, "commands-without-registration", 6,
            f"{mod}: commands.nix existiert, registriert aber weder CLI noch GUI",
            "Prüfen: unbemerkter No-Op? Registrierung ergänzen oder commands.nix entfernen.",
        ))

    # --- GUI ------------------------------------------------------------------
    has_page_py = any("ui/gui/page.py" in str(p) for p in texts)
    gui_registered = bool(re.search(r'registerGuiPage\s+"', code_joined))
    if has_page_py and not gui_registered:
        findings.append(Finding(
            mod, "gui-page-unregistered", 6,
            f"{mod}: ui/gui/page.py vorhanden, aber kein registerGuiPage",
            "Seite via cliRegistry.registerGuiPage registrieren — sonst ist die GUI-Fläche tot.",
        ))
    if gui_registered and not has_page_py:
        findings.append(Finding(
            mod, "gui-registered-no-page", 6,
            f"{mod}: registerGuiPage ohne ui/gui/page.py im Modul",
            "page.py ergänzen oder Registrierung entfernen (mk-domain-pages verlangt page.py).",
        ))
    # NOTE: no "core domain without GUI" check here on purpose — the GUI gate
    # (validate-gui-catalog) enforces the owner-curated CORE set, and core/base
    # domains outside it (audio, boot, localization) are config-only by design
    # (presets/blueprints write their options; see validate-systemconfig-writes).

    # --- TUI parity -----------------------------------------------------------
    # A TUI surface needs at least one real file under ui/tui/ — an empty dir
    # (e.g. stale leftover in a working tree, invisible to git) is not a surface
    # and must not produce parity findings.
    has_tui = any("ui/tui/" in str(p) for p in texts) or any(
        p.is_file() for p in (path / "ui" / "tui").rglob("*")
    )
    has_gui = gui_registered or has_page_py
    if mod not in ENGINE_MODULES:
        if has_gui and not has_tui:
            findings.append(Finding(
                mod, "tui-parity-missing", 4,
                f"{mod}: GUI-Fläche ohne TUI-Parität",
                "TUI-Surface aus docs/tui/module-integration-guide.md ableiten (Bubbletea-Patterns).",
            ))
        if has_tui and not has_gui:
            findings.append(Finding(
                mod, "gui-parity-missing", 4,
                f"{mod}: TUI-Surface ohne GUI-Parität",
                "GUI-Page nachziehen oder TUI als absichtlichen Sole-Zug dokumentieren.",
            ))

    # --- TUI stub wrappers (audit-extension) --------------------------------------
    # tui-engine's buildDomainTui/buildRootTui (lib/domain-tui.nix) require real
    # Go sources (model.go/view.go/update.go) and fall back to an `exit 1` stub
    # otherwise. If a module's own .nix files import ui/tui/default.nix while the
    # module ships no Go sources, enabling the TUI hands users a broken surface —
    # distinct from the documented no-TUI designs (those have no ui/tui at all).
    tui_default = path / "ui" / "tui" / "default.nix"
    if tui_default.exists():
        go_present = any((path / "ui" / "tui" / g).exists()
                         for g in ("model.go", "view.go", "update.go"))
        if not go_present:
            imported = any(
                re.search(r"ui/tui/default\.nix", text)
                for p, text in texts.items()
                if p.suffix == ".nix" and p != tui_default
            )
            if imported:
                findings.append(Finding(
                    mod, "tui-stub-wrapper", 7,
                    f"{mod}: ui/tui/default.nix wird importiert, aber ohne Go-Quellen (exit-1-Stub)",
                    "Entweder ui/tui/*.go liefern (funktionale TUI), oder Wrapper + Import entfernen und das No-TUI-Design in doc/cli.md dokumentieren (Muster der deferred-TUI-Policy-Items).",
                    detail=str(tui_default.relative_to(path)),
                ))

    # --- AI pack ----------------------------------------------------------------
    if not (path / "ai" / "manifest.nix").exists():
        findings.append(Finding(
            mod, "missing-ai-manifest", 1,
            f"{mod}: kein ai/manifest.nix (Assistant Pack)",
            "Falls der Assistant diese Domain ansteuern soll: doc/ai-overview.md + ai/manifest.nix (domain-ai-packs.md).",
        ))

    # --- TODO markers -------------------------------------------------------------
    todos = []
    for p, text in texts.items():
        if p.name == "CHANGELOG.md":
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if TODO_RE.search(line):
                todos.append(f"{p.relative_to(path)}:{i}")
    if todos:
        findings.append(Finding(
            mod, "todo-markers", min(3, 1 + len(todos)),
            f"{mod}: {len(todos)} TODO/FIXME/HACK-Marker offen",
            "Marker abarbeiten oder als Backlog-Item überführen und aus dem Produktbaum räumen.",
            detail="; ".join(todos[:5]),
        ))

    # --- forbidden patterns (code files only, comment lines excluded) --------------
    scan_exts = {".nix", ".py", ".go", ".sh", ".json", ".toml", ".yaml", ".yml"}
    for check, rx, why in FORBIDDEN_PATTERNS:
        if f"{mod}:{check}" in FORBIDDEN_EXEMPT:
            continue
        for p, text in texts.items():
            if p.suffix not in scan_exts:
                continue
            if check == "forbidden-moduleapi-null" and API_NULL_GUARD in text:
                continue  # hard-fail guard, not soft wiring
            for line_no, line in code_lines(p, text):
                m = rx.search(line)
                if m:
                    findings.append(Finding(
                        mod, check, 10,
                        f"{mod}: verbotenes Muster in {p.relative_to(path)}:{line_no}",
                        why,
                        detail=m.group(0).strip()[:60],
                        path=str(p.relative_to(path.parent.parent.parent)),
                    ))

    # --- test files under nixos/ (law 8) ------------------------------------------
    for p in texts:
        if p.name.startswith("test_") and p.suffix == ".py" or p.name.endswith("_test.py"):
            findings.append(Finding(
                mod, "test-under-nixos", 10,
                f"{mod}: Python-Test unter nixos/ ({p.relative_to(path)})",
                "Test nach tests/ bewegen — nixos/**/test_*.py würde mitdeployt (Law 8).",
            ))

    # --- options descriptions (heuristic) -------------------------------------------
    options_file = path / "options.nix"
    if options_file.exists():
        otext = read_text(options_file)
        n_mk = len(re.findall(r"\bmkOption\b", otext))
        n_enable = len(re.findall(r"\bmkEnableOption\b", otext))
        n_desc = len(re.findall(r"description\s*=", otext))
        n_internal = len(re.findall(r"internal\s*=\s*true", otext))
        if n_mk - n_internal > n_desc and n_mk > 0:
            findings.append(Finding(
                mod, "options-without-description", 3,
                f"{mod}: ~{n_mk - n_internal - n_desc} mkOption(s) ohne description (Heuristik)",
                "Options-Beschreibungen prüfen — Enduserfreundlichkeit beginnt bei `ncc modules info`.",
            ))


def check_tests_coverage(mods, tests_dir: Path, findings: list[Finding]) -> None:
    """Modules whose short name never appears under tests/ -> low-weight item."""
    test_texts = []
    for dirpath, _d, filenames in os.walk(tests_dir):
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix in TEXT_SUFFIXES or fn.endswith(".nix"):
                test_texts.append(read_text(p))
    blob = "\n".join(test_texts)
    for mod, _path, _layer in mods:
        if mod in ENGINE_MODULES:
            continue
        if not re.search(rf"\b{re.escape(mod)}\b", blob, re.IGNORECASE):
            findings.append(Finding(
                mod, "no-test-coverage", 3,
                f"{mod}: kein Test unter tests/ nennt das Modul",
                "Mindestens einen Smoke/Guard-Test unter tests/ ergänzen (tests/TESTING.md).",
            ))


def check_runtime_junk(nixos: Path, mods, findings: list[Finding]) -> None:
    """Runtime debris under nixos/ that ships with `ncc system-update --local`
    because the deploy copies the working tree:

    1. *.pyc — gitignored (0 tracked) but .gitignore does not protect the nix
       path copy.
    2. File-less directories (AUDIT-ERWEITERUNG #9, 2026-12-17) — git cannot
       track empty directories, so every file-less directory in a working tree
       is untracked debris (dev-era leftovers); measured 2026-12-17: 9 such
       directories in 6 modules (e.g. tui-engine src/{lib,tui,builder} from
       the 2025-12/2026-02 dev era). The deploy copy carries them to hosts.
       Calibration: nothing in the repo creates or expects them (reference
       grep 2026-12-17; the tui-engine main.go src/tui import resolves via
       the generated go.mod in the Nix store build path, not the source tree).
       Flagged topmost-only (a file-less parent covers its file-less children)
       so one deletion round converges."""
    mod_roots = {p: name for name, p, _ in mods}

    def owner_of(p: Path) -> str:
        for parent in [p, *p.parents]:
            if parent in mod_roots:
                return mod_roots[parent]
        rel = p.relative_to(nixos)
        return rel.parts[0] if rel.parts else "nixos"

    junk: dict[str, list[str]] = {}
    for dirpath, _dirnames, filenames in os.walk(nixos):
        for fn in filenames:
            if fn.endswith(".pyc"):
                p = Path(dirpath) / fn
                junk.setdefault(owner_of(p), []).append(str(p.relative_to(nixos)))
    for owner, paths in sorted(junk.items()):
        findings.append(Finding(
            owner, "runtime-junk", 5,
            f"{owner}: {len(paths)} *.pyc-Datei(en) unter nixos/ (Runtime-Müll)",
            "Löschen und prüfen, ob der Deploy-Pfad (ncc system-update) __pycache__/*.pyc ausschließt — gitignore schützt die working-tree-Kopie nicht.",
            detail="; ".join(paths[:3]),
        ))

    # EXT #9: file-less directories (bottom-up; topmost only).
    fileless: set[Path] = set()
    for dirpath, dirnames, filenames in os.walk(nixos, topdown=False):
        if filenames:
            continue
        d = Path(dirpath)
        if all((d / sub) in fileless for sub in dirnames):
            fileless.add(d)
    tops = [d for d in fileless if not any(anc in fileless for anc in d.parents)]

    empty_junk: dict[str, list[str]] = {}
    for d in sorted(tops):
        empty_junk.setdefault(owner_of(d), []).append(str(d.relative_to(nixos)))
    for owner, paths in sorted(empty_junk.items()):
        findings.append(Finding(
            owner, "runtime-junk", 5,
            f"{owner}: {len(paths)} file-loses Verzeichnis(se) unter nixos/ (Überreste — git trackt keine leeren Verzeichnisse)",
            "Löschen und prüfen, dass nichts sie zur Build-/Laufzeit erzeugt oder erwartet — die Deploy-Kopie (ncc system-update) nimmt Working-Tree-Überreste mit.",
            detail="; ".join(paths[:5]),
        ))


def check_dead_lib_files(repo: Path, nixos: Path, mods, findings: list[Finding]) -> None:
    """lib/*.nix that no other file anywhere in the repo references (any file
    type, conservative: any mention counts) is dead code shipping in the deploy
    tree. File-level only — attribute-level dead code inside an imported lib
    (e.g. chronicle multiMonitorSupport) is out of scope and tracked as owner
    decisions in deferred.md."""
    mod_roots = {p: name for name, p, _ in mods}
    lib_files = sorted(nixos.rglob("lib/*.nix"))
    if not lib_files:
        return
    # One repo-wide pass; skip VCS/tooling dirs AND docs/roadmap — the loop's
    # own bookkeeping (backlog/rounds/deferred) mentions item names and would
    # otherwise blind the conservative "any mention counts" reference check.
    others: list[tuple[Path, str]] = []
    skip_dirs = {".git", ".qwen", ".pytest_cache", ".cocoindex_code", "node_modules"}
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        if "roadmap" in Path(dirpath).relative_to(repo).parts:
            continue
        for fn in filenames:
            p = Path(dirpath) / fn
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                others.append((p, p.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
    for lib in lib_files:
        stem = lib.stem
        referenced = any(
            p != lib and stem in text for p, text in others
        )
        if referenced:
            continue
        owner = next((mod_roots[r] for r in [lib, *lib.parents] if r in mod_roots), None)
        if owner is None:
            continue
        findings.append(Finding(
            owner, "dead-lib-file", 6,
            f"{owner}: lib/{lib.name} wird von keiner Datei im Repo referenziert",
            "Verdrahten oder löschen (Löschen = Migration/CHANGELOG-Pflicht); als Roadmap-Ziel stehengelassen? dann in doc/ kennzeichnen.",
            detail=str(lib.relative_to(nixos)),
        ))


def check_unwired_tests(repo: Path, mods, findings: list[Finding]) -> None:
    """test_*.py files under tests/ that no gate runner executes never run —
    regression protection rots silently (measured 2026-12-17: 11 files, one
    already stale against a changed nix signature). Coverage = directory-level
    runners (pytest <dir> / unittest discover -s <dir>) in run-gates.sh or any
    gate script it invokes, or an explicit filename mention inside those."""
    tests_dir = repo / "tests"
    test_files = sorted(tests_dir.rglob("test_*.py"))
    gates_sh_path = tests_dir / "run-gates.sh"
    if not test_files or not gates_sh_path.exists():
        return
    gates_sh = read_text(gates_sh_path)
    scripts = [gates_sh_path]
    for m in re.findall(r'bash "\$ROOT/([^"]+\.sh)"', gates_sh):
        p = repo / m
        if p.exists():
            scripts.append(p)
    blob = "\n".join(read_text(s) for s in scripts)
    dir_runs = set(re.findall(r'pytest\s+"?\$\{?ROOT\}?/(tests/[^"\s]+)"?', blob))
    dir_runs |= set(re.findall(r'-s\s+"\$ROOT/(tests/[^"]+)"', blob))

    def module_of(rel: Path) -> str:
        top = rel.parts[1] if rel.parts[0] == "tests" else rel.parts[0]
        return "gui-engine" if top == "gui" else top

    for p in test_files:
        if p.name in blob:
            continue
        rel = p.relative_to(repo)
        if any(str(rel).startswith(d.rstrip("/") + "/") for d in dir_runs):
            continue
        mod = module_of(rel)
        findings.append(Finding(
            mod, "unwired-test", 6,
            f"{mod}: {p.relative_to(repo)} läuft in keinem Gate",
            "In einen bestehenden Gate-Runner verdrahten (run-gates.sh discover/pytest-Dir oder validate-*.sh run-Liste) oder als bewusst manueller Test in tests/TESTING.md kennzeichnen.",
            detail=str(p.relative_to(repo)),
        ))


def check_broken_doc_links(repo: Path, mods, findings: list[Finding]) -> None:
    """Markdown link targets that do not resolve. Measured 2026-12-17: 57 hits —
    mostly SSOT links one level too short (targets exist), plus case mismatches
    and stale references. docs/todo/ is excluded: plan artefacts legitimately
    reference not-yet-existing modules. Code fences and non-path targets
    (prose symbols like `listConfig`) are skipped."""
    md_files = sorted(
        set(list(repo.glob("nixos/**/README.md"))
            + list(repo.glob("nixos/**/doc/*.md"))
            + list(repo.glob("docs/**/*.md"))
            + list(repo.glob("*.md")))
    )
    link_re = re.compile(r'\[[^\]]*\]\(([^)\s]+)\)')
    path_like = re.compile(r'\.(md|nix|py|sh|go|json|template|qml|yaml|yml|toml)$')
    mod_roots = {p: name for name, p, _ in mods}

    def module_of(md: Path) -> str:
        for parent in [md, *md.parents]:
            if parent in mod_roots:
                return mod_roots[parent]
        return "docs"

    for md in md_files:
        rel_md = md.relative_to(repo)
        if str(rel_md).startswith("docs/todo/"):
            continue
        in_fence = False
        broken: list[str] = []
        for i, line in enumerate(read_text(md).splitlines(), 1):
            if line.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for m in link_re.finditer(line):
                target = m.group(1).split("#")[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                if "$" in target or "{" in target:
                    continue
                if "/" not in target and not path_like.search(target):
                    continue
                if (md.parent / target).exists() or (repo / target).exists():
                    continue
                broken.append(f"{rel_md}:{i} -> {target}")
        if broken:
            mod = module_of(md)
            findings.append(Finding(
                mod, "broken-doc-link", 4,
                f"{mod}: {len(broken)} Markdown-Link(s) zeigen ins Leere",
                "Referenz reparieren (Tiefe/Großschreibung/Ziel — Ziele existieren oft nur mit anderer Tiefe), entfernen, oder ehrlich als „geplant“ kennzeichnen.",
                detail="; ".join(broken[:4]) + (f"; +{len(broken) - 4} weitere" if len(broken) > 4 else ""),
            ))


def check_empty_source_files(repo: Path, mods, findings: list[Finding]) -> None:
    """Zero-byte files under nixos/ (except .gitkeep) are dead scaffolding that
    ships with the module tree. Measured 2026-12-17: 54 files across 8 modules.
    Empty .nix files do not parse at all (verified: `nix-instantiate --parse`
    fails), so any import of one is a latent eval break; unimported ones are
    deploy weight or unfinished features — investigate per file (delete dead
    scaffold, or park if tied to a product decision)."""
    mod_roots = {p: name for name, p, _ in mods}
    for p in sorted(repo.glob("nixos/**/*")):
        if not p.is_file():
            continue
        try:
            if p.stat().st_size != 0 or p.name == ".gitkeep":
                continue
        except OSError:
            continue
        mod = next((mod_roots[r] for r in [p, *p.parents] if r in mod_roots), "nixos")
        rel = p.relative_to(repo)
        findings.append(Finding(
            mod, "empty-source-file", 5,
            f"{mod}: {rel} ist 0 Bytes (Dead Scaffold)",
            "Untersuchen: tote Schablone löschen (Referenzen gegenprüfen), oder — falls Produktentscheidung/Feature-Rest — als solches kennzeichnen und parken. Leere .nix-Dateien parsen nicht: ein Import wäre ein latenter Eval-Fehler.",
            detail=str(rel),
        ))


def check_dead_options(repo: Path, mods, findings: list[Finding]) -> None:
    """Options declared in <module>/options.nix that no code file references
    by name. Measured 2026-12-17: 28 candidates across 6 modules (chronicle 14
    — options declared under systemConfig.modules.specialized.chronicle while
    some lib code reads services.nixos-control-center.chronicle; lock-manager 8
    — handlers use their own env vars, e.g. USE_FIDO2 vs requireFIDO2; vm 1 —
    storage.enable, already parked as vm/core-storage-orphan). End-user impact:
    the options surface promises behaviour that never runs. Declaration side:
    `key = (lib.)?mk(Enable)?Option` lines (dotted keys are the norm); internal
    `_`-prefixed and `options.`-prefixed metadata skipped. Consumer side: dotted
    leaves need the dotted path (bare tails like `enable` are too generic),
    single words a word-boundary match; blob = code files only (.nix/.py/.sh),
    excluding options.nix/template-config.nix/CHANGELOG/doc/tests/migrations.
    Workers must still rule out generic consumption (attrNames/getAttr/
    serialization) per item before acting."""
    mod_roots = {p: name for name, p, _ in mods}
    decl_re = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.\-]*)\s*=\s*(?:lib\.)?mk(?:Enable)?Option\b")
    skip_dirs = {".git", ".qwen", ".pytest_cache", ".cocoindex_code", "node_modules",
                 "doc", "docs", "tests", "migrations"}
    code_texts: list[tuple[Path, str]] = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        rel = Path(dirpath).relative_to(repo)
        if not rel.parts or "roadmap" in rel.parts:
            continue
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix not in (".nix", ".py", ".sh"):
                continue
            if fn == "options.nix" or fn == "template-config.nix" or fn.startswith("CHANGELOG"):
                continue
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                code_texts.append((p, p.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
    for mod, mod_path, _layer in mods:
        opt = mod_path / "options.nix"
        if not opt.is_file():
            continue
        leaves: list[str] = []
        for line in read_text(opt).splitlines():
            m = decl_re.match(line)
            if not m:
                continue
            key = m.group(1)
            if key.startswith("options."):
                key = key[len("options."):]
            if key.startswith("_"):
                continue
            leaves.append(key)
        dead: list[str] = []
        for leaf in leaves:
            if "." in leaf:
                pats = [re.compile(re.escape(leaf))]
            else:
                pats = [re.compile(rf"\b{re.escape(leaf)}\b")]
            referenced = False
            for _p, text in code_texts:
                if any(pt.search(text) for pt in pats):
                    referenced = True
                    break
            if not referenced:
                dead.append(leaf)
        if not dead:
            continue
        owner = next((mod_roots[r] for r in [mod_path, *mod_path.parents] if r in mod_roots), mod)
        findings.append(Finding(
            owner, "dead-option", 5,
            f"{owner}: {len(dead)} deklarierte Option(en) ohne Namens-Referenz im Code ({', '.join(dead[:4])}{'…' if len(dead) > 4 else ''})",
            "Je Item: generischen Konsum (attrNames/getAttr/Serialisierung) und Namespace-Drift ausschließen; dann Verdrahtung = Produkt-Entscheidung (Owner) — sonst Intent in doc/ kennzeichnen oder parken. OptionEN löschen ist Breaking (Hosts setzen sie; Law 7).",
            detail="; ".join(dead[:6]) + ("; …" if len(dead) > 6 else ""),
        ))


def check_wizard_dead_writes(repo: Path, nixos: Path, mods, findings: list[Finding]) -> None:
    """install-wizard config-writer functions that write module config to a path
    with NO corresponding module (no dir with template-config.nix under nixos/).

    Leaf configs load leniently (config-loader `importNix` + `recursiveUpdate`,
    NOT strict NixOS module eval), so a write to a nonexistent module path is
    silently dropped — a dead write that ships with the wizard and misleads
    readers into thinking the option does something. Measured 2026-12-18:
    `write_overrides_config` -> core/base/overrides and `write_logging_config`
    -> core/base/logging (both defined in scripts/setup/config/config-writer.nix,
    called from collect-system-data.nix + apply-install-template.nix, read by
    nothing outside install-wizard; `enableSSH`/`buildLogLevel` live in
    ssh-manager / system-manager instead). Only literal targets are checked;
    dynamic `$var` targets (e.g. `write_module_config "$rel"`) are skipped."""
    valid = {str(p.relative_to(nixos)) for _n, p, _layer in mods}
    wizard = nixos / "core/management/install-wizard"
    if not wizard.is_dir():
        return
    target_re = re.compile(r'write_module_config\s*\\?"([^"\\$]+)\\?"')
    dead: dict[str, set[str]] = {}
    for p in sorted(wizard.rglob("*.nix")):
        text = read_text(p)
        for m in target_re.finditer(text):
            target = m.group(1)
            if not (target.startswith("core/") or target.startswith("modules/")):
                continue
            if target in valid:
                continue
            dead.setdefault(target, set()).add(str(p.relative_to(wizard)))
    for target, files in sorted(dead.items()):
        findings.append(Finding(
            "install-wizard", "wizard-dead-write", 6,
            f"install-wizard: schreibt Module-Config nach `{target}` — es gibt kein Modul unter nixos/{target} (Dead Write)",
            "write_*_config-Funktion auf das reale Modul umhängen oder die tote Funktion entfernen (v1-Überrest); der lenient Loader verschluckt den Write geräuschlos. (Nicht vermischen mit dem audio-`system`-Key-Mismatch — das ist ein Key-, kein Pfad-Problem.)",
            detail=f"{target} <- {', '.join(sorted(files)[:2])}",
        ))


def check_shared_tmp_test_paths(repo: Path, findings: list[Finding]) -> None:
    """Test files writing to a fixed /tmp/<name> path (instead of a unique
    temp dir) race under parallel execution. Measured 2026-12-17: 16 literals
    across 12 files; two wave-11 workers independently hit gate-red from
    concurrent evals of /tmp/ncc-schedule-grant-eval.nix (foreign values in
    the eval result). Fix: tempfile.mkdtemp() or PID-unique paths."""
    tests_dir = repo / "tests"
    if not tests_dir.is_dir():
        return
    hit_re = re.compile(r'(?:Path|open)\(\s*["\'](/tmp/[A-Za-z0-9_.\-]+)["\']')
    ok_re = re.compile(r'tempfile|mkdtemp|mkstemp|gettempdir|TMPDIR|NamedTemporary')
    for p in sorted(tests_dir.rglob("*.py")):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = p.relative_to(repo)
        top = rel.parts[1] if rel.parts[0] == "tests" else rel.parts[0]
        mod = "gui-engine" if top == "gui" else top
        for lineno, line in enumerate(text.splitlines(), 1):
            if ok_re.search(line):
                continue
            m = hit_re.search(line)
            if not m:
                continue
            findings.append(Finding(
                mod, "shared-tmp-test-path", 6,
                f"{mod}: {rel}:{lineno} schreibt auf fixen Pfad {m.group(1)}",
                "Auf tempfile.mkdtemp()/PID-eindeutigen Pfad umstellen — parallele Wellen-Worker schreiben sonst in denselben Pfad (gemessen: Gate-Races Welle 11). Suite muss danach grün bleiben.",
                detail=f"{rel}:{lineno}",
            ))


# --- Use-case coverage (Scout-Messklasse: top-down Endnutzer-Abdeckung) -------
#
# Frage je Endnutzer-Use-Case: verdrahtet irgendein Modulteil die kanonische
# Tooling-Schicht für das Bedürfnis? Gemessen 2026-12-18 (Scout-Runde, Klasse
# "Use-Case-Abdeckung"): sieben kanonische Bedürfnisse hatten null Modulteile —
# Belege je Keyword stehen in den Finding-Texten. Ein Keyword-Treffer zählt als
# Abdeckung, egal in welchem Modul (Backlog = Funktion des Repo-Zustands: das
# Modul bauen lässt das Item verschwinden). Floor, nicht Ceiling.
#
# Scan-Fläche: *.nix unter nixos/, Kommentarzeilen gestrippt (code_lines);
# nixos/custom/ ist AUSGESCHLOSSEN — custom/ ist das Copy-Paste-Beispielbuch,
# keine Module (custom/example_borg_backup.nix ist der BELEG für das Backup-
# Loch, nicht deren Abdeckung). .go/.py/.md sind keine Service-Wiring-Fläche.
#
# Kalibrierung (gemessen 2026-12-18 — beim Erweitern der Tabelle beachten):
# - `openvpn` ist kein VPN-Keyword: einziger Treffer ist nm-openvpn in der
#   System-Konto-Ausschlussliste des user-Moduls (core/base/user/password-
#   manager.nix:34), kein VPN-Wiring. wireguard|tailscale messen 0.
# - Kurze Tokens mit Wortgrenze (\bnfs\b): "confs" in bootentry-manager/
#   commands.nix:121 ist kein NFS-Bezug.
# - "Bluetooth"-Prosa in hardware/default.nix:27 ist ein Kommentar (Firmware-
#   Notiz) — Comment-Stripping entfernt ihn; `bluez` (der Stack) misst 0.
# - `printing` allein würde nixify/data/programs-database.nix (Scan-Mapping-
#   DB, "HP Linux Imaging and Printing") permanent maskieren → nur cups/
#   services.printing.

USE_CASE_NEEDS: list[dict] = [
    {
        "need": "backup-user-data",
        "module": "backup-manager",
        "weight": 8,
        "patterns": [r"\bborgmatic\b", r"\brestic\b", r"\bborgbackup\b"],
        "summary": "Backup/Recovery: kein Modulteil verdrahtet User-Data-Backup (borg/restic) — einziger Borg-Stack ist custom/example_borg_backup.nix (manuell kopieren)",
        "action": "Builder: neues opt-in Modul (enable=false) — deklare Backup-Jobs (Quellen, Ziel lokal/NAS, Zeitplan, Encryption) + `ncc backup run|status|restore`. Beleg: borgmatic/restic/borgbackup = 0 Modultreffer; install-wizard-Texte versprechen 'backup tools' (SETUP_FEATURES server), install-bases/server.nix hat aber packageModules=[].",
    },
    {
        "need": "vpn-remote-access",
        "module": "vpn-manager",
        "weight": 7,
        "patterns": [r"wireguard", r"tailscale"],
        "summary": "Network/Remote-Access: kein VPN (wireguard/tailscale) — network-Modul deckt nur NM/WiFi/Firewall/DNS/hostname",
        "action": "Builder: opt-in VPN-Modul — WireGuard (Schlüsselgenerierung, Peer-Verwaltung, Firewall-Integration über network-API) und/oder Tailscale; `ncc vpn status|peer …`. Beleg: wireguard/tailscale = 0 Treffer in nixos/.",
    },
    {
        "need": "file-sharing-nas",
        "module": "storage-manager",
        "weight": 6,
        "patterns": [r"\bsamba\b", r"\bcifs\b", r"\bnfs\b", r"\bautofs\b"],
        "summary": "Homelab/Desktop: kein Filesharing/NAS (samba/cifs/nfs) und keine Mount-Verwaltung nach der Installation",
        "action": "Builder: opt-in storage-Modul — deklare Mounts (Device/UUID, fsType, automount) + optional Samba-Shares; `ncc storage mounts|shares`. Beleg: samba/cifs/nfs/autofs = 0 Modultreffer; fileSystems nur in install-wizard (Install-Partitionierung) + nixify-ISO; custom/example_borg_backup.nix:28-33 mountet das NAS per Hand (cifs).",
    },
    {
        "need": "printing",
        "module": "printing",
        "weight": 5,
        "patterns": [r"\bcups\b", r"cupsd", r"services\.printing"],
        "summary": "Desktop/Office: kein Drucken/CUPS — null Konfiguration; install-wizard-Text behauptet 'printer support' für die desktop-Basis",
        "action": "Klein, opt-in: services.printing + Treiber-Pakete + Status-Fläche. Platzierungs-Entscheidung (eigenes Modul vs. packages-Set + desktop-Modul-Komponente) an Owner. Beleg: cups/cupsd/services.printing = 0 Treffer in nixos/.",
    },
    {
        "need": "laptop-power",
        "module": "power-manager",
        "weight": 5,
        "patterns": [r"\btlp\b", r"auto-cpufreq", r"power-profiles-daemon"],
        "summary": "Laptop/Desktop: keine Power-Verwaltung (TLP/power-profiles-daemon/auto-cpufreq, Suspend/Lid) — 0 Treffer",
        "action": "Klein, opt-in: Power-Profile, Suspend-bei-Lid, Battery-Schwellen; detektionsgetrieben (Laptop vs. Desktop). Hinweis: docs/features.md tracked '[~] Deeper CPU power / frequency UX' — Owner entscheidet, ob konsolidiert wird. Beleg: tlp/auto-cpufreq/power-profiles-daemon = 0 Treffer.",
    },
    {
        "need": "bluetooth-devices",
        "module": "bluetooth",
        "weight": 4,
        "patterns": [r"\bbluez\b", r"hardware\.bluetooth"],
        "summary": "Desktop/Gaming: kein Bluetooth-Stack/-Gerätemanagement (bluez) — nur eine Firmware-Kommentar-Erwähnung im hardware-Modul",
        "action": "Owner-Entscheidung: hardware-Modul-Komponente (services + Pairing-Fläche) vs. eigenes Modul; Bedarf für BT-Kopfhörer/Controller (Gaming-Use-Case). Beleg: bluez/hardware.bluetooth = 0 Code-Treffer (hardware/default.nix:27 'Bluetooth' ist Kommentar — scan-stripped).",
    },
    {
        "need": "firmware-updates",
        "module": "firmware-manager",
        "weight": 4,
        "patterns": [r"\bfwupd\b", r"\blvfs\b"],
        "summary": "Security/Wartung: keine Firmware-Updates (fwupd/LVFS) — hardware-Modul macht nur Erkennung/Treiber-Konfig",
        "action": "Klein, opt-in: services.fwupd + Update-Prüf-Fläche (könnte auf system-manager-Update-Tooling aufsetzen — Owner entscheidet Platzierung). Beleg: fwupd/lvfs = 0 Treffer in nixos/.",
    },
]


def check_use_case_coverage(nixos: Path, findings: list[Finding]) -> None:
    """Top-down use-case coverage: kanonische Bedürfnis-Tooling je Use-Case.

    Ein Finding pro unbeantwortem Bedürfnis (stable ID über den need-Token im
    detail-Feld). Siehe USE_CASE_NEEDS-Kommentar oben für Scan-Fläche +
    Kalibrierung."""
    if not nixos.is_dir():
        return
    code_texts: list[str] = []
    for p in sorted(nixos.rglob("*.nix")):
        rel_parts = p.relative_to(nixos).parts
        if rel_parts and rel_parts[0] == "custom":
            continue
        text = read_text(p)
        if not text:
            continue
        joined = "\n".join(line for _n, line in code_lines(p, text))
        if joined:
            code_texts.append(joined)
    blob = "\n".join(code_texts)
    for need in USE_CASE_NEEDS:
        if any(re.search(pat, blob) for pat in need["patterns"]):
            continue
        findings.append(Finding(
            need["module"], "use-case-gap", need["weight"],
            need["summary"],
            need["action"],
            detail=need["need"],
        ))


def check_doc_substance(mods, findings: list[Finding]) -> None:
    """Doku/UX-Konsistenz (Messklasse: Endnutzer-Hilfe-Substanz).

    Regressions-Guard für die wichtigste Endnutzer-Doku je Modul (doc/usage.md):
    eine usage.md, die existiert aber substanzlos ist, ist schlechter als keine —
    sie täuscht Hilfe vor, ohne zu geben. `missing-doc-usage` fängt das Fehlen,
    dieser Check fängt den Stub. Engine-Module sind Infra-Struktur (ihre Doku ist
    für Integratoren), deshalb ausgenommen. Kalibriert 2026-12-18: Nicht-Engine-
    usage.md Minimum 555 Zeichen → Schwelle 300 ist aktuell 0-Finding (Doku
    gesund) und fängt künftiges Doku-Rot als Backlog-Item."""
    for mod, path, _layer in mods:
        if mod in ENGINE_MODULES:
            continue
        usage = path / "doc" / "usage.md"
        if not usage.exists():
            continue
        n = len(re.sub(r"\s+", "", read_text(usage)))
        if n < DOC_SUBSTANCE_MIN_CHARS:
            findings.append(Finding(
                mod, "thin-doc-usage", 3,
                f"{mod}: doc/usage.md ist ein Stub ({n} Zeichen ohne Whitespace < {DOC_SUBSTANCE_MIN_CHARS}) — Endnutzer-Hilfe fehlt inhaltlich",
                "usage.md mit substanzierter Endnutzer-Hilfe anreichern: was macht das Modul, wie aktiviere ich es, welche Optionen sind typisch (docs/developing/new-module.md, usage.md-Kapitel).",
                detail=f"{n} Zeichen",
            ))


def coverage_snapshot(nixos: Path) -> dict:
    snap: dict = {}
    env_dir = nixos / "core/base/desktop/components/environments"
    if env_dir.is_dir():
        snap["desktop_environments"] = sorted(d.name for d in env_dir.iterdir() if d.is_dir())
    catalog = nixos / "core/base/packages/lib/intent-catalog.nix"
    if catalog.exists():
        sets = sorted(set(re.findall(r'partOfSet\s*=\s*"([^"]+)"', read_text(catalog))))
        if sets:
            snap["package_sets"] = sets
    domains: dict[str, str] = {}
    for commands in nixos.rglob("commands.nix"):
        text = read_text(commands)
        for m in DOMAIN_RE.finditer(text):
            gm = re.search(r'group\s*=\s*"(core|features)"', m.group(2))
            domains[m.group(1)] = gm.group(1) if gm else "?"
    snap["gui_domains"] = dict(sorted(domains.items()))
    return snap


def aggregate(findings: list[Finding]) -> list[Finding]:
    """Merge multiple hits of the same (module, check) into one backlog item."""
    groups: dict[tuple[str, str], list[Finding]] = {}
    for f in findings:
        groups.setdefault((f.module, f.check), []).append(f)
    out = []
    for (_mod, _check), fs in groups.items():
        if len(fs) == 1:
            out.append(fs[0])
            continue
        base = fs[0]
        locs = "; ".join(filter(None, [(f.detail or f.path) for f in fs[:3]]))
        extra = len(fs) - 3
        if extra > 0:
            locs += f"; +{extra} weitere"
        agg = Finding(
            base.module, base.check, max(f.weight for f in fs),
            f"{base.summary} ({len(fs)} Stellen)",
            base.action, detail=locs, path=base.path,
        )
        agg.id = f"{base.module}/{base.check}"
        out.append(agg)
    return out


def parse_deferred(repo: Path) -> set[str]:
    f = repo / "docs/roadmap/deferred.md"
    if not f.exists():
        return set()
    ids = set()
    for line in read_text(f).splitlines():
        # Documented format: "- `<item-id>` — reason". Only the line-leading
        # id counts; backticks in the reason text (paths, code) are not ids.
        # The old finditer required two slashes and silently dropped shorter
        # ids like `system-manager/empty-source-file`.
        m = re.match(r"^\s*-\s*`([^`]+/[^`]+)`", line)
        if m:
            ids.add(m.group(1))
    return ids


def git_head(repo: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--max-items", type=int, default=80)
    args = parser.parse_args()

    repo = Path(args.repo_root).resolve() if args.repo_root else Path(__file__).resolve().parents[2]
    nixos = repo / "nixos"
    out = Path(args.out) if args.out else repo / "docs/roadmap/backlog.md"

    mods = find_modules(nixos)
    findings: list[Finding] = []
    for mod, path, layer in mods:
        check_module(mod, path, layer, findings)
    check_tests_coverage(mods, repo / "tests", findings)
    check_runtime_junk(nixos, mods, findings)
    check_dead_lib_files(repo, nixos, mods, findings)
    check_unwired_tests(repo, mods, findings)
    check_broken_doc_links(repo, mods, findings)
    check_empty_source_files(repo, mods, findings)
    check_dead_options(repo, mods, findings)
    check_wizard_dead_writes(repo, nixos, mods, findings)
    check_shared_tmp_test_paths(repo, findings)
    check_use_case_coverage(nixos, findings)
    check_doc_substance(mods, findings)
    findings = aggregate(findings)

    deferred = parse_deferred(repo)
    open_items = [f for f in findings if f.id not in deferred]
    deferred_items = [f for f in findings if f.id in deferred]
    open_items.sort(key=lambda f: (-f.weight, f.module, f.id))

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# NCC Autonomous Backlog",
        "",
        "<!-- Generated by tests/audit/audit.py — nicht von Hand pflegen.",
        "     Backlog ist eine Funktion des Repo-Zustands: behobene Items verschwinden.",
        "     Festgehackte Items nach docs/roadmap/deferred.md (Item-ID in Backticks). -->",
        "",
        f"Generated: {now} · Commit: `{git_head(repo)}` · Module: {len(mods)} · "
        f"Offene Items: {len(open_items)} · Deferred: {len(deferred_items)}",
        "",
    ]
    if FORBIDDEN_EXEMPT:
        lines += [
            "## Bekannte Ausnahmen (bewusst nicht gescort — Owner-Entscheidung nötig)",
            "",
        ]
        for key, reason in sorted(FORBIDDEN_EXEMPT.items()):
            lines.append(f"- `{key}`: {reason}")
        lines.append("")
    lines += [
        "## Top-Items (der Agent wählt das höchstbewertete offene Item — 1 Item = 1 Runde)",
        "",
        "| # | Score | Modul | Kategorie | Befund | Nächster Schritt | ID |",
        "|---|-------|-------|-----------|--------|------------------|----|",
    ]
    for i, f in enumerate(open_items[: args.max_items], 1):
        summary = f.summary.replace("|", "\\|")
        action = f.action.replace("|", "\\|")
        lines.append(f"| {i} | {f.weight} | `{f.module}` | `{f.check}` | {summary} | {action} | `{f.id}` |")
    if len(open_items) > args.max_items:
        lines.append(f"| … | | | | {len(open_items) - args.max_items} weitere Items | vgl. Sektion 'Alle Items' | |")

    lines += ["", "## Alle Items nach Modul", ""]
    by_mod: dict[str, list[Finding]] = {}
    for f in open_items:
        by_mod.setdefault(f.module, []).append(f)
    for mod in sorted(by_mod):
        lines.append(f"### {mod}")
        for f in by_mod[mod]:
            detail = f" — `{f.detail}`" if f.detail else ""
            lines.append(f"- **[{f.weight}]** {f.check}: {f.summary}{detail}")
            lines.append(f"  - Aktion: {f.action}")
            if f.path:
                lines.append(f"  - Pfad: `{f.path}` · ID: `{f.id}`")
        lines.append("")

    if deferred_items:
        lines += ["## Deferred (nicht neu picken, solange sich nichts ändert)", ""]
        for f in deferred_items:
            lines.append(f"- `{f.id}` — {f.summary}")
        lines.append("")

    snap = coverage_snapshot(nixos)
    lines += ["## Coverage-Snapshot (informativ, nicht gescort)", ""]
    if "desktop_environments" in snap:
        lines.append(f"- Desktop-Umgebungen: {', '.join(snap['desktop_environments'])}")
    if "package_sets" in snap:
        lines.append(f"- Paket-Sets (Use-Cases): {', '.join(snap['package_sets'])}")
    if "gui_domains" in snap:
        core = [d for d, g in snap["gui_domains"].items() if g == "core"]
        feat = [d for d, g in snap["gui_domains"].items() if g == "features"]
        lines.append(f"- GUI-Domains (core): {', '.join(core) or '—'}")
        lines.append(f"- GUI-Domains (features): {', '.join(feat) or '—'}")
    lines.append("")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")

    try:
        shown_out = out.relative_to(repo)
    except ValueError:
        shown_out = out
    print(f"audit: {len(findings)} findings ({len(open_items)} open, {len(deferred_items)} deferred) "
          f"across {len(mods)} modules -> {shown_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())