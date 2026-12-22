"""``ncc voice`` CLI — status | say | listen | transcribe. Stdlib only."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from . import tts, wakeword
from .config import VoiceConfig, mask_key


def _service_active() -> str | None:
    """is-active of the user service, or None when systemctl is unavailable."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return None
    try:
        proc = subprocess.run(
            [systemctl, "--user", "is-active", "ncc-voice"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return None


def cmd_status(cfg: VoiceConfig) -> int:
    active = _service_active()
    from pathlib import Path

    socket_ok = bool(cfg.socket_path) and Path(cfg.socket_path).exists()
    print("NCC Voice-Status")
    print(f"  Service ncc-voice : {active or '(systemctl nicht verfügbar)'}")
    print(f"  Engine            : {cfg.wake_word_engine}")
    print(f"  Socket            : {cfg.socket_path} "
          f"({'vorhanden' if socket_ok else 'nicht vorhanden'})")
    print(f"  Gateway           : {cfg.endpoint}")
    print(f"  API-Key           : {mask_key(cfg.api_key)}")
    print(f"  STT               : model={cfg.stt_model} url={cfg.stt_url} sprache={cfg.language}")
    print(f"  TTS               : model={cfg.tts_model} stimme={cfg.tts_voice} url={cfg.tts_url}")
    print(f"  Aktionen          : {len(cfg.actions)} freigegeben"
          + (f" ({', '.join(a.name for a in cfg.actions[:8])}…)" if len(cfg.actions) > 8 else ""))
    return 0


def cmd_say(cfg: VoiceConfig, text: str) -> int:
    try:
        tts.speak(text, cfg)
    except tts.TtsError as exc:
        print(f"TTS fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return 0


def _run_turn(cfg: VoiceConfig, command: str, exec_action: bool) -> int:
    """Talk to the daemon when it runs; otherwise do a local one-shot turn."""
    try:
        reply = wakeword.trigger(cfg.socket_path, command)
        print(reply)
        return 0 if not reply.startswith("FEHLER") else 1
    except (OSError, ConnectionRefusedError):
        pass  # daemon not running → local one-shot
    try:
        from .daemon import run_pipeline
    except Exception as exc:  # noqa: BLE001
        print(f"Lokaler Einshot nicht möglich: {exc}", file=sys.stderr)
        return 1
    try:
        result = run_pipeline(cfg, exec_action=exec_action)
    except Exception as exc:  # noqa: BLE001 — mic/STT errors surface here
        print(f"Voice-Turn fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    print(result.format())
    return 0


def cmd_listen(cfg: VoiceConfig, no_exec: bool) -> int:
    command = "listen --no-exec" if no_exec else "listen"
    return _run_turn(cfg, command, exec_action=not no_exec)


def cmd_transcribe(cfg: VoiceConfig) -> int:
    return _run_turn(cfg, "transcribe", exec_action=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ncc voice",
        description="Voice-Steuerung: Wake-Word/PTT → STT → Aktion → TTS",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="Service-, Gateway- und Aktions-Status")
    say = sub.add_parser("say", help="Text per TTS vorlesen")
    say.add_argument("text", nargs="+", help="Zu sprechender Text")
    listen = sub.add_parser("listen", help="Aufnahme → Transkript → Aktion (PTT-Trigger)")
    listen.add_argument("--no-exec", action="store_true",
                        help="nur transkribieren, keine Aktion ausführen")
    sub.add_parser("transcribe", help="Aufnahme → Transkript (ohne Aktion)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = VoiceConfig.from_env()
    except ValueError as exc:
        print(f"Konfiguration ungültig: {exc}", file=sys.stderr)
        return 2

    if args.command == "status":
        return cmd_status(cfg)
    if args.command == "say":
        return cmd_say(cfg, " ".join(args.text))
    if args.command == "listen":
        return cmd_listen(cfg, no_exec=args.no_exec)
    if args.command == "transcribe":
        return cmd_transcribe(cfg)

    build_parser().print_help()
    return 0