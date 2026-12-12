#!/usr/bin/env bash
# Behaviour: scripts/ensure-commit-docs.py, called by .githooks/pre-commit.
# No existing test covers commit-time changelog/version staging (tests/gates/*
# checks migrations and docs layout, not the index).
set -euo pipefail
# Pre-commit exports GIT_INDEX_FILE. Keep this fixture on its own repo.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR GIT_OBJECT_DIRECTORY

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/scripts/ensure-commit-docs.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

g() { git -C "$TMP" "$@"; }
gc() {
  git -C "$TMP" -c user.email="ncc-test@example.com" -c user.name="ncc test" "$@"
}

g init -q -b main

write() {
  local path="$1"
  mkdir -p "$(dirname "$TMP/$path")"
  cat >"$TMP/$path"
}

write nixos/mods/demo/default.nix <<'EOF'
{
  _module.metadata = {
    name = "demo";
    version = "1.0.0";
  };
}
EOF
write nixos/mods/demo/options.nix <<'EOF'
{ lib }:
{
  _version = lib.mkOption {
    type = lib.types.str;
    default = "1.0.0";
    description = "Demo module version";
  };
}
EOF
write nixos/mods/demo/config.nix <<'EOF'
{ }
EOF
write nixos/mods/demo/template-config.nix <<'EOF'
{
  configVersion = "2.1";
}
EOF
write nixos/mods/demo/components/config-migration/schema.nix <<'EOF'
{
  currentVersion = "2.1";
}
EOF
write nixos/mods/demo/doc/usage.md <<'EOF'
# usage
EOF
write nixos/mods/demo/CHANGELOG.md <<'EOF'
# Changelog

## [Unreleased]

## [1.0.0] - 2025-12-09

### Added
- Initial release of the demo module
EOF
write nixos/mods/demo/nested/default.nix <<'EOF'
{
  _module.metadata = {
    name = "nested";
    version = "1.0.0";
  };
}
EOF
write nixos/mods/demo/nested/config.nix <<'EOF'
{ }
EOF
write nixos/mods/demo/nested/CHANGELOG.md <<'EOF'
# Changelog

## [Unreleased]

## [1.0.0] - 2025-12-09

### Added
- Initial release of the nested module
EOF
write README.md <<'EOF'
# fixture
EOF

g add .
gc commit -q -m "init"

