#!/usr/bin/env bash
# Configure or verify owner-routed GitHub HTTPS credentials and the owner-routed
# gh CLI wrapper (~/.local/bin/gh) on non-Omarchy Linux.
# Delegates setup to groundwork-core's git-credential/setup-github-https.sh
# (with --install-gh-wrapper ~/.local/bin) and read-only verification to
# git-credential/check-github-https.sh plus a gh wrapper PATH check; does not
# copy core's credential logic and never writes SSH-to-HTTPS insteadOf rewrites.
#
# When invoked without --map, reads ~/.config/groundwork/github-https-accounts.conf
# (overlaying jasondockery=jasondockery, trimming whitespace around '=', with
# later lines overriding earlier ones) if present, else preserves existing
# [ghaccount] entries in ~/.config/groundwork/github-https.gitconfig if present,
# else defaults to jasondockery=jasondockery.
#
# If gh is missing or a mapped account is not logged into gh, that mapping is
# reported and skipped without leaving the owner helper active for it (which
# would emit quit=1 and stop git) and without aborting setup/apply/update.
# If core's setup fails verification (and not due to lock contention or signals),
# any newly written owned file is rolled back atomically under core's lock so
# existing git pushes keep working.
# bash 4.0+ (Linux).
set -euo pipefail

DEFAULT_OWNER_MAP="jasondockery=jasondockery"

usage() {
  echo "Usage: $0 [--map OWNER=ACCOUNT]... [--doctor | --verify] [--root DIR]..."
  echo "Configure owner-routed GitHub HTTPS credentials and the ~/.local/bin/gh"
  echo "wrapper via groundwork-core."
  echo "Without --map, reads ~/.config/groundwork/github-https-accounts.conf"
  echo "(overlaying ${DEFAULT_OWNER_MAP}), else keeps existing mappings in"
  echo "github-https.gitconfig, else defaults to ${DEFAULT_OWNER_MAP}."
  echo "Works on desktop, headless, and WSL Linux. Omarchy is refused."
  echo "Never writes SSH-to-HTTPS insteadOf or pushInsteadOf rewrites."
  echo "  --map OWNER=ACCOUNT  Map a GitHub owner to a gh account (repeatable; setup only)."
  echo "  --doctor             Run read-only verification via core check-github-https.sh"
  echo "                       and verify the Groundwork gh wrapper is first on PATH."
  echo "  --verify             Alias for --doctor."
  echo "  --root DIR           Code directory to scan in --doctor mode (repeatable;"
  echo "                       defaults to existing ~/code and ~/worktrees)."
}

