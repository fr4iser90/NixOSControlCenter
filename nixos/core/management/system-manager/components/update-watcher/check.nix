{ pkgs, lib, getModuleApi, repoUrl, branch, localSourceDir }:

let
  ui = getModuleApi "cli-formatter";
  git = "${pkgs.git}/bin/git";
  curl = "${pkgs.curl}/bin/curl";
  jq = "${pkgs.jq}/bin/jq";
  grep = "${pkgs.gnugrep}/bin/grep";
  timeout = "${pkgs.coreutils}/bin/timeout";
  repoDefault = lib.escapeShellArg repoUrl;
  branchDefault = lib.escapeShellArg branch;
  localDefault = lib.escapeShellArg localSourceDir;

  # Exit codes:
  #   0  = nothing to install (current, local-ahead, untracked, or compare unknown)
  #  10  = GitHub is strictly ahead, or the histories diverged
  #   1  = the branch tip could not be read, or the compare did not say which side is ahead
  checkScript = pkgs.writeScriptBin "ncc-update-check" ''
    #!${pkgs.bash}/bin/bash
    set -euo pipefail

    REPO_DEFAULT=${repoDefault}
    BRANCH_DEFAULT=${branchDefault}
    LOCAL_DEFAULT=${localDefault}

    REPO="''${NCC_WATCH_REPO:-$REPO_DEFAULT}"
    BRANCH="''${NCC_WATCH_BRANCH:-$BRANCH_DEFAULT}"
    LOCAL_DIR="''${NCC_WATCH_LOCAL_DIR:-$LOCAL_DEFAULT}"
    QUIET=0
    JSON=0
    CHECK_GITHUB=1
    EXPLICIT_BRANCH=0
    EXPLICIT_REPO=0

    while [ $# -gt 0 ]; do
      case "$1" in
        --quiet|-q) QUIET=1; shift ;;
        --json) JSON=1; shift ;;
        --skip-github) CHECK_GITHUB=0; shift ;;
        --branch)
          BRANCH="$2"
          EXPLICIT_BRANCH=1
          shift 2
          ;;
        --repo)
          REPO="$2"
          EXPLICIT_REPO=1
          shift 2
          ;;
        --help|-h)
          echo "Usage: ncc system update-check [--quiet] [--json] [--branch NAME] [--repo URL] [--skip-github]"
          echo "Exit 0 = repo matches this PC, 10 = public repo is ahead, 1 = error"
          echo "NixOS release (25.05, 26.05, …): ncc system check-release"
          exit 0
          ;;
        *)
          ${ui.messages.error "Unknown option: $1"}
          exit 1
          ;;
      esac
    done

    if ! printf '%s' "$BRANCH" | ${grep} -Eq '^[A-Za-z0-9._/-]+$'; then
      ${ui.messages.error "Invalid branch name"}
      exit 1
    fi

    slug() {
      local u="$1"
      u="''${u%.git}"
      u="''${u#https://github.com/}"
      u="''${u#http://github.com/}"
      u="''${u#ssh://git@github.com/}"
      u="''${u#git@github.com:}"
      printf '%s' "$u"
    }

    is_sha() {
      printf '%s' "$1" | ${grep} -Eq '^[0-9a-fA-F]{40}$'
    }

    STAMP_REPO=""
    STAMP_BRANCH=""
    STAMP_REV=""
    if [ -f /var/lib/ncc/source-rev ]; then
      while IFS='=' read -r key value; do
        case "$key" in
          repo) STAMP_REPO="$value" ;;
          branch) STAMP_BRANCH="$value" ;;
          rev) STAMP_REV="$value" ;;
        esac
      done < /var/lib/ncc/source-rev
    fi

    # Installed revision wins when it was recorded for the branch we watch.
    # With no stamp yet, fall back to a checkout of this branch.
    LOCAL_SHA=""
    LOCAL_KIND=""
    if [ "$EXPLICIT_BRANCH" -eq 0 ] && [ -n "$STAMP_BRANCH" ] && [ -z "''${NCC_WATCH_BRANCH:-}" ]; then
      BRANCH="$STAMP_BRANCH"
    fi
    if [ "$EXPLICIT_REPO" -eq 0 ] && [ -n "$STAMP_REPO" ] && [ -z "''${NCC_WATCH_REPO:-}" ]; then
      REPO="$STAMP_REPO"
    fi
    if is_sha "$STAMP_REV"; then
      if [ -z "$STAMP_BRANCH" ] || [ "$STAMP_BRANCH" = "$BRANCH" ]; then
        if [ -z "$STAMP_REPO" ] || [ "$(slug "$STAMP_REPO")" = "$(slug "$REPO")" ]; then
          LOCAL_SHA="$STAMP_REV"
          LOCAL_KIND="installed"
          if [ "$EXPLICIT_REPO" -eq 0 ] && [ -n "$STAMP_REPO" ]; then
            REPO="$STAMP_REPO"
          fi
        fi
      fi
    fi

    try_git_head() {
      local dir="$1" head="" gbranch=""
      [ -n "$dir" ] && [ -d "$dir" ] || return 1
      ${git} -C "$dir" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 1
      head=$(${git} -C "$dir" rev-parse HEAD 2>/dev/null || true)
      gbranch=$(${git} -C "$dir" symbolic-ref --short HEAD 2>/dev/null || true)
      if [ -n "$gbranch" ] && [ "$gbranch" != "$BRANCH" ]; then
        return 1
      fi
      if is_sha "$head"; then
        LOCAL_SHA="$head"
        LOCAL_KIND="checkout"
        return 0
      fi
      return 1
    }

    if [ -z "$LOCAL_SHA" ] && [ "$CHECK_GITHUB" -eq 1 ]; then
      try_git_head "$LOCAL_DIR" || try_git_head /etc/nixos || true
    fi

    GH_STATUS="skipped"
    GH_REMOTE=""
    SUMMARY=""
    HARD_FAIL=0

    add_summary() {
      if [ -z "$SUMMARY" ]; then
        SUMMARY="$1"
      else
        SUMMARY="$SUMMARY"$'\n'"$1"
      fi
    }

    if [ "$CHECK_GITHUB" -eq 1 ]; then
      if [ "$QUIET" -eq 0 ] && [ "$JSON" -eq 0 ]; then
        ${ui.messages.loading "Checking GitHub ($BRANCH)..."}
      fi
      LS=$(${timeout} 20 ${git} ls-remote --heads "$REPO" "refs/heads/$BRANCH" 2>/dev/null || true)
      GH_REMOTE=$(printf '%s\n' "$LS" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -f1)
      if ! is_sha "$GH_REMOTE"; then
        GH_STATUS="error"
        HARD_FAIL=1
        add_summary "Could not fetch GitHub branch $BRANCH"
      elif [ -z "$LOCAL_SHA" ]; then
        GH_STATUS="untracked"
        add_summary "GitHub $BRANCH is $GH_REMOTE — no installed revision yet"
      elif [ "$LOCAL_SHA" = "$GH_REMOTE" ]; then
        GH_STATUS="current"
        add_summary "GitHub $BRANCH matches this system"
      else
        SLUG=$(slug "$REPO")
        if ! printf '%s' "$SLUG" | ${grep} -Eq '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'; then
          GH_STATUS="differs"
          add_summary "Could not compare $BRANCH (repository is not a GitHub owner/name)"
        else
          COMPARE=$(${timeout} 20 ${curl} -fsSL -A ncc-update-check \
            -H "Accept: application/vnd.github+json" \
            "https://api.github.com/repos/$SLUG/compare/$LOCAL_SHA...$GH_REMOTE" 2>/dev/null || true)
          CMP_STATUS=$(printf '%s' "$COMPARE" | ${jq} -r '.status // empty' 2>/dev/null || true)
          case "$CMP_STATUS" in
            ahead)
              GH_STATUS="update-available"
              add_summary "GitHub $BRANCH is ahead of this system"
              ;;
            behind)
              GH_STATUS="local-ahead"
              add_summary "This system is ahead of GitHub $BRANCH"
              ;;
            diverged)
              GH_STATUS="diverged"
              add_summary "GitHub $BRANCH and this system have diverged"
              ;;
            identical)
              GH_STATUS="current"
              add_summary "GitHub $BRANCH matches this system"
              ;;
            *)
              GH_STATUS="differs"
              add_summary "Could not tell whether GitHub $BRANCH is ahead"
              ;;
          esac
        fi
      fi
    fi

    OVERALL="current"
    EXIT=0
    case "$GH_STATUS" in
      update-available) OVERALL="update-available"; EXIT=10 ;;
      diverged) OVERALL="diverged"; EXIT=10 ;;
    esac
    if [ "$EXIT" -eq 0 ] && [ "$HARD_FAIL" -eq 1 ]; then
      OVERALL="error"
      EXIT=1
    fi
    if [ "$GH_STATUS" = "differs" ]; then
      OVERALL="differs"
      EXIT=1
    elif [ "$GH_STATUS" = "local-ahead" ]; then
      OVERALL="local-ahead"
    elif [ "$GH_STATUS" = "untracked" ]; then
      OVERALL="untracked"
    fi

    if [ "$JSON" -eq 1 ]; then
      ${jq} -n \
        --arg status "$OVERALL" \
        --arg summary "$SUMMARY" \
        --arg gh_status "$GH_STATUS" \
        --arg branch "$BRANCH" \
        --arg repo "$(slug "$REPO")" \
        --arg localSha "$LOCAL_SHA" \
        --arg remote "$GH_REMOTE" \
        '{status:$status, summary:$summary, github:{status:$gh_status, branch:$branch, repo:$repo, local:$localSha, remote:$remote}}'
      exit "$EXIT"
    fi

    if [ "$QUIET" -eq 0 ]; then
      if [ -z "''${NCC_CLI_NESTED:-}" ]; then
        ${ui.text.header "NCC Update Check"}
      fi
      if [ "$EXIT" -eq 10 ]; then
        printf '%s\n' "$SUMMARY" | while IFS= read -r line; do
          [ -n "$line" ] || continue
          ${ui.messages.warning "$line"}
        done
        if [ -z "''${NCC_CLI_NESTED:-}" ] && [ "$GH_STATUS" = "update-available" ]; then
          ${ui.messages.info "Next: sudo ncc system update --yes --remote --branch $BRANCH"}
        fi
      elif [ "$OVERALL" = "error" ]; then
        printf '%s\n' "$SUMMARY" | while IFS= read -r line; do
          [ -n "$line" ] || continue
          ${ui.messages.error "$line"}
        done
      elif [ "$GH_STATUS" = "local-ahead" ]; then
        ${ui.messages.success "This system is ahead of GitHub $BRANCH"}
      elif [ "$GH_STATUS" = "differs" ]; then
        ${ui.messages.warning "Could not tell whether GitHub $BRANCH is ahead"}
      else
        ${ui.messages.success "This PC matches the public Git repo"}
        if [ "$GH_STATUS" = "untracked" ] && [ -z "''${NCC_CLI_NESTED:-}" ]; then
          ${ui.messages.info "Next: run a system update once so this host records its revision"}
        fi
      fi
    fi

    exit "$EXIT"
  '';
in {
  inherit checkScript;
}
