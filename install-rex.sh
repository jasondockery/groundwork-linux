#!/usr/bin/env bash
# Install and configure Rex (https://www.superlogical.com/rex) on non-Omarchy Linux.
# Uses Superlogical's official installer (https://pkgs.superlogical.com/rex/install.sh),
# falling back to --user when running without root/sudo or inside a container.
# Runs `rex server install` when systemd is active so persistent sessions survive
# logout/reboot, and seeds a clean default ~/.config/rex/init.lua non-destructively.
# Works on desktop, headless, and WSL Linux. Omarchy is refused.
# update-all runs this with GROUNDWORK_UPDATE_SCOPE=maintenance and updates a
# --user install while letting the distribution updater manage a system package.
# A configuration-only apply keeps an existing install unchanged.
# A failed download or upstream install warns and returns success so the rest of
# chezmoi apply continues; the next update-all retries Rex.
# bash 4.0+ (Linux).
set -euo pipefail

REX_INSTALLER_URL="${GROUNDWORK_REX_INSTALLER_URL:-https://pkgs.superlogical.com/rex/install.sh}"

usage() {
  echo "Usage: $0 [--user] [--doctor | --verify]"
  echo "Install and configure Rex on non-Omarchy Linux."
  echo "Uses Superlogical's official installer (${REX_INSTALLER_URL}),"
  echo "with --user fallback when running without root/sudo or in a container."
  echo "Runs 'rex server install' when systemd is active and creates a default"
  echo "~/.config/rex/init.lua only if one does not already exist."
  echo "  --user    Install into ~/.local/bin without root or sudo."
  echo "  --doctor  Run read-only verification checks for Rex, init.lua, and server status."
  echo "  --verify  Alias for --doctor."
}

force_user=0
doctor_only=0
for arg in "$@"; do
  case "$arg" in
    --user) force_user=1 ;;
    --doctor | --verify) doctor_only=1 ;;
    --help | -h) usage; exit 0 ;;
    *) echo "Unknown argument: $arg" >&2; usage >&2; exit 64 ;;
  esac
done

[[ "$(uname -s)" == Linux ]] || { echo "Run this installer on Linux." >&2; exit 1; }
# GROUNDWORK_OMARCHY_DIR lets a fixture stand in for /usr/share/omarchy.
omarchy_share="${GROUNDWORK_OMARCHY_DIR:-/usr/share/omarchy}"
if command -v omarchy >/dev/null 2>&1 || [[ -d "$omarchy_share" ]]; then
  echo "Omarchy owns this environment. Use groundwork-omarchy-mac-arm64 on Apple Silicon." >&2
  exit 1
fi

case ":${PATH}:" in
  *":${HOME}/.local/bin:"*) ;;
  *) export PATH="${HOME}/.local/bin:${PATH}" ;;
esac

is_container() {
  if [[ -n "${GROUNDWORK_CONTAINER:-}" && "${GROUNDWORK_CONTAINER}" != "0" ]]; then
    return 0
  fi
  [[ -f "${GROUNDWORK_DOCKERENV_FILE:-/.dockerenv}" || -f "${GROUNDWORK_CONTAINERENV_FILE:-/run/.containerenv}" ]]
}

systemd_running() {
  [[ -d "${GROUNDWORK_SYSTEMD_RUN_DIR:-/run/systemd/system}" ]] && command -v systemctl >/dev/null 2>&1
}

can_use_system_install() {
  if [[ "$force_user" -eq 1 ]]; then
    return 1
  fi
  if is_container; then
    return 1
  fi
  if [[ "$(id -u)" -eq 0 ]]; then
    return 0
  fi
  if command -v sudo >/dev/null 2>&1; then
    if sudo -n true >/dev/null 2>&1; then
      return 0
    fi
    if [[ -t 0 && -t 1 ]]; then
      return 0
    fi
  fi
  return 1
}

config_file_path() {
  printf '%s/rex/init.lua\n' "${XDG_CONFIG_HOME:-$HOME/.config}"
}

seed_default_config() {
  local config_file config_dir
  config_file="$(config_file_path)"
  if [[ -e "$config_file" ]]; then
    echo "Groundwork: keeping existing Rex config at ${config_file}."
    return 0
  fi
  config_dir="$(dirname "$config_file")"
  mkdir -p "$config_dir"
  cat >"$config_file" <<'EOF'
-- Groundwork default Rex configuration (~/.config/rex/init.lua)
-- Managed non-destructively: Groundwork creates this file only when missing
-- and never overwrites your edits.
--
-- Validate syntax:  rex config check
-- Reload server:    rex config reload
-- Remote connect:   rex -S ssh://<user>@<host>
--
-- Examples:
-- rex.bind("alt+enter", "pane.split", { direction = "right" })
-- rex.set("resume.trust.codex", false)
EOF
  chmod 644 "$config_file"
  echo "Groundwork: wrote default Rex config at ${config_file}."
}

