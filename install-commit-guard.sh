#!/usr/bin/env bash
# Configure or verify the Groundwork commit identity guard on non-Omarchy Linux.
# Delegates setup and read-only verification (--doctor / --check / --verify) to
# groundwork-core's commit-guard/install-commit-guard.sh without duplicating
# hook dispatch or includeIf wiring logic.
#
# When invoked without --owner or --accounts-file/--account (for example during
# non-interactive bootstrap.sh / chezmoi apply / update-all), reads optional
# machine-local settings from ~/.config/groundwork/commit-guard.conf. If no
# owner or accounts are configured yet, setup soft-skips cleanly (exit 0) so a
# fresh bootstrap never breaks.
# bash 3.2+ (Linux; compatible with local fixture runs).
set -euo pipefail

usage() {
  echo "Usage: $0 [--owner OWNER]... [--accounts-file PATH --account ACCOUNT]"
  echo "          [--guard PATH] [--user-email EMAIL] [--user-name NAME]"
  echo "          [--claude-attribution | --no-claude-attribution]"
  echo "          [--doctor | --check | --verify]"
  echo "Configure or verify the Groundwork commit identity guard via groundwork-core."
  echo "Without --owner or --accounts-file/--account, reads"
  echo "  ~/.config/groundwork/commit-guard.conf if present; otherwise setup"
  echo "soft-skips cleanly so non-interactive bootstrap never breaks."
  echo "Works on desktop, headless, and WSL Linux. Omarchy is refused."
  echo "  --owner OWNER             GitHub owner to guard (repeatable)."
  echo "  --accounts-file PATH      OWNER=ACCOUNT file to filter with --account."
  echo "  --account ACCOUNT         Account name to match in --accounts-file."
  echo "  --guard PATH              Absolute path to commit-identity-guard.sh."
  echo "  --user-email EMAIL        Set user.email in commit-guard.gitconfig."
  echo "  --user-name NAME          Set user.name in commit-guard.gitconfig."
  echo "  --claude-attribution      Ensure Claude Code commit/pr attribution is empty (default)."
  echo "  --no-claude-attribution   Do not inspect or modify Claude Code settings."
  echo "  --doctor, --check, --verify"
  echo "                            Run read-only verification via core install-commit-guard.sh."
}

