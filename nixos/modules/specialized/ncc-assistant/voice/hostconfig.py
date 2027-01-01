"""Host-config editor for the voice feature — monolith ``systemConfig.nix`` surgery.

``ncc ai voice enable|disable|set-gateway`` rewrite the ``voice`` submodule of the
host's ``ncc-assistant`` module block. The monolith is a Nix attribute set; this
module locates the module block by string/comment-aware brace matching and then
replaces, inserts, or field-patches the ``voice = { … };`` entry. Everything
outside the touched statement is preserved byte for byte.

Two layers, deliberately split so the gate can test the surgery without a host:

* **pure** — ``find_module_block``, ``set_voice_block``, ``set_voice_field``,
  ``render_voice_block``: text in, text out. No I/O, no subprocess.
* **io** — ``read_config`` / ``write_config``: read the (world-readable) monolith,
  write it back through a timestamped backup. The monolith is root-owned, so the
  write escalates with ``sudo`` only when a direct write is refused.

Stdlib only.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

#: Default monolith location (the config facade's ``MONOLITH_FILE`` default).
DEFAULT_HOST_CONFIG = "/etc/nixos/systemConfig.nix"

#: Module whose ``voice`` submodule these commands manage.
MODULE_NAME = "ncc-assistant"


def host_config_path() -> str:
    """Monolith path, overridable for tests/hosts via ``NCC_VOICE_HOST_CONFIG``."""
    return os.environ.get("NCC_VOICE_HOST_CONFIG") or DEFAULT_HOST_CONFIG


# --------------------------------------------------------------------------
# Nix lexer helpers (string- and comment-aware brace matching)
# --------------------------------------------------------------------------


def _skip_dq_string(text: str, i: int) -> int:
    """``text[i] == '"'`` → index after the closing quote. Handles ``\\`` escapes
    and ``${…}`` interpolation (brace-counted, recursive)."""
    i += 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "$" and i + 1 < n and text[i + 1] == "{":
            i = _skip_interpolation(text, i + 1)
            continue
        if c == '"':
            return i + 1
        i += 1
    raise ValueError("unterminated \" string in host config")


def _skip_interpolation(text: str, i: int) -> int:
    """``text[i] == '{'`` (start of a ``${…}``) → index after the matching ``}``."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == '"':
            i = _skip_dq_string(text, i)
            continue
        elif c == "#":
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        i += 1
    raise ValueError("unbalanced ${…} interpolation in host config")


def _skip_sq_string(text: str, i: int) -> int:
    """``text[i] == "'"`` → index after a Nix indented string ``''…''``.
    ``'''`` is an escaped quote; ``''`` closes. Rare in config values."""
    i += 2
    n = len(text)
    while i < n:
        if text[i] == "$" and i + 1 < n and text[i + 1] == "{":
            i = _skip_interpolation(text, i + 1)
            continue
        if text[i] == "'":
            if text[i + 1 : i + 3] == "''":
                i += 3
                continue
            if text[i + 1] == "'":
                return i + 2
            i += 1
            continue
        i += 1
    raise ValueError("unterminated '' string in host config")


def match_brace(text: str, open_idx: int) -> int:
    """Given the index of ``{``, return the index of its matching ``}``.
    Strings (``"…"`` incl. ``${…}``, ``''…''``) and ``#`` comments are skipped."""
    if text[open_idx] != "{":
        raise ValueError(f"expected '{{' at {open_idx}, found {text[open_idx]!r}")
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        c = text[i]
        if c == "#":
            j = text.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if c == '"':
            i = _skip_dq_string(text, i)
            continue
        if c == "'":
            i = _skip_sq_string(text, i)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced braces in host config")


def _line_start(text: str, idx: int) -> int:
    return text.rfind("\n", 0, idx) + 1


def _statement_end(text: str, close_idx: int) -> int:
    """Index just past the ``;`` that terminates the statement whose attrset
    closes at ``close_idx`` (Nix: ``key = { … };``)."""
    j = close_idx + 1
    n = len(text)
    while j < n and text[j] in " \t":
        j += 1
    if j < n and text[j] == ";":
        return j + 1
    return close_idx + 1


# --------------------------------------------------------------------------
# pure surgery
# --------------------------------------------------------------------------


def find_module_block(text: str, module_name: str) -> tuple[int, int, int, str]:
    """Locate ``"<module_name>" = { … };``. Returns
    ``(line_start, open_brace_idx, close_brace_idx, key_indent)``.

    Raises ``ValueError`` when the module block is absent — the host then does
    not use this module and the command must not invent a placement for it.
    """
    pat = re.compile(
        r'^([ \t]*)"?%s"?\s*=\s*\{' % re.escape(module_name), re.MULTILINE
    )
    m = pat.search(text)
    if not m:
        raise ValueError(
            f"module block {module_name!r} not found — is the module enabled on this host?"
        )
    open_idx = m.end() - 1
    close_idx = match_brace(text, open_idx)
    return m.start(), open_idx, close_idx, m.group(1)


