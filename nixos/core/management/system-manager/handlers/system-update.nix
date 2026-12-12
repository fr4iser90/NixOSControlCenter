{ config, lib, pkgs, systemConfig, getModuleConfig, getModuleApi, getModuleMetadata, cliRegistry, ... }:

with lib;

let
  backupSettings = {
    enabled = true;
    retention = 5;
    directory = "/var/backup/nixos";
  };

  updateSources = [
    {
      name = "remote";
      url = "https://github.com/fr4iser90/NixOSControlCenter.git";
      branches = [ "main" "develop" "experimental" ];
    }
    {
      name = "local";
      url = if hostLocalSourceDir != "" then hostLocalSourceDir else "/etc/nixos";
      branches = [];
    }
  ];

  ui = getModuleApi "cli-formatter";
  commandCenter = getModuleConfig "cli-registry";
  # Discovers <module>/migrations/ — never hardcodes peer module paths
  applyMigrations = import ../../module-manager/components/module-migration/apply-migrations.nix {
    inherit pkgs;
  };
  # Cross-module migrations: discover <module>/migrations/plan-*.nix (rename/merge)
  # Must run BEFORE build so seeding doesn't create conflicting defaults
  moduleMigrate = (import ../../module-manager/components/module-migration/runner.nix {
    inherit pkgs lib getModuleApi getModuleMetadata;
  }).moduleMigrate;

  # Extract configuration values
  userCfg = getModuleConfig "user";
  username = if attrNames userCfg == [] then "root" else head (attrNames userCfg);
  hostname = lib.attrByPath ["hostName"] "nixos" (getModuleConfig "network");
  # Host policy (systemConfig) — baked into ncc-system-update-main at rebuild
  nccHostCfg = getModuleConfig "nixos-control-center";
  systemMgrCfg = getModuleConfig "system-manager";
  dangerousIgnore = nccHostCfg.dangerousIgnore or false;
  autoBuild = systemMgrCfg.autoBuild or false;
  hostLocalSourceDir = systemMgrCfg.localSourceDir or "";
  hostAutoBuild = if autoBuild then "true" else "false";
  hostDangerousIgnore = if dangerousIgnore then "true" else "false";
  systemChecks = lib.attrByPath ["enable"] false (getModuleConfig "system-checks");
  configLayout = lib.attrByPath [ "layout" ] "monolith" (getModuleConfig "system-manager");
  isSplitLayout = configLayout == "split";
  configFacade = import ../lib/config-facade.nix { inherit pkgs; };
  # Nested build: preserve quiet/nested/verbose env through sudo.
  nccBuildSwitchCmd = ''sudo --preserve-env=NCC_CLI_NESTED,NCC_QUIET_SWITCH,NCC_CLI_VERBOSE,NCC_PREFLIGHT_VERBOSE env NCC_CLI_NESTED=1 NCC_QUIET_SWITCH=1 ncc system build switch --flake /etc/nixos#${hostname}'';

  prompt_build = ''
    while true; do
      printf "Do you want to build and switch to the new configuration? (y/n): "
      read build_choice
      case $build_choice in
        y|Y)
          BUILD_CMD="${nccBuildSwitchCmd}"
          if [ "''${VERBOSE:-false}" = "true" ] || [ -n "''${NCC_CLI_VERBOSE:-}" ]; then
            BUILD_CMD="$BUILD_CMD --verbose"
            export NCC_CLI_VERBOSE=1
          fi
          BUILD_LOG=$(mktemp /tmp/ncc-update-build.XXXXXX.log)
          set +e
          sh -c "$BUILD_CMD" 2>&1 | tee "$BUILD_LOG"
          EXIT_CODE=''${PIPESTATUS[0]}
          set -e
          if [ "$EXIT_CODE" -eq 0 ]; then
            ${ui.badges.success "Update complete"}
            rm -f "$BUILD_LOG"
          else
            ${ui.badges.error "Update incomplete"}
            ${ui.messages.error "Build FAILED (exit $EXIT_CODE) — files were updated, but the running system was NOT switched."}
            print_copyable_build_error "$BUILD_LOG" "$EXIT_CODE"
            ${ui.messages.info "Next: sudo ncc system build switch --flake /etc/nixos#${hostname}"}
          fi
          break
          ;;
        n|N)
          ${ui.messages.info "Skipping build"}
          ${ui.messages.info "Next: sudo ncc system build switch --flake /etc/nixos#${hostname}"}
          break
          ;;
        *)
          ${ui.messages.error "Invalid choice, please enter y or n"}
          ;;
      esac
    done
  '';
  
  # Import config management (single import, clean API)
  # CLI Formatter wird von config-migration selbst geholt
  configPath = (getModuleMetadata "system-manager").configPath;
  configModule = import ./../components/config-migration {
    inherit config pkgs lib systemConfig getModuleApi getModuleMetadata configPath;
    backupHelpers = import ../lib/backup-helpers.nix { inherit pkgs lib; };
  };

  flakeExtras = import ../components/system-checks/prebuild/checks/system/flake-extras.nix {
    inherit pkgs getModuleApi;
  };
  flakeExtrasCheck = flakeExtras.checkScript;
  flakeExtrasMerge = flakeExtras.mergeScript;
  
  # Create script with runtime dependencies (only available for this script, not system-wide)
  systemUpdateMainScript = pkgs.symlinkJoin {
    name = "ncc-system-update-main";
    paths = [
      (pkgs.writeScriptBin "ncc-system-update-main" ''
    #!${pkgs.bash}/bin/bash
    set -e

    # Parse arguments for verbose mode, force-migration, force-update, cleanup, and auto-confirm
    VERBOSE=false
    FORCE_MIGRATION=false
    FORCE_UPDATE=false
    ALLOW_FLAKE_EXTRAS=false
    DRY_RUN=false
    CLEANUP=false
    AUTO_CONFIRM=false
    AUTO_SOURCE=""
    AUTO_BUILD=false
    WITH_CHANNELS=false
    AUTO_BRANCH=""
    SOURCE_DIR_OVERRIDE=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --verbose|--debug|-v)
          VERBOSE=true
          ;;
        --force-migration)
          FORCE_MIGRATION=true
          ;;
        --force-update)
          FORCE_UPDATE=true
          ;;
        --allow-flake-extras|--drop-flake-extras)
          # Destructive opt-out: skip merge — stock NCC flake (drops host inputs)
          ALLOW_FLAKE_EXTRAS=true
          ;;
        --dry-run|-d)
          # Preview only: source resolve + flake extras merge to /tmp, no /etc/nixos writes
          DRY_RUN=true
          ;;
        --cleanup)
          CLEANUP=true
          ;;
        --yes|-y|--auto)
          AUTO_CONFIRM=true
          ;;
        --local)
          AUTO_SOURCE="local"
          ;;
        --remote)
          AUTO_SOURCE="remote"
          ;;
        --channels)
          AUTO_SOURCE="channels"
          ;;
        --with-channels)
          WITH_CHANNELS=true
          ;;
        --auto-build)
          AUTO_BUILD=true
          ;;
        --branch=*)
          AUTO_BRANCH="''${1#--branch=}"
          ;;
        --branch)
          shift
          AUTO_BRANCH="''${1:-}"
          ;;
        --source-dir=*)
          SOURCE_DIR_OVERRIDE="''${1#--source-dir=}"
          ;;
        --source-dir)
          shift
          SOURCE_DIR_OVERRIDE="''${1:-}"
          ;;
      esac
      shift || true
    done

    # Host policy from systemConfig (rebuild required after changing Safety settings)
    NCC_HOST_DANGEROUS_IGNORE="${hostDangerousIgnore}"
    NCC_HOST_AUTO_BUILD="${hostAutoBuild}"
    NCC_HOST_LOCAL_SOURCE_DIR="${hostLocalSourceDir}"
    if [ "$NCC_HOST_DANGEROUS_IGNORE" = "true" ] || [ -n "''${NCC_ASSUME_YES:-}" ]; then
      AUTO_CONFIRM=true
    fi
    if [ "$NCC_HOST_AUTO_BUILD" = "true" ]; then
      AUTO_BUILD=true
    fi

    if [ "$VERBOSE" = "true" ]; then
      export NCC_CLI_VERBOSE=1
    fi

    # Sudo-Check (dry-run is read-only — allow non-root)
    if [ "$EUID" -ne 0 ] && [ "$DRY_RUN" != "true" ]; then
      ${ui.messages.error "Root required for a real update"}
      ${ui.messages.info "Try: sudo ncc system update …"}
      ${ui.messages.info "Preview only: ncc system update --dry-run --local --source-dir /path/to/nixos"}
      exit 1
    fi

    # Configuration
    NIXOS_DIR="/etc/nixos"
    BACKUP_ROOT="${backupSettings.directory}"

    # Layout/paths SSOT — never hardcode monolith vs split elsewhere in this script
    ${configFacade.sourcePreamble { nixosRoot = "/etc/nixos"; }}

    # flake.nix requires system-manager.system.platform — heal before rebuild (no silent x86).
    # Sets HEALED_PLATFORM for the checklist badge (e.g. Platform: x86_64-linux).
    ensure_system_platform() {
      local platform current have
      HEALED_PLATFORM=""
      case "$(uname -m 2>/dev/null || true)" in
        aarch64|arm64) platform="aarch64-linux" ;;
        x86_64|amd64) platform="x86_64-linux" ;;
        *)
          ${ui.messages.error "Cannot detect platform from uname -m"}
          return 1
          ;;
      esac
      HEALED_PLATFORM="$platform"
      current=$(ncc_read_module_config "core/management/system-manager" 2>/dev/null || echo "{}")
      have=""
      if echo "$current" | grep -qE 'system\.platform[[:space:]]*='; then
        have=$(echo "$current" | grep -oE 'system\.platform[[:space:]]*=[[:space:]]*"[^"]*"' | head -1 | cut -d'"' -f2 || true)
      elif echo "$current" | grep -qE '^[[:space:]]*platform[[:space:]]*='; then
        have=$(echo "$current" | grep -E '^[[:space:]]*platform[[:space:]]*=' | head -1 | cut -d'"' -f2 || true)
      fi
      if [ "$have" = "$platform" ]; then
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "system.platform already $platform"}
        fi
        return 0
      fi
      if echo "$current" | grep -qE 'system\.platform[[:space:]]*='; then
        current=$(echo "$current" | sed -E "s/system\.platform[[:space:]]*=[[:space:]]*\"[^\"]*\"/system.platform = \"$platform\"/")
      elif echo "$current" | grep -qE '^[[:space:]]*platform[[:space:]]*='; then
        current=$(echo "$current" | sed -E "s/(^[[:space:]]*platform[[:space:]]*=[[:space:]]*)\"[^\"]*\"/\1\"$platform\"/")
      elif echo "$current" | grep -qE 'system\.channel[[:space:]]*='; then
        current=$(echo "$current" | sed -E "s/(system\.channel[[:space:]]*=[[:space:]]*\"[^\"]*\"[[:space:]]*;)/\1\n  system.platform = \"$platform\";/")
      elif echo "$current" | grep -qE '^[[:space:]]*channel[[:space:]]*='; then
        current=$(echo "$current" | sed -E "s/(^[[:space:]]*channel[[:space:]]*=[[:space:]]*\"[^\"]*\"[[:space:]]*;)/\1\n    platform = \"$platform\";/")
      elif echo "$current" | grep -qE 'system[[:space:]]*=[[:space:]]*\{'; then
        current=$(echo "$current" | ${pkgs.gnused}/bin/sed -E "0,/system[[:space:]]*=[[:space:]]*\{/s//system = {\n    platform = \"$platform\";/")
      elif echo "$current" | grep -qE 'systemType[[:space:]]*='; then
        current=$(echo "$current" | sed -E "s/(systemType[[:space:]]*=[[:space:]]*\"[^\"]*\"[[:space:]]*;)/\1\n  system.platform = \"$platform\";/")
      else
        current=$(printf '%s\n' "$current" | ${pkgs.gnused}/bin/sed "\$ i\  system.platform = \"$platform\";")
      fi
      if ! ncc_write_module_config "core/management/system-manager" "$current"; then
        ${ui.messages.error "Failed to write system.platform = $platform"}
        return 1
      fi
      ${ui.messages.success "Set system.platform = $platform (required by flake)"}
      return 0
    }

    print_copyable_build_error() {
      local log="$1"
      local rc="$2"
      echo ""
      echo "======== COPYABLE ERROR (start) ========"
      if [ -f "$log" ] && grep -q 'error:' "$log" 2>/dev/null; then
        # First error: and following context (cap size for easy copy)
        awk '/error:/{p=1} p{print; c++; if(c>=40) exit}' "$log"
      elif [ -f "$log" ]; then
        tail -n 50 "$log"
      else
        echo "(no build log captured)"
      fi
      echo "======== COPYABLE ERROR (end) ========"
      echo "exit code: $rc"
      if [ -f "$log" ]; then
        echo "full log: $log"
      fi
    }

    # Legacy: core.base.packages.userPackages = { alice = […]; }
    # → users.<name>.userPackages = […]; then delete packages.userPackages.
    # Idempotent: no-op when the key is absent.
    migrate_legacy_packages_user_packages() {
      local layout root pkg_json up user pkgs_json leaf_nix leaf_json merged_json tmp_json nix_out moved=0
      layout=$(ncc_detect_layout 2>/dev/null || echo "")
      [[ -n "$layout" ]] || return 0

      case "$layout" in
        monolith)
          [[ -f "$MONOLITH_FILE" ]] || return 0
          root=$("$NIX_INSTANTIATE_BIN" --eval --strict --json -E "import $MONOLITH_FILE" 2>/dev/null) || return 0
          echo "$root" | "$JQ_BIN" -e '.core.base.packages | type == "object" and has("userPackages")' >/dev/null 2>&1 || return 0
          up=$(echo "$root" | "$JQ_BIN" -c '.core.base.packages.userPackages')
          ;;
        split)
          local pkg_file
          pkg_file=$(ncc_module_config_path "core/base/packages")
          [[ -f "$pkg_file" ]] || return 0
          pkg_json=$("$NIX_INSTANTIATE_BIN" --eval --strict --json -E "import $pkg_file" 2>/dev/null) || return 0
          echo "$pkg_json" | "$JQ_BIN" -e 'type == "object" and has("userPackages")' >/dev/null 2>&1 || return 0
          up=$(echo "$pkg_json" | "$JQ_BIN" -c '.userPackages')
          root=""
          ;;
        *)
          return 0
          ;;
      esac

      ${ui.messages.loading "Migrating legacy packages.userPackages → users.<name>.userPackages…"}

      # Move non-empty list entries onto user leaves
      if echo "$up" | "$JQ_BIN" -e 'type == "object"' >/dev/null 2>&1; then
        while IFS= read -r user; do
          [[ -n "$user" ]] || continue
          pkgs_json=$(echo "$up" | "$JQ_BIN" -c --arg u "$user" '.[$u] // []')
          if ! echo "$pkgs_json" | "$JQ_BIN" -e 'type == "array" and length > 0' >/dev/null 2>&1; then
            continue
          fi
          leaf_nix=$(ncc_read_module_config "users/$user" 2>/dev/null || echo "{ }")
          leaf_json=$(_ncc_eval_nix_to_json "$leaf_nix") || leaf_json="{}"
          merged_json=$(echo "$leaf_json" | "$JQ_BIN" -c --argjson add "$pkgs_json" '
            .userPackages = (((.userPackages // []) + $add) | unique)
          ') || continue
          tmp_json=$(mktemp --suffix=.json)
          printf '%s\n' "$merged_json" > "$tmp_json"
          nix_out=$(_ncc_json_to_nix "$tmp_json") || { rm -f "$tmp_json"; continue; }
          rm -f "$tmp_json"
          if ncc_write_module_config "users/$user" "$nix_out"; then
            moved=$((moved + 1))
            _pkg_list=$(echo "$pkgs_json" | "$JQ_BIN" -r 'join(", ")')
            echo "  → users.$user.userPackages ← $_pkg_list"
          fi
        done < <(echo "$up" | "$JQ_BIN" -r 'keys[]' 2>/dev/null)
      else
        ${ui.messages.warning "packages.userPackages is not an attrset — dropping key only"}
      fi

      # Strip key from packages leaf
      case "$layout" in
        monolith)
          root=$("$NIX_INSTANTIATE_BIN" --eval --strict --json -E "import $MONOLITH_FILE" 2>/dev/null) || return 0
          root=$(echo "$root" | "$JQ_BIN" -c 'del(.core.base.packages.userPackages)')
          tmp_json=$(mktemp --suffix=.json)
          printf '%s\n' "$root" > "$tmp_json"
          if _ncc_write_monolith_json "$tmp_json"; then
            echo "Removed core.base.packages.userPackages (migrated $moved user leaf/leaves)"
          else
            ${ui.messages.error "Failed to rewrite monolith after packages.userPackages migration"}
          fi
          rm -f "$tmp_json"
          ;;
        split)
          local pkg_file_strip
          pkg_file_strip=$(ncc_module_config_path "core/base/packages")
          pkg_json=$("$NIX_INSTANTIATE_BIN" --eval --strict --json -E "import $pkg_file_strip" 2>/dev/null) || return 0
          pkg_json=$(echo "$pkg_json" | "$JQ_BIN" -c 'del(.userPackages)')
          tmp_json=$(mktemp --suffix=.json)
          printf '%s\n' "$pkg_json" > "$tmp_json"
          nix_out=$(_ncc_json_to_nix "$tmp_json") || { rm -f "$tmp_json"; return 1; }
          rm -f "$tmp_json"
          if ncc_write_module_config "core/base/packages" "$nix_out"; then
            echo "Removed packages.userPackages (migrated $moved user leaf/leaves)"
          else
            ${ui.messages.error "Failed to rewrite packages config after userPackages migration"}
          fi
          ;;
      esac
    }
    
    # Show dangerous warning unless auto-confirm or dry-run
    if [ "$AUTO_CONFIRM" != "true" ] && [ "$DRY_RUN" != "true" ]; then
      ${ui.messages.warning "WARNING: This command is potentially dangerous!"}
      ${ui.messages.info "This may cause system instability or data loss."}
      while true; do
        printf "Do you want to continue? (yes/no): "
        read confirm_choice
        case $confirm_choice in
          yes|y|Y)
            ${ui.messages.info "Proceeding with dangerous command..."}
            echo ""
            break
            ;;
          no|n|N)
            ${ui.messages.info "Operation cancelled by user."}
            exit 0
            ;;
          *)
            ${ui.messages.error "Please answer yes or no"}
            ;;
        esac
      done
    fi
    
    if [ "$DRY_RUN" = "true" ]; then
      ${ui.text.header "NixOS System Update (dry-run)"}
      ${ui.messages.info "Preview only — nothing will be written under $NIXOS_DIR"}
    else
      ${ui.text.header "NixOS System Update"}
    fi

    # Step 1: Check system configuration
    # dry-run → validate + migration preview only (ncc-config-check --dry-run)
    # Nested: child owns work lines only; this script owns header / dry banner / next
    _cfg_flags=""
    [ "$VERBOSE" = "true" ] && _cfg_flags="$_cfg_flags --verbose"
    [ "$DRY_RUN" = "true" ] && _cfg_flags="$_cfg_flags --dry-run"
    if ! NCC_CLI_NESTED=1 ${configModule.configCheck}/bin/ncc-config-check $_cfg_flags 2>&1; then
      ${ui.messages.warning "Configuration has issues"}
      if [ "$DRY_RUN" = "true" ]; then
        ${ui.messages.info "Dry-run continues so you can still review flake extras"}
      elif [ "$AUTO_CONFIRM" != "true" ]; then
        ${ui.messages.info "You may want to review the configuration before proceeding"}
      fi
    fi

    # Drop legacy packages.userPackages (attrs) → users.<name>.userPackages
    # Never mutate during dry-run.
    if [ "$DRY_RUN" != "true" ]; then
      migrate_legacy_packages_user_packages || true
    fi
    
    # Auto-select source if specified
    if [ -n "$AUTO_SOURCE" ]; then
      case "$AUTO_SOURCE" in
        local)
          source_choice=2
          ;;
        remote)
          source_choice=1
          ;;
        channels)
          source_choice=3
          ;;
        *)
          ${ui.messages.error "Invalid auto-source value: $AUTO_SOURCE"}
          exit 1
          ;;
      esac
    else
      ${ui.messages.info "Select update source or action:"}
      
      echo "1) Update Configuration (Remote Repository)"
      echo "2) Update Configuration (Local Directory)"
      echo "3) Update Channels (flake inputs)"
      
      source_choice=""
      while true; do
        printf "Select option (1-3): "
        # -r: no backslash escapes; empty/EOF → cancel
        if ! read -r source_choice; then
          ${ui.messages.info "Update cancelled"}
          exit 0
        fi
        # Trim whitespace
        source_choice="''${source_choice#"''${source_choice%%[![:space:]]*}"}"
        source_choice="''${source_choice%"''${source_choice##*[![:space:]]}"}"
        case "$source_choice" in
          1|2|3) break ;;
          "")
            ${ui.messages.warning "Empty input — please choose 1, 2, or 3"}
            ;;
          *)
            ${ui.messages.warning "Option '$source_choice' is not available — please choose 1, 2, or 3"}
            ;;
        esac
      done
    fi
    
    while true; do
      case $source_choice in
        1)
          # Remote update configuration
          REPO_URL="https://github.com/fr4iser90/NixOSControlCenter.git"
          TEMP_DIR="/tmp/nixos-update"
          
          ${ui.messages.info "Available branches:"}
          
          if [ -n "$AUTO_BRANCH" ]; then
            SELECTED_BRANCH="$AUTO_BRANCH"
          elif [ "$AUTO_CONFIRM" = "true" ]; then
            SELECTED_BRANCH="main"
          else
            echo "1) main"
            echo "2) develop"
            echo "3) experimental"
            echo "4) custom"

            while true; do
              printf "Select branch (1-4): "
              if ! read -r choice; then
                ${ui.messages.info "Update cancelled"}
                exit 0
              fi
              choice="''${choice#"''${choice%%[![:space:]]*}"}"
              choice="''${choice%"''${choice##*[![:space:]]}"}"
              case $choice in
                1)
                  SELECTED_BRANCH="main"
                  break
                  ;;
                2)
                  SELECTED_BRANCH="develop"
                  break
                  ;;
                3)
                  SELECTED_BRANCH="experimental"
                  break
                  ;;
                4)
                  printf "Enter custom branch name: "
                  read -r SELECTED_BRANCH
                  break
                  ;;
                "")
                  ${ui.messages.warning "Empty input — please choose 1-4"}
                  ;;
                *)
                  ${ui.messages.warning "Option '$choice' is not available — please choose 1-4"}
                  ;;
              esac
            done
          fi

          ${ui.tables.keyValue "Selected branch" "$SELECTED_BRANCH"}
          
          # Create temporary directory and clone repository
          ${ui.messages.loading "Cloning repository..."}
          rm -rf "$TEMP_DIR"
          mkdir -p "$TEMP_DIR"
          
          if ! git clone --depth 1 --branch "$SELECTED_BRANCH" "$REPO_URL" "$TEMP_DIR"; then
            ${ui.messages.error "Failed to clone repository!"}
            exit 1
          fi
          
          SOURCE_DIR="$TEMP_DIR/nixos"
          ${ui.badges.success "Source: remote — $SELECTED_BRANCH ($SOURCE_DIR)"}
          break
          ;;
        2)
          # Local update configuration
          _ncc_resolve_source_dir() {
            local cand="''${1:-}"
            [[ -z "$cand" ]] && return 1
            if [[ -f "$cand/flake.nix" && -d "$cand/core/management" ]]; then
              printf '%s\n' "$cand"
              return 0
            fi
            if [[ -f "$cand/nixos/flake.nix" && -d "$cand/nixos/core/management" ]]; then
              printf '%s\n' "$cand/nixos"
              return 0
            fi
            return 1
          }
          if [ -n "$SOURCE_DIR_OVERRIDE" ]; then
            SOURCE_DIR="$SOURCE_DIR_OVERRIDE"
          else
            _resolved=""
            if [ -n "$NCC_HOST_LOCAL_SOURCE_DIR" ]; then
              _resolved="$(_ncc_resolve_source_dir "$NCC_HOST_LOCAL_SOURCE_DIR")"
            fi
            if [ -n "$_resolved" ]; then
              SOURCE_DIR="$_resolved"
            else
              _resolved="$(_ncc_resolve_source_dir /etc/nixos)"
              if [ -n "$_resolved" ]; then
                SOURCE_DIR="$_resolved"
              else
                SOURCE_DIR=""
              fi
            fi
          fi

          if [ -z "$SOURCE_DIR" ] || [ ! -d "$SOURCE_DIR" ]; then
            if [ -n "$SOURCE_DIR_OVERRIDE" ] || [ "$AUTO_CONFIRM" = "true" ]; then
              ${ui.messages.error "Local source directory not found: $SOURCE_DIR"}
              exit 1
            fi
            ${ui.messages.warning "Default directory not found: $SOURCE_DIR"}
            ${ui.messages.info "Looking for NixOS flakes in common locations..."}
            
            while true; do
              echo ""
              echo "1) Select from detected NixOS flakes (fzf)"
              echo "2) Browse directories (fzf)"
              echo "3) Enter path manually"
              echo "4) Cancel"
              printf "Select option (1-4): "
              if ! read -r local_choice; then
                ${ui.messages.info "Update cancelled"}
                exit 0
              fi
              local_choice="''${local_choice#"''${local_choice%%[![:space:]]*}"}"
              local_choice="''${local_choice%"''${local_choice##*[![:space:]]}"}"
              
              case $local_choice in
                1)
                  # Auto-detect directories containing flake.nix
                  FLAKE_DIRS=$(find /home /opt /srv /mnt -maxdepth 6 -name "flake.nix" -type f 2>/dev/null | xargs -I{} dirname {} 2>/dev/null | sort -u)
                  
                  if [ -z "$FLAKE_DIRS" ]; then
                    ${ui.messages.error "No NixOS flakes found automatically"}
                    ${ui.messages.info "Try option 2 to browse or 3 for manual entry"}
                  else
                    SELECTED=$(echo "$FLAKE_DIRS" | fzf --height=50% --border --prompt="Select NixOS source > ")
                    if [ -n "$SELECTED" ] && [ -d "$SELECTED" ]; then
                      SOURCE_DIR="$SELECTED"
                      break
                    fi
                  fi
                  ;;
                2)
                  # Browse with fzf + tree preview
                  BROWSE_DIR=$(find /home /opt /srv /mnt -maxdepth 6 -type d 2>/dev/null | \
                    fzf --height=70% --border \
                    --header="Navigate to your NixOS source directory" \
                    --preview='tree -C -L 1 {}' \
                    --prompt="Directory > ")
                  
                  if [ -n "$BROWSE_DIR" ] && [ -d "$BROWSE_DIR" ]; then
                    SOURCE_DIR="$BROWSE_DIR"
                    break
                  else
                    ${ui.messages.error "No directory selected"}
                  fi
                  ;;
                3)
                  printf "Enter path to NixOS source directory: "
                  read -r raw_path
                  SOURCE_DIR=$(eval echo "$raw_path")
                  if [ -d "$SOURCE_DIR" ]; then
                    break
                  else
                    ${ui.messages.error "Directory not found: $SOURCE_DIR"}
                  fi
                  ;;
                4)
                  ${ui.messages.info "Update cancelled"}
                  exit 0
                  ;;
                "")
                  ${ui.messages.warning "Empty input — please choose 1-4"}
                  ;;
                *)
                  ${ui.messages.warning "Option '$local_choice' is not available — please choose 1-4"}
                  ;;
              esac
            done
          fi
          
          ${ui.badges.success "Source: local — $SOURCE_DIR"}
          break
          ;;
        3)
          # Execute the separate channel update script
          ${ui.badges.success "Source: channels"}
          ${ui.messages.info "Executing ncc-update-channels..."}
          # The ncc-update-channels script should handle its own sudo checks and messages
          if sudo ncc-update-channels; then
            ${ui.messages.success "Channel update process finished."}
          else
            ${ui.messages.error "Channel update process failed."}
          fi
          exit 0 # Exit after channel update is done
          ;;
        *)
          # Should not happen — source_choice already validated
          ${ui.messages.error "Unexpected source choice: $source_choice"}
          exit 1
          ;;
      esac
    done

    # Helper functions for selective module copying
    # Extract version from _module.metadata (SOURCE)
    get_source_version() {
      local module_path="$1"
      local default_file="$module_path/default.nix"
      if [ -f "$default_file" ]; then
        nix-instantiate --eval "$default_file" 2>/dev/null | jq -r '._module.metadata.version // "unknown"' 2>/dev/null || echo "unknown"
      else
        echo "unknown"
      fi
    }
    
    # Extract version from _module.metadata (TARGET - deployed system)
    # Version comes from deployed code, not config files
    get_target_version() {
      local module_path="$1"
      local default_file="$module_path/default.nix"
      if [ -f "$default_file" ]; then
        nix-instantiate --eval "$default_file" 2>/dev/null | jq -r '._module.metadata.version // "unknown"' 2>/dev/null || echo "unknown"
      else
        echo "unknown"
      fi
    }
    
    # Check if config file exists (now directly in module directory)
    check_user_config_exists() {
      local target_module="$1"
      local module_name="$2"

      # Standard pattern: check for config.nix in module subdirectory
      if [ -f "$target_module/$module_name/config.nix" ]; then
        echo "config.nix"
        return 0
      fi
      return 1
    }
    
    # Mirror module code from source. --delete drops files removed in source;
    # without it, stale paths under /etc/nixos break Nix eval after renames/removals.
    # SYNC_CHANGED counts content only (new file / size / checksum) — not owner/perm/time-only.
    update_module_code() {
      local source_module="$1"
      local target_module="$2"
      local rsync_out rsync_rc=0
      local n_up=0 n_del=0
      local _counts

      # Create target_module if it doesn't exist
      mkdir -p "$target_module"

      set +e
      rsync_out=$(rsync -ai --delete "$source_module/" "$target_module/" 2>&1)
      rsync_rc=$?
      set -e

      if [ "$rsync_rc" -ne 0 ]; then
        # Fallback: recursively copy (no orphan cleanup on failure)
        cp -r "$source_module"/* "$target_module/" 2>/dev/null || true
        if [ "$VERBOSE" = "true" ]; then
          _rsync_fail_mod=$(basename "$source_module")
          ${ui.messages.warning "rsync failed for $_rsync_fail_mod — used cp fallback"}
        fi
        return 0
      fi

      if [ "$VERBOSE" = "true" ] && [ -n "$rsync_out" ]; then
        echo "$rsync_out"
      fi

      # Itemize: >f + 9 attrs (cstpoguax). Content = new (+++) or checksum/size (c/s).
      # Ignore permission/owner/time-only noise (common git → /etc/nixos as root).
      _counts=$(printf '%s\n' "$rsync_out" | ${pkgs.gawk}/bin/awk '
        /^\*deleting/ { d++; next }
        /^>f/ {
          a = substr($0, 3, 9)
          if (a ~ /^\+{9}$/ || a ~ /[cs]/) u++
        }
        END { printf "%d %d", u+0, d+0 }
      ')
      # $VAR — bash expands at runtime (Nix must not eat this)
      n_up=''${_counts%% *}
      n_del=''${_counts##* }
      SYNC_CHANGED=$((SYNC_CHANGED + n_up))
      SYNC_REMOVED=$((SYNC_REMOVED + n_del))
    }
    
    # Handle versioned module (Stage 1+)
    handle_versioned_module() {
      local source_module="$1"
      local target_module="$2"
      local module_name="$3"
      local item_type="$4"  # "core" or "modules"
      
      # In v1-Architektur liegt die Modul-Konfiguration in systemConfig/,
      # NICHT im Modul-Verzeichnis (dort liegt nur die Modul-Definition config.nix)
      SYSTEM_CONFIG_FILE="$NIXOS_DIR/systemConfig/$item_type/$module_name/config.nix"
      
      if [ -f "$SYSTEM_CONFIG_FILE" ]; then
        # Config in systemConfig/ existiert → normaler Update-Prozess
        # Config bleibt erhalten, nur Modul-Code wird ggf. aktualisiert
        
        SOURCE_VERSION=$(get_source_version "$source_module")
        CONFIG_FILE="$target_module/$module_name/config.nix"
        
        if [ -f "$CONFIG_FILE" ]; then
          TARGET_VERSION=$(get_target_version "$target_module" "$module_name")
          
          if [ "$SOURCE_VERSION" != "$TARGET_VERSION" ] || [ "$FORCE_MIGRATION" = "true" ]; then
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.info "Module $module_name: Migration needed (v$TARGET_VERSION → v$SOURCE_VERSION)"}
            fi
            update_module_code "$source_module" "$target_module"
          elif [ "$FORCE_UPDATE" = "true" ]; then
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.info "Module $module_name: Force update requested (v$SOURCE_VERSION), updating code"}
            fi
            update_module_code "$source_module" "$target_module"
          else
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.info "Module $module_name: Syncing code (v$SOURCE_VERSION)"}
            fi
            update_module_code "$source_module" "$target_module"
          fi
        else
          # Modul-Verzeichnis hat kein config.nix → mirror from source
          if [ "$VERBOSE" = "true" ]; then
            ${ui.messages.info "Module $module_name: No module config file found, syncing from source"}
          fi
          update_module_code "$source_module" "$target_module"
        fi
      else
        # KEINE Config in systemConfig/ → Stage 0 → 1 Migration von system-config.nix
        # Dies passiert wenn der User noch im alten Format (v0) in system-config.nix definiert ist
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Module $module_name: No systemConfig found, running Stage 0 → 1 migration"}
        fi
        migrate_stage0_to_stage1 "$source_module" "$target_module" "$module_name" "$item_type"
      fi
     }
     
     # Extract module config from system-config.nix (for Stage 0 → 1 migration)
    extract_module_config() {
      local system_config_file="$1"
      local module_name="$2"
      
      # Load system-config.nix as JSON
      if ! command -v nix-instantiate >/dev/null 2>&1 && ! command -v nix >/dev/null 2>&1; then
        ${ui.messages.error "nix-instantiate or nix required for Stage 0 → 1 migration"}
        return 1
      fi
      
      # Try with nix-instantiate (older Nix versions)
      if command -v nix-instantiate >/dev/null 2>&1; then
        OLD_CONFIG_JSON=$(nix-instantiate --eval --strict --json -E "import $system_config_file" 2>/dev/null || echo "{}")
      elif command -v nix >/dev/null 2>&1; then
        OLD_CONFIG_JSON=$(nix eval --json --file "$system_config_file" 2>/dev/null || echo "{}")
      else
        OLD_CONFIG_JSON="{}"
      fi
      
      if [ "$OLD_CONFIG_JSON" = "{}" ] || [ -z "$OLD_CONFIG_JSON" ]; then
        # No config found → return empty
        echo "{}"
        return 0
      fi
      
      # Extract module config with jq (if available)
      # NOTE: Manche Module haben Plural-Namen in der Config (z.B. "users" statt "user")
      # Daher versuchen wir sowohl Singular als auch Plural (module_name + "s")
      if command -v jq >/dev/null 2>&1; then
        MODULE_CONFIG=$(echo "$OLD_CONFIG_JSON" | jq -c ".''${module_name} // .''${module_name}s // {}" 2>/dev/null || echo "{}")
        echo "$MODULE_CONFIG"
      else
        # Fallback: Try with grep (not ideal, but works for simple cases)
        # jq is required for complex configs
        ${ui.messages.warning "jq not available, using fallback extraction (may be incomplete)"}
        echo "{}"
      fi
    }
    
    # Migrate module from Stage 0 → Stage 1
    migrate_stage0_to_stage1() {
      local source_module="$1"
      local target_module="$2"
      local module_name="$3"
      local item_type="$4"  # "core" or "modules"

      local system_config_file="$NIXOS_DIR/system-config.nix"
      
      # v1 already active → just copy module code, skip migration noise
      if [ ! -f "$system_config_file" ]; then
        update_module_code "$source_module" "$target_module"
        return 0
      fi
      
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.loading "Migrating module $module_name from Stage 0 → 1..."}
      fi
      
      # 2. Extract module config from system-config.nix
      MODULE_CONFIG_JSON=$(extract_module_config "$system_config_file" "$module_name")
      
      # 3. Create target_module if it doesn't exist
      mkdir -p "$target_module"
      
      # 4. Copy module code (including options.nix)
      update_module_code "$source_module" "$target_module"
      
      # 5. Create config file in systemConfig/ (v1-Architektur)
      # Configs liegen in systemConfig/$item_type/$module_name/config.nix,
      # NICHT im Modul-Verzeichnis (dort liegt nur der Modul-Code)
      SYSTEM_CONFIG_DIR="$NIXOS_DIR/systemConfig/$item_type/$module_name"
      mkdir -p "$SYSTEM_CONFIG_DIR"
      
      if command -v nix-instantiate >/dev/null 2>&1; then
        # Try to extract config directly as Nix attrset
        MODULE_CONFIG_NIX=$(nix-instantiate --eval --strict -E "
          let config = import $system_config_file;
              result = if config ? ''${module_name} then config.''${module_name}
                      else if config ? ''${module_name}s then config.''${module_name}s
                      else {};
          in builtins.toJSON result
        " 2>/dev/null || echo "{}")
        
        # Convert JSON back to Nix (simple approach: use builtins.fromJSON in Nix)
        # Create temporary Nix file for conversion
        TEMP_NIX=$(mktemp)
        cat > "$TEMP_NIX" <<'TEMPEOF'
{ moduleConfigJson, moduleName, moduleVersion }:
let
  config = builtins.fromJSON moduleConfigJson;
in
  if config == {} then
    "{}"
  else
    # Config wird FLAT geschrieben (ohne moduleName-Wrapper).
    # Der Config-Loader mapped via File-Path (systemConfig/.../config.nix → richtiger Scope).
    builtins.toJSON (config // (if moduleVersion != "unknown" then { _version = moduleVersion; } else {}))
TEMPEOF
        
        SOURCE_VERSION=$(get_source_version "$source_module")
        FINAL_CONFIG_JSON=$(nix-instantiate --eval --strict --json "$TEMP_NIX" \
          --argstr moduleConfigJson "$MODULE_CONFIG_JSON" \
          --argstr moduleName "$module_name" \
          --argstr moduleVersion "$SOURCE_VERSION" 2>/dev/null || echo "{}")
        rm -f "$TEMP_NIX"
        
        # Convert JSON to Nix format (simple: use jq for formatting)
        if command -v jq >/dev/null 2>&1 && [ "$FINAL_CONFIG_JSON" != "{}" ]; then
          # jq can convert JSON to Nix-like format (not perfect, but works)
          CONFIG_NIX=$(echo "$FINAL_CONFIG_JSON" | jq -r '
            def to_nix(v):
              if v == null then "null"
              elif (v | type) == "boolean" then (if v then "true" else "false" end)
              elif (v | type) == "number" then (v | tostring)
              elif (v | type) == "string" then ("\"" + v + "\"")
              elif (v | type) == "array" then ("[ " + (v | map(to_nix) | join(", ")) + " ]")
              elif (v | type) == "object" then
                ("{ " + (v | to_entries | map(.key + " = " + to_nix(.value)) | join("; ")) + "; }")
              else "null" end;
            to_entries | map(.key + " = " + to_nix(.value)) | join("; ")
          ' 2>/dev/null || echo "")
          
          if [ -n "$CONFIG_NIX" ]; then
            cat > "$SYSTEM_CONFIG_DIR/config.nix" <<EOF
{
  $CONFIG_NIX
}
EOF
            ${ui.messages.success "Created config.nix from system-config.nix"}
          else
            ${ui.messages.warning "Could not convert JSON to Nix format"}
            touch "$SYSTEM_CONFIG_DIR/config.nix"
          fi
        else
          # Fallback: Create empty config (will be filled by activationScripts)
          ${ui.messages.warning "jq not available or config empty, creating empty config"}
          ${ui.messages.info "Config will be filled with defaults by activationScripts"}
          touch "$SYSTEM_CONFIG_DIR/config.nix"
        fi
      else
        # nix-instantiate not available → create empty config
        ${ui.messages.warning "nix-instantiate not available, cannot extract config"}
        ${ui.messages.info "Creating empty config (will be filled with defaults by activationScripts)"}
        touch "$SYSTEM_CONFIG_DIR/config.nix"
      fi
      
      ${ui.messages.success "Module $module_name migrated from Stage 0 → 1"}
    }
    
    # Handle non-versioned module (Stage 0)
    handle_stage0_module() {
      local source_module="$1"
      local target_module="$2"
      local module_name="$3"
      local item_type="$4"  # "core" or "modules"
      
      if [ -d "$target_module" ]; then
        # Module exists in TARGET → Stage 0 → 1 migration
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Module $module_name: Stage 0 → 1 migration needed"}
        fi
        migrate_stage0_to_stage1 "$source_module" "$target_module" "$module_name" "$item_type"
      else
        # New module → copy completely
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Module $module_name: New module, copying completely"}
        fi
        cp -r "$source_module" "$target_module" 2>/dev/null || true
        _new_n=$(find "$target_module" -type f 2>/dev/null | wc -l | tr -d ' ')
        SYNC_CHANGED=$((SYNC_CHANGED + ''${_new_n:-0}))
      fi
    }
    
    # Remove leaf modules gone from SOURCE (always). Nested under categories
    # are not covered by top-level rsync without --delete, so stale trees
    # keep evaluating and break rebuilds after renames/removals.
    cleanup_stale_leaf_modules() {
      local item_type="$1"  # "core" or "modules"
      local base="$NIXOS_DIR/$item_type"
      local removed_count=0

      if [ ! -d "$base" ]; then
        return 0
      fi

      # Leaf module = directory containing options.nix (and usually default.nix)
      while IFS= read -r -d $'\0' options_file; do
        [ -n "$options_file" ] || continue
        local target_module
        target_module=$(dirname "$options_file")
        local rel="''${target_module#$base/}"
        # Skip if path math failed
        if [ "$rel" = "$target_module" ]; then
          continue
        fi
        local source_module="$SOURCE_DIR/$item_type/$rel"
        if [ ! -f "$source_module/options.nix" ]; then
          ${ui.messages.warning "Removing stale module: $item_type/$rel (gone from source)"}
          rm -rf "$target_module"
          removed_count=$((removed_count + 1))
        fi
      done < <(find "$base" -type f -name options.nix -print0 2>/dev/null)

      if [ "$removed_count" -gt 0 ]; then
        SYNC_REMOVED=$((SYNC_REMOVED + removed_count))
        ${ui.messages.success "Removed $removed_count stale module(s) from $item_type/"}
      elif [ "$VERBOSE" = "true" ]; then
        ${ui.messages.info "No stale leaf modules in $item_type/"}
      fi
    }

    # Cleanup top-level category dirs that no longer exist in SOURCE (--cleanup only)
    cleanup_removed_modules() {
      local item_type="$1"  # "core" or "modules"
      
      if [ "$CLEANUP" != "true" ]; then
        return 0  # Skip aggressive top-level cleanup if flag not set
      fi
      
      ${ui.messages.loading "Cleaning up removed top-level dirs in $item_type/..."}
      
      local removed_count=0
      
      # For each module in TARGET
      for target_module in "$NIXOS_DIR/$item_type"/*; do
        if [ ! -d "$target_module" ]; then
          continue
        fi
        
        MODULE_NAME=$(basename "$target_module")
        SOURCE_MODULE="$SOURCE_DIR/$item_type/$MODULE_NAME"
        
        # Check if module exists in SOURCE
        if [ ! -d "$SOURCE_MODULE" ]; then
          # Module doesn't exist in SOURCE → remove it
          if [ "$VERBOSE" = "true" ]; then
            ${ui.messages.warning "Removing module: $item_type/$MODULE_NAME (no longer exists in source)"}
          fi
          rm -rf "$target_module"
          removed_count=$((removed_count + 1))
        fi
      done
      
      if [ $removed_count -gt 0 ]; then
        ${ui.messages.success "Cleaned up $removed_count removed module(s) from $item_type/"}
      elif [ "$VERBOSE" = "true" ]; then
        ${ui.messages.info "No modules to clean up in $item_type/"}
      fi
    }

    # Directories and files to copy
    COPY_ITEMS=(
        "core"            # Base system configuration
        "custom"          # User-defined modules
        "modules"        # Optional modules
        "packages"        # Packages directory
        "flake.nix"       # Flake configuration
    )

    # --- Flake extras preview / merge (end-user friendly) ---
    # Writes a readable preview under /tmp, lists extras, optional confirm.
    # Used by --dry-run (exit after) and by real update (confirm then apply).
    ncc_flake_extras_prepare() {
      FLAKE_COPY_SRC="$SOURCE_DIR/flake.nix"
      FLAKE_MERGED_TMP=""
      FLAKE_PREVIEW_PATH="/tmp/ncc-flake-update-preview.nix"
      if [ ! -f "$SOURCE_DIR/flake.nix" ]; then
        ${ui.messages.error "Incoming flake missing: $SOURCE_DIR/flake.nix"}
        return 1
      fi
      if [ ! -e "$NIXOS_DIR/flake.nix" ]; then
        ${ui.messages.info "No existing system flake to compare — using the new one as-is"}
        return 0
      fi
      if [ ! -r "$NIXOS_DIR/flake.nix" ]; then
        ${ui.messages.error "Live flake exists but is not readable: $NIXOS_DIR/flake.nix"}
        ${ui.messages.info "Next: fix /etc/nixos permissions so dry-run can read it"}
        return 1
      fi
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.loading "Checking whether this machine has extra flake inputs…"}
      fi
      set +e
      EXTRAS_JSON=$(${flakeExtrasCheck}/bin/ncc-check-flake-extras --live "$NIXOS_DIR/flake.nix" --incoming "$SOURCE_DIR/flake.nix" --json 2>/dev/null)
      FLAKE_EXTRAS_RC=$?
      set -e
      if [ "''${FLAKE_EXTRAS_RC:-0}" -eq 0 ]; then
        ${ui.badges.success "Flake extras"}
        return 0
      fi
      if [ "''${FLAKE_EXTRAS_RC:-0}" -ne 2 ]; then
        ${ui.badges.error "Flake extras"}
        [ "$VERBOSE" = "true" ] && ${ui.messages.info "check rc=$FLAKE_EXTRAS_RC"}
        return 1
      fi
      EXTRAS_LIST=$(echo "$EXTRAS_JSON" | ${pkgs.jq}/bin/jq -r '.hostOnlyExtras // [] | join(", ")' 2>/dev/null || echo "unknown")
      ${ui.badges.info "Flake extras — will keep and merge"}
      echo "$EXTRAS_JSON" | ${pkgs.jq}/bin/jq -r '.hostOnlyExtras[]?' 2>/dev/null | while read -r x; do
        [ -n "$x" ] && echo "    • $x"
      done
      if [ "$ALLOW_FLAKE_EXTRAS" = "true" ]; then
        ${ui.messages.warning "Dropping those extras (--drop-flake-extras)"}
        FLAKE_COPY_SRC="$SOURCE_DIR/flake.nix"
        return 0
      fi
      ${ui.messages.loading "Preparing merged update preview…"}
      if ! ${flakeExtrasMerge}/bin/ncc-merge-flake-extras \
          --live "$NIXOS_DIR/flake.nix" \
          --incoming "$SOURCE_DIR/flake.nix" \
          --out "$FLAKE_PREVIEW_PATH"; then
        ${ui.messages.error "Could not build the merged preview"}
        # Chicken-egg / broken live extras (aliases, stray names like `ncc`):
        # never block `ncc system-update --local` — continue with stock NCC flake.
        _alias_only=true
        while read -r _x; do
          [ -z "$_x" ] && continue
          case "$_x" in
            nixpkgs|home-manager) ;;
            *) _alias_only=false; break ;;
          esac
        done < <(echo "$EXTRAS_JSON" | ${pkgs.jq}/bin/jq -r '.hostOnlyExtras[]?' 2>/dev/null)
        if [ "$_alias_only" = "true" ] && [ -n "$EXTRAS_LIST" ] && [ "$EXTRAS_LIST" != "unknown" ]; then
          ${ui.messages.warning "Only nixpkgs/home-manager aliases — using stock NCC flake"}
        else
          ${ui.messages.warning "Unmergeable host flake extras ($EXTRAS_LIST) — using stock NCC flake"}
        fi
        FLAKE_COPY_SRC="$SOURCE_DIR/flake.nix"
        return 0
      fi
      FLAKE_MERGED_TMP="$FLAKE_PREVIEW_PATH"
      FLAKE_COPY_SRC="$FLAKE_PREVIEW_PATH"
      ${ui.messages.success "Preview ready — extras will be kept"}
      if [ "$VERBOSE" = "true" ]; then
        ${ui.tables.keyValue "Extras" "$EXTRAS_LIST"}
        ${ui.tables.keyValue "Preview" "$FLAKE_PREVIEW_PATH"}
        echo "  less $FLAKE_PREVIEW_PATH"
        echo "  diff -u $SOURCE_DIR/flake.nix $FLAKE_PREVIEW_PATH | less"
      else
        ${ui.messages.info "Preview: $FLAKE_PREVIEW_PATH  (add --verbose for diff hints)"}
      fi
      if [ "$DRY_RUN" = "true" ]; then
        return 0
      fi
      if [ "$AUTO_CONFIRM" = "true" ]; then
        ${ui.messages.info "Continuing update…"}
        return 0
      fi
      while true; do
        printf "Continue update? [Y/n]: "
        read -r _fe_ans || _fe_ans=n
        case "''${_fe_ans:-Y}" in
          y|Y|yes|YES|"") return 0 ;;
          n|N|no|NO)
            ${ui.messages.info "Cancelled — nothing was changed"}
            exit 0
            ;;
          *) echo "Please answer Y or n" ;;
        esac
      done
    }

    if [ "$DRY_RUN" = "true" ]; then
      # Header + dry banner already printed at start — do not repeat
      if [ "$VERBOSE" = "true" ]; then
        ${ui.tables.keyValue "Source" "$SOURCE_DIR"}
        ${ui.tables.keyValue "Target" "$NIXOS_DIR"}
      fi
      if ! ncc_flake_extras_prepare; then
        ${ui.messages.error "Dry-run failed at flake extras"}
        ${ui.messages.info "Next: fix the issue above, or retry with --drop-flake-extras after reviewing"}
        exit 1
      fi
      ${ui.messages.success "Dry-run OK — safe to run the real update when ready"}
      ${ui.messages.info "Next: sudo ncc system update --local --source-dir \"$SOURCE_DIR\""}
      exit 0
    fi

    # Preview + confirm extras merge BEFORE backup/writes
    if ! ncc_flake_extras_prepare; then
      ${ui.messages.error "Flake extras step failed — nothing written under $NIXOS_DIR"}
      exit 1
    fi
    
    # Create backup directory and perform backup
    BACKUP_DIR="$BACKUP_ROOT/$(date +%Y-%m-%d_%H-%M-%S)"
    if [ "$VERBOSE" = "true" ]; then
      ${ui.messages.loading "Creating a safety backup…"}
      ${ui.messages.info "Backup path: $BACKUP_DIR"}
    fi
    
    # Prepare backup directory
    mkdir -p "$BACKUP_ROOT"
    
    # Clean up old backups (keep the last 5)
    cleanup_old_backups() {
      local keep=5
      [ "$VERBOSE" = "true" ] && ${ui.messages.loading "Cleaning up old backups (keeping last $keep)..."}
      ls -dt "$BACKUP_ROOT"/* | tail -n +$((keep + 1)) | xargs -r rm -rf
    }
    
    # Perform backup
    if cp -r "$NIXOS_DIR" "$BACKUP_DIR"; then
      ${ui.badges.success "Backup"}
      cleanup_old_backups
    else
      ${ui.badges.error "Backup"}
      exit 1
    fi
    
    # Update files
    SYNC_CHANGED=0
    SYNC_REMOVED=0
    if [ "$VERBOSE" = "true" ]; then
      ${ui.messages.loading "Updating system files…"}
    fi
    
    # Copy defined directories and files
    # IMPORTANT: systemConfig/ and custom/ are NEVER overwritten - user-specific
    for item in "''${COPY_ITEMS[@]}"; do
      if [ -e "$SOURCE_DIR/$item" ] || { [ "$item" = "flake.nix" ] && [ -n "''${FLAKE_COPY_SRC:-}" ] && [ -f "$FLAKE_COPY_SRC" ]; }; then
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.loading "Copying $item..."}
        fi
        # Use cp with --update to only copy new files (no overwrite)
        # But for directories we need to be more careful
        if [ -d "$SOURCE_DIR/$item" ]; then
          # For directories: Only copy if target doesn't exist, or only new files
          if [ "$item" = "custom" ]; then
            # custom/ is NEVER overwritten (user-specific)
            if [ ! -d "$NIXOS_DIR/$item" ]; then
              if [ "$VERBOSE" = "true" ]; then
                ${ui.messages.loading "Copying $item... ($item/ does not exist)"}
              fi
              sudo cp -r "$SOURCE_DIR/$item" "$NIXOS_DIR/"
              _new_n=$(find "$NIXOS_DIR/$item" -type f 2>/dev/null | wc -l | tr -d ' ')
              SYNC_CHANGED=$((SYNC_CHANGED + ''${_new_n:-0}))
            else
              if [ "$VERBOSE" = "true" ]; then
                ${ui.messages.info "$item exists, skipping (preserving existing $item)..."}
              fi
            fi
          elif [ "$item" = "core" ] || [ "$item" = "modules" ]; then
            # CRITICAL: Selective copying module-by-module (NEVER rm -rf!)
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.loading "Updating $item/ modules (preserving systemConfig)..."}
            fi
            
            # Create target_dir if it doesn't exist
            mkdir -p "$NIXOS_DIR/$item"
            
            # For each module in SOURCE
            for source_module in "$SOURCE_DIR/$item"/*; do
              if [ ! -d "$source_module" ]; then
                continue
              fi
              
              MODULE_NAME=$(basename "$source_module")
              TARGET_MODULE="$NIXOS_DIR/$item/$MODULE_NAME"
              
              # Check if module is versioned (has options.nix in SOURCE)
              if [ -f "$source_module/options.nix" ]; then
                # Module has version (Stage 1+)
                handle_versioned_module "$source_module" "$TARGET_MODULE" "$MODULE_NAME" "$item"
              else
                # Module has no version (Stage 0)
                handle_stage0_module "$source_module" "$TARGET_MODULE" "$MODULE_NAME" "$item"
              fi
            done
            
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.success "$item/ updated (systemConfig preserved)"}
            fi
            
            # Always drop leaf modules missing from source (renames/removals)
            cleanup_stale_leaf_modules "$item"
            # Aggressive: also drop top-level category dirs (only if --cleanup)
            cleanup_removed_modules "$item"
          elif [ "$item" = "packages" ]; then
            # CRITICAL: packages/ is a single module - use SAME GENERIC LOGIC as core/modules
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.loading "Updating packages/ (preserving systemConfig)..."}
            fi
            
            # Create target_dir if it doesn't exist
            mkdir -p "$NIXOS_DIR/$item"
            
            # Treat packages as a versioned module (has options.nix) - use handle_versioned_module
            SOURCE_MODULE="$SOURCE_DIR/$item"
            TARGET_MODULE="$NIXOS_DIR/$item"
            MODULE_NAME="packages"
            
            # Check if module is versioned (has options.nix in SOURCE)
            if [ -f "$SOURCE_MODULE/options.nix" ]; then
              # Module has version (Stage 1+) - use handle_versioned_module
              handle_versioned_module "$SOURCE_MODULE" "$TARGET_MODULE" "$MODULE_NAME" "$item"
            else
              # Module has no version (Stage 0) - use handle_stage0_module
              handle_stage0_module "$SOURCE_MODULE" "$TARGET_MODULE" "$MODULE_NAME" "$item"
            fi
            
            if [ "$VERBOSE" = "true" ]; then
              ${ui.messages.success "packages/ updated (systemConfig preserved)"}
            fi
          else
            # Other directories: recursive copy of new files only
            sudo cp -rn "$SOURCE_DIR/$item/." "$NIXOS_DIR/$item/" 2>/dev/null || sudo cp -r "$SOURCE_DIR/$item" "$NIXOS_DIR/"
          fi
        else
          # Files: copy if missing or always update flake.nix
          if [ "$item" = "flake.nix" ]; then
            if [ -f "$NIXOS_DIR/flake.nix" ] && cmp -s "$FLAKE_COPY_SRC" "$NIXOS_DIR/flake.nix"; then
              :
            else
              sudo cp "$FLAKE_COPY_SRC" "$NIXOS_DIR/flake.nix"
              SYNC_CHANGED=$((SYNC_CHANGED + 1))
            fi
          elif [ ! -e "$NIXOS_DIR/$item" ]; then
            sudo cp "$SOURCE_DIR/$item" "$NIXOS_DIR/$item"
            SYNC_CHANGED=$((SYNC_CHANGED + 1))
          fi
        fi
      fi
    done
    # Keep preview at stable path for the user; only remove if it was a random mktemp (legacy)
    if [ -n "''${FLAKE_MERGED_TMP:-}" ] && [ "$FLAKE_MERGED_TMP" != "$FLAKE_PREVIEW_PATH" ]; then
      rm -f "$FLAKE_MERGED_TMP"
    fi
     
      # Template sync / per-user leaf migration — SPLIT only (via facade layout).
      # Monolith SSOT is $MONOLITH_FILE; scrub leftover split leaves instead of recreating them.
      if [ "$(ncc_detect_layout)" = "monolith" ]; then
        SCRUBBED=$(ncc_scrub_split_leaves_if_monolith || true)
        if [ -n "''${SCRUBBED:-}" ]; then
          ${ui.messages.info "Monolith: scrubbed hybrid systemConfig/ ($SCRUBBED)"}
        elif [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Monolith layout: SSOT is $MONOLITH_FILE only (no systemConfig/ tree)"}
        fi
      else
      if [ "$VERBOSE" = "true" ]; then
        echo "=== Syncing config templates ==="
      fi
      SYNCED=0
      while IFS= read -r -d $'\0' tmpl_file; do
        rel_path="''${tmpl_file#$SOURCE_DIR/}"
        
        if [[ "$rel_path" == core/base/user/* ]]; then
          target_config="$NIXOS_DIR/systemConfig/$rel_path"
          target_config="''${target_config/template-config.nix/config.nix}"
          
          if [ -f "$target_config" ]; then
            continue
          fi
          
          if [ -f "$NIXOS_DIR/system-config.nix" ] && command -v nix-instantiate >/dev/null 2>&1; then
            if [ "$VERBOSE" = "true" ]; then
              echo "  [MIGRATING] $rel_path - extracting users from system-config.nix..."
            fi
            
            target_dir=$(dirname "$target_config")
            TMP_EXTRACT=$(mktemp)
            cat > "$TMP_EXTRACT" << 'NIXEOF'
{ configFile }:
let
  cfg = import configFile;
  data = if builtins.hasAttr "users" cfg then cfg.users
         else if builtins.hasAttr "user" cfg then cfg.user
         else {};
  toNix = v:
    if builtins.isBool v then if v then "true" else "false"
    else if builtins.isInt v then toString v
    else if builtins.isFloat v then toString v
    else if builtins.isString v then "\"" + v + "\""
    else if builtins.isList v then "[ " + builtins.concatStringsSep " " (map toNix v) + " ]"
    else if builtins.isAttrs v then
      "{ " + builtins.concatStringsSep "; " (builtins.mapAttrsToList (n: val: n + " = " + toNix val + ";") v) + " }"
    else "null";
in
  "{\n" + builtins.concatStringsSep ";\n" (builtins.mapAttrsToList (n: val: "  " + n + " = " + toNix val + ";") data) + "\n}\n"
NIXEOF
            
            USER_CONFIG_NIX=""
            EVAL_ERR=$(mktemp)
            if USER_CONFIG_RAW=$(nix-instantiate --eval --strict \
                                    --argstr configFile "$NIXOS_DIR/system-config.nix" \
                                    "$TMP_EXTRACT" 2>"$EVAL_ERR"); then
              if [ -n "$USER_CONFIG_RAW" ]; then
                USER_CONFIG_RAW=''${USER_CONFIG_RAW#\"}
                USER_CONFIG_RAW=''${USER_CONFIG_RAW%\"}
                USER_CONFIG_RAW=''${USER_CONFIG_RAW//\\\"/\"}
                USER_CONFIG_RAW=''${USER_CONFIG_RAW//\\n/$'\n'}
                USER_CONFIG_RAW=''${USER_CONFIG_RAW//\\t/$'\t'}
                USER_CONFIG_NIX="$USER_CONFIG_RAW"
              fi
            else
              ${ui.messages.warning "Template sync: failed to extract users from system-config.nix"}
              if [ -s "$EVAL_ERR" ]; then
                sed 's/^/    /' "$EVAL_ERR" >&2
              fi
            fi
            rm -f "$TMP_EXTRACT" "$EVAL_ERR"
            
            if [ -n "$USER_CONFIG_NIX" ] && [ "$USER_CONFIG_NIX" != "{}" ] && [ "$USER_CONFIG_NIX" != "{}\n" ]; then
              mkdir -p "$target_dir"
              printf '%s\n' "$USER_CONFIG_NIX" > "$target_config"
              SYNCED=$((SYNCED + 1))
              if [ "$VERBOSE" = "true" ]; then
                echo "  [CREATED] $(basename $target_config) in systemConfig/core/base/user/"
              fi
            fi
          fi
          continue
        fi
        
        target_config="$NIXOS_DIR/systemConfig/$rel_path"
        target_config="''${target_config/template-config.nix/config.nix}"
        target_dir=$(dirname "$target_config")
        if [ ! -f "$target_config" ]; then
          mkdir -p "$target_dir"
          cp "$tmpl_file" "$target_config"
          SYNCED=$((SYNCED + 1))
          if [ "$VERBOSE" = "true" ]; then
            echo "  [COPIED] $rel_path"
          fi
        fi
      done < <(find "$SOURCE_DIR/core" "$SOURCE_DIR/modules" -name "template-config.nix" -print0 2>/dev/null)
      if [ "$SYNCED" -gt 0 ]; then
        echo "  Synced $SYNCED config(s) from templates"
      elif [ "$VERBOSE" = "true" ]; then
        echo "  No template sync needed"
      fi
      
      # === Per-User Config Migration (split only) ===
      # Creates users/<name>/config.nix from central core/base/user/config.nix
      # Per-user config contains ONLY overrides (packages, home-manager, system)
      # User definition (role, shell, autoLogin) stays in core/base/user/config.nix
      PER_USER_MIGRATED=0
      USER_CONFIG_NIX="''${NIXOS_DIR}/systemConfig/core/base/user/config.nix"

      if [ ! -f "$USER_CONFIG_NIX" ]; then
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Per-user config migration: $USER_CONFIG_NIX not found, skipping"}
        fi
      elif ! command -v nix-instantiate >/dev/null 2>&1; then
        ${ui.messages.warning "Per-user config migration: nix-instantiate not available, skipping"}
      else
        TMP_PER_USER=$(mktemp --suffix=.nix)
        cat > "$TMP_PER_USER" << 'NIXEOF'
{ configFile }:
let
  cfg = import configFile;
in
  builtins.filter (n: builtins.isAttrs (cfg.''${n})) (builtins.attrNames cfg)
NIXEOF

        USER_JSON=""
        EVAL_ERR=$(mktemp)
        if USER_JSON=$(nix-instantiate --eval --strict --json \
                        --argstr configFile "$USER_CONFIG_NIX" \
                        "$TMP_PER_USER" 2>"$EVAL_ERR"); then
          : # success
        else
          USER_JSON=""
          ${ui.messages.warning "Per-user config migration: failed to evaluate user list"}
          if [ -s "$EVAL_ERR" ]; then
            sed 's/^/    /' "$EVAL_ERR" >&2
          fi
        fi
        rm -f "$TMP_PER_USER" "$EVAL_ERR"

        if [ -z "$USER_JSON" ] || [ "$USER_JSON" = "null" ] || [ "$USER_JSON" = "[]" ]; then
          if [ "$VERBOSE" = "true" ]; then
            ${ui.messages.info "Per-user config migration: no users found in core/base/user/config.nix"}
          fi
        else
          USERNAMES=$(echo "$USER_JSON" | jq -r '.[]' 2>/dev/null)
          if [ -z "$USERNAMES" ]; then
            ${ui.messages.warning "Per-user config migration: could not parse user list (jq failed)"}
            echo "    raw: $USER_JSON" >&2
          fi
          for USERNAME in $USERNAMES; do
            USER_PER_CONFIG="''${NIXOS_DIR}/systemConfig/users/''${USERNAME}/config.nix"

            if [ -f "$USER_PER_CONFIG" ]; then
              if [ "$VERBOSE" = "true" ]; then
                echo "  [SKIP] Per-user config exists: $USERNAME"
              fi
              continue
            fi

            mkdir -p "''${NIXOS_DIR}/systemConfig/users/''${USERNAME}"

            cat > "$USER_PER_CONFIG" << EOF
# Per-User Config for: $USERNAME
# Generated by system-update migration
# User definition (role, shell) stays in core/base/user/config.nix
# This file is for package/override customizations only.

{
  # === User Packages (per-user, not global) ===
  # userPackages = [ "vscode" "firefox" ];

  # === System Packages (per-user) ===
  # environment.systemPackages = [ "git" ];

  # === Home Manager ===
  # programs.git = {
  #   userName = "$USERNAME";
  #   userEmail = "";
  # };

  # === System Overrides ===
  # services.openssh.enable = true;
  # networking.firewall.allowedTCPPorts = [ 22 ];
}
EOF
            PER_USER_MIGRATED=$((PER_USER_MIGRATED + 1))
            echo "  [CREATED] Per-user config: $USERNAME"
          done
        fi
      fi

      if [ "$PER_USER_MIGRATED" -gt 0 ]; then
        echo "  Migrated $PER_USER_MIGRATED user(s) to per-user configs"
      fi
      
      # Fix placeholder hostname in synced configs
      ADJUSTED=0
      if [ -d "$NIXOS_DIR/systemConfig" ]; then
        for cf in $(find "$NIXOS_DIR/systemConfig" -name "config.nix" 2>/dev/null); do
          if grep -q 'hostName = "nixos"' "$cf" 2>/dev/null; then
            ch=$(hostname 2>/dev/null || echo "nixos")
            sed -i "s/hostName = \"nixos\"/hostName = \"$ch\"/g" "$cf"
            echo "  [FIXED] hostname → $ch in $(basename $(dirname $cf))"
            ADJUSTED=$((ADJUSTED + 1))
          fi
        done
      fi
      if [ "$ADJUSTED" -gt 0 ]; then
        echo "  Fixed $ADJUSTED placeholder(s)"
      fi
      fi  # end split-only template sync / per-user migration

     # Re-run after tree sync (idempotent) in case packages leaf still has the key
     migrate_legacy_packages_user_packages || true
     
     # ADDITIONAL PROTECTION: Ensure protected directories are not overwritten
     # Even if they were accidentally in COPY_ITEMS or copied through another directory
     if [ -d "$NIXOS_DIR/systemConfig" ] && [ -d "$SOURCE_DIR/systemConfig" ]; then
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.info "systemConfig/ exists in both locations - preserving existing systemConfig (not overwriting)"}
      fi
    fi
    if [ -d "$NIXOS_DIR/custom" ] && [ -d "$SOURCE_DIR/custom" ]; then
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.info "custom/ exists in both locations - preserving existing custom modules (not overwriting)"}
      fi
    fi

    # Purge leftover pre-v1 configs/ (never leave dead legacy trees)
    if [ -d "$NIXOS_DIR/configs" ]; then
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.loading "Cleaning leftover legacy configs/ directory..."}
      fi
      NIXOS_CONFIG_DIR="$NIXOS_DIR" ${configModule.cleanupLegacyConfigs}/bin/ncc-cleanup-legacy-configs $([ "$VERBOSE" = "true" ] && echo "--verbose") 2>&1 || true
    fi
    
    # PROTECT: hardware-configuration.nix and flake.lock (never overwrite)
    if [ "$VERBOSE" = "true" ]; then
      if [ -f "$NIXOS_DIR/hardware-configuration.nix" ]; then
        ${ui.messages.info "Preserving hardware-configuration.nix (system-specific, never overwritten)"}
      fi
      if [ -f "$NIXOS_DIR/flake.lock" ]; then
        ${ui.messages.info "Preserving flake.lock (generated file, never overwritten)"}
      fi
    fi
    
    # Set permissions
    if [ "$VERBOSE" = "true" ]; then
      ${ui.messages.loading "Setting permissions..."}
    fi
    for dir in core modules desktop packages modules lib; do
      if [ -d "$NIXOS_DIR/$dir" ]; then
        chown -R root:root "$NIXOS_DIR/$dir"
        chmod -R 644 "$NIXOS_DIR/$dir"
        find "$NIXOS_DIR/$dir" -type d -exec chmod 755 {} \;
      fi
    done
    # Set permissions for files
    for file in flake.nix hardware-configuration.nix; do
      if [ -f "$NIXOS_DIR/$file" ]; then
        chown root:root "$NIXOS_DIR/$file"
        chmod 644 "$NIXOS_DIR/$file"
      fi
    done
    
    if [ "''${SYNC_CHANGED:-0}" -eq 0 ] && [ "''${SYNC_REMOVED:-0}" -eq 0 ]; then
      ${ui.badges.success "Files synced — up to date"}
    else
      sync_parts=()
      if [ "''${SYNC_CHANGED:-0}" -gt 0 ]; then
        sync_parts+=("$SYNC_CHANGED file(s)")
      fi
      if [ "''${SYNC_REMOVED:-0}" -gt 0 ]; then
        sync_parts+=("$SYNC_REMOVED removed")
      fi
      _sync_detail=$(printf '%s, ' "''${sync_parts[@]}")
      _sync_detail="''${_sync_detail%, }"
      ${ui.badges.success "Files synced — $_sync_detail"}
    fi
    if [ "$VERBOSE" = "true" ]; then
      ${ui.tables.keyValue "Backup" "$BACKUP_DIR"}
      ${ui.messages.info "Note: running system is not switched until build succeeds."}
    fi

    # Remember the commit we just installed (update-watch compares it to GitHub).
    _ncc_stamp_source_rev() {
      local _rev="" _branch="" _repo="https://github.com/fr4iser90/NixOSControlCenter.git" _origin=""
      if ! command -v git >/dev/null 2>&1; then
        return 0
      fi
      if [ "$source_choice" = "1" ] && [ -n "''${TEMP_DIR:-}" ] && [ -d "$TEMP_DIR/.git" ]; then
        _rev=$(git -C "$TEMP_DIR" rev-parse HEAD 2>/dev/null || true)
        _branch="''${SELECTED_BRANCH:-}"
      elif [ "$source_choice" = "2" ] && [ -n "''${SOURCE_DIR:-}" ] && git -C "$SOURCE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        _rev=$(git -C "$SOURCE_DIR" rev-parse HEAD 2>/dev/null || true)
        _branch=$(git -C "$SOURCE_DIR" symbolic-ref --short HEAD 2>/dev/null || true)
        _origin=$(git -C "$SOURCE_DIR" remote get-url origin 2>/dev/null || true)
        if [ -n "$_origin" ]; then
          _repo="$_origin"
        fi
      else
        return 0
      fi
      if [ -z "$_rev" ]; then
        return 0
      fi
      mkdir -p /var/lib/ncc
      printf 'repo=%s\nbranch=%s\nrev=%s\n' "$_repo" "$_branch" "$_rev" > /var/lib/ncc/source-rev
      chmod 644 /var/lib/ncc/source-rev
      if [ "$VERBOSE" = "true" ]; then
        ${ui.tables.keyValue "Tracked revision" "$_branch $_rev"}
      fi
    }
    _ncc_stamp_source_rev

    # Post-sync: code cleanup + module migrate BEFORE build
    # QUIET: child → log; parent prints ONE "Migrations" badge (hybrid D).
    if [ "$DRY_RUN" != "true" ]; then
      SINGLE_OK=true
      CROSS_OK=true
      _mig_log=$(mktemp /tmp/ncc-migrate.XXXXXX.log)
      if [ "$VERBOSE" = "true" ]; then
        ${ui.messages.loading "Running module migrations…"}
      fi
      if ! ${applyMigrations}/bin/ncc-apply-migrations "$NIXOS_DIR" 0 >"$_mig_log" 2>&1; then
        SINGLE_OK=false
      fi
      if ! NCC_CLI_NESTED=1 ${moduleMigrate}/bin/ncc-module-migrate >>"$_mig_log" 2>&1; then
        CROSS_OK=false
      fi
      if [ "$VERBOSE" = "true" ] || [ "$SINGLE_OK" != "true" ] || [ "$CROSS_OK" != "true" ]; then
        cat "$_mig_log"
      fi
      # Action detection from child logs (idle → "up to date")
      mig_parts=()
      _rm_count=$(grep -c 'removing:' "$_mig_log" 2>/dev/null || true)
      if [ "''${_rm_count:-0}" -gt 0 ]; then
        mig_parts+=("cleaned $_rm_count file(s)")
      elif grep -qE 'Applying migration |Re-applying migration ' "$_mig_log" 2>/dev/null; then
        mig_parts+=("cleaned module files")
      fi
      if grep -qE 'Renamed →|Migrated →|Legacy SSH module|Removed [1-9][0-9]* orphan module config' "$_mig_log" 2>/dev/null; then
        mig_parts+=("applied plan(s)")
      fi
      if [ "$SINGLE_OK" = "true" ] && [ "$CROSS_OK" = "true" ]; then
        if [ "''${#mig_parts[@]}" -eq 0 ]; then
          ${ui.badges.success "Migrations — up to date"}
        else
          _mig_detail=$(printf '%s, ' "''${mig_parts[@]}")
          _mig_detail="''${_mig_detail%, }"
          ${ui.badges.success "Migrations — $_mig_detail"}
        fi
      else
        ${ui.badges.warning "Migrations"}
        if [ "$SINGLE_OK" != "true" ]; then
          ${ui.messages.info "Retry: sudo ncc-apply-migrations /etc/nixos"}
        fi
        if [ "$CROSS_OK" != "true" ]; then
          ${ui.messages.info "Retry: sudo ncc modules migrate"}
        fi
      fi
      rm -f "$_mig_log"
    fi
    
    # Password hash integrity (silent OK — users preflight owns the real check;
    # warn only if secrets/passwords looks broken before build).
    if [ "$VERBOSE" = "true" ]; then
      ${ui.messages.loading "Checking password file integrity..."}
    fi
    PASSWORD_DIR="$NIXOS_DIR/secrets/passwords"
    pw_issues=0
    if [ -d "$PASSWORD_DIR" ]; then
      for user_dir in "$PASSWORD_DIR"/*; do
        [ -e "$user_dir" ] || continue
        user_name=$(basename "$user_dir")
        if [ ! -f "$user_dir/.hashedPassword" ]; then
          ${ui.badges.warning "User '$user_name' has password directory but no .hashedPassword file!"}
          pw_issues=$((pw_issues + 1))
        elif [ ! -s "$user_dir/.hashedPassword" ]; then
          ${ui.badges.warning "User '$user_name' has empty .hashedPassword file!"}
          pw_issues=$((pw_issues + 1))
        fi
      done
    fi
    if [ "$pw_issues" -gt 0 ]; then
      ${ui.badges.warning "System checks — users (password files: $pw_issues issue(s))"}
    elif [ "$VERBOSE" = "true" ]; then
      ${ui.messages.info "Password files look intact (users check will re-check)"}
    fi

    # After copying a flake that requires system.platform, heal before rebuild
    if [ "$VERBOSE" = "true" ]; then
      ${ui.messages.loading "Ensuring system.platform is set for flake eval..."}
    fi
    if ! ensure_system_platform; then
      ${ui.badges.error "Platform"}
      ${ui.messages.info "Retry heal: sudo ncc-migrate-config --verbose"}
      exit 1
    fi
    # $VAR (not ''${}) — badge text is Nix-baked; bash expands $HEALED_PLATFORM at runtime
    ${ui.badges.success "Platform: $HEALED_PLATFORM"}

    # After config update (opt 1/2): offer channel bump when a newer stable pin exists
    CHANNELS_UPDATED=false
    if command -v ncc-check-release >/dev/null 2>&1; then
      set +e
      CHECK_JSON=$(ncc-check-release --json --flake "$NIXOS_DIR/flake.nix" 2>/dev/null)
      CHECK_RC=$?
      set -e
      if [ "$CHECK_RC" -eq 10 ]; then
        CURRENT_PIN=$(echo "$CHECK_JSON" | ${pkgs.jq}/bin/jq -r '.current // empty' 2>/dev/null || true)
        LATEST_PIN=$(echo "$CHECK_JSON" | ${pkgs.jq}/bin/jq -r '.latest // empty' 2>/dev/null || true)
        ${ui.messages.warning "Channel update available"}
        echo "  nixos-''${CURRENT_PIN:-unknown} → nixos-''${LATEST_PIN:-unknown}"
        ${ui.messages.info "This bumps flake input URLs and runs nix flake update (stateVersion unchanged)."}
        do_channels=false
        if [ "$WITH_CHANNELS" = "true" ]; then
          do_channels=true
          ${ui.messages.info "--with-channels: including channel update"}
        elif [ "$AUTO_CONFIRM" = "true" ]; then
          ${ui.messages.info "Skipping channel update (use --with-channels to include)"}
        else
          while true; do
            printf "Also perform channel update? (y/n): "
            if ! read -r channel_choice; then
              channel_choice=n
            fi
            case "$channel_choice" in
              y|Y) do_channels=true; break ;;
              n|N) do_channels=false; break ;;
              *)
                ${ui.messages.warning "Please answer y or n"}
                ;;
            esac
          done
        fi
        if [ "$do_channels" = "true" ]; then
          if command -v ncc-update-channels >/dev/null 2>&1; then
            BUMP_ARGS=(--skip-rebuild --flake "$NIXOS_DIR")
            if [ -n "''${LATEST_PIN:-}" ]; then
              BUMP_ARGS+=(--bump-to "$LATEST_PIN")
            fi
            if ncc-update-channels "''${BUMP_ARGS[@]}"; then
              CHANNELS_UPDATED=true
              ${ui.badges.success "Channel: nixos-$LATEST_PIN"}
            else
              ${ui.badges.error "Channel"}
              ${ui.messages.error "Channel update failed — continuing with config-only rebuild"}
            fi
          else
            ${ui.messages.warning "ncc-update-channels not found — skip channel update"}
          fi
        fi
      elif [ "$CHECK_RC" -eq 0 ]; then
        CURRENT_PIN=$(echo "$CHECK_JSON" | ${pkgs.jq}/bin/jq -r '.current // empty' 2>/dev/null || true)
        if [ -n "$CURRENT_PIN" ]; then
          ${ui.badges.success "Channel: nixos-$CURRENT_PIN"}
        else
          ${ui.badges.success "Channel: current"}
        fi
      else
        ${ui.badges.warning "Channel"}
        if [ "$VERBOSE" = "true" ]; then
          ${ui.messages.info "Channel check skipped or failed (exit $CHECK_RC)"}
        fi
      fi
    fi

    if [ "$CHANNELS_UPDATED" = "true" ] && [ "$VERBOSE" = "true" ]; then
      ${ui.messages.info "Config + channel updates ready — one rebuild applies both"}
    fi
    
    # Check if auto-build or --auto-build flag is enabled
    if [ "$AUTO_BUILD" = "true" ] || [ "$NCC_HOST_AUTO_BUILD" = "true" ]; then
      BUILD_CMD="${nccBuildSwitchCmd}"
      if [ "$VERBOSE" = "true" ] || [ -n "''${NCC_CLI_VERBOSE:-}" ]; then
        BUILD_CMD="$BUILD_CMD --verbose"
        export NCC_CLI_VERBOSE=1
      fi
      BUILD_LOG=$(mktemp /tmp/ncc-autobuild.XXXXXX.log)

      set +e
      sh -c "$BUILD_CMD" 2>&1 | tee "$BUILD_LOG"
      EXIT_CODE=''${PIPESTATUS[0]}
      set -e

      if [ "$EXIT_CODE" -eq 0 ]; then
        rm -f "$BUILD_LOG"
        # Tree sync preserves systemConfig — schema bump is migrate-config (1.0→2.1…)
        # Hybrid D: badge only on change / error; idle silent (show with -v).
        _sch_log=$(mktemp /tmp/ncc-schema.XXXXXX.log)
        _schema_ok=true
        _schema_changed=false
        _schema_detail="updated"
        if command -v ncc-migrate-config >/dev/null 2>&1; then
          if ! ncc-migrate-config >"$_sch_log" 2>&1; then
            _schema_ok=false
          fi
        elif command -v ncc >/dev/null 2>&1; then
          if ! ncc system migrate-config >"$_sch_log" 2>&1; then
            _schema_ok=false
          fi
        else
          _schema_ok=false
          : >"$_sch_log"
        fi
        if [ "$_schema_ok" = "true" ]; then
          if grep -qE 'Migrating v|Leaf schema migrate|Config version |Removing stale system-config|system\.platform = .*from live arch|Removed stale aggregator' "$_sch_log" 2>/dev/null; then
            _schema_changed=true
            _ver=$(grep -oE 'Config version [^[:space:]]+' "$_sch_log" 2>/dev/null | tail -1 | sed 's/^Config version //' || true)
            if [ -z "$_ver" ]; then
              _ver=$(grep -oE '→ v[^[:space:]]+' "$_sch_log" 2>/dev/null | tail -1 | sed 's/^→ v//' || true)
            fi
            if [ -n "$_ver" ]; then
              _schema_detail="bumped to $_ver"
            fi
          fi
          if [ "$VERBOSE" = "true" ]; then
            cat "$_sch_log"
          fi
          rm -f "$_sch_log"
          if [ "$_schema_changed" = "true" ]; then
            ${ui.badges.success "Config schema — $_schema_detail"}
          elif [ "$VERBOSE" = "true" ]; then
            ${ui.badges.success "Config schema — already current"}
          fi
        else
          cat "$_sch_log"
          rm -f "$_sch_log"
          ${ui.badges.warning "Config schema"}
          ${ui.messages.info "Next: sudo ncc system migrate-config"}
        fi
        _mod_log=$(mktemp /tmp/ncc-modmig.XXXXXX.log)
        # Post-rebuild merge: silent on success (badge already post-sync); warn only on fail.
        if command -v ncc-module-migrate >/dev/null 2>&1; then
          if NCC_CLI_NESTED=1 ncc-module-migrate >"$_mod_log" 2>&1; then
            if [ "$VERBOSE" = "true" ]; then
              cat "$_mod_log"
              ${ui.badges.success "Migrations — up to date (post-rebuild)"}
            fi
            rm -f "$_mod_log"
          else
            cat "$_mod_log"
            rm -f "$_mod_log"
            ${ui.badges.warning "Migrations"}
            ${ui.messages.info "Next: sudo ncc modules migrate"}
          fi
        elif command -v ncc >/dev/null 2>&1; then
          if NCC_CLI_NESTED=1 ncc modules migrate >"$_mod_log" 2>&1; then
            if [ "$VERBOSE" = "true" ]; then
              cat "$_mod_log"
              ${ui.badges.success "Migrations — up to date (post-rebuild)"}
            fi
            rm -f "$_mod_log"
          else
            cat "$_mod_log"
            rm -f "$_mod_log"
            ${ui.badges.warning "Migrations"}
            ${ui.messages.info "Next: sudo ncc modules migrate"}
          fi
        else
          rm -f "$_mod_log"
          if [ "$VERBOSE" = "true" ]; then
            ${ui.badges.warning "Migrations"}
            ${ui.messages.info "Next: sudo ncc modules migrate"}
          fi
        fi
        ${ui.badges.success "Update complete"}
      else
        ${ui.messages.error "Auto-build FAILED (exit $EXIT_CODE) — files are updated, but the system was NOT switched."}
        print_copyable_build_error "$BUILD_LOG" "$EXIT_CODE"
        ${ui.messages.info "Heal platform: sudo ncc-migrate-config"}
        ${ui.messages.info "Retry build:  sudo ncc system build switch --flake /etc/nixos#${hostname}"}
        exit "$EXIT_CODE"
      fi
    elif [ "$AUTO_CONFIRM" = "true" ]; then
      # Auto-confirm enabled but no auto-build - skip build prompt
      ${ui.messages.info "Skipping build"}
      ${ui.messages.info "Next: sudo ncc system build switch --flake /etc/nixos#${hostname}"}
      ${ui.messages.info "Then migrate schema: sudo ncc system migrate-config"}
    else
      ${prompt_build}
    fi
  '')
      pkgs.git
      pkgs.rsync
      pkgs.jq
      pkgs.fzf
      pkgs.tree
      flakeExtrasCheck
      flakeExtrasMerge
    ];
  };

in lib.mkMerge [
  {
    # Enable terminal-ui dependency
    # modules.terminal-ui.enable removed (cli-formatter is Core) = true;

    environment.systemPackages = [
      systemUpdateMainScript
      flakeExtrasCheck
      flakeExtrasMerge
      configModule.configCheck
      configModule.cleanupLegacyConfigs
    ];

    system.activationScripts.nixosBackupDir = ''
      # Create main backup directory
      mkdir -p ${backupSettings.directory}
      chmod 700 ${backupSettings.directory}
      chown root:root ${backupSettings.directory}

      # Create subdirectories for organized backups
      mkdir -p ${backupSettings.directory}/systemConfig
      mkdir -p ${backupSettings.directory}/directories
      mkdir -p ${backupSettings.directory}/migrations
      mkdir -p ${backupSettings.directory}/ssh
      mkdir -p ${backupSettings.directory}/system-updates

      # Set permissions for all subdirectories
      chmod 700 ${backupSettings.directory}/systemConfig
      chmod 700 ${backupSettings.directory}/directories
      chmod 700 ${backupSettings.directory}/migrations
      chmod 700 ${backupSettings.directory}/ssh
      chmod 700 ${backupSettings.directory}/system-updates

      chown root:root ${backupSettings.directory}/systemConfig
      chown root:root ${backupSettings.directory}/directories
      chown root:root ${backupSettings.directory}/migrations
      chown root:root ${backupSettings.directory}/ssh
      chown root:root ${backupSettings.directory}/system-updates
    '';

    # Self-healing per-user config migration (SPLIT layout only).
    # Monolith keeps per-user overrides in systemConfig.nix under users.<name>.
    system.activationScripts.migratePerUserConfigs =
      let
        userAttrs = getModuleConfig "user";
        usernames =
          if builtins.isAttrs userAttrs
          then builtins.filter (n: builtins.isAttrs (userAttrs.${n})) (builtins.attrNames userAttrs)
          else [];
      in lib.optionalString (isSplitLayout && usernames != []) ''
        for USERNAME in ${lib.concatStringsSep " " usernames}; do
          USER_DIR="/etc/nixos/systemConfig/users/$USERNAME"
          USER_CFG="$USER_DIR/config.nix"

          if [ -f "$USER_CFG" ]; then
            continue
          fi

          mkdir -p "$USER_DIR"
          cat > "$USER_CFG" <<EOF_USERCFG
        # Per-User Config for: $USERNAME
        # Auto-generated by system-manager activation script.
        # User definition (role, shell) stays in core/base/user/config.nix.
        # This file is for package/override customizations only.

        {
          # === User Packages (per-user, not global) ===
          # userPackages = [ "vscode" "firefox" ];

          # === System Packages (per-user) ===
          # environment.systemPackages = [ "git" ];

          # === Home Manager ===
          # programs.git = {
          #   userName = "$USERNAME";
          #   userEmail = "";
          # };

          # === System Overrides ===
          # services.openssh.enable = true;
          # networking.firewall.allowedTCPPorts = [ 22 ];
        }
        EOF_USERCFG
          chmod 644 "$USER_CFG"
          chown root:root "$USER_CFG"
          echo "[migratePerUserConfigs] created $USER_CFG"
        done
      '';
  }

]
//
{
  inherit systemUpdateMainScript;
}
