#!/usr/bin/env python3
"""Stage module changelog + version-only edits, then refuse undocumented code.

Runs from .githooks/pre-commit before the hard gates.

- Code under a module (not doc/ or other markdown) needs a new Keep a Changelog
  bullet in <module>/CHANGELOG.md. A vague "TODO" does not count.
- A written Unreleased note is git-added only when the rest of CHANGELOG.md
  is unchanged. Edits to an already released section stay unstaged, and a
  bullet there does not document the commit. A worktree that would drop
  staged Unreleased notes is left unstaged.
- A version edit is staged only when it is the only unstaged change in that
  file. Versions cannot move backwards. This script does not bump either one.
- Module track: <module>/migrations/vFROM-to-vTO.nix requires
  _module.metadata.version and options _version >= TO, and those two match.
- Config-schema track: config-migration/schema/migrations/ requires
  schema.nix currentVersion >= TO, kept equal to template-config configVersion,
  plus schema/vTO.nix in the commit. That number is never copied onto the
  module version.

Docs-only commits, merges, and paths that are not a module are left alone.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

META_RE = re.compile(
    r'_module\.metadata\s*=\s*\{[^}]*?\bversion\s*=\s*"([^"]+)"',
    re.S,
)
OPT_RE = re.compile(
    r'_version\s*=\s*lib\.mkOption\s*\{.*?default\s*=\s*"([^"]+)"',
    re.S,
)
MIG_RE = re.compile(r"migrations/v([0-9]+(?:\.[0-9]+)*)-to-v([0-9]+(?:\.[0-9]+)*)\.nix$")
CURRENT_RE = re.compile(r'\bcurrentVersion\s*=\s*"([^"]+)"')
CONFIG_VER_RE = re.compile(r'\bconfigVersion\s*=\s*"([^"]+)"')
SCHEMA_MIG_PART = "config-migration/schema/migrations/"
BULLET_RE = re.compile(r"^\s*[-*]\s+(.+?)\s*$", re.M)
UNRELEASED_SECTION = re.compile(
    r"^## \[Unreleased\][^\n]*\n.*?(?=^## \[|\Z)",
    re.M | re.S,
)
VAGUE_RE = re.compile(
    r"(?i)^(todo|tbd|wip|xxx|fixme|\.\.\.|update|updated|changes?|misc)\.?$"
)
SKIP_SUFFIX = {
    ".md",
    ".mdc",
    ".png",
    ".svg",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
}
MIN_BULLET = 12

FOOTER = """
Add a real sentence under ## [Unreleased], then commit again:

  - What changed and why.

A note under an already released version does not count. The hook stages
CHANGELOG.md only when that edit stays inside Unreleased, and stages a version
file only when the version string is the only unstaged change. Versions cannot
move backwards. Module version and config schema stay separate. Shipping a
config schema also needs schema/vX.Y.nix in the commit.
""".rstrip()


def parse_ver(v: str) -> tuple[int, ...]:
    out: list[int] = []
    for part in v.split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def ver_ge(a: str, b: str) -> bool:
    return parse_ver(a) >= parse_ver(b)


def metadata_version(text: str | None) -> str | None:
    if not text:
        return None
    match = META_RE.search(text)
    return match.group(1) if match else None


def options_version(text: str | None) -> str | None:
    if not text:
        return None
    match = OPT_RE.search(text)
    return match.group(1) if match else None


def current_version(text: str | None) -> str | None:
    if not text:
        return None
    match = CURRENT_RE.search(text)
    return match.group(1) if match else None


def config_version(text: str | None) -> str | None:
    if not text:
        return None
    match = CONFIG_VER_RE.search(text)
    return match.group(1) if match else None


def is_schema_migration(path: str) -> bool:
    return SCHEMA_MIG_PART in path and MIG_RE.search(path) is not None


def schema_nix_for(path: str) -> str | None:
    marker = SCHEMA_MIG_PART
    index = path.find(marker)
    if index == -1:
        return None
    return path[:index] + "config-migration/schema.nix"


def replace_version(text: str, pattern: re.Pattern[str], new: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    start, end = match.span(1)
    return text[:start] + new + text[end:]


def sections(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in re.split(r"(?=^## \[)", text, flags=re.M):
        match = re.match(r"## \[([^\]]+)\]", part)
        if not match:
            continue
        title = match.group(1).strip()
        out.setdefault(title, []).extend(BULLET_RE.findall(part))
    return out


def documenting_bullets(old: str | None, new: str | None) -> list[str]:
    """Bullets that count: ## [Unreleased], or a version heading new in this commit."""
    old_sections = sections(old or "")
    new_sections = sections(new or "")
    titles: list[str] = []
    if "Unreleased" in old_sections or "Unreleased" in new_sections:
        titles.append("Unreleased")
    for title in new_sections:
        if title != "Unreleased" and title not in old_sections:
            titles.append(title)
    added: list[str] = []
    for title in titles:
        leftover = Counter(old_sections.get(title, []))
        for bullet in new_sections.get(title, []):
            if leftover[bullet]:
                leftover[bullet] -= 1
            else:
                added.append(bullet)
    return added


def outside_unreleased(text: str) -> str:
    return UNRELEASED_SECTION.sub("", text)


def version_went_back(old: str | None, new: str | None) -> bool:
    return bool(old and new and old != new and not ver_ge(new, old))


def version_token(version: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\d.]){re.escape(version)}(?![\d.])")


def covers(bigger: list[str], smaller: list[str]) -> bool:
    have = Counter(bigger)
    for bullet, count in Counter(smaller).items():
        if have[bullet] < count:
            return False
    return True


def new_headings(old: str | None, new: str | None) -> set[str]:
    return set(sections(new or "")) - set(sections(old or ""))


def mentions(old: str | None, new: str | None, version: str) -> bool:
    if version in new_headings(old, new):
        return True
    pattern = version_token(version)
    return any(pattern.search(bullet) for bullet in documenting_bullets(old, new))


def bullet_problem(bullet: str) -> str | None:
    text = bullet.strip()
    if VAGUE_RE.fullmatch(text):
        return f"too vague ({text!r})"
    if len(text) < MIN_BULLET:
        return f"too short ({text!r}) — say what changed and why"
    return None


def substantive(path: str) -> bool:
    if "/doc/" in path:
        return False
    if Path(path).name in {"README.md", "CHANGELOG.md"}:
        return False
    return Path(path).suffix.lower() not in SKIP_SUFFIX


class Git:
    def __init__(self, repo: Path):
        self.repo = repo

    def run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=self.repo,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def ok(self, args: list[str]) -> bool:
        return self.run(args).returncode == 0

    def out(self, args: list[str]) -> str:
        proc = self.run(args)
        if proc.returncode != 0:
            return ""
        return proc.stdout

    def show(self, spec: str) -> str | None:
        proc = self.run(["show", spec])
        if proc.returncode != 0:
            return None
        return proc.stdout.replace("\r\n", "\n")

    def worktree(self, rel: str) -> str | None:
        path = self.repo / rel
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")

    def add(self, rel: str) -> None:
        proc = self.run(["add", "--", rel])
        if proc.returncode != 0:
            detail = proc.stderr.strip() or f"git add failed for {rel}"
            raise RuntimeError(detail)


def module_roots(git: Git) -> list[str]:
    nixos = git.repo / "nixos"
    roots: list[str] = []
    if not nixos.is_dir():
        return roots
    for dirpath, dirnames, filenames in os.walk(nixos):
        dirnames[:] = [name for name in dirnames if name not in {".git", "result"}]
        directory = Path(dirpath)
        rel = directory.relative_to(git.repo).as_posix()
        if "CHANGELOG.md" in filenames:
            roots.append(rel)
            continue
        if "default.nix" in filenames and metadata_version(
            (directory / "default.nix").read_text(encoding="utf-8", errors="replace")
        ):
            roots.append(rel)
            continue
        if "options.nix" in filenames and options_version(
            (directory / "options.nix").read_text(encoding="utf-8", errors="replace")
        ):
            roots.append(rel)
    return roots


def owner(path: str, roots: list[str]) -> str | None:
    best: str | None = None
    for root in roots:
        if path == root or path.startswith(root + "/"):
            if best is None or len(root) > len(best):
                best = root
    return best


def migration_target(paths: list[str], schema: bool) -> str | None:
    target: str | None = None
    for path in paths:
        if is_schema_migration(path) != schema:
            continue
        match = MIG_RE.search(path)
        if not match:
            continue
        to_ver = match.group(2)
        if target is None or ver_ge(to_ver, target):
            target = to_ver
    return target


def schema_nix_rel(git: Git, module: str, paths: list[str]) -> str | None:
    for path in paths:
        if path.endswith("config-migration/schema.nix"):
            return path
        if is_schema_migration(path):
            found = schema_nix_for(path)
            if found:
                return found
    candidate = f"{module}/components/config-migration/schema.nix"
    if git.worktree(candidate) is not None or git.show(f":{candidate}") is not None:
        return candidate
    return None


