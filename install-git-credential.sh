#!/usr/bin/env bash
# Configure or verify owner-routed GitHub HTTPS credentials on non-Omarchy Linux.
# Delegates setup to groundwork-core's git-credential/setup-github-https.sh and
# read-only verification to git-credential/check-github-https.sh; does not copy
# core's credential logic and never writes SSH-to-HTTPS insteadOf rewrites.
#
# When invoked without --map, reads ~/.config/groundwork/github-https-accounts.conf
# if present, else preserves existing [ghaccount] entries in
# ~/.config/groundwork/github-https.gitconfig if present, else defaults to
# jasondockery=jasondockery.
#
# If gh is missing or a mapped account is not logged into gh, that mapping is
# reported and skipped without leaving the owner helper active for it (which
# would emit quit=1 and stop git) and without aborting setup/apply/update.
# If core's setup fails verification, any newly written owned file is rolled
# back so existing git pushes keep working.
# bash 4.0+ (Linux).
set -euo pipefail

DEFAULT_OWNER_MAP="jasondockery=jasondockery"

usage() {
  echo "Usage: $0 [--map OWNER=ACCOUNT]... [--doctor | --verify] [--root DIR]..."
  echo "Configure owner-routed GitHub HTTPS credentials via groundwork-core."
  echo "Without --map, reads ~/.config/groundwork/github-https-accounts.conf,"
  echo "else keeps existing mappings in github-https.gitconfig, else defaults to"
  echo "${DEFAULT_OWNER_MAP}."
  echo "Works on desktop, headless, and WSL Linux. Omarchy is refused."
  echo "Never writes SSH-to-HTTPS insteadOf or pushInsteadOf rewrites."
  echo "  --map OWNER=ACCOUNT  Map a GitHub owner to a gh account (repeatable; setup only)."
  echo "  --doctor             Run read-only verification via core check-github-https.sh."
  echo "  --verify             Alias for --doctor."
  echo "  --root DIR           Code directory to scan in --doctor mode (repeatable;"
  echo "                       defaults to existing ~/code and ~/worktrees)."
}

validate_map_entry() {
  local entry="$1"
  local source_label="$2"
  local owner account owner_lc
  if [[ "$entry" != *=* ]]; then
    echo "${source_label}: --map needs OWNER=ACCOUNT: ${entry}" >&2
    return 1
  fi
  owner="${entry%%=*}"
  account="${entry#*=}"
  owner_lc="${owner,,}"
  if [[ ! "$owner_lc" =~ ^[a-z][a-z0-9-]*$ ]]; then
    echo "${source_label}: owner must start with a letter and hold only letters, digits, and hyphens: ${owner}" >&2
    return 1
  fi
  if [[ ! "$account" =~ ^[A-Za-z0-9][A-Za-z0-9-]*$ ]]; then
    echo "${source_label}: account must start with a letter or digit and hold only letters, digits, and hyphens: ${account}" >&2
    return 1
  fi
  return 0
}

doctor_only=0
declare -a maps=()
declare -a roots=()
declare -a extra_repos=()
seen_owners=" "