def find_voice_block(
    text: str, mod_open: int, mod_close: int
) -> tuple[int, int, int, str] | None:
    """Locate a line-anchored ``voice = { … };`` between the module braces.
    Returns ``(line_start, open_brace_idx, close_brace_idx, key_indent)`` or None."""
    pat = re.compile(r"^([ \t]*)voice\s*=\s*\{", re.MULTILINE)
    for m in pat.finditer(text, mod_open, mod_close):
        open_idx = m.end() - 1
        close_idx = match_brace(text, open_idx)
        if close_idx < mod_close:
            return m.start(), open_idx, close_idx, m.group(1)
    return None


def _escape_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _render_list_item(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return f'"{_escape_str(value)}"'
    if isinstance(value, (int, float)):
        return str(value)
    raise TypeError(f"unsupported list item: {value!r}")


def _render_value(
    key: str, value: object, inner: str, out: list[str]
) -> None:
    if isinstance(value, dict):
        out.append(f"{inner}{key} = {{")
        for k2, v2 in value.items():
            _render_value(k2, v2, inner + "  ", out)
        out.append(f"{inner}}};")
    elif isinstance(value, bool):
        out.append(f"{inner}{key} = {'true' if value else 'false'};")
    elif value is None:
        out.append(f"{inner}{key} = null;")
    elif isinstance(value, str):
        out.append(f'{inner}{key} = "{_escape_str(value)}";')
    elif isinstance(value, (int, float)):
        out.append(f"{inner}{key} = {value};")
    elif isinstance(value, list):
        items = " ".join(_render_list_item(x) for x in value)
        out.append(f"{inner}{key} = [ {items} ];")
    else:
        raise TypeError(f"unsupported value for {key!r}: {value!r}")


def render_voice_block(fields: dict, base_indent: str) -> str:
    """Serialize ``fields`` to a ``voice = { … };`` statement indented at
    ``base_indent`` (no trailing newline). Nested dicts become nested attrsets."""
    inner = base_indent + "  "
    out: list[str] = [f"{base_indent}voice = {{"]
    for key, value in fields.items():
        _render_value(key, value, inner, out)
    out.append(f"{base_indent}}};")
    return "\n".join(out)


def set_voice_block(text: str, module_name: str, block: str) -> str:
    """Replace the module's ``voice`` statement with ``block`` (a rendered
    ``voice = { … };``), or insert it before the module's closing brace when
    absent. Returns the new full text."""
    _ls, open_idx, close_idx, key_indent = find_module_block(text, module_name)
    voice_indent = key_indent + "  "
    vb = find_voice_block(text, open_idx, close_idx)
    if vb is not None:
        v_ls, _v_open, v_close, _v_indent = vb
        stmt_end = _statement_end(text, v_close)
        return text[:v_ls] + block + text[stmt_end:]
    # insert: the block is already rendered at voice_indent — place it on its
    # own line(s) just before the module's closing-brace line.
    close_line_start = _line_start(text, close_idx)
    return text[:close_line_start] + block + "\n" + text[close_line_start:]


def set_voice_field(
    text: str, module_name: str, field: str, value_nix: str
) -> tuple[str, bool]:
    """Patch a single scalar field (``endpoint``, ``enable``) inside the existing
    ``voice`` block: replace its line, or insert one after ``voice = {`` when the
    field is absent. Returns ``(new_text, created)``.

    Raises ``ValueError`` when there is no ``voice`` block yet (run ``enable``
    first). Only single-line scalar assignments are supported — which is exactly
    what ``endpoint``/``enable`` are.
    """
    _ls, open_idx, close_idx, _ki = find_module_block(text, module_name)
    vb = find_voice_block(text, open_idx, close_idx)
    if vb is None:
        raise ValueError(
            "no voice block yet — run `ncc ai voice enable` first"
        )
    v_ls, v_open, v_close, v_indent = vb
    inner = v_indent + "  "
    pat = re.compile(
        r"^[ \t]*%s\s*=[^\n]*;" % re.escape(field), re.MULTILINE
    )
    m = pat.search(text, v_open, v_close)
    if m is not None:
        line_end = text.find("\n", m.start())
        if line_end == -1:
            line_end = len(text)
        new_line = f"{inner}{field} = {value_nix};"
        return text[: m.start()] + new_line + text[line_end:], False
    # absent → insert right after the `voice = {` opening line
    nl = text.find("\n", v_open)
    insert_at = (nl + 1) if (nl != -1 and nl < v_close) else (v_open + 1)
    new_line = f"{inner}{field} = {value_nix};"
    return text[:insert_at] + new_line + "\n" + text[insert_at:], True


def set_voice_subfield(
    text: str, module_name: str, sub: str, field: str, value_nix: str
) -> tuple[str, bool]:
    """Patch ``field`` inside a nested ``sub = { … };`` block of the voice block.

    Unlike :func:`set_voice_field` (single-line scalars directly under
    ``voice = {``), this descends one level: it locates ``sub`` within the voice
    block and patches ``field`` inside it, leaving every sibling (``endpoint``,
    ``tts``, ``agent``, …) byte-for-byte intact — which is exactly what a
    ``set-wake-word`` needs (change ``wakeWord.model`` without touching the rest).

    * sub-block exists, field exists  → replace that line only.
    * sub-block exists, field missing → insert the field as the sub-block's first entry.
    * sub-block missing               → create ``sub = { field = value; };`` right
      after ``voice = {``.

    Returns ``(new_text, created)``; ``created`` is True when the sub-block or the
    field had to be added. Raises ``ValueError`` when there is no voice block
    (run ``enable`` first).
    """
    _ls, open_idx, close_idx, _ki = find_module_block(text, module_name)
    vb = find_voice_block(text, open_idx, close_idx)
    if vb is None:
        raise ValueError("no voice block yet — run `ncc ai voice enable` first")
    v_ls, v_open, v_close, v_indent = vb
    inner = v_indent + "  "

    sub_pat = re.compile(r"^([ \t]*)%s\s*=\s*\{" % re.escape(sub), re.MULTILINE)
    m = sub_pat.search(text, v_open, v_close)
    if m is not None:
        sub_open = m.end() - 1
        sub_close = match_brace(text, sub_open)
        # Die Einrückung der ``sub``-Zeile kommt aus der Capture-Gruppe:
        # ``m.start()`` steht auf Zeilenanfang (``^``-Anker), ein Slice dort
        # lieferte immer "" — ersetzte Zeilen verloren ihre Einrückung.
        sub_key_indent = m.group(1)
        sub_inner = sub_key_indent + "  "
        fpat = re.compile(r"^[ \t]*%s\s*=[^\n]*;" % re.escape(field), re.MULTILINE)
        fm = fpat.search(text, sub_open, sub_close)
        if fm is not None:
            line_end = text.find("\n", fm.start())
            if line_end == -1:
                line_end = len(text)
            new_line = f"{sub_inner}{field} = {value_nix};"
            return text[: fm.start()] + new_line + text[line_end:], False
        # field absent inside the sub-block → insert after its opening line
        nl = text.find("\n", sub_open)
        insert_at = (nl + 1) if (nl != -1 and nl < sub_close) else (sub_open + 1)
        new_line = f"{sub_inner}{field} = {value_nix};"
        return text[:insert_at] + new_line + "\n" + text[insert_at:], True

    # sub-block absent → create it right after the `voice = {` opening line
    nl = text.find("\n", v_open)
    insert_at = (nl + 1) if (nl != -1 and nl < v_close) else (v_open + 1)
    sub_block = f"{inner}{sub} = {{\n{inner}  {field} = {value_nix};\n{inner}}};"
    return text[:insert_at] + sub_block + "\n" + text[insert_at:], True


def disable_voice_block(text: str, module_name: str) -> tuple[str, str]:
    """Set ``enable = false`` inside the existing voice block. Returns
    ``(new_text, note)``; when there is no voice block the text is unchanged
    (voice is already off by default)."""
    _ls, open_idx, close_idx, _ki = find_module_block(text, module_name)
    if find_voice_block(text, open_idx, close_idx) is None:
        return text, "no voice block present — already disabled"
    new_text, _created = set_voice_field(text, module_name, "enable", "false")
    return new_text, "voice.enable = false"


# --------------------------------------------------------------------------
# io (read the monolith, write it back through a backup)
# --------------------------------------------------------------------------


def read_config(path: str | None = None) -> str:
    p = Path(path or host_config_path())
    return p.read_text(encoding="utf-8")


def _sudo(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["sudo", *args], check=True, capture_output=True, text=True)


def write_config(text: str, path: str | None = None) -> str:
    """Write ``text`` to the monolith through a timestamped backup next to it.

    A direct write works when the caller owns the file (tests, dev checkouts);
    the root-owned host monolith is written via ``sudo`` (backup with ``sudo cp``).
    Returns the backup path.
    """
    p = Path(path or host_config_path())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = p.with_name(f"{p.name}.bak-{stamp}-voice-cmd")

    if os.access(p, os.W_OK):
        shutil.copy2(p, backup)
        p.write_text(text, encoding="utf-8")
        return str(backup)

    # root-owned: back up and write through sudo.
    _sudo(["cp", "-p", str(p), str(backup)])
    fd, tmp = tempfile.mkstemp(prefix=".ncc-voice-cfg-", suffix=".nix")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        # cp onto the existing file keeps its owner/mode (root:root 644).
        _sudo(["cp", tmp, str(p)])
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return str(backup)