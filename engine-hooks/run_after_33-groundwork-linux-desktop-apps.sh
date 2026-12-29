#!/usr/bin/env bash
# Local apply hook installed by groundwork-linux bootstrap.sh.
# chezmoi apply runs it, which is how update-all and groundwork-update
# install FreeTube, EasyEffects, Brave (Brave becomes the default once), Rex,
# owner-routed GitHub HTTPS credentials, and the commit identity guard.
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
commit_guard="${GROUNDWORK_LINUX_COMMIT_GUARD:-$HOME/.local/lib/groundwork-linux/install-commit-guard.sh}"
freetube_status=0
easyeffects_status=0
brave_status=0
rex_status=0
git_credential_status=0
commit_guard_status=0
run_helper "$freetube" "FreeTube" "$@" || freetube_status=$?
run_helper "$easyeffects" "EasyEffects" "$@" || easyeffects_status=$?
run_helper "$brave" "Brave" "$@" || brave_status=$?
run_helper "$rex" "Rex" "$@" || rex_status=$?
# Defer to the shared groundwork-mac engine's run_after_25 hook only when its
# core/git-credential/gh-owner-wrapper.sh is checked out AND the engine
# installer actually passes --install-gh-wrapper. Otherwise run the local
# install-git-credential.sh (which is idempotent) so ~/.local/bin/gh is still
# installed when the engine is on core v0.15.0 or its core submodule is absent.
if [[ -n "${CHEZMOI_SOURCE_DIR:-}" ]]; then
  engine_home="${CHEZMOI_SOURCE_DIR}"
elif [[ "${BASH_SOURCE[0]}" == */* ]]; then
  engine_home="${BASH_SOURCE[0]%/*}"
else
  engine_home="."
fi
if [[ -n "${CHEZMOI_WORKING_TREE:-}" ]]; then
  engine_root="${CHEZMOI_WORKING_TREE}"
else
  engine_root="$(cd "${engine_home}/.." 2>/dev/null && pwd || true)"
fi

engine_owns_gh_wrapper() {
  local hook_file=""
  local installer="${engine_home}/dot_local/share/groundwork/lib/github-https-install.sh"
  if [[ -e "${engine_home}/run_after_25-github-https-credentials.sh.tmpl" ]]; then
    hook_file="${engine_home}/run_after_25-github-https-credentials.sh.tmpl"
  elif [[ -e "${engine_home}/run_after_25-github-https-credentials.sh" ]]; then
    hook_file="${engine_home}/run_after_25-github-https-credentials.sh"
  else
    return 1
  fi
  [[ -n "$engine_root" && -f "${engine_root}/core/git-credential/gh-owner-wrapper.sh" ]] || return 1
  if grep -qF -- '--install-gh-wrapper' "$hook_file" 2>/dev/null; then
    return 0
  fi
  if [[ -f "$installer" ]] && grep -qF -- '--install-gh-wrapper' "$installer" 2>/dev/null; then
    return 0
  fi
  return 1
}

engine_owns_commit_guard() {
  local config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/groundwork"
  local hook_file=""
  local hooks_path=""
  if [[ -n "$engine_root" && -f "${engine_root}/core/commit-guard/commit-identity-guard.sh" ]]; then
    for hook_file in \
      "${engine_home}"/run_after_24-commit-identity-guard* \
      "${engine_root}"/home/run_after_24-commit-identity-guard*; do
      if [[ -f "$hook_file" ]] \
        && grep -qE -- 'commit-identity-install\.sh|commit-identity-guard\.sh|install-commit-guard\.sh' "$hook_file" 2>/dev/null; then
        return 0
      fi
    done
  fi
  if [[ -f "${config_dir}/commit-guard.gitconfig" ]]; then
    if command -v git >/dev/null 2>&1; then
      hooks_path="$(git config --file "${config_dir}/commit-guard.gitconfig" --get core.hooksPath 2>/dev/null || true)"
    fi
    if [[ -z "$hooks_path" ]]; then
      hooks_path="$(awk '/^[[:space:]]*hooksPath[[:space:]]*=/ { sub(/^[[:space:]]*hooksPath[[:space:]]*=[[:space:]]*/, ""); print; exit }' "${config_dir}/commit-guard.gitconfig" 2>/dev/null || true)"
    fi
    hooks_path="${hooks_path%/}"
    # shellcheck disable=SC2088
    case "$hooks_path" in
      "${config_dir}/git-hooks" | "~/.config/groundwork/git-hooks" | "${HOME}/.config/groundwork/git-hooks" | */groundwork/git-hooks)
        return 0
        ;;
    esac
  fi
  if [[ ! -e "${config_dir}/hooks/dispatch" ]] \
    && { [[ -e "${config_dir}/git-hooks/pre-commit" || -L "${config_dir}/git-hooks/pre-commit" ]] \
      || [[ -e "${config_dir}/git-hooks/commit-identity-guard.sh" || -L "${config_dir}/git-hooks/commit-identity-guard.sh" ]]; }; then
    return 0
  fi
  return 1
}

if engine_owns_gh_wrapper; then
  echo "Groundwork: skipping local GitHub HTTPS credential hook because the shared engine owns run_after_25-github-https-credentials."
else
  run_helper "$git_credential" "GitHub HTTPS credentials" "$@" || git_credential_status=$?
fi
if engine_owns_commit_guard; then
  echo "Groundwork: skipping local commit-identity guard hook because the shared engine owns run_after_24-commit-identity-guard."
else
  run_helper "$commit_guard" "commit-identity guard" "$@" || commit_guard_status=$?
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
if [[ "$git_credential_status" -ne 0 ]]; then
  exit "$git_credential_status"
fi
exit "$commit_guard_status"
