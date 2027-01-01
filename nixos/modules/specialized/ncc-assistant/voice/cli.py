"""``ncc ai voice`` CLI. Stdlib only.

Runtime: status | say | listen | transcribe.
Management (host config + rebuild): enable | disable | set-gateway |
set-wake-word | set-tts | set-model | set-busy | set-reply — these edit the
``voice`` submodule of the host's ncc-assistant block via
:mod:`.hostconfig` and trigger ``ncc system update --local``, so the owner
never hand-edits ``systemConfig.nix``.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import hostconfig, tts, wakeword
from .config import VoiceConfig, mask_key

MODULE = hostconfig.MODULE_NAME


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
    from pathlib import Path

    from . import agent_bridge

    active = _service_active()
    socket_ok = bool(cfg.socket_path) and Path(cfg.socket_path).exists()
    name, available, detail = agent_bridge.harness_status(cfg.agent_harness)
    print("NCC Voice-Status (Feature von ncc-assistant)")
    print(f"  Service ncc-voice : {active or '(systemctl nicht verfügbar)'}")
    print(f"  Engine            : {cfg.wake_word_engine}")
    if cfg.wake_word_engine == "openwakeword":
        print(f"  Wake-Word         : {cfg.wake_word_model}")
    print(
        f"  Socket            : {cfg.socket_path} "
        f"({'vorhanden' if socket_ok else 'nicht vorhanden'})"
    )
    print(f"  Gateway           : {cfg.endpoint}")
    print(f"  API-Key           : {mask_key(cfg.api_key)}")
    print(
        f"  STT               : model={cfg.stt_model} url={cfg.stt_url} sprache={cfg.language}"
    )
    tts_state = (
        f"model={cfg.tts_model} stimme={cfg.tts_voice} url={cfg.tts_url}"
        if cfg.tts_enable
        else f"AUS — Antwort als Notification (model={cfg.tts_model} url={cfg.tts_url})"
    )
    print(f"  TTS               : {tts_state}")
    print(f"  Agent-Harness     : {name} ({'verfügbar' if available else 'FEHLT'}) — {detail}")
    confirm_state = (
        f"Popup, {cfg.confirm_timeout}s, Timeout→{cfg.confirm_on_timeout}"
        if cfg.confirm_enabled
        else "aus (direkt senden)"
    )
    print(f"  Confirm           : {confirm_state}")
    print(f"  Busy-Policy       : {cfg.busy_policy}")
    return 0


def cmd_say(cfg: VoiceConfig, text: str) -> int:
    try:
        tts.speak(text, cfg)
    except tts.TtsError as exc:
        print(f"TTS fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return 0


def _run_turn(cfg: VoiceConfig, command: str, with_agent: bool) -> int:
    """Talk to the daemon when it runs; otherwise do a local one-shot turn."""
    try:
        reply = wakeword.trigger(cfg.socket_path, command)
        print(reply)
        return 0 if not reply.startswith("FEHLER") else 1
    except (OSError, ConnectionRefusedError):
        pass  # daemon not running → local one-shot
    try:
        from .daemon import run_turn
    except Exception as exc:  # noqa: BLE001
        print(f"Lokaler Einshot nicht möglich: {exc}", file=sys.stderr)
        return 1
    try:
        result = run_turn(cfg, with_agent=with_agent)
    except Exception as exc:  # noqa: BLE001 — mic/STT errors surface here
        print(f"Voice-Turn fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    print(result.format())
    return 0


def cmd_listen(cfg: VoiceConfig) -> int:
    return _run_turn(cfg, "listen", with_agent=True)


def cmd_transcribe(cfg: VoiceConfig) -> int:
    return _run_turn(cfg, "transcribe", with_agent=False)


# --------------------------------------------------------------------------
# management: enable / disable / set-gateway (host config + rebuild)
# --------------------------------------------------------------------------


def _run_rebuild() -> int:
    """``ncc system update --local`` — syncs the repo modules and switches.
    Streams output to the terminal; returns the command's exit code."""
    ncc = shutil.which("ncc")
    if not ncc:
        print(
            "'ncc' nicht im PATH — Rebuild übersprungen.\n"
            "Manuell ausführen: ncc system update --local",
            file=sys.stderr,
        )
        return 127
    # Run in the NCC root (the monolith's directory) — where `ncc system update`
    # expects to operate, regardless of the caller's cwd.
    cwd = str(Path(hostconfig.host_config_path()).parent)
    try:
        return subprocess.run([ncc, "system", "update", "--local"], cwd=cwd).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Rebuild-Fehler: {exc}", file=sys.stderr)
        return 1