while [[ $# -gt 0 ]]; do
  case "$1" in
    --map)
      [[ $# -ge 2 ]] || { echo "Missing value for --map." >&2; usage >&2; exit 64; }
      if ! validate_map_entry "$2" "install-git-credential"; then
        usage >&2
        exit 64
      fi
      owner_lc="${2%%=*}"
      owner_lc="${owner_lc,,}"
      if [[ "$seen_owners" == *" ${owner_lc} "* ]]; then
        echo "install-git-credential: owner given twice: ${owner_lc}" >&2
        usage >&2
        exit 64
      fi
      seen_owners+="${owner_lc} "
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

if [[ "$doctor_only" -eq 0 && ${#roots[@]} -gt 0 ]]; then
  echo "install-git-credential: --root can only be used with --doctor or --verify." >&2
  usage >&2
  exit 64
fi
if [[ "$doctor_only" -eq 1 && ${#maps[@]} -gt 0 ]]; then
  echo "install-git-credential: --map cannot be used with --doctor or --verify." >&2
  usage >&2
  exit 64
fi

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

config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/groundwork"
owned_file="${config_dir}/github-https.gitconfig"
accounts_conf="${config_dir}/github-https-accounts.conf"

if [[ "$doctor_only" -eq 1 ]]; then
  if [[ ! -f "$owned_file" ]]; then
    echo "Groundwork: ${owned_file} is not present (setup may have been skipped if gh was missing or no mapped account was logged in). After signing in to gh, run: bash install-git-credential.sh" >&2
  fi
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

load_accounts_conf() {
  local line trimmed owner_lc
  local conf_label="$accounts_conf"
  local conf_seen=" "
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    # Trim leading and trailing ASCII whitespace.
    trimmed="${line#"${line%%[![:space:]]*}"}"
    trimmed="${trimmed%"${trimmed##*[![:space:]]}"}"
    [[ -n "$trimmed" ]] || continue
    if ! validate_map_entry "$trimmed" "$conf_label"; then
      return 1
    fi
    owner_lc="${trimmed%%=*}"
    owner_lc="${owner_lc,,}"
    if [[ "$conf_seen" == *" ${owner_lc} "* ]]; then
      echo "${conf_label}: owner given twice: ${owner_lc}" >&2
      return 1
    fi
    conf_seen+="${owner_lc} "
    maps+=("$trimmed")
  done <"$accounts_conf"
  return 0
}

load_existing_owned_maps() {
  local key val owner
  while read -r key val; do
    [[ -n "$key" && -n "$val" ]] || continue
    owner="${key#ghaccount.}"
    if validate_map_entry "${owner}=${val}" "$owned_file" 2>/dev/null; then
      maps+=("${owner}=${val}")
    fi
  done < <(git config --file "$owned_file" --get-regexp '^ghaccount\.' 2>/dev/null || true)
}

if [[ ${#maps[@]} -eq 0 ]]; then
  if [[ -f "$accounts_conf" ]]; then
    if ! load_accounts_conf; then
      echo "Groundwork: ${accounts_conf} has invalid entries; skipping GitHub HTTPS credential setup without changing existing config. The rest of the apply continues." >&2
      exit 0
    fi
  elif [[ -f "$owned_file" ]]; then
    load_existing_owned_maps
  fi
  if [[ ${#maps[@]} -eq 0 ]]; then
    maps=("$DEFAULT_OWNER_MAP")
  fi
fi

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

# Snapshot any pre-existing owned file so a failed setup-github-https.sh run
# (which writes the owned file before verifying include/shadow/probe) never
# leaves an unverified file active that could break existing pushes with quit=1.
had_owned_file=0
owned_backup=""
cleanup_backup() {
  if [[ -n "${owned_backup:-}" ]]; then
    rm -f "$owned_backup"
    owned_backup=""
  fi
}
trap cleanup_backup EXIT

if [[ -f "$owned_file" ]]; then
  had_owned_file=1
  owned_backup="$(mktemp "${TMPDIR:-/tmp}/groundwork-github-https-backup.XXXXXX")"
  cat "$owned_file" >"$owned_backup"
fi

setup_rc=0
bash "${git_cred_dir}/setup-github-https.sh" "${setup_args[@]}" || setup_rc=$?
if [[ "$setup_rc" -ne 0 ]]; then
  if [[ "$had_owned_file" -eq 1 && -f "$owned_backup" ]]; then
    mv -f "$owned_backup" "$owned_file"
    owned_backup=""
  else
    rm -f "$owned_file"
  fi
  if [[ "$setup_rc" -eq 64 ]]; then
    exit 64
  fi
  echo "Groundwork: GitHub HTTPS credential setup did not complete; restored previous state so existing git pushes keep working. The rest of the apply continues." >&2
  exit 0
fi
