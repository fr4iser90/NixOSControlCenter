{ lib, ... }:

let
  inherit (lib) mkOption mkEnableOption types;

  actionModule = types.submodule {
    options = {
      name = mkOption {
        type = types.str;
        description = "Identifier of this action (used in status output and logs).";
        example = "gw2";
      };
      phrases = mkOption {
        type = types.listOf types.str;
        description = ''
          Transcript phrases (folded, case/umlaut-insensitive; regex allowed) that
          trigger this action. Matching is substring-based — keep phrases distinctive.
        '';
        example = [ "guild wars" "gw2" ];
      };
      argv = mkOption {
        type = types.listOf types.str;
        description = ''
          Command executed on a match — an argv list, never a shell string.
          Voice text NEVER enters argv; the only placeholder is {{seconds}},
          replaced with the parsed timer integer (actions only match when the
          intent carries seconds).
        '';
        example = [ "steam" "steam://run/1284210" ];
      };
      description = mkOption {
        type = types.str;
        default = "";
        description = "Human note for status output.";
      };
    };
  };
in
{
  options.systemConfig.modules.specialized.voice-control = {
    _version = mkOption {
      type = types.str;
      default = "1.0.0";
      internal = true;
      description = "Module version";
    };

    _dependencies = mkOption {
      type = types.listOf types.str;
      default = [ "cli-registry" "ncc-assistant" ];
      internal = true;
      description = "Modules this module depends on";
    };

    _conflicts = mkOption {
      type = types.listOf types.str;
      default = [ ];
      internal = true;
      description = "Modules that conflict with this module";
    };

    enable = mkEnableOption "NCC voice control (wake word / push-to-talk → STT → allowlisted action → TTS)";

    language = mkOption {
      type = types.str;
      default = "de";
      description = "STT language hint sent to the gateway (whisper language code).";
      example = "de";
    };

    endpoint = mkOption {
      type = types.nullOr types.str;
      default = null;
      description = ''
        OpenAI-compatible gateway base URL (host-only gets /v1 appended).
        null = use the ncc-assistant endpoint (one gateway config for both).
      '';
      example = "https://ai.fr4iser.com/v1";
    };

    apiKeyFile = mkOption {
      type = types.nullOr types.str;
      default = null;
      description = ''
        Path to the gateway API key file (sops/agenix). Runtime chain:
        NCC_VOICE_API_KEY → NCC_ASSISTANT_API_KEY → OPENAI_API_KEY → key file.
        null = use the ncc-assistant apiKeyFile.
      '';
    };

    apiHeaderName = mkOption {
      type = types.nullOr types.str;
      default = null;
      description = ''
        Header carrying the API key (null = Authorization: Bearer).
        null = use the ncc-assistant apiHeaderName.
      '';
    };

    stt = {
      model = mkOption {
        type = types.str;
        default = "stt";
        description = "Gateway model id for transcription (the ai.fr4iser.com key mirrors 'stt').";
      };
      path = mkOption {
        type = types.str;
        default = "/audio/transcriptions";
        description = "Path appended to the endpoint base for the transcription request.";
      };
      timeout = mkOption {
        type = types.ints.positive;
        default = 30;
        description = "Request timeout in seconds (also used for TTS).";
      };
    };

    tts = {
      model = mkOption {
        type = types.str;
        default = "tts";
        description = "Gateway model id for speech synthesis.";
      };
      voice = mkOption {
        type = types.str;
        default = "de_DE-kerstin-low";
        description = "Voice id passed to the gateway (piper voices are mirrored by the key).";
        example = "de_DE-thorsten-high";
      };
      path = mkOption {
        type = types.str;
        default = "/audio/speech";
        description = "Path appended to the endpoint base for the speech request.";
      };
      responseFormat = mkOption {
        type = types.nullOr (types.enum [ "wav" "pcm" "mp3" "opus" "flac" ]);
        default = null;
        description = "Optional response_format for the speech request (null = gateway default).";
      };
      playback = mkOption {
        type = types.str;
        default = "pw-play";
        description = "Player used for local audio output (argv, no shell).";
      };
    };

    wakeWord = {
      engine = mkOption {
        type = types.enum [ "ptt" "openwakeword" ];
        default = "ptt";
        description = ''
          Trigger engine. ptt: the daemon serves a Unix socket that
          `ncc voice listen` (or any hotkey bound to it) triggers — reliable,
          zero always-on listening. openwakeword: always-on microphone detection
          (needs the model file or a first-run download of the pretrained model).
        '';
      };

      model = mkOption {
        type = types.str;
        default = "hey_jarvis";
        description = "Pretrained openWakeWord model name used for the first-run cache download.";
      };

      modelFile = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = ''
          Path to a .onnx wake-word model (own trained model or a manual
          download). Upstream ships no models in the package, so this is the
          reproducible way; null falls back to the pretrained cache download.
        '';
      };

      sensitivity = mkOption {
        type = types.float;
        default = 0.5;
        description = "Detection threshold (0..1); lower fires more easily.";
      };
    };

    vad = {
      aggressiveness = mkOption {
        type = types.ints.between 0 3;
        default = 2;
        description = "webrtcvad aggressiveness (0 = permissive, 3 = strict).";
      };
      silenceMs = mkOption {
        type = types.ints.positive;
        default = 800;
        description = "Recording stops after this much trailing silence.";
      };
      maxSeconds = mkOption {
        type = types.ints.positive;
        default = 15;
        description = "Hard cap for one recording.";
      };
    };

    actions = mkOption {
      type = types.listOf actionModule;
      default = [ ];
      description = ''
        Declarative allowlist of voice actions. This is the ONLY way voice text
        can reach a command — built-ins (timer/volume) are fixed in code. Voice
        transcripts are never interpolated into argv ({{seconds}} integer only).
      '';
      example = [
        {
          name = "gw2";
          phrases = [ "guild wars" "gw2" ];
          argv = [ "steam" "steam://run/1284210" ];
        }
      ];
    };

    extraPackages = mkOption {
      type = types.listOf types.package;
      default = [ ];
      description = ''
        Extra packages whose bin/ joins the daemon PATH (e.g. steam for
        steam:// actions).
      '';
    };
  };
}