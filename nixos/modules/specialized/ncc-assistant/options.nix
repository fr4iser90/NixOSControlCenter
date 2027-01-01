{ lib, ... }:

let
  inherit (lib) mkOption mkEnableOption types;

  # Phase 39 L8: what a run may spend per day. Null means "use the built-in default"
  # (see budgets.py) and 0 turns the counter off, so the numbers live in one place.
  budgetModule = types.submodule {
    options = {
      maxRunsPerDay = mkOption {
        type = types.nullOr types.ints.unsigned;
        default = null;
        example = 1;
        description = ''
          Agent runs per day (UTC) for this actor. Null keeps the built-in default of
          no limit; 0 also means no limit. A run that would exceed it is skipped before
          the LLM call — it costs nothing and the unit still exits 0.
        '';
      };
      maxPrsPerDay = mkOption {
        type = types.nullOr types.ints.unsigned;
        default = null;
        example = 3;
        description = ''
          Agent pull requests per repository per day. Default 3. Over budget the work
          stops at push: the branch is on the remote, the PR is held for tomorrow.
        '';
      };
      maxDiffLines = mkOption {
        type = types.nullOr types.ints.unsigned;
        default = null;
        example = 800;
        description = ''
          Changed lines (added plus removed) allowed in one commit, measured on what is
          already staged. Default 800. Over budget the commit is refused and unstaged,
          so the work stays local and the task stays open.
        '';
      };
      maxOpenAgentPrs = mkOption {
        type = types.nullOr types.ints.unsigned;
        default = null;
        example = 5;
        description = ''
          Agent pull requests kept open per repository. Default 5, counted locally from
          PRs this assistant opened minus the ones it merged. Over budget no new PR is
          opened until one lands or is closed.
        '';
      };
    };
  };

  mcpServerModule = types.submodule {
    options = {
      enable = mkOption {
        type = types.bool;
        default = true;
        description = "Enable this MCP server";
      };
      transport = mkOption {
        type = types.enum [ "stdio" "sse" "http" ];
        default = "stdio";
        description = "MCP transport type";
      };
      command = mkOption {
        type = types.str;
        description = "Command to run for stdio transport";
      };
      args = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "Arguments to pass to the command";
      };
      env = mkOption {
        type = types.attrsOf types.str;
        default = { };
        description = "Environment variables for the MCP server";
      };
    };
  };

  scheduleModule = types.submodule {
    options = {
      enable = mkOption {
        type = types.bool;
        default = true;
        description = "Enable this scheduled job";
      };
      trigger = mkOption {
        type = types.enum [ "calendar" "poll" ];
        default = "calendar";
        description = ''
          How the timer wakes this schedule.

          calendar = fires on onCalendar, at a wall-clock time.
          poll     = fires every pollInterval (monotonic: OnBootSec + OnUnitActiveSec)
                     and the run then checks pollWatch; with nothing changed it exits
                     before the LLM call, so an idle interval costs no tokens. This is
                     the consumer for scheduleKind: "poll" in the agent templates.
        '';
      };
      onCalendar = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "daily";
        description = "systemd calendar expression (e.g. daily, weekly, *-*-* 03:00:00). Required when trigger = calendar.";
      };
      pollInterval = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "15min";
        description = "systemd time span between polls. Required when trigger = poll.";
      };
      pollWatch = mkOption {
        type = types.listOf types.str;
        default = [ ];
        example = [ "workspace:ncc" "file:/home/me/.config/ncc-assistant/presence.json" ];
        description = ''
          What a poll compares against its last run. Each entry is either
          ``workspace:<id>`` — the registered workspace's HEAD, branch and
          ``git status --porcelain`` — or ``file:<absolute path>``. Required when
          trigger = poll: a poll that watches nothing cannot tell changed from
          unchanged, so it would be a calendar timer that burns a run every interval.
        '';
      };
      persistent = mkOption {
        type = types.bool;
        default = true;
        description = "Run missed jobs on next boot (calendar timers only; a poll has no missed slot)";
      };
      after = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "nightly-audit";
        description = ''
          The schedule whose completion wakes this one, turning ``audit → ship`` into a
          declared chain instead of two timers guessed apart.

          systemd cannot do this on its own: ``systemd.timer(5)`` measures
          ``OnUnitInactiveSec=`` relative to when the unit *the timer itself activates* last
          deactivated, so no timer can wait on a sibling. The upstream unit's post-start step
          asks ``ncc-assistant chain release`` whether this run really ended ``completed`` in
          this very unit invocation, and only then starts this schedule. The run itself is
          gated too: without an unconsumed ``completed`` outcome upstream it is skipped before
          the budget counters, the poll observation and the first LLM call, so a failed or
          never-run audit cannot push work on to the next stage.

          Omit it and the schedule is on its own clock: it fires whether or not the schedule it
          depends on did anything. Set it together with onCalendar for "whichever comes first"
          — a completion is spent once, so the earlier wake-up is the run.
        '';
      };
      goal = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Natural language goal for the agent (optional if workflow is set)";
      };
      workflow = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "health-report";
        description = "Catalog workflow id under data/agents (e.g. health-report)";
      };
      playbook = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "health-report";
        description = "Deprecated alias for workflow (existing host schedules keep evaluating)";
      };
      kind = mkOption {
        type = types.enum [ "agent" "probe" ];
        default = "agent";
        description = ''
          agent = LLM workflow/goal.
          probe = tool-only check (e.g. disk-nix); escalate to workflow only over threshold.
        '';
      };
      probe = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "disk-nix";
        description = "Probe id when kind = probe (currently: disk-nix)";
      };
      thresholdPct = mkOption {
        type = types.nullOr types.number;
        default = 85;
        description = "For disk-nix probe: root usage %% that triggers agent escalation";
      };
      escalateWorkflow = mkOption {
        type = types.nullOr types.str;
        default = "disk-nix-gc-advisor";
        description = "Workflow to run when probe exceeds threshold";
      };
      escalatePlaybook = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Deprecated alias for escalateWorkflow";
      };
      maxSteps = mkOption {
        type = types.nullOr types.int;
        default = null;
        description = "Override agent.maxSteps for this schedule";
      };
      allowWrite = mkOption {
        type = types.nullOr types.bool;
        default = null;
        description = "Override agent.allowWrite for this schedule";
      };
      allowRebuild = mkOption {
        type = types.nullOr types.bool;
        default = null;
        description = "Override agent.allowRebuild for this schedule";
      };
      dryRun = mkOption {
        type = types.nullOr types.bool;
        default = null;
        description = "Override agent.dryRun for this schedule";
      };
      profile = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Override agent.profile for this schedule";
      };
      confirm = mkOption {
        type = types.nullOr (types.enum [ "always" "writes" "never" ]);
        default = null;
        example = "always";
        description = ''
          Override agent.confirm for this schedule, which decides what a prompt asks about:
          always every tool, writes only writes and rebuilds, never nothing. Null inherits
          {{Option|systemConfig.aiAssistant.agent.confirm}}.

          Only narrows, and narrowing here means asking *more*: confirm sits in the opposite
          direction to the permission ladder, so a schedule asking a wider mode than the host
          declared is reported and the host value is what the unit gets. On a timer nobody is
          there to answer, so a prompt the grant covers is answered by the grant itself — a
          schedule granted system=none has no approval to give and the write is refused.
        '';
      };
      permissions = {
        repo = mkOption {
          type = types.nullOr (types.enum [
            "observe"
            "propose"
            "commit"
            "push"
            "pr"
            "merge"
            "release"
          ]);
          default = null;
          example = "push";
          description = ''
            Repo step for this schedule (phase 39 permission ladder). Null derives the
            step from dryRun / profile / allowWrite, so existing hosts keep behaving as
            before. Only narrows the host ceiling
            ({{Option|systemConfig.aiAssistant.grants.repoCeiling}}) — it never widens it.
          '';
        };
        system = mkOption {
          type = types.nullOr (types.enum [ "none" "config-write" "rebuild" ]);
          default = null;
          example = "none";
          description = ''
            System step for this schedule. Null derives it from dryRun / allowWrite /
            allowRebuild. A schedule can never gain rights the host denies.
          '';
        };
        budget = mkOption {
          type = budgetModule;
          default = { };
          example = { maxRunsPerDay = 1; maxPrsPerDay = 3; maxDiffLines = 800; };
          description = ''
            Per-day budgets for this schedule, narrowing
            {{Option|systemConfig.aiAssistant.grants.budget}}. Each counter left null
            takes the host value; a schedule never gets more room than the host.
          '';
        };
      };
      model = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Override model for this schedule";
      };
    };
  };

  profileModule = types.submodule {
    options = {
      hostname = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Target hostname for this profile";
      };
      flakeAttr = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Flake attribute for this profile";
      };
      endpoint = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "LLM endpoint override for this profile";
      };
      model = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Model override for this profile";
      };
    };
  };