clear_merge() {
  local merge
  merge="$(g rev-parse --git-path MERGE_HEAD 2>/dev/null || true)"
  if [[ -n "$merge" && "$merge" != /* ]]; then
    merge="$TMP/$merge"
  fi
  if [[ -n "${merge:-}" ]]; then
    rm -f "$merge"
  fi
}

reset_repo() {
  clear_merge
  g reset -q --hard HEAD
  g clean -fdq
}

out=""
rc=0
run_hook() {
  set +e
  out="$(python3 "$SCRIPT" --repo "$TMP" 2>&1)"
  rc=$?
  set -e
}

fail() {
  echo "FAIL: $*" >&2
  echo "$out" >&2
  exit 1
}

assert_ok() {
  run_hook
  if [[ "$rc" -ne 0 ]]; then
    fail "expected exit 0 — $*"
  fi
}

assert_fail() {
  local needle="$1"
  shift
  run_hook
  if [[ "$rc" -eq 0 ]]; then
    fail "expected exit 1 — $*"
  fi
  if ! grep -qF -- "$needle" <<<"$out"; then
    fail "missing [$needle] — $*"
  fi
}

cached_has() {
  g diff --cached --name-only | grep -qx "$1"
}

note_changelog() {
  local rel="$1"
  local line="$2"
  REPO="$TMP" REL="$rel" LINE="$line" python3 - <<'PY'
import os
from pathlib import Path
path = Path(os.environ["REPO"]) / os.environ["REL"]
text = path.read_text()
old = "## [Unreleased]\n"
new = "## [Unreleased]\n\n- " + os.environ["LINE"] + "\n"
if old not in text:
    raise SystemExit(f"no unreleased heading in {path}")
path.write_text(text.replace(old, new, 1))
PY
}

bump_version_files() {
  local ver="$1"
  REPO="$TMP" VER="$ver" python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["REPO"]) / "nixos/mods/demo"
ver = os.environ["VER"]
for name in ("default.nix", "options.nix"):
    file = root / name
    file.write_text(file.read_text().replace("1.0.0", ver, 1))
PY
}

# 1. Code without a changelog bullet is refused.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
g add nixos/mods/demo/config.nix
assert_fail "no new changelog bullet" "code without changelog"

# 2. A written but unstaged changelog is staged and the commit is allowed.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
g add nixos/mods/demo/config.nix
note_changelog nixos/mods/demo/CHANGELOG.md "Enable the demo flag so hosts can turn the module on."
assert_ok "unstaged changelog"
if ! grep -q "staged nixos/mods/demo/CHANGELOG.md" <<<"$out"; then
  fail "changelog was not staged"
fi
if ! cached_has "nixos/mods/demo/CHANGELOG.md"; then
  fail "changelog missing from index"
fi

# 3. Docs-only commits do not pull an unstaged changelog in.
reset_repo
printf '# usage\n\nMore detail.\n' >"$TMP/nixos/mods/demo/doc/usage.md"
g add nixos/mods/demo/doc/usage.md
printf '\n- Unrelated note that must stay unstaged for now.\n' >>"$TMP/nixos/mods/demo/CHANGELOG.md"
assert_ok "docs only"
if grep -q "staged " <<<"$out"; then
  fail "docs-only commit staged extra files: $out"
fi
if cached_has "nixos/mods/demo/CHANGELOG.md"; then
  fail "docs-only commit included CHANGELOG.md"
fi

# 4. Version-only unstaged edits are staged when the changelog names the version.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "Bump demo to 1.1.0 so hosts drop the old path."
g add nixos/mods/demo/config.nix nixos/mods/demo/CHANGELOG.md
bump_version_files 1.1.0
assert_ok "version-only stage"
for f in nixos/mods/demo/default.nix nixos/mods/demo/options.nix; do
  if ! grep -q "staged $f" <<<"$out"; then
    fail "did not stage $f: $out"
  fi
  if ! cached_has "$f"; then
    fail "$f not in index"
  fi
done

# 5. A version bump mixed with other unstaged edits is not auto-staged.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "Adjust demo config for the new flag."
g add nixos/mods/demo/config.nix nixos/mods/demo/CHANGELOG.md
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
file = Path(os.environ["REPO"]) / "nixos/mods/demo/default.nix"
file.write_text(file.read_text().replace(
    'version = "1.0.0";',
    'version = "1.2.0";\n    note = "wip";',
))
PY
assert_fail "other unstaged" "mixed version edit"
if cached_has "nixos/mods/demo/default.nix"; then
  fail "mixed default.nix was staged"
fi
if ! grep -q 'version = "1.0.0"' <<<"$(g show :nixos/mods/demo/default.nix)"; then
  fail "index version changed"
fi

# 6. Staged migration without a version bump is refused.
reset_repo
mkdir -p "$TMP/nixos/mods/demo/migrations"
printf '{ }\n' >"$TMP/nixos/mods/demo/migrations/v1.0.0-to-v1.1.0.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "Remove the obsolete demo script path."
g add nixos/mods/demo/migrations/v1.0.0-to-v1.1.0.nix nixos/mods/demo/CHANGELOG.md
assert_fail "metadata version >= 1.1.0" "migration without bump"

# 7. Migration plus unstaged version bumps and a named changelog entry passes.
reset_repo
mkdir -p "$TMP/nixos/mods/demo/migrations"
printf '{ }\n' >"$TMP/nixos/mods/demo/migrations/v1.0.0-to-v1.1.0.nix"
g add nixos/mods/demo/migrations/v1.0.0-to-v1.1.0.nix
note_changelog nixos/mods/demo/CHANGELOG.md "Bump demo to 1.1.0 and drop the old script."
bump_version_files 1.1.0
assert_ok "migration with bump"
for f in nixos/mods/demo/CHANGELOG.md nixos/mods/demo/default.nix nixos/mods/demo/options.nix; do
  if ! cached_has "$f"; then
    fail "$f was not staged for migration bump"
  fi
done

# 8. Metadata and options versions must move together.
reset_repo
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["REPO"]) / "nixos/mods/demo"
file = root / "default.nix"
file.write_text(file.read_text().replace("1.0.0", "1.1.0", 1))
log = root / "CHANGELOG.md"
old = "## [Unreleased]\n"
log.write_text(log.read_text().replace(old, old + "\n- Bump demo metadata to 1.1.0 only.\n", 1))
PY
g add nixos/mods/demo/default.nix nixos/mods/demo/CHANGELOG.md
assert_fail "must be the same value" "version skew"

# 9. Vague bullets do not count.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "TODO"
g add nixos/mods/demo/config.nix nixos/mods/demo/CHANGELOG.md
assert_fail "too vague" "placeholder bullet"

# 10. Nested module uses its own changelog, not the parent.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/nested/config.nix"
g add nixos/mods/demo/nested/config.nix
printf '\n- Parent note that must not satisfy the nested module.\n' >>"$TMP/nixos/mods/demo/CHANGELOG.md"
assert_fail "nixos/mods/demo/nested/CHANGELOG.md" "nested changelog"
if cached_has "nixos/mods/demo/CHANGELOG.md"; then
  fail "parent changelog was staged for a nested change"
fi

# 11. A staged changelog note survives a worktree that dropped it.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "Keep the staged demo note about the flag."
g add nixos/mods/demo/config.nix nixos/mods/demo/CHANGELOG.md
g show HEAD:nixos/mods/demo/CHANGELOG.md >"$TMP/nixos/mods/demo/CHANGELOG.md"
assert_ok "keep staged changelog"
if ! g show :nixos/mods/demo/CHANGELOG.md | grep -q "Keep the staged demo note"; then
  fail "staged changelog note was overwritten"
fi

# 12. Paths that are not a module do not need a module changelog.
reset_repo
printf '# fixture\n\nEdited.\n' >"$TMP/README.md"
g add README.md
mkdir -p "$TMP/nixos/custom"
printf '{ }\n' >"$TMP/nixos/custom/note.nix"
g add nixos/custom/note.nix
assert_ok "outside module"
if grep -q "ensure-commit-docs: ok" <<<"$out"; then
  fail "non-module paths were treated as a module: $out"
fi

# 13. Merges are not asked for a second changelog pass.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
g add nixos/mods/demo/config.nix
merge="$(g rev-parse --git-path MERGE_HEAD)"
if [[ "$merge" != /* ]]; then
  merge="$TMP/$merge"
fi
echo "0123456789abcdef0123456789abcdef01234567" >"$merge"
assert_ok "merge skip"
rm -f "$merge"

# 14. A config-schema migration must not demand a module version bump.
reset_repo
mkdir -p "$TMP/nixos/mods/demo/components/config-migration/schema/migrations"
printf '{ }\n' >"$TMP/nixos/mods/demo/components/config-migration/schema/migrations/v2.1-to-v2.2.nix"
note_changelog nixos/mods/demo/CHANGELOG.md "Ship config schema 2.2 for the platform field."
g add nixos/mods/demo/components/config-migration/schema/migrations/v2.1-to-v2.2.nix nixos/mods/demo/CHANGELOG.md
assert_fail "currentVersion >= 2.2" "schema migration without currentVersion"
if grep -q "metadata version" <<<"$out"; then
  fail "schema migration required a module version bump: $out"
fi

# 15. Schema currentVersion and template configVersion stage together; module version stays.
reset_repo
mkdir -p "$TMP/nixos/mods/demo/components/config-migration/schema/migrations"
printf '{ }\n' >"$TMP/nixos/mods/demo/components/config-migration/schema/migrations/v2.1-to-v2.2.nix"
g add nixos/mods/demo/components/config-migration/schema/migrations/v2.1-to-v2.2.nix
printf '{ }\n' >"$TMP/nixos/mods/demo/components/config-migration/schema/v2.2.nix"
g add nixos/mods/demo/components/config-migration/schema/v2.2.nix
note_changelog nixos/mods/demo/CHANGELOG.md "Bump config schema to 2.2 and keep the module at 1.0.0."
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["REPO"]) / "nixos/mods/demo"
for rel in ("components/config-migration/schema.nix", "template-config.nix"):
    file = root / rel
    file.write_text(file.read_text().replace("2.1", "2.2", 1))
PY
assert_ok "schema version-only stage"
for f in \
  nixos/mods/demo/CHANGELOG.md \
  nixos/mods/demo/components/config-migration/schema.nix \
  nixos/mods/demo/template-config.nix
do
  if ! cached_has "$f"; then
    fail "$f was not staged for the config schema bump"
  fi
done
if cached_has "nixos/mods/demo/default.nix"; then
  fail "module default.nix was staged for a config schema bump"
fi
if ! grep -q 'version = "1.0.0"' <<<"$(g show :nixos/mods/demo/default.nix)"; then
  fail "module version changed during a config schema bump"
fi

# 16. currentVersion and template configVersion must stay equal.
reset_repo
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["REPO"]) / "nixos/mods/demo"
file = root / "components/config-migration/schema.nix"
file.write_text(file.read_text().replace("2.1", "2.2", 1))
log = root / "CHANGELOG.md"
old = "## [Unreleased]\n"
log.write_text(log.read_text().replace(old, old + "\n- Move config schema currentVersion to 2.2.\n", 1))
PY
g add nixos/mods/demo/components/config-migration/schema.nix nixos/mods/demo/CHANGELOG.md
assert_fail "must match" "schema/template skew"

# 17. A bullet under an already released version does not document the commit.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
path = Path(os.environ["REPO"]) / "nixos/mods/demo/CHANGELOG.md"
text = path.read_text()
old = "- Initial release of the demo module\n"
new = old + "- Reword the already released demo note after the fact.\n"
if old not in text:
    raise SystemExit("released bullet missing")
path.write_text(text.replace(old, new, 1))
PY
g add nixos/mods/demo/config.nix nixos/mods/demo/CHANGELOG.md
assert_fail "no new changelog bullet" "released section bullet"

# 18. An Unreleased note does not pull a released-section edit into the commit.
reset_repo
printf '{ enabled = true; }\n' >"$TMP/nixos/mods/demo/config.nix"
g add nixos/mods/demo/config.nix
note_changelog nixos/mods/demo/CHANGELOG.md "Describe the demo flag in the unreleased section."
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
path = Path(os.environ["REPO"]) / "nixos/mods/demo/CHANGELOG.md"
text = path.read_text().replace("Initial release", "Initial public release", 1)
path.write_text(text)
PY
assert_fail "no new changelog bullet" "do not autostage released edits"
if cached_has "nixos/mods/demo/CHANGELOG.md"; then
  fail "released-section edit was staged with the Unreleased note"
fi

# 19. A module version cannot move backwards.
reset_repo
note_changelog nixos/mods/demo/CHANGELOG.md "Roll the demo module back to 0.9.0 for the fixture."
REPO="$TMP" python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["REPO"]) / "nixos/mods/demo"
for name in ("default.nix", "options.nix"):
    file = root / name
    file.write_text(file.read_text().replace("1.0.0", "0.9.0", 1))
PY
g add nixos/mods/demo/default.nix nixos/mods/demo/options.nix nixos/mods/demo/CHANGELOG.md
assert_fail "went backwards" "version downgrade"

echo "OK: ensure-commit-docs"
