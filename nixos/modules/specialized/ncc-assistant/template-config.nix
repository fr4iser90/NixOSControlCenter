{
  enable = false;
  # OpenAI-compatible gateway (Ollama, llama.cpp, OpenWebUI, etc.)
  endpoint = "http://localhost:11434/v1";
  # Auth: leave unset - ncc ai prompts + caches in ~/.config/ncc-assistant/
  # apiKeyFile = "/run/secrets/ncc-llm-api-key";  # sops/agenix
  allowWrite = true;
  mcpAllowWrite = false;
  allowRebuild = false;

  # Tools: shell access and external MCP servers
  # tools.allowShell = false;
  # tools.shellAllowlist = [ "systemctl status" "journalctl" ];
  # tools.mcpServers = { };

  # Agent: autonomous mode settings
  # agent.enable = true;
  # agent.maxSteps = 24;
  # agent.confirm = "writes";  # always | writes | never
  # agent.dryRun = false;
  # agent.profile = "read-only";
  # agent.notifications.enable = true;
  # agent.tray.enable = false;
  # agent.companion.enable = false;  # desktop avatar + mini chat (ncc ai companion)
  # agent.harness = "native";        # native | qwen | dsh
  # agent.codingHarness = "auto";    # auto | native | qwen | dsh (git/coding templates)

  # Voice (feature: wake word / PTT → gateway STT → assistant agent → TTS).
  # These are the EFFECTIVE defaults: getModuleConfig merges template-config.nix
  # under the host config (it does NOT apply the mkOption defaults from
  # options.nix), and package.nix reads language/stt/vad/extraPackages unguarded.
  # A host only overrides what differs — e.g. via `ncc ai voice enable`.
  voice = {
    enable = false;
    # Audio gateway override — null = inherit the assistant's endpoint/key chain.
    # A host whose audio gateway differs sets e.g. endpoint = "https://audio.example.com".
    endpoint = null;
    apiKeyFile = null;       # file holding the audio gateway key (mode 600)
    apiHeaderName = null;    # header the gateway reads the key from (null = Bearer)
    language = "de";         # STT language hint (whisper code)
    stt = {
      model = "stt";
      path = "/audio/transcriptions";
      timeout = 30;
    };
    tts = {
      enable = true;        # false = Antwort als Notification-Fenster statt Sprachausgabe
      # A piper-backed gateway may know the VOICE NAME as the model id —
      # `model = "tts"` then answers 404 unknown_model. See `ncc ai voice status`.
      model = "tts";
      voice = "de_DE-kerstin-low";
      path = "/audio/speech";
      responseFormat = null; # wav | pcm | mp3 | opus | flac | null = gateway default
      playback = "pw-play";
    };
    wakeWord = {
      engine = "ptt";        # ptt | openwakeword (always-on "Hey …" detection)
      model = "hey_jarvis";  # pretrained openWakeWord model name (first-run cache)
      modelFile = null;      # own .onnx model path (reproducible) — null = cache download
      sensitivity = 0.5;     # 0..1, lower fires more easily
    };
    vad = {
      aggressiveness = 2;    # webrtcvad 0 (permissive) .. 3 (strict)
      silenceMs = 800;       # stop recording after this much trailing silence
      maxSeconds = 15;       # hard cap for one recording
    };
    agent = {
      harness = null;        # null = assistant default | native | qwen | dsh | auto
      qwenBin = null;        # absolute qwen path for the user unit (minimal PATH)
      # Headless qwen cannot prompt — without an approval mode every tool call
      # is declined and voice commands can only be talked about, not executed.
      approvalMode = "yolo"; # plan | default | auto-edit | auto | yolo | null (no flag)
      # Voice replies are governed: language + TTS brevity as a prompt directive.
      responseLanguage = "de"; # null = no directive (old behaviour)
      # Speed lever: qwen provider/model name for -m — point at a no-thinking
      # entry (measured 2026-12-23: trivial turn 24.5s -> 6.5s, out 1634 -> 51).
      model = null;            # null = qwen's configured default (old behaviour)
    };
    confirm = {
      enable = true;         # editable confirmation popup before the agent sees the transcript
      timeoutSeconds = 5;    # countdown (s) — 3 s auto-sent around a cancel-click (measured 2026-12-23)
      onTimeout = "send";    # send | cancel — action when the countdown expires
    };
    # Wake word while a turn runs: queue (capture at detection time + FIFO,
    # journal line) | feedback (say "busy", drop) | drop (log only). The old
    # synchronous loop silently swallowed busy wake words — two attempts left
    # no trace (measured 2026-12-23).
    busyPolicy = "queue";    # queue | feedback | drop — `ncc ai voice set-busy`
    extraPackages = [ ];     # extra bin/ joined into the daemon PATH
  };

  # Always-on domain sinkhole (Windows hosts equivalent via networking.extraHosts).
  # Domains only — cannot block URL path /shorts/. Timed blocks use Settings 4f + nft.
  # focus.hostsBlock.enable = true;
  # focus.hostsBlock.domains = [
  #   "youtube.com" "www.youtube.com" "m.youtube.com"
  #   "tiktok.com" "www.tiktok.com"
  # ];

  # --- Recommended schedules (opt-in: uncomment to enable) ---
  # Safe defaults: workflow + read-only + dryRun. Only one agent runs at a time.
  # Staggered nights so they don't compete for LLM slots.
  #
  # agent.schedules.daily-health = {
  #   enable = true;
  #   onCalendar = "*-*-* 03:15:00";
  #   workflow = "health-report";
  #   profile = "read-only";
  #   dryRun = true;
  #   maxSteps = 15;
  # };
  #
  # agent.schedules.weekly-module-audit = {
  #   enable = true;
  #   onCalendar = "Sun *-*-* 04:00:00";
  #   workflow = "unused-modules-dry-run";
  #   profile = "read-only";
  #   dryRun = true;
  #   maxSteps = 30;
  # };
  #
  # Tool-only disk probe — LLM only if root usage >= thresholdPct
  # agent.schedules.daily-disk-probe = {
  #   enable = true;
  #   onCalendar = "*-*-* 02:45:00";
  #   kind = "probe";
  #   probe = "disk-nix";
  #   thresholdPct = 85;
  #   escalateWorkflow = "disk-nix-gc-advisor";
  # };
}
