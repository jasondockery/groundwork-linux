#!/usr/bin/env bash
# Configure or verify owner-routed GitHub HTTPS credentials on non-Omarchy Linux.
# Delegates setup to groundwork-core's git-credential/setup-github-https.sh and
# read-only verification to git-credential/check-github-https.sh; does not copy
# core's credential logic and never writes SSH-to-HTTPS insteadOf rewrites.
#
# Personal non-Omarchy Linux machines default to mapping jasondockery=jasondockery.
# If gh is missing or a mapped account is not logged into gh, that mapping is
# reported and skipped without leaving the owner helper active for it (which
# would emit quit=1 and stop git) and without aborting setup/apply/update.
# bash 4.0+ (Linux).
set -euo pipefail

DEFAULT_OWNER_MAP="jasondockery=jasondockery"

usage() {
  echo "Usage: $0 [--map OWNER=ACCOUNT]... [--doctor | --verify] [--root DIR]..."
  echo "Configure owner-routed GitHub HTTPS credentials via groundwork-core."
  echo "Defaults to --map ${DEFAULT_OWNER_MAP} when no --map is given."
  echo "Works on desktop, headless, and WSL Linux. Omarchy is refused."
  echo "Never writes SSH-to-HTTPS insteadOf or pushInsteadOf rewrites."
  echo "  --map OWNER=ACCOUNT  Map a GitHub owner to a gh account (repeatable)."
  echo "  --doctor             Run read-only verification via core check-github-https.sh."
  echo "  --verify             Alias for --doctor."
  echo "  --root DIR           Code directory to scan in --doctor mode (repeatable;"
  echo "                       defaults to existing ~/code and ~/worktrees)."
}

doctor_only=0
declare -a maps=()
declare -a roots=()
declare -a extra_repos=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --map)
      [[ $# -ge 2 ]] || { echo "Missing value for --map." >&2; usage >&2; exit 64; }
      [[ "$2" == *=* ]] || { echo "--map needs OWNER=ACCOUNT: $2" >&2; usage >&2; exit 64; }
      maps+=("$2")
      shift 2
      ;;
    --doctor | --verify)
      doctor_only=1
      shift
      ;;
    --root)
      [[ $# -ge 2 ]] || { echo "Missing value for --root." >&2; usage >&2; exit 64; }
      roots+=("$2")
      shift 2
      ;;
    --help | -h)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 64
      ;;
    *)
      if [[ "$doctor_only" -eq 1 ]]; then
        extra_repos+=("$1")
        shift
      else
        echo "Unknown argument: $1" >&2
        usage >&2
        exit 64
      fi
      ;;
  esac
done

[[ "$(uname -s)" == Linux ]] || { echo "Run this installer on Linux." >&2; exit 1; }
# GROUNDWORK_OMARCHY_DIR lets a fixture stand in for /usr/share/omarchy.
omarchy_share="${GROUNDWORK_OMARCHY_DIR:-/usr/share/omarchy}"
if command -v omarchy >/dev/null 2>&1 || [[ -d "$omarchy_share" ]]; then
  echo "Omarchy owns this environment. Use groundwork-omarchy-mac-arm64 on Apple Silicon." >&2
  exit 1
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
resolve_git_credential_dir() {
  local candidate
  for candidate in \
    "${GROUNDWORK_GIT_CREDENTIAL_DIR:-}" \
    "${script_dir}/core/git-credential" \
    "${script_dir}/git-credential"; do
    if [[ -n "$candidate" && -d "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

git_cred_dir="$(resolve_git_credential_dir || true)"
if [[ -z "$git_cred_dir" ]] \
  || [[ ! -f "${git_cred_dir}/setup-github-https.sh" ]] \
  || [[ ! -f "${git_cred_dir}/check-github-https.sh" ]] \
  || [[ ! -f "${git_cred_dir}/owner-credential-helper.sh" ]] \
  || [[ ! -f "${git_cred_dir}/github-https-lib.sh" ]]; then
  echo "The core git-credential scripts are missing. Run git submodule update --init core, then rerun bootstrap.sh." >&2
  exit 1
fi

if [[ "$doctor_only" -eq 1 ]]; then
  declare -a check_args=()
  if [[ ${#roots[@]} -gt 0 ]]; then
    for r in "${roots[@]}"; do
      check_args+=(--root "$r")
    done
  else
    for r in "${HOME}/code" "${HOME}/worktrees"; do
      if [[ -d "$r" ]]; then
        check_args+=(--root "$r")
      fi
    done
  fi
  if [[ ${#extra_repos[@]} -gt 0 ]]; then
    check_args+=("${extra_repos[@]}")
  fi
  exec bash "${git_cred_dir}/check-github-https.sh" "${check_args[@]}"
fi

if [[ ${#maps[@]} -eq 0 ]]; then
  maps=("$DEFAULT_OWNER_MAP")
fi

owned_file="${XDG_CONFIG_HOME:-$HOME/.config}/groundwork/github-https.gitconfig"

remove_stale_owned_file() {
  local reason="$1"
  if [[ -f "$owned_file" ]]; then
    rm -f "$owned_file"
    echo "Groundwork: removed stale ${owned_file} (${reason}) so existing git pushes are not blocked." >&2
  fi
}

# Use core's own gh lookup order (GROUNDWORK_GH, groundwork.ghPath, mise shim, PATH).
gh_bin="$(bash "${git_cred_dir}/owner-credential-helper.sh" gh-path 2>/dev/null || true)"
if [[ -z "$gh_bin" ]]; then
  echo "Groundwork: gh is not installed; skipping GitHub HTTPS credential routing. Install gh and sign in (gh auth login --hostname github.com --git-protocol https), then rerun setup or update-all." >&2
  remove_stale_owned_file "gh is not installed"
  exit 0
fi

# Verify each mapped account has a gh token before calling core's setup.
# Core's setup writes its owned file before verifying, and a mapped owner with
# no token makes the helper answer quit=1, which stops git.
declare -a active_maps=()
for m in "${maps[@]}"; do
  owner="${m%%=*}"
  account="${m#*=}"
  token="$(GH_PROMPT_DISABLED=1 "$gh_bin" auth token -h github.com -u "$account" </dev/null 2>/dev/null || true)"
  if [[ -n "$token" && "$token" != *[[:space:]]* ]]; then
    active_maps+=("$m")
  else
    printf 'Groundwork: skipping GitHub HTTPS credential mapping %s -> %s (account %s is not logged in to gh; fix: gh auth login --hostname github.com --git-protocol https).\n' \
      "$owner" "$account" "$account" >&2
  fi
  token=""
done

if [[ ${#active_maps[@]} -eq 0 ]]; then
  remove_stale_owned_file "no mapped gh accounts are logged in"
  echo "Groundwork: no mapped GitHub accounts are logged in to gh; skipping GitHub HTTPS credential setup. The rest of the apply continues." >&2
  exit 0
fi

declare -a setup_args=()
for m in "${active_maps[@]}"; do
  setup_args+=(--map "$m")
done

if ! bash "${git_cred_dir}/setup-github-https.sh" "${setup_args[@]}"; then
  echo "Groundwork: GitHub HTTPS credential setup did not complete. The rest of the apply continues." >&2
  exit 0
fi
