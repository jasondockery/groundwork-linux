#!/usr/bin/env bash
# Local apply hook installed by groundwork-linux bootstrap.sh.
# chezmoi apply runs it, which is how update-all and groundwork-update
# install FreeTube, EasyEffects, Brave (Brave becomes the default once), Rex,
# and owner-routed GitHub HTTPS credentials.
# Each helper owns its skip rules.
# bash 4.0+ (Linux).
set -euo pipefail

run_helper() {
  local helper="$1"
  local label="$2"
  shift 2
  if [[ ! -x "$helper" ]]; then
    echo "Groundwork: ${label} helper is not executable: ${helper}" >&2
    echo "Groundwork: a missing helper only skips ${label}. The rest of the apply continues." >&2
    return 0
  fi
  "$helper" "$@"
}

freetube="${GROUNDWORK_LINUX_DESKTOP_APPS:-$HOME/.local/lib/groundwork-linux/install-desktop-apps.sh}"
easyeffects="${GROUNDWORK_LINUX_EASYEFFECTS:-$HOME/.local/lib/groundwork-linux/install-easyeffects.sh}"
brave="${GROUNDWORK_LINUX_BRAVE:-$HOME/.local/lib/groundwork-linux/install-brave.sh}"
rex="${GROUNDWORK_LINUX_REX:-$HOME/.local/lib/groundwork-linux/install-rex.sh}"
git_credential="${GROUNDWORK_LINUX_GIT_CREDENTIAL:-$HOME/.local/lib/groundwork-linux/install-git-credential.sh}"
freetube_status=0
easyeffects_status=0
brave_status=0
rex_status=0
git_credential_status=0
run_helper "$freetube" "FreeTube" "$@" || freetube_status=$?
run_helper "$easyeffects" "EasyEffects" "$@" || easyeffects_status=$?
run_helper "$brave" "Brave" "$@" || brave_status=$?
run_helper "$rex" "Rex" "$@" || rex_status=$?
# If the shared groundwork-mac engine ships its own run_after_25 GitHub HTTPS
# credential hook, let it own setup so two hooks do not overwrite each other.
if [[ -n "${CHEZMOI_SOURCE_DIR:-}" ]]; then
  engine_home="${CHEZMOI_SOURCE_DIR}"
elif [[ "${BASH_SOURCE[0]}" == */* ]]; then
  engine_home="${BASH_SOURCE[0]%/*}"
else
  engine_home="."
fi
if [[ -e "${engine_home}/run_after_25-github-https-credentials.sh.tmpl" \
   || -e "${engine_home}/run_after_25-github-https-credentials.sh" ]]; then
  echo "Groundwork: skipping local GitHub HTTPS credential hook because the shared engine owns run_after_25-github-https-credentials."
else
  run_helper "$git_credential" "GitHub HTTPS credentials" "$@" || git_credential_status=$?
fi
if [[ "$freetube_status" -ne 0 ]]; then
  exit "$freetube_status"
fi
if [[ "$easyeffects_status" -ne 0 ]]; then
  exit "$easyeffects_status"
fi
if [[ "$brave_status" -ne 0 ]]; then
  exit "$brave_status"
fi
if [[ "$rex_status" -ne 0 ]]; then
  exit "$rex_status"
fi
exit "$git_credential_status"