run_doctor() {
  local rex_bin version config_file status=0
  rex_bin="$(command -v rex 2>/dev/null || true)"
  if [[ -z "$rex_bin" ]]; then
    echo "Groundwork: rex is not installed (not found on PATH or in ~/.local/bin)." >&2
    return 1
  fi
  version="$("$rex_bin" --version 2>&1 | head -n 1 || true)"
  echo "Groundwork: rex found at ${rex_bin}${version:+ (${version})}."

  config_file="$(config_file_path)"
  if [[ -f "$config_file" ]]; then
    echo "Groundwork: Rex config found at ${config_file}."
    if "$rex_bin" config check >/dev/null 2>&1; then
      echo "Groundwork: 'rex config check' passed."
    else
      echo "Groundwork: 'rex config check' failed for ${config_file}." >&2
      status=1
    fi
  else
    echo "Groundwork: Rex config is missing at ${config_file}. Run install-rex.sh to create the default."
  fi

  if systemd_running; then
    if "$rex_bin" server status >/dev/null 2>&1 \
      || systemctl --user is-active --quiet rex-server.service 2>/dev/null \
      || systemctl --user is-active --quiet rex.service 2>/dev/null; then
      echo "Groundwork: Rex systemd user server is active."
    else
      echo "Groundwork: Rex systemd user server is not active. Run 'rex server install' to enable persistent sessions."
    fi
  else
    echo "Groundwork: systemd is not running here. Start a Rex server manually with 'rex server start'."
  fi

  return "$status"
}

if [[ "$doctor_only" -eq 1 ]]; then
  run_doctor
  exit $?
fi

tmp_script=""
cleanup_tmp() {
  if [[ -n "${tmp_script:-}" ]]; then
    rm -f "$tmp_script"
    tmp_script=""
  fi
}
trap cleanup_tmp EXIT

rex_continue() {
  cleanup_tmp
  echo "Groundwork: Rex wasn't installed or updated. The rest of the apply continues. Run update-all to retry it." >&2
  exit 0
}

install_or_update_rex() {
  local first_line="" mode="system"
  local -a installer_args=()

  if ! command -v curl >/dev/null 2>&1; then
    echo "Rex installation needs curl. Install curl with your distribution's package manager, then rerun this script or update-all." >&2
    exit 1
  fi

  if ! can_use_system_install; then
    mode="user"
    installer_args+=(--user)
  fi

  tmp_script="$(mktemp "${TMPDIR:-/tmp}/groundwork-rex-install.XXXXXX")"

  if ! curl -fsSL "$REX_INSTALLER_URL" -o "$tmp_script"; then
    rex_continue
  fi
  if [[ ! -s "$tmp_script" ]]; then
    rex_continue
  fi
  IFS= read -r first_line <"$tmp_script" || true
  if [[ "$first_line" != '#!'* ]]; then
    rex_continue
  fi

  if ! sh "$tmp_script" "${installer_args[@]}"; then
    rex_continue
  fi
  cleanup_tmp

  if [[ "$mode" == "user" ]]; then
    echo "Groundwork: installed or updated Rex for this user (~/.local/bin/rex)."
  else
    echo "Groundwork: installed or updated Rex from Superlogical's package repository."
  fi
}

rex_bin="$(command -v rex 2>/dev/null || true)"
user_rex="${HOME}/.local/bin/rex"

if [[ -z "$rex_bin" ]]; then
  install_or_update_rex
  rex_bin="$(command -v rex 2>/dev/null || true)"
elif [[ "${GROUNDWORK_UPDATE_SCOPE:-}" == "configuration" ]]; then
  echo "Configuration-only apply: keeping the installed Rex. Run update-all to update it."
elif [[ "$force_user" -eq 1 || "$rex_bin" == "$user_rex" ]]; then
  force_user=1
  install_or_update_rex
  rex_bin="$(command -v rex 2>/dev/null || true)"
else
  echo "Groundwork: keeping system-installed Rex (${rex_bin}). Your distribution's package updater keeps it up to date."
fi

seed_default_config

if [[ -n "$rex_bin" ]]; then
  if systemd_running; then
    if "$rex_bin" server install; then
      echo "Groundwork: configured Rex systemd user server ('rex server install')."
    else
      echo "Groundwork: 'rex server install' did not complete. Run 'rex server install' (or 'rex server start') from a user session to enable persistent sessions." >&2
    fi
  else
    echo "Groundwork: systemd is not running here; skipping 'rex server install'. Start a server manually with 'rex server start'."
  fi
fi