trim_ascii() {
  local LC_ALL=C
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

validate_map_entry() {
  local LC_ALL=C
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
explicit_maps=0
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
      owner_lc="$(LC_ALL=C printf '%s' "${2%%=*}" | LC_ALL=C tr '[:upper:]' '[:lower:]')"
      if [[ "$seen_owners" == *" ${owner_lc} "* ]]; then
        echo "install-git-credential: owner given twice: ${owner_lc}" >&2
        usage >&2
        exit 64
      fi
      seen_owners+="${owner_lc} "
      maps+=("$2")
      explicit_maps=1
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
  || [[ ! -f "${git_cred_dir}/gh-owner-wrapper.sh" ]] \
  || [[ ! -f "${git_cred_dir}/github-https-lib.sh" ]]; then
  echo "The core git-credential scripts are missing. Run git submodule update --init core, then rerun bootstrap.sh." >&2
  exit 1
fi

config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/groundwork"
owned_file="${config_dir}/github-https.gitconfig"
accounts_conf="${config_dir}/github-https-accounts.conf"
wrapper_dir="${HOME}/.local/bin"
wrapper_target="${wrapper_dir}/gh"

is_gh_wrapper() {
  local f="$1" l1="" l2=""
  [[ -r "$f" && ! -d "$f" ]] || return 1
  {
    IFS= read -r l1 || true
    IFS= read -r l2 || true
  } <<EOF
$(dd if="$f" bs=128 count=1 2>/dev/null | tr -d '\0')
EOF
  [[ "$l1" == "# groundwork-gh-owner-wrapper" || "$l2" == "# groundwork-gh-owner-wrapper" ]]
}

check_gh_wrapper() {
  local rc=0 first_gh=""
  if [[ -x "$wrapper_target" && ! -L "$wrapper_target" ]] && is_gh_wrapper "$wrapper_target"; then
    printf 'ok: Groundwork gh wrapper is installed at %s\n' "$wrapper_target"
  elif [[ -L "$wrapper_target" ]] || { [[ -e "$wrapper_target" ]] && ! is_gh_wrapper "$wrapper_target"; }; then
    printf 'FAIL: %s is not the Groundwork gh wrapper\n  fix: move or remove %s, then run: bash install-git-credential.sh\n' \
      "$wrapper_target" "$wrapper_target"
    rc=1
  else
    printf 'FAIL: Groundwork gh wrapper is missing or not executable at %s\n  fix: bash install-git-credential.sh\n' \
      "$wrapper_target"
    rc=1
  fi

  first_gh="$(type -P gh 2>/dev/null || true)"
  if [[ -z "$first_gh" ]]; then
    # shellcheck disable=SC2016
    printf 'FAIL: gh is not on PATH (expected Groundwork gh wrapper at %s first on PATH)\n  fix: add %s ahead of the real gh on PATH (for example: export PATH="%s:$PATH")\n' \
      "$wrapper_target" "$wrapper_dir" "$wrapper_dir"
    rc=1
  elif [[ -x "$first_gh" && ! -L "$first_gh" ]] && is_gh_wrapper "$first_gh"; then
    printf 'ok: Groundwork gh wrapper is first on PATH (%s)\n' "$first_gh"
  elif [[ -L "$first_gh" ]]; then
    printf 'FAIL: first gh on PATH is a symlink (%s), not the installed Groundwork gh wrapper (%s)\n  fix: move or remove %s, then run: bash install-git-credential.sh\n' \
      "$first_gh" "$wrapper_target" "$first_gh"
    rc=1
  elif [[ "$first_gh" == "$wrapper_target" ]]; then
    printf 'FAIL: first gh on PATH is %s, not the Groundwork gh wrapper\n  fix: move or remove %s, then run: bash install-git-credential.sh\n' \
      "$first_gh" "$first_gh"
    rc=1
  else
    # shellcheck disable=SC2016
    printf 'FAIL: first gh on PATH is %s, not the Groundwork gh wrapper (%s)\n  fix: put %s ahead of %s on PATH (for example: export PATH="%s:$PATH")\n' \
      "$first_gh" "$wrapper_target" "$wrapper_dir" "$(dirname "$first_gh")" "$wrapper_dir"
    rc=1
  fi

  return "$rc"
}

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
  doctor_rc=0
  bash "${git_cred_dir}/check-github-https.sh" "${check_args[@]}" || doctor_rc=$?
  check_gh_wrapper || doctor_rc=1
  exit "$doctor_rc"
fi

load_accounts_conf() {
  local LC_ALL=C
  local line trimmed owner account owner_lc
  local conf_label="$accounts_conf"
  local -a order=()
  local -A by_owner=()
  # Overlay DEFAULT_OWNER_MAP so a single-line work-org=work-account file
  # extends the default personal mapping, matching groundwork-mac.
  local def_owner="${DEFAULT_OWNER_MAP%%=*}"
  local def_acct="${DEFAULT_OWNER_MAP#*=}"
  order+=("${def_owner,,}")
  by_owner["${def_owner,,}"]="$def_acct"

  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    trimmed="$(trim_ascii "$line")"
    [[ -n "$trimmed" ]] || continue
    if [[ "$trimmed" != *=* ]]; then
      echo "${conf_label}: expected OWNER=ACCOUNT: ${trimmed}" >&2
      return 1
    fi
    owner="$(trim_ascii "${trimmed%%=*}")"
    account="$(trim_ascii "${trimmed#*=}")"
    if ! validate_map_entry "${owner}=${account}" "$conf_label"; then
      return 1
    fi
    owner_lc="${owner,,}"
    if [[ -z "${by_owner[$owner_lc]+set}" ]]; then
      order+=("$owner_lc")
    fi
    by_owner["$owner_lc"]="$account"
  done <"$accounts_conf"

  for owner_lc in "${order[@]}"; do
    maps+=("${owner_lc}=${by_owner[$owner_lc]}")
  done
  return 0
}

load_existing_owned_maps() {
  local LC_ALL=C
  local key val owner owner_lc
  local -a order=()
  local -A by_owner=()
  while read -r key val; do
    [[ -n "$key" && -n "$val" ]] || continue
    owner="${key#ghaccount.}"
    if validate_map_entry "${owner}=${val}" "$owned_file" 2>/dev/null; then
      owner_lc="${owner,,}"
      if [[ -z "${by_owner[$owner_lc]+set}" ]]; then
        order+=("$owner_lc")
      fi
      by_owner["$owner_lc"]="$val"
    fi
  done < <(git config --file "$owned_file" --get-regexp '^ghaccount\.' 2>/dev/null || true)

  for owner_lc in "${order[@]}"; do
    maps+=("${owner_lc}=${by_owner[$owner_lc]}")
  done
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

# Use core's own gh lookup order (GROUNDWORK_GH, groundwork.ghPath, mise shim,
# trusted system locations, then absolute PATH entries strictly after wrapper_dir).
gh_bin="$(bash "${git_cred_dir}/owner-credential-helper.sh" gh-path --after-dir "$wrapper_dir" 2>/dev/null || true)"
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
  token="$(GROUNDWORK_GH_WRAPPER_SEEN=1 GH_PROMPT_DISABLED=1 "$gh_bin" auth token -h github.com -u "$account" </dev/null 2>/dev/null || true)"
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

declare -a setup_args=(--install-gh-wrapper "$wrapper_dir")
for m in "${active_maps[@]}"; do
  setup_args+=(--map "$m")
done

# Snapshot any pre-existing owned file in the same directory so rollback is an
# atomic rename(2) on the same filesystem. Guard rollback with core's .lock so
# lock contention never clobbers another active setup run, and propagate signal
# exits (>= 128) instead of swallowing them.
had_owned_file=0
owned_backup=""
setup_err=""
rollback_lock=""
rollback_token=""
cleanup_tmp() {
  if [[ -n "${owned_backup:-}" ]]; then
    rm -f "$owned_backup"
    owned_backup=""
  fi
  if [[ -n "${setup_err:-}" ]]; then
    rm -f "$setup_err"
    setup_err=""
  fi
  if [[ -n "${rollback_lock:-}" && -n "${rollback_token:-}" && "$rollback_lock" -ef "$rollback_token" ]]; then
    rm -f "$rollback_lock"
    rollback_lock=""
  fi
  if [[ -n "${rollback_token:-}" ]]; then
    rm -f "$rollback_token"
    rollback_token=""
  fi
}
trap cleanup_tmp EXIT

if [[ -f "$owned_file" ]]; then
  had_owned_file=1
  owned_backup="$(mktemp "${config_dir}/.github-https.gitconfig.backup.XXXXXX")"
  cat "$owned_file" >"$owned_backup"
fi
setup_err="$(mktemp "${TMPDIR:-/tmp}/groundwork-github-https-err.XXXXXX")"

setup_rc=0
bash "${git_cred_dir}/setup-github-https.sh" "${setup_args[@]}" 2>"$setup_err" || setup_rc=$?
if [[ -s "$setup_err" ]]; then
  cat "$setup_err" >&2
fi

if [[ "$setup_rc" -ne 0 ]]; then
  if [[ "$setup_rc" -ge 128 ]]; then
    exit "$setup_rc"
  fi
  if grep -qF "${owned_file}.lock exists:" "$setup_err"; then
    echo "Groundwork: another GitHub HTTPS credential setup is already running; skipping rollback so it is not disturbed. The rest of the apply continues." >&2
    exit 0
  fi

  # Acquire core's lock briefly before rolling back so we never race with a new writer.
  mkdir -p "$config_dir"
  rollback_token="$(mktemp "${config_dir}/.rollback-lock.XXXXXX")"
  if ln "$rollback_token" "${owned_file}.lock" 2>/dev/null; then
    rollback_lock="${owned_file}.lock"
    if [[ "$had_owned_file" -eq 1 && -f "$owned_backup" ]]; then
      mv -f "$owned_backup" "$owned_file"
      owned_backup=""
    else
      rm -f "$owned_file"
    fi
    rm -f "$rollback_lock"
    rollback_lock=""
  else
    echo "Groundwork: another GitHub HTTPS credential setup is already running; skipping rollback so it is not disturbed. The rest of the apply continues." >&2
    exit 0
  fi

  if [[ "$setup_rc" -eq 64 && "$explicit_maps" -eq 1 ]]; then
    exit 64
  fi
  echo "Groundwork: GitHub HTTPS credential setup did not complete; restored previous state so existing git pushes keep working. The rest of the apply continues." >&2
  exit 0
fi