def stage_changelog(git: Git, rel: str, staged: list[str]) -> None:
    worktree = git.worktree(rel)
    index = git.show(f":{rel}")
    if worktree is None or worktree == index:
        return
    if index is None:
        git.add(rel)
        staged.append(rel)
        return
    # A released-section edit must not ride along with an Unreleased note.
    if outside_unreleased(worktree) != outside_unreleased(index):
        return
    has_head = git.ok(["rev-parse", "--verify", "HEAD"])
    head = git.show(f"HEAD:{rel}") if has_head else None
    work_notes = documenting_bullets(head, worktree)
    index_notes = documenting_bullets(head, index)
    if not covers(work_notes, index_notes):
        return
    git.add(rel)
    staged.append(rel)


def stage_version_file(
    git: Git,
    rel: str,
    pattern: re.Pattern[str],
    read_version,
    issues: list[str],
    staged: list[str],
) -> None:
    index = git.show(f":{rel}")
    worktree = git.worktree(rel)
    if index is None or worktree is None:
        return
    index_ver = read_version(index)
    work_ver = read_version(worktree)
    if not index_ver or not work_ver or index_ver == work_ver:
        return
    if version_went_back(index_ver, work_ver):
        issues.append(f"{rel}: version went backwards {index_ver} → {work_ver}")
        return
    swapped = replace_version(index, pattern, work_ver)
    if swapped == worktree:
        git.add(rel)
        staged.append(rel)
        return
    issues.append(
        f"{rel}: version moved {index_ver} → {work_ver} but the file has other unstaged "
        "edits, so it was not auto-staged. Stage that file yourself."
    )