in
{
  options.systemConfig.modules.specialized.ncc-assistant = {
    _version = mkOption {
      type = types.str;
      default = "1.0.0";
      internal = true;
      description = "Module version";
    };

    _dependencies = mkOption {
      type = types.listOf types.str;
      default = [ "cli-registry" "system-manager" ];
      internal = true;
      description = "Modules this module depends on";
    };

    _conflicts = mkOption {
      type = types.listOf types.str;
      default = [ ];
      internal = true;
      description = "Modules that conflict with this module";
    };

    enable = mkEnableOption "NCC AI Assistant (chat + MCP tools for systemConfig)";

    endpoint = mkOption {
      type = types.str;
      default = "http://localhost:11434/v1";
      example = "https://llm.example.com/v1";
      description = ''
        Base URL for an OpenAI-compatible API. Host-only URLs get /v1 appended.
        Unused when api = "anthropic".
      '';
    };

    api = mkOption {
      type = types.enum [ "openai-compatible" "anthropic" ];
      default = "openai-compatible";
      description = ''
        Wire protocol: openai-compatible (Ollama, llama.cpp, OpenAI, etc.)
        or anthropic (native Messages API).
      '';
    };

    provider = mkOption {
      type = types.nullOr (types.enum [ "openai-compatible" "anthropic" "ollama" "openai" ]);
      default = null;
      description = "Deprecated alias of api. Prefer setting api instead.";
    };

    model = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = "Qwen3.6-35B-A3B";
      description = "Model id sent in chat requests. null = auto-detect from gateway.";
    };

    apiKeyFile = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = "/run/secrets/ncc-llm-api-key";
      description = "Path to API key file (sops/agenix). Usually leave null.";
    };

    apiHeaderName = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = "X-API-KEY";
      description = "HTTP header for the API key. null = auto-detect.";
    };

    maxTokens = mkOption {
      type = types.nullOr types.int;
      default = null;
      description = "Optional max_tokens in requests. null = server default.";
    };

    temperature = mkOption {
      type = types.nullOr types.float;
      default = null;
      description = "Sampling temperature. null = server default.";
    };

    allowWrite = mkOption {
      type = types.bool;
      default = true;
      description = "Allow apply_module_config from built-in ncc ai chat (still requires confirm)";
    };

    mcpAllowWrite = mkOption {
      type = types.bool;
      default = false;
      description = "Allow write tools when serving MCP to external clients";
    };

    allowRebuild = mkOption {
      type = types.bool;
      default = false;
      description = "Allow apply_system tool (ncc system build switch). Requires confirm=CONFIRM";
    };

    forceDangerous = mkOption {
      type = types.bool;
      default = false;
      description = "Acknowledge dangerous configurations (e.g. scheduled rebuilds)";
    };

    # Permission ladder (phase 39): the host is the ceiling, runs and schedules narrow.
    grants = {
      repoCeiling = mkOption {
        type = types.enum [
          "observe"
          "propose"
          "commit"
          "push"
          "pr"
          "merge"
          "release"
        ];
        default = "pr";
        description = ''
          Highest repo step any agent run on this host may reach: observe, propose,
          commit, push, pr, merge, release. The default pr is exactly what the
          workflow tools could already do, so hosts that set nothing keep behaving
          as before. Schedules and --grant may only lower this; asking for more is
          refused, not clamped. merge/release additionally need a human unless the
          grant explicitly carries them.
        '';
      };
      budget = mkOption {
        type = budgetModule;
        default = { };
        example = { maxRunsPerDay = 1; maxDiffLines = 400; };
        description = ''
          Per-day budgets for granted runs (phase 39). They bind schedules and
          {{Command|ncc ai agent run --grant …}}, not a human at the CLI: with no grant
          in play the counters are not consulted. Leave a counter null for the built-in
          default, set 0 to switch it off. Schedules may lower these, never raise them.
        '';
      };
    };

    # Tools configuration
    tools = {
      allowShell = mkOption {
        type = types.bool;
        default = false;
        description = "Allow shell command execution tool";
      };

      shellAllowlist = mkOption {
        type = types.listOf types.str;
        default = [ ];
        example = [ "systemctl status" "journalctl" "df" ];
        description = ''
          Shell command prefixes allowed when allowShell is true. An empty list
          denies every command: allowShell alone never runs a command.
        '';
      };

      mcpServers = mkOption {
        type = types.attrsOf mcpServerModule;
        default = { };
        example = {
          filesystem = {
            command = "npx";
            args = [ "-y" "@anthropic/mcp-filesystem" "/home" ];
          };
        };
        description = "External MCP servers the agent can connect to";
      };
    };

    # Agent configuration
    agent = {
      enable = mkOption {
        type = types.bool;
        default = true;
        description = "Enable autonomous agent mode";
      };

      maxSteps = mkOption {
        type = types.int;
        default = -1;
        description = ''
          Maximum tool steps per agent run. -1 (default) means unlimited, like
          qwen-code's model.maxSessionTurns; set a positive integer to opt in to a
          budget. Schedules and workflows that set maxSteps keep their own value.
        '';
      };

      chatMaxRounds = mkOption {
        type = types.int;
        default = -1;
        description = ''
          Tool-call rounds per chat message (Companion / GUI chat / ncc-assistant chat).
          -1 (default) means unlimited, like qwen-code; set a positive integer to cap
          a round-hungry model.
        '';
      };

      contextWindow = mkOption {
        type = types.nullOr types.int;
        default = null;
        description = ''
          Context window for chat in tokens. null (default) lets the assistant
          discover it from the gateway (llama.cpp /props, Ollama num_ctx,
          /models max_model_len) per endpoint+model and falls back to 8192 when
          nothing advertises one. Set a number to override a wrong or missing
          reading — that value is then used without probing.
        '';
      };

      compactThreshold = mkOption {
        type = types.int;
        default = -1;
        description = ''
          Token count at which a chat is compacted (older turns replaced by an
          LLM summary). -1 (default) derives it like qwen-code: 85 percent of
          the context window, capped at the window minus 33000 tokens (20000
          kept for the summary output plus a 13000 buffer) whenever that cap is
          positive — 6963 at an 8192 window, 167000 at 200000. A positive value
          is used as-is in tokens.
        '';
      };

      autoCompact = mkOption {
        type = types.bool;
        default = true;
        description = ''
          Compact automatically before a request that would pass the threshold.
          false keeps the whole transcript and relies on manual compaction
          (ncc ai context compact), so an over-long prompt fails instead.
        '';
      };

      timeoutSec = mkOption {
        type = types.int;
        default = 1800;
        description = "Agent run timeout in seconds";
      };

      allowWrite = mkOption {
        type = types.bool;
        default = false;
        description = "Allow agent to write config (requires confirmation based on confirm mode)";
      };

      allowRebuild = mkOption {
        type = types.bool;
        default = false;
        description = "Allow agent to trigger system rebuilds";
      };

      confirm = mkOption {
        type = types.enum [ "always" "writes" "never" ];
        default = "writes";
        description = ''
          Confirmation mode: always (every tool), writes (only destructive),
          never (autonomous - dangerous).
        '';
      };

      dryRun = mkOption {
        type = types.bool;
        default = false;
        description = "Agent proposes changes without applying them";
      };

      profile = mkOption {
        type = types.nullOr types.str;
        default = "read-only";
        description = "Default agent profile (read-only, config-writer, ops; aliases: cautious, autonomous)";
      };

      runAsUser = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "alice";
        description = ''
          The account scheduled agent runs execute as. null (default) keeps the unit root, and
          mkHomePreamble then borrows the first normal user's HOME — which is a read of that
          person's files by a process holding root credentials, not a run as them.

          Set it (your own account on a personal host) and three things close at once: a timer
          can no longer read a home it was not granted with root credentials; the audit line in
          audit.jsonl names the actor whose files were touched, since actor and file owner become
          one uid; and the agent's git invocations stop being "dubious ownership" refusals,
          because git compares the process uid against the repository owner and a root process
          never matches a repository owned by you.

          This is not covered by safe.directory — that only hushes the git complaint, and it would
          hush it for a process that still holds root. A run that writes this host is unaffected:
          /etc/nixos and nixos-rebuild both need root, so a schedule whose resolved grant reaches
          system=config-write or system=rebuild keeps running as root and says so at evaluation.
        '';
      };

      requirePreflightBeforeRebuild = mkOption {
        type = types.bool;
        default = false;
        description = "Require preflight check before any rebuild";
      };

      notifications = {
        enable = mkOption {
          type = types.bool;
          default = true;
          description = "Enable desktop notifications for agent events";
        };

        timeoutSec = mkOption {
          type = types.int;
          default = 300;
          description = "Timeout for notification response";
        };

        onTimeout = mkOption {
          type = types.enum [ "block" "queue" "pause" ];
          default = "block";
          description = "Action when notification times out waiting for response";
        };

        notifyOnScheduleStart = mkOption {
          type = types.bool;
          default = false;
          description = ''
            Send a notification when a run started by a schedule unit begins (agent goal or
            disk probe). Only runs whose actor is schedule notify — an interactive session is
            already on screen.
          '';
        };

        notifyOnJobEnd = mkOption {
          type = types.bool;
          default = true;
          description = "Send notification when an agent run ends, whatever the outcome: finished, cancelled or failed";
        };
      };

      tray = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = "Enable system tray icon for agent status";
        };
      };

      companion = {
        enable = mkOption {
          type = types.bool;
          default = false;
          description = "Ship desktop companion (avatar + mini chat) entry / optional autostart hint";
        };
      };

      # Doomscroll: real DNS/hosts-style domain blocks (not URL-path /shorts/)
      focus = {
        hostsBlock = {
          enable = mkOption {
            type = types.bool;
            default = false;
            description = ''
              When true, listed domains are added to networking.extraHosts (0.0.0.0 / ::1),
              same idea as a Windows hosts file. Blocks whole domains — not URL paths
              like /shorts/. Timed blocks after an interrupt use ncc-focus-netblock (nft).
            '';
          };
          domains = mkOption {
            type = types.listOf types.str;
            default = [ ];
            example = [
              "www.youtube.com"
              "youtube.com"
              "m.youtube.com"
              "www.tiktok.com"
              "tiktok.com"
            ];
            description = "Domains to sinkhole via networking.extraHosts when hostsBlock.enable.";
          };
        };
      };

      harness = mkOption {
        type = types.enum [ "native" "qwen" "dsh" ];
        default = "native";
        description = ''
          Default agent/chat harness. ``native`` = NCC ChatSession + ToolRuntime.
          ``qwen`` / ``dsh`` = external coding harness (must be installed on PATH).
        '';
      };

      codingHarness = mkOption {
        type = types.enum [ "auto" "native" "qwen" "dsh" ];
        default = "auto";
        description = ''
          Harness for coding/git-tagged templates and coding-like goals.
          ``auto`` picks qwen if installed, else dsh, else falls back to ``harness``.
        '';
      };

      schedules = mkOption {
        type = types.attrsOf scheduleModule;
        default = { };
        example = {
          daily-health = {
            enable = true;
            onCalendar = "*-*-* 03:15:00";
            workflow = "health-report";
            profile = "read-only";
            dryRun = true;
            maxSteps = 15;
          };
          weekly-module-audit = {
            enable = true;
            onCalendar = "Sun *-*-* 04:00:00";
            workflow = "unused-modules-dry-run";
            profile = "read-only";
            dryRun = true;
            maxSteps = 30;
          };
        };
        description = ''
          Scheduled agent jobs (systemd timers). Prefer workflow + read-only + dryRun.
          Leave empty by default — copy examples from template-config.nix to opt in.
        '';
      };
    };

    # Voice control — the voice feature lives in the assistant: mic/wake-word →
    # STT → agent runtime (harness) → TTS. The agent IS the brain; there is no
    # separate intent engine (the standalone voice-control module was folded in
    # here 2026-12-23, Owner directive). The gateway defaults to the assistant's
    # own endpoint/key; endpoint/apiKeyFile/apiHeaderName below override it for
    # hosts whose audio gateway differs from the chat one.
    voice = mkOption {
      type = types.submodule {
        options = {
          enable = mkEnableOption "NCC voice control (wake word / push-to-talk → STT → assistant agent → TTS)";

          endpoint = mkOption {
            type = types.nullOr types.str;
            default = null;
            description = "Audio gateway base URL. null = the assistant's endpoint (NCC_ASSISTANT_ENDPOINT).";
            example = "https://audio.example.com";
          };
          apiKeyFile = mkOption {
            type = types.nullOr types.path;
            default = null;
            description = "File holding the audio gateway key. null = the assistant's key chain (NCC_ASSISTANT_API_KEY_FILE → OPENAI_API_KEY).";
          };
          apiHeaderName = mkOption {
            type = types.nullOr types.str;
            default = null;
            description = "Header the gateway reads the key from. null = the assistant's (NCC_ASSISTANT_API_HEADER_NAME, else Bearer).";
            example = "X-API-KEY";
          };

          language = mkOption {
            type = types.str;
            default = "de";
            description = "STT language hint sent to the gateway (whisper language code).";
            example = "de";
          };

          stt = {
            model = mkOption {
              type = types.str;
              default = "stt";
              description = "Gateway model id for transcription (the gateway key mirrors 'stt').";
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
            enable = mkOption {
              type = types.bool;
              default = true;
              description = ''
                Speak the reply via TTS. false = no speech — the reply
                arrives as a notification window instead (owner, 2027-01-01).
                The window auto-closes after 15 s and blocks the turn worker
                while open (like TTS playback did); busy feedback stays
                journal-only when speech is off. Fail-open: with no display
                the journal keeps the reply. Change with
                `ncc ai voice set-reply tts|notification`.
              '';
            };
            model = mkOption {
              type = types.str;
              default = "tts";
              description = "Gateway model id for speech synthesis.";
              # A piper-backed gateway may know the VOICE NAME as the model id
              # — `model=tts` then answers 404 unknown_model instead.
              example = "de_DE-kerstin-low";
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
                `ncc ai voice listen` (or any hotkey bound to it) triggers —
                reliable, zero always-on listening. openwakeword: always-on
                microphone detection (needs the model file or a first-run
                download of the pretrained model).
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
                download). Upstream ships no models in the package, so this is
                the reproducible way; null falls back to the pretrained cache
                download.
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

          agent = {
            harness = mkOption {
              type = types.nullOr (types.enum [ "native" "qwen" "dsh" "auto" ]);
              default = null;
              description = ''
                Harness for voice turns. null = the assistant default
                (agent.harness / coding auto). "qwen" = Qwen Code drives the
                computer for every voice command.
              '';
              example = "qwen";
            };
            qwenBin = mkOption {
              type = types.nullOr types.str;
              default = null;
              description = ''
                Path to the qwen binary for the voice service (exported as
                NCC_ASSISTANT_QWEN_BIN). User units have a minimal PATH, so a
                user-installed qwen is invisible to the daemon unless given
                here (or baked into the system via the harness nix file).
              '';
            };
            approvalMode = mkOption {
              type = types.nullOr (types.enum [ "plan" "default" "auto-edit" "auto" "yolo" ]);
              default = "yolo";
              description = ''
                qwen approval mode for voice turns, exported to the daemon
                wrapper as NCC_ASSISTANT_QWEN_APPROVAL_MODE and passed to the
                harness as --approval-mode. Headless `qwen -p` cannot prompt,
                so without an approval mode EVERY tool call is declined and
                the agent can only talk ("shell fehlt" — measured 2026-12-23:
                "Öffne Firefox" ended in a permission-declined wall of text).
                "yolo" (default) lets voice commands actually execute; tighten
                to "auto" / "auto-edit" / "default" to restrict. null = do not
                pass the flag (old behaviour: tools declined headless). The
                transcript confirmation popup (voice.confirm) stays the human
                gate for what the agent receives. Daemon-only: `ncc ai agent
                run --harness qwen` keeps its own grant/confirm semantics.
              '';
              example = "auto";
            };
            responseLanguage = mkOption {
              type = types.nullOr types.str;
              default = "de";
              description = ''
                Language the voice agent must reply in, exported to the daemon
                wrapper as NCC_VOICE_AGENT_RESPONSE_LANGUAGE. The qwen harness
                turns it into a prompt directive: reply ONLY in this language,
                kept to 1-3 short plain sentences because the reply is read
                aloud via TTS. Measured 2026-12-23 without it: an ungoverned
                turn replied in English with a 14-minute markdown essay that
                TTS then died on mid-sentence. null = no directive (old
                behaviour). Daemon-only like approvalMode — `ncc ai agent run`
                is unaffected. The transcript itself still reaches the harness
                verbatim; the directive is prompt chrome, not task text.
              '';
              example = "en";
            };
            model = mkOption {
              type = types.nullOr types.str;
              default = null;
              description = ''
                qwen model/provider name for voice turns, exported to the
                daemon wrapper as NCC_VOICE_AGENT_MODEL and passed to the
                harness as -m. Point it at a provider entry that runs WITHOUT
                thinking: measured 2026-12-23 A/B on the same trivial turn —
                24.5 s wall / 1634 output tokens (thinking on) vs 6.5 s / 51
                (thinking off). Thinking tokens are the per-round cost driver
                (~8-20 s per tool round) and a voice turn runs several rounds
                (measured: agent stage 141.1 s of a 154.8 s turn). The
                no-thinking provider entry itself lives in the host's qwen
                settings, outside this repo. null = qwen's configured default
                (old behaviour). Daemon-only like approvalMode — `ncc ai agent
                run` is unaffected.
              '';
              example = "voice";
            };
          };

          confirm = {
            enable = mkOption {
              type = types.bool;
              default = true;
              description = ''
                Show a confirmation popup with the STT transcript before it
                goes to the agent — the transcript is editable, so an STT
                mishearing can be corrected instead of reaching the agent as
                garbage. A visible countdown (timeoutSeconds) runs, then
                onTimeout fires. If the popup cannot open (no display
                reachable by the daemon), the transcript is sent directly: the
                voice flow never blocks on a missing GUI.
              '';
            };
            timeoutSeconds = mkOption {
              type = types.ints.positive;
              default = 5;
              description = ''
                Countdown length of the confirmation popup, in seconds.
                Default raised 3 → 5 (owner, 2026-12-23): the 3 s countdown
                auto-sent before/around a cancel-click, so the popup gave no
                margin to read and correct the transcript first.
              '';
            };
            onTimeout = mkOption {
              type = types.enum [ "send" "cancel" ];
              default = "send";
              description = ''
                What happens when the countdown expires: "send" passes the
                (possibly edited) transcript to the agent, "cancel" discards
                the turn (no agent call, no TTS).
              '';
            };
          };

          busyPolicy = mkOption {
            type = types.enum [ "queue" "feedback" "drop" ];
            default = "queue";
            description = ''
              What a wake word does while a voice turn is still running.
              "queue" (default): the command is captured AT DETECTION TIME
              and processed FIFO after the current turn, with a journal line
              ("Befehl eingereiht, Position n"). "feedback": speak "Ich bin
              beschäftigt" and drop the command. "drop": log only.
              Measured 2026-12-23 with the old synchronous loop: every wake
              word during a running turn was silently swallowed — two
              attempts left no trace in the journal at all. Pipeline
              mechanics only: a queued command reaches the agent harness
              verbatim like any other turn (no intent/rule interpretation).
              Only meaningful with wakeWord.engine = "openwakeword" — PTT
              turns queue naturally on the daemon socket.
            '';
            example = "feedback";
          };

          extraPackages = mkOption {
            type = types.listOf types.package;
            default = [ ];
            description = "Extra packages whose bin/ joins the daemon PATH.";
          };
        };
      };
      default = { };
      description = ''
        Voice control feature — wake word / push-to-talk → gateway STT →
        assistant agent runtime (harness) → gateway TTS. Folded in from the
        former standalone voice-control module (2026-12-23, Owner directive:
        voice belongs to ncc-assistant, the Qwen Code harness steers).
      '';
    };

    # Multi-host profiles
    profiles = mkOption {
      type = types.attrsOf profileModule;
      default = { };
      example = {
        server = {
          hostname = "server.local";
          flakeAttr = "nixosConfigurations.server";
        };
      };
      description = "Named profiles for multi-host management";
    };
  };
}