trim_ascii() {
  local s="$1"
  s="${s%$'\r'}"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

lower_ascii() {
  printf '%s' "$1" | LC_ALL=C tr '[:upper:]' '[:lower:]'
}

doctor_only=0
explicit_scope=0
explicit_cli=0
owners=()
accounts_file=""
account=""
guard_path=""
user_email=""
user_name=""
claude_attr_flag=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --owner)
      [[ $# -ge 2 ]] || { echo "Missing value for --owner." >&2; usage >&2; exit 64; }
      owners+=("$2")
      explicit_scope=1
      explicit_cli=1
      shift 2
      ;;
    --accounts-file)
      [[ $# -ge 2 ]] || { echo "Missing value for --accounts-file." >&2; usage >&2; exit 64; }
      accounts_file="$2"
      explicit_scope=1
      explicit_cli=1
      shift 2
      ;;
    --account)
      [[ $# -ge 2 ]] || { echo "Missing value for --account." >&2; usage >&2; exit 64; }
      account="$2"
      explicit_scope=1
      explicit_cli=1
      shift 2
      ;;
    --guard)
      [[ $# -ge 2 ]] || { echo "Missing value for --guard." >&2; usage >&2; exit 64; }
      guard_path="$2"
      explicit_cli=1
      shift 2
      ;;
    --user-email)
      [[ $# -ge 2 ]] || { echo "Missing value for --user-email." >&2; usage >&2; exit 64; }
      user_email="$2"
      explicit_cli=1
      shift 2
      ;;
    --user-name)
      [[ $# -ge 2 ]] || { echo "Missing value for --user-name." >&2; usage >&2; exit 64; }
      user_name="$2"
      explicit_cli=1
      shift 2
      ;;
    --claude-attribution)
      claude_attr_flag="--claude-attribution"
      explicit_cli=1
      shift
      ;;
    --no-claude-attribution)
      claude_attr_flag="--no-claude-attribution"
      explicit_cli=1
      shift
      ;;
    --doctor | --check | --verify)
      doctor_only=1
      shift
      ;;
    --help | -h)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 64
      ;;
  esac
done

if [[ -n "$accounts_file" && -z "$account" ]]; then
  echo "install-commit-guard: --accounts-file requires --account." >&2
  usage >&2
  exit 64
fi
if [[ -z "$accounts_file" && -n "$account" ]]; then
  echo "install-commit-guard: --account requires --accounts-file." >&2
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
resolve_commit_guard_dir() {
  local candidate
  for candidate in \
    "${GROUNDWORK_COMMIT_GUARD_DIR:-}" \
    "${script_dir}/core/commit-guard" \
    "${script_dir}/commit-guard"; do
    if [[ -n "$candidate" && -d "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

commit_guard_dir="$(resolve_commit_guard_dir || true)"
if [[ -z "$commit_guard_dir" ]] \
  || [[ ! -f "${commit_guard_dir}/install-commit-guard.sh" ]] \
  || [[ ! -f "${commit_guard_dir}/commit-identity-guard.sh" ]] \
  || [[ ! -f "${commit_guard_dir}/owner-remote-patterns" ]]; then
  echo "The core commit-guard scripts are missing. Run git submodule update --init core, then rerun bootstrap.sh." >&2
  exit 1
fi

config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/groundwork"
opt_out_file="${config_dir}/commit-guard-off"
guard_conf="${config_dir}/commit-guard.conf"
include_file="${config_dir}/commit-guard.gitconfig"
legacy_hooks_dir="${config_dir}/git-hooks"
new_dispatch="${config_dir}/hooks/dispatch"

if [[ -e "$opt_out_file" ]]; then
  if [[ "$doctor_only" -eq 1 ]]; then
    printf 'note: commit-guard opt-out active (%s)\n' "$opt_out_file"
  fi
  exit 0
fi

engine_candidates=()
_primary_engine="${GROUNDWORK_ENGINE_DIR:-$HOME/code/groundwork-mac}"
if [[ "$_primary_engine" != "/" ]]; then
  _primary_engine="${_primary_engine%/}"
fi
engine_candidates+=("$_primary_engine")
_share_engine="${HOME}/.local/share/groundwork/engine"
if [[ "$_share_engine" != "$_primary_engine" ]]; then
  engine_candidates+=("$_share_engine")
fi

config_uses_legacy_git_hooks() {
  local hooks_path=""
  [[ -f "$include_file" ]] || return 1
  if command -v git >/dev/null 2>&1; then
    hooks_path="$(git config --file "$include_file" --get core.hooksPath 2>/dev/null || true)"
  fi
  if [[ -z "$hooks_path" ]]; then
    hooks_path="$(awk '/^[[:space:]]*hooksPath[[:space:]]*=/ { sub(/^[[:space:]]*hooksPath[[:space:]]*=[[:space:]]*/, ""); print; exit }' "$include_file" 2>/dev/null || true)"
  fi
  hooks_path="${hooks_path%/}"
  # shellcheck disable=SC2088
  case "$hooks_path" in
    "${legacy_hooks_dir}" | "~/.config/groundwork/git-hooks" | "${HOME}/.config/groundwork/git-hooks" | */groundwork/git-hooks)
      return 0
      ;;
  esac
  return 1
}

legacy_git_hooks_active() {
  [[ ! -e "$new_dispatch" ]] \
    && { [[ -e "${legacy_hooks_dir}/pre-commit" || -L "${legacy_hooks_dir}/pre-commit" ]] \
      || [[ -e "${legacy_hooks_dir}/commit-identity-guard.sh" || -L "${legacy_hooks_dir}/commit-identity-guard.sh" ]]; }
}

engine_has_run_after_24() {
  local dir f
  for dir in "${engine_candidates[@]}"; do
    for f in "${dir}"/home/run_after_24-commit-identity-guard*; do
      if [[ -e "$f" || -L "$f" ]]; then
        return 0
      fi
    done
  done
  return 1
}

dispatch_guard_path() {
  local line
  [[ -r "$new_dispatch" ]] || return 1
  line="$(grep -m 1 '^guard=' "$new_dispatch" 2>/dev/null || true)"
  [[ -n "$line" ]] || return 1
  line="${line#guard=}"
  case "$line" in
    \'*\')
      line="${line#\'}"
      line="${line%\'}"
      line="$(printf '%s' "$line" | sed "s/'\\\\''/'/g")"
      ;;
  esac
  printf '%s' "$line"
}

dispatch_targets_engine() {
  local gpath dir dir_real
  gpath="$(dispatch_guard_path)" || return 1
  for dir in "${engine_candidates[@]}"; do
    if [[ -d "$dir" ]]; then
      dir_real="$(cd "$dir" && pwd -P)"
    else
      dir_real="$dir"
    fi
    case "$gpath" in
      "${dir}"/* | "${dir_real}"/*) return 0 ;;
    esac
  done
  return 1
}

find_engine_doctor_installer() {
  local gpath dir dir_real installer
  gpath="$(dispatch_guard_path)" || return 1
  for dir in "${engine_candidates[@]}"; do
    if [[ -d "$dir" ]]; then
      dir_real="$(cd "$dir" && pwd -P)"
    else
      dir_real="$dir"
    fi
    installer="${dir}/core/commit-guard/install-commit-guard.sh"
    case "$gpath" in
      "${dir}/core/commit-guard/commit-identity-guard.sh" | \
      "${dir_real}/core/commit-guard/commit-identity-guard.sh")
        if [[ -x "$installer" ]]; then
          printf '%s\n' "$installer"
          return 0
        fi
        ;;
    esac
  done
  return 1
}

groundwork_mac_owns_commit_guard() {
  config_uses_legacy_git_hooks \
    || legacy_git_hooks_active \
    || engine_has_run_after_24 \
    || dispatch_targets_engine
}

engine_doctor_installer=""
if groundwork_mac_owns_commit_guard; then
  if [[ "$doctor_only" -eq 1 ]]; then
    engine_doctor_installer="$(find_engine_doctor_installer || true)"
    if [[ -z "$engine_doctor_installer" ]]; then
      echo "install-commit-guard: commit-identity guard is managed by groundwork-mac; verify with groundwork-doctor --commit-identity" >&2
      exit 1
    fi
  elif [[ "$explicit_cli" -eq 1 ]]; then
    echo "install-commit-guard: commit-identity guard is managed by groundwork-mac; configure via chezmoi / groundwork-update and verify with groundwork-doctor --commit-identity" >&2
    exit 1
  else
    echo "install-commit-guard: commit-identity guard is managed by groundwork-mac; skipping local setup (verify with groundwork-doctor --commit-identity). The rest of the apply continues." >&2
    exit 0
  fi
fi

load_guard_conf() {
  local line trimmed key val key_lc val_lc
  local conf_owners=()
  local conf_accounts_file=""
  local conf_account=""
  local conf_guard=""
  local conf_email=""
  local conf_name=""
  local conf_claude=""

  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    line="${line%%#*}"
    trimmed="$(trim_ascii "$line")"
    [[ -n "$trimmed" ]] || continue
    if [[ "$trimmed" != *=* ]]; then
      echo "${guard_conf}: expected KEY=VALUE: ${trimmed}" >&2
      return 1
    fi
    key="$(trim_ascii "${trimmed%%=*}")"
    val="$(trim_ascii "${trimmed#*=}")"
    key_lc="$(lower_ascii "$key")"
    case "$key_lc" in
      owner)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty owner value" >&2; return 1; }
        conf_owners+=("$val")
        ;;
      accounts_file)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty accounts_file value" >&2; return 1; }
        # shellcheck disable=SC2088
        if [[ "$val" == "~/"* ]]; then
          val="${HOME}/${val#\~/}"
        fi
        conf_accounts_file="$val"
        ;;
      account)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty account value" >&2; return 1; }
        conf_account="$val"
        ;;
      guard)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty guard value" >&2; return 1; }
        conf_guard="$val"
        ;;
      user_email)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty user_email value" >&2; return 1; }
        conf_email="$val"
        ;;
      user_name)
        [[ -n "$val" ]] || { echo "${guard_conf}: empty user_name value" >&2; return 1; }
        conf_name="$val"
        ;;
      claude_attribution)
        val_lc="$(lower_ascii "$val")"
        case "$val_lc" in
          1 | true | yes | on) conf_claude="--claude-attribution" ;;
          0 | false | no | off) conf_claude="--no-claude-attribution" ;;
          *) echo "${guard_conf}: invalid claude_attribution value: ${val}" >&2; return 1 ;;
        esac
        ;;
      *)
        echo "${guard_conf}: unknown key: ${key}" >&2
        return 1
        ;;
    esac
  done <"$guard_conf"

  if [[ -n "$conf_accounts_file" && -z "$conf_account" ]]; then
    echo "${guard_conf}: accounts_file requires account" >&2
    return 1
  fi
  if [[ -z "$conf_accounts_file" && -n "$conf_account" ]]; then
    echo "${guard_conf}: account requires accounts_file" >&2
    return 1
  fi

  if [[ ${#conf_owners[@]} -gt 0 ]]; then
    owners+=("${conf_owners[@]}")
  fi
  if [[ -n "$conf_accounts_file" ]]; then
    accounts_file="$conf_accounts_file"
    account="$conf_account"
  fi
  if [[ -z "$guard_path" && -n "$conf_guard" ]]; then
    guard_path="$conf_guard"
  fi
  if [[ -z "$user_email" && -n "$conf_email" ]]; then
    user_email="$conf_email"
  fi
  if [[ -z "$user_name" && -n "$conf_name" ]]; then
    user_name="$conf_name"
  fi
  if [[ -z "$claude_attr_flag" && -n "$conf_claude" ]]; then
    claude_attr_flag="$conf_claude"
  fi
  return 0
}

if [[ "$explicit_scope" -eq 0 && -f "$guard_conf" ]]; then
  if ! load_guard_conf; then
    if [[ "$doctor_only" -eq 1 ]]; then
      exit 1
    fi
    echo "Groundwork: ${guard_conf} has invalid entries; skipping commit-identity guard setup without changing existing config. The rest of the apply continues." >&2
    exit 0
  fi
fi

if [[ ${#owners[@]} -eq 0 && -z "$accounts_file" ]]; then
  if [[ "$doctor_only" -eq 1 ]]; then
    printf 'FAIL: no commit-guard owner or accounts configured (%s not found)\n  fix: run bash install-commit-guard.sh --owner <github-owner> (or configure %s)\n' \
      "$guard_conf" "$guard_conf"
    exit 1
  fi
  echo "Groundwork: no commit-guard owner or accounts configured; skipping commit-identity guard setup. Run bash install-commit-guard.sh --owner <github-owner> (or configure ${guard_conf}) to enable it. The rest of the apply continues." >&2
  exit 0
fi

if [[ -z "$guard_path" && -z "$engine_doctor_installer" ]]; then
  staged_guard="${GROUNDWORK_LINUX_STAGED_LIB:-${HOME}/.local/lib/groundwork-linux}/commit-guard/commit-identity-guard.sh"
  if [[ -x "$staged_guard" ]]; then
    guard_path="$staged_guard"
  else
    guard_path="${commit_guard_dir}/commit-identity-guard.sh"
  fi
fi

core_args=()
for o in ${owners[@]+"${owners[@]}"}; do
  core_args+=(--owner "$o")
done
if [[ -n "$accounts_file" ]]; then
  core_args+=(--accounts-file "$accounts_file" --account "$account")
fi
if [[ -n "$guard_path" ]]; then
  core_args+=(--guard "$guard_path")
fi
if [[ -n "$user_email" ]]; then
  core_args+=(--user-email "$user_email")
fi
if [[ -n "$user_name" ]]; then
  core_args+=(--user-name "$user_name")
fi
if [[ -n "$claude_attr_flag" ]]; then
  core_args+=("$claude_attr_flag")
fi
if [[ "$doctor_only" -eq 1 ]]; then
  core_args+=(--doctor)
fi

if [[ -n "$engine_doctor_installer" ]]; then
  exec bash "$engine_doctor_installer" "${core_args[@]}"
fi

if [[ "$doctor_only" -eq 1 || "$explicit_scope" -eq 1 ]]; then
  exec bash "${commit_guard_dir}/install-commit-guard.sh" "${core_args[@]}"
fi

# Non-interactive apply via commit-guard.conf: surface warnings without aborting
# the rest of chezmoi apply / update-all if lock contention or an older git
# version prevents installation.
install_err="$(mktemp "${TMPDIR:-/tmp}/groundwork-commit-guard-err.XXXXXX")"
trap 'rm -f "$install_err"' EXIT
install_rc=0
bash "${commit_guard_dir}/install-commit-guard.sh" "${core_args[@]}" 2>"$install_err" || install_rc=$?
if [[ -s "$install_err" ]]; then
  cat "$install_err" >&2
fi
if [[ "$install_rc" -ne 0 ]]; then
  if [[ "$install_rc" -ge 128 ]]; then
    exit "$install_rc"
  fi
  echo "Groundwork: commit-identity guard setup did not complete; the rest of the apply continues." >&2
  exit 0
fi