def check_module(git: Git, root: str, paths: list[str], issues: list[str]) -> None:
    has_head = git.ok(["rev-parse", "--verify", "HEAD"])
    changelog = f"{root}/CHANGELOG.md"
    default_rel = f"{root}/default.nix"
    options_rel = f"{root}/options.nix"

    head_log = git.show(f"HEAD:{changelog}") if has_head else None
    index_log = git.show(f":{changelog}")
    head_default = git.show(f"HEAD:{default_rel}") if has_head else None
    index_default = git.show(f":{default_rel}")
    head_options = git.show(f"HEAD:{options_rel}") if has_head else None
    index_options = git.show(f":{options_rel}")

    meta_index = metadata_version(index_default)
    opt_index = options_version(index_options)
    meta_head = metadata_version(head_default)
    opt_head = options_version(head_options)

    shown = ", ".join(paths[:6])
    if len(paths) > 6:
        shown += f", +{len(paths) - 6} more"

    bullets = documenting_bullets(head_log, index_log)
    problems = [problem for bullet in bullets if (problem := bullet_problem(bullet))]
    if problems:
        issues.append(f"{changelog}: new bullet is {problems[0]} (from {shown})")
    elif not bullets:
        if index_log is None and git.worktree(changelog) is None:
            issues.append(f"{root}: code is staged ({shown}) but CHANGELOG.md does not exist")
        else:
            issues.append(
                f"{changelog}: code is staged ({shown}) but there is no new changelog bullet"
            )

    bumped: list[str] = []
    if meta_head is not None and meta_index is not None and meta_index != meta_head:
        bumped.append(meta_index)
    if opt_head is not None and opt_index is not None and opt_index != opt_head:
        if opt_index not in bumped:
            bumped.append(opt_index)

    if version_went_back(meta_head, meta_index):
        issues.append(
            f"{default_rel}: module version went backwards {meta_head} → {meta_index}"
        )
    if version_went_back(opt_head, opt_index):
        issues.append(
            f"{options_rel}: module version went backwards {opt_head} → {opt_index}"
        )

    if bumped and meta_index and opt_index and meta_index != opt_index:
        issues.append(
            f"{root}: metadata version {meta_index} and options _version {opt_index} "
            "must be the same value"
        )

    names = list(bumped)
    schema_rel = schema_nix_rel(git, root, paths)
    template_rel = f"{root}/template-config.nix"
    head_schema = git.show(f"HEAD:{schema_rel}") if has_head and schema_rel else None
    index_schema = git.show(f":{schema_rel}") if schema_rel else None
    head_template = git.show(f"HEAD:{template_rel}") if has_head else None
    index_template = git.show(f":{template_rel}")
    schema_head = current_version(head_schema)
    schema_index = current_version(index_schema)
    cfg_head = config_version(head_template)
    cfg_index = config_version(index_template)
    schema_changed = (
        schema_head is not None and schema_index is not None and schema_index != schema_head
    )
    cfg_changed = cfg_head is not None and cfg_index is not None and cfg_index != cfg_head
    if schema_changed and schema_index not in names:
        names.append(schema_index)
    if cfg_changed and cfg_index not in names:
        names.append(cfg_index)

    schema_required = migration_target(paths, schema=True)
    if schema_required or schema_changed or cfg_changed:
        if schema_index and cfg_index and schema_index != cfg_index:
            issues.append(
                f"{root}: config schema currentVersion {schema_index} and template "
                f"configVersion {cfg_index} must match"
            )
    if schema_required:
        if schema_index is None:
            issues.append(
                f"{root}: config schema migration to {schema_required} is staged but "
                "schema.nix currentVersion was not found"
            )
        elif not ver_ge(schema_index, schema_required):
            issues.append(
                f"{schema_rel}: config schema migration requires currentVersion >= "
                f"{schema_required}, staged currentVersion is {schema_index}"
            )
    if version_went_back(schema_head, schema_index):
        issues.append(
            f"{schema_rel}: config schema went backwards {schema_head} → {schema_index}"
        )
    if version_went_back(cfg_head, cfg_index):
        issues.append(
            f"{template_rel}: configVersion went backwards {cfg_head} → {cfg_index}"
        )
    shipped = None
    if schema_index and schema_required and ver_ge(schema_index, schema_required):
        shipped = schema_required
    elif schema_changed and schema_index:
        shipped = schema_index
    if shipped and schema_rel:
        doc = f"{Path(schema_rel).parent.as_posix()}/schema/v{shipped}.nix"
        if git.show(f":{doc}") is None:
            if git.worktree(doc) is None:
                issues.append(
                    f"{doc}: config schema {shipped} needs schema/v{shipped}.nix in the commit"
                )
            else:
                issues.append(f"{doc}: schema file for {shipped} is written but not staged")

    for version in names:
        if not mentions(head_log, index_log, version):
            issues.append(
                f"{changelog}: version is now {version} — name {version} in a new bullet "
                f"or a new ## [{version}] section"
            )

    required = migration_target(paths, schema=False)
    if not required:
        return
    current = meta_index or opt_index
    if current is None:
        issues.append(
            f"{root}: module migration to {required} is staged but the module version "
            "could not be read from default.nix / options.nix"
        )
    elif not ver_ge(current, required):
        issues.append(
            f"{root}: module migration requires metadata version >= {required}, "
            f"staged module version is {current}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    git = Git(repo)

    if not git.ok(["rev-parse", "--is-inside-work-tree"]):
        print("ensure-commit-docs: not a git work tree", file=sys.stderr)
        return 1

    merge_raw = git.out(["rev-parse", "--git-path", "MERGE_HEAD"]).strip()
    if merge_raw:
        candidate = Path(merge_raw)
        if not candidate.is_absolute():
            candidate = repo / candidate
        if candidate.is_file():
            return 0

    staged_paths = [
        line.strip()
        for line in git.out(["diff", "--cached", "--name-only"]).splitlines()
        if line.strip()
    ]
    if not staged_paths:
        return 0

    roots = module_roots(git)
    touched: dict[str, list[str]] = {}
    for path in staged_paths:
        if not path.startswith("nixos/") or not substantive(path):
            continue
        module = owner(path, roots)
        if module is None:
            continue
        touched.setdefault(module, []).append(path)

    if not touched:
        return 0

    issues: list[str] = []
    staged: list[str] = []
    try:
        for module in touched:
            stage_changelog(git, f"{module}/CHANGELOG.md", staged)
            stage_version_file(
                git, f"{module}/default.nix", META_RE, metadata_version, issues, staged
            )
            stage_version_file(
                git, f"{module}/options.nix", OPT_RE, options_version, issues, staged
            )
            schema_rel = schema_nix_rel(git, module, touched[module])
            if schema_rel:
                stage_version_file(
                    git, schema_rel, CURRENT_RE, current_version, issues, staged
                )
            stage_version_file(
                git,
                f"{module}/template-config.nix",
                CONFIG_VER_RE,
                config_version,
                issues,
                staged,
            )
        for module, paths in touched.items():
            check_module(git, module, paths, issues)
    except RuntimeError as exc:
        print(f"ensure-commit-docs: {exc}", file=sys.stderr)
        return 1

    for path in staged:
        print(f"ensure-commit-docs: staged {path}")
    if issues:
        for issue in issues:
            print(f"ensure-commit-docs: {issue}", file=sys.stderr)
        print(FOOTER, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