def _systemctl(*args: str) -> None:
    """Best-effort ``systemctl --user …`` (user service — no sudo)."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return
    try:
        subprocess.run(
            [systemctl, "--user", *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _start_voice_service() -> None:
    # No `systemctl --user enable` here: measured 2026-12-23, enable re-creates
    # ~/.config/systemd/user/ncc-voice.service (+ default.target.wants/) pinned
    # to the unit of that moment — and the user dir WINS over /etc/systemd/user
    # in systemd's search order, so the next deploy's fresh unit got shadowed
    # and the daemon kept running old code/env (bit twice the same day: the
    # confirm-popup and the responseLanguage deploy). Boot enablement is
    # NixOS's job: voice.nix's wantedBy already creates the system-side wants
    # symlink. daemon-reload + restart are all this needs.
    _systemctl("daemon-reload")
    _systemctl("restart", "ncc-voice")


def _stop_voice_service() -> None:
    _systemctl("stop", "ncc-voice")
    _systemctl("disable", "ncc-voice")


def _apply_and_activate(new_text: str, path: str, what: str) -> int:
    """Write the config, rebuild, (re)start the user service."""
    try:
        backup = hostconfig.write_config(new_text, path)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Config nicht schreibbar: {exc}", file=sys.stderr)
        return 1
    print(f"{what}  (Backup: {backup})")
    rc = _run_rebuild()
    if rc != 0:
        print(
            f"Rebuild fehlgeschlagen (exit {rc}) — geschrieben, aber nicht aktiv.\n"
            "Manuell: ncc system update --local",
            file=sys.stderr,
        )
        return rc
    _start_voice_service()
    print("Aktiv. Status prüfen: ncc ai voice status")
    return 0


def _build_voice_fields(args: argparse.Namespace) -> dict:
    """Ordered voice-block fields from the enable flags (only what was given)."""
    fields: dict = {"enable": True}
    if args.endpoint:
        fields["endpoint"] = args.endpoint
    if args.api_key_file:
        fields["apiKeyFile"] = args.api_key_file
    if args.api_header_name:
        fields["apiHeaderName"] = args.api_header_name
    wake: dict = {}
    if args.engine:
        wake["engine"] = args.engine
    if args.wake_word_model:
        wake["model"] = args.wake_word_model
    if wake:
        fields["wakeWord"] = wake
    tts_fields: dict = {}
    if args.tts_model:
        tts_fields["model"] = args.tts_model
    if args.tts_voice:
        tts_fields["voice"] = args.tts_voice
    if tts_fields:
        fields["tts"] = tts_fields
    if args.harness:
        fields["agent"] = {"harness": args.harness}
    return fields


def cmd_enable(args: argparse.Namespace) -> int:
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        _ls, open_idx, close_idx, key_indent = hostconfig.find_module_block(
            text, MODULE
        )
        block = hostconfig.render_voice_block(
            _build_voice_fields(args), key_indent + "  "
        )
        new_text = hostconfig.set_voice_block(text, MODULE, block)
    except (OSError, ValueError) as exc:
        print(f"Enable fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(new_text, path, "Voice-Konfig geschrieben")


def cmd_disable(args: argparse.Namespace) -> int:
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        new_text, note = hostconfig.disable_voice_block(text, MODULE)
    except (OSError, ValueError) as exc:
        print(f"Disable fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    if note.startswith("no voice block"):
        print("Voice ist bereits aus (kein voice-Block).")
        return 0
    try:
        backup = hostconfig.write_config(new_text, path)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Config nicht schreibbar: {exc}", file=sys.stderr)
        return 1
    print(f"Voice deaktiviert  (Backup: {backup})")
    _stop_voice_service()
    rc = _run_rebuild()
    if rc != 0:
        print(f"Rebuild fehlgeschlagen (exit {rc}).", file=sys.stderr)
        return rc
    print("Status prüfen: ncc ai voice status")
    return 0


def cmd_set_gateway(args: argparse.Namespace) -> int:
    if not args.reset and not args.url:
        print("set-gateway: URL angeben oder --reset verwenden.", file=sys.stderr)
        return 2
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        if args.reset:
            value, what = "null", "voice.endpoint = null (erbt den Assistent-Endpoint)"
        else:
            value = f'"{hostconfig._escape_str(args.url)}"'
            what = f"voice.endpoint = {args.url}"
        new_text, _created = hostconfig.set_voice_field(text, MODULE, "endpoint", value)
    except (OSError, ValueError) as exc:
        print(f"set-gateway fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(new_text, path, what)


def cmd_set_wake_word(args: argparse.Namespace) -> int:
    """Change only ``voice.wakeWord.model`` — surgical, like ``set-gateway``.

    ``enable --wake-word-model`` rewrites the whole voice block (and would drop
    endpoint/key/tts/harness if not re-passed); this patches the single nested
    field and leaves every sibling intact.
    """
    if not args.model:
        print(
            "set-wake-word: Modellname angeben (z. B. hey_jarvis, alexa).",
            file=sys.stderr,
        )
        return 2
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        value = f'"{hostconfig._escape_str(args.model)}"'
        new_text, _created = hostconfig.set_voice_subfield(
            text, MODULE, "wakeWord", "model", value
        )
    except (OSError, ValueError) as exc:
        print(f"set-wake-word fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(new_text, path, f"voice.wakeWord.model = {args.model}")


def cmd_set_tts(args: argparse.Namespace) -> int:
    """Change only ``voice.tts.model``/``voice.tts.voice`` — surgical, like ``set-wake-word``.

    Piper gateways use the voice name as the model ID; ``VOICE`` therefore
    defaults to ``MODEL`` so one argument switches both fields consistently.
    """
    if not args.model:
        print(
            "set-tts: Stimm-/Modellname angeben (z. B. de_DE-thorsten-high).",
            file=sys.stderr,
        )
        return 2
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        new_text, _created = hostconfig.set_voice_subfield(
            text, MODULE, "tts", "model", f'"{hostconfig._escape_str(args.model)}"'
        )
        voice = args.voice or args.model
        new_text, _created = hostconfig.set_voice_subfield(
            new_text, MODULE, "tts", "voice", f'"{hostconfig._escape_str(voice)}"'
        )
    except (OSError, ValueError) as exc:
        print(f"set-tts fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(
        new_text, path, f"voice.tts.model = {args.model} (Stimme: {args.voice or args.model})"
    )


def cmd_set_model(args: argparse.Namespace) -> int:
    """Change only ``voice.agent.model`` — surgical, like ``set-wake-word``.

    The value is the qwen provider/model name the harness passes as ``-m``;
    point it at a no-thinking provider entry (measured 2026-12-23: trivial
    voice turn 24.5 s -> 6.5 s wall, output tokens 1634 -> 51).
    """
    if not args.model:
        print(
            "set-model: Modell-/Provider-Namen angeben (z. B. voice).",
            file=sys.stderr,
        )
        return 2
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        new_text, _created = hostconfig.set_voice_subfield(
            text, MODULE, "agent", "model", f'"{hostconfig._escape_str(args.model)}"'
        )
    except (OSError, ValueError) as exc:
        print(f"set-model fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(new_text, path, f"voice.agent.model = {args.model}")


def cmd_set_busy(args: argparse.Namespace) -> int:
    """Change only ``voice.busyPolicy`` — surgical, like ``set-wake-word``.

    What a wake word does while a turn is running: queue (capture at
    detection time + FIFO, the default), feedback (say "busy", drop the
    command) or drop (log only).
    """
    policy = (args.policy or "").strip().lower()
    if policy not in ("queue", "feedback", "drop"):
        print(
            "set-busy: Policy angeben — queue | feedback | drop.",
            file=sys.stderr,
        )
        return 2
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        new_text, _created = hostconfig.set_voice_field(
            text, MODULE, "busyPolicy", f'"{policy}"'
        )
    except (OSError, ValueError) as exc:
        print(f"set-busy fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(new_text, path, f"voice.busyPolicy = {policy}")


def cmd_set_reply(args: argparse.Namespace) -> int:
    """Change only ``voice.tts.enable`` — reply channel: spoken (tts) or
    notification window (notification). Owner, 2027-01-01."""
    channel = (args.channel or "").strip().lower()
    if channel not in ("tts", "notification"):
        print(
            "set-reply: Kanal angeben — tts | notification.",
            file=sys.stderr,
        )
        return 2
    speak = channel == "tts"
    path = hostconfig.host_config_path()
    try:
        text = hostconfig.read_config(path)
        new_text, _created = hostconfig.set_voice_subfield(
            text, MODULE, "tts", "enable", "true" if speak else "false"
        )
    except (OSError, ValueError) as exc:
        print(f"set-reply fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    return _apply_and_activate(
        new_text, path, f"voice.tts.enable = {'true' if speak else 'false'}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ncc ai voice",
        description="Voice-Steuerung: Wake-Word/PTT → STT → Assistent-Agent → TTS",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="Service-, Gateway- und Agent-Status")
    say = sub.add_parser("say", help="Text per TTS vorlesen")
    say.add_argument("text", nargs="+", help="Zu sprechender Text")
    sub.add_parser("listen", help="Aufnahme → Transkript → Agent-Ausführung → Antwort")
    sub.add_parser("transcribe", help="Aufnahme → Transkript (ohne Agent)")

    en = sub.add_parser(
        "enable",
        help="Voice aktivieren — schreibt den voice-Block, rebuildet, startet den Service",
    )
    en.add_argument("--endpoint", help="Audio-Gateway-Base-URL (weglassen = Assistent-Endpoint erben)")
    en.add_argument("--engine", choices=["ptt", "openwakeword"], help="Wake-Word-Engine")
    en.add_argument("--wake-word-model", help="openWakeWord-Modellname (z. B. hey_jarvis)")
    en.add_argument(
        "--harness",
        choices=["native", "qwen", "dsh", "auto"],
        help="Agent-Harness für Voice-Turns",
    )
    en.add_argument("--tts-model", help="TTS-Modell-ID (piper-Gateways: Stimmname)")
    en.add_argument("--tts-voice", help="TTS-Stimmen-ID")
    en.add_argument("--api-key-file", help="Datei mit dem Audio-Gateway-Key")
    en.add_argument("--api-header-name", help="Header, aus dem das Gateway den Key liest")

    sub.add_parser(
        "disable",
        help="Voice deaktivieren — enable=false, rebuild, Service stoppen",
    )

    sg = sub.add_parser("set-gateway", help="Nur voice.endpoint ändern (+ rebuild)")
    sg.add_argument("url", nargs="?", help="neue Audio-Gateway-Base-URL")
    sg.add_argument(
        "--reset",
        action="store_true",
        help="Endpoint auf null setzen (Assistent-Endpoint erben)",
    )

    sw = sub.add_parser(
        "set-wake-word",
        help="Nur wakeWord.model ändern (+ rebuild) — das gesprochene Keyword",
    )
    sw.add_argument(
        "model",
        nargs="?",
        help="neues Wake-Word-Modell (z. B. hey_jarvis, alexa)",
    )

    st = sub.add_parser(
        "set-tts",
        help="Nur tts.model/tts.voice ändern (+ rebuild) — die TTS-Stimme",
    )
    st.add_argument(
        "model",
        nargs="?",
        help="neue Stimm-/Modell-ID (z. B. de_DE-thorsten-high, de_DE-kerstin-low)",
    )
    st.add_argument(
        "voice",
        nargs="?",
        help="Stimmen-ID (Default = model — Piper-Gateways nutzen den Stimmnamen als Modell-ID)",
    )

    sm = sub.add_parser(
        "set-model",
        help="Nur agent.model ändern (+ rebuild) — qwen-Modell/Provider für Voice-Turns",
    )
    sm.add_argument(
        "model",
        nargs="?",
        help="Modell-/Provider-Name (z. B. voice — ein Thinking-freier Eintrag beschleunigt Voice-Turns)",
    )

    sb = sub.add_parser(
        "set-busy",
        help="Nur busyPolicy ändern (+ rebuild) — Wake-Word während eines laufenden Turns",
    )
    sb.add_argument(
        "policy",
        nargs="?",
        choices=["queue", "feedback", "drop"],
        help="queue (Default: Befehl eingereiht) | feedback (durchsagen, verwerfen) | drop (nur loggen)",
    )

    sr = sub.add_parser(
        "set-reply",
        help="Nur tts.enable ändern (+ rebuild) — Antwort per Sprachausgabe oder Notification",
    )
    sr.add_argument(
        "channel",
        nargs="?",
        choices=["tts", "notification"],
        help="tts = vorlesen (Default) | notification = Fenster statt Sprache",
    )
    return parser


_MANAGEMENT = {
    "enable": cmd_enable,
    "disable": cmd_disable,
    "set-gateway": cmd_set_gateway,
    "set-wake-word": cmd_set_wake_word,
    "set-tts": cmd_set_tts,
    "set-model": cmd_set_model,
    "set-busy": cmd_set_busy,
    "set-reply": cmd_set_reply,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command in _MANAGEMENT:
        return _MANAGEMENT[args.command](args)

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
        return cmd_listen(cfg)
    if args.command == "transcribe":
        return cmd_transcribe(cfg)

    build_parser().print_help()
    return 0