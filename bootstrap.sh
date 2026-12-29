#!/usr/bin/env bash
set -euo pipefail

ENGINE_DESKTOP_HOOK=home/run_after_33-groundwork-linux-desktop-apps.sh

usage() {
  echo "Usage: $0 [--prepare-only] [--with-git-filter-repo]"
  echo "Prepare the shared Groundwork engine, then run its Linux setup."
  echo "Setup registers an apply hook for FreeTube, EasyEffects, Brave, Rex, GitHub HTTPS credentials, and the commit identity guard."
  echo "--prepare-only clones the engine and prints preview steps without applying it."
  echo "--with-git-filter-repo installs git-filter-repo for your user with pipx, never with root. It is off by default."
  echo "See docs/git-filter-repo.md."
}

ignore_engine_desktop_hook() {
  local exclude="$engine_dir/.git/info/exclude"
  mkdir -p "$(dirname "$exclude")"
  if [[ -s "$exclude" && -n "$(tail -c 1 "$exclude")" ]]; then
    printf '\n' >>"$exclude"
  fi
  if [[ ! -f "$exclude" ]] || ! grep -qxF "$ENGINE_DESKTOP_HOOK" "$exclude"; then
    printf '%s\n' "$ENGINE_DESKTOP_HOOK" >>"$exclude"
  fi
}

install_linux_desktop_apps() {
  local script_dir helper easyeffects_helper brave_helper rex_helper git_cred_helper commit_guard_helper
  local spec_src spec_dest git_cred_src git_cred_dest commit_guard_src commit_guard_dest hook_src hook_dest lib f
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  lib="${HOME}/.local/lib/groundwork-linux"
  mkdir -p "$lib"
  helper="${lib}/install-desktop-apps.sh"
  easyeffects_helper="${lib}/install-easyeffects.sh"
  brave_helper="${lib}/install-brave.sh"
  rex_helper="${lib}/install-rex.sh"
  git_cred_helper="${lib}/install-git-credential.sh"
  commit_guard_helper="${lib}/install-commit-guard.sh"
  spec_src="${script_dir}/core/browser/brave.json"
  spec_dest="${lib}/brave.json"
  git_cred_src="${script_dir}/core/git-credential"
  git_cred_dest="${lib}/git-credential"
  commit_guard_src="${script_dir}/core/commit-guard"
  commit_guard_dest="${lib}/commit-guard"
  if [[ ! -f "$spec_src" ]]; then
    echo "The core submodule is missing browser/brave.json. Run git submodule update --init core, then rerun this entry point." >&2
    exit 1
  fi
  for f in setup-github-https.sh check-github-https.sh owner-credential-helper.sh gh-owner-wrapper.sh github-https-lib.sh; do
    if [[ ! -f "${git_cred_src}/${f}" ]]; then
      echo "The core submodule is missing git-credential/${f}. Run git submodule update --init core, then rerun this entry point." >&2
      exit 1
    fi
  done
  for f in install-commit-guard.sh commit-identity-guard.sh owner-remote-patterns; do
    if [[ ! -f "${commit_guard_src}/${f}" ]]; then
      echo "The core submodule is missing commit-guard/${f}. Run git submodule update --init core, then rerun this entry point." >&2
      exit 1
    fi
  done
  cp "${script_dir}/install-desktop-apps.sh" "$helper"
  cp "${script_dir}/install-easyeffects.sh" "$easyeffects_helper"
  cp "${script_dir}/install-brave.sh" "$brave_helper"
  cp "${script_dir}/install-rex.sh" "$rex_helper"
  cp "${script_dir}/install-git-credential.sh" "$git_cred_helper"
  cp "${script_dir}/install-commit-guard.sh" "$commit_guard_helper"
  cp "$spec_src" "$spec_dest"
  mkdir -p "$git_cred_dest" "$commit_guard_dest"
  for f in setup-github-https.sh check-github-https.sh owner-credential-helper.sh gh-owner-wrapper.sh github-https-lib.sh; do
    cp "${git_cred_src}/${f}" "${git_cred_dest}/${f}"
  done
  for f in install-commit-guard.sh commit-identity-guard.sh owner-remote-patterns; do
    cp "${commit_guard_src}/${f}" "${commit_guard_dest}/${f}"
  done
  chmod 755 "$helper" "$easyeffects_helper" "$brave_helper" "$rex_helper" "$git_cred_helper" "$commit_guard_helper" \
    "${git_cred_dest}/setup-github-https.sh" \
    "${git_cred_dest}/check-github-https.sh" \
    "${git_cred_dest}/owner-credential-helper.sh" \
    "${git_cred_dest}/gh-owner-wrapper.sh" \
    "${commit_guard_dest}/install-commit-guard.sh" \
    "${commit_guard_dest}/commit-identity-guard.sh"
  chmod 644 "$spec_dest" "${git_cred_dest}/github-https-lib.sh" "${commit_guard_dest}/owner-remote-patterns"
  hook_src="${script_dir}/engine-hooks/run_after_33-groundwork-linux-desktop-apps.sh"
  hook_dest="${engine_dir}/${ENGINE_DESKTOP_HOOK}"
  mkdir -p "$(dirname "$hook_dest")"
  cp "$hook_src" "$hook_dest"
  chmod 755 "$hook_dest"
  ignore_engine_desktop_hook
  printf 'Registered the Linux desktop apply hook at %s\n' "$hook_dest"
}

prepare_only=0
with_git_filter_repo=0
for arg in "$@"; do
  case "$arg" in
    --prepare-only) prepare_only=1 ;;
    --with-git-filter-repo) with_git_filter_repo=1 ;;
    --help | -h) usage; exit 0 ;;
    *) echo "Unknown argument: $arg" >&2; usage >&2; exit 64 ;;
  esac
done

[[ $(uname -s) == Linux ]] || { echo "Run this entry point on Linux." >&2; exit 1; }
if command -v omarchy >/dev/null 2>&1 || [[ -d /usr/share/omarchy ]]; then
  echo "Omarchy owns this environment. Use groundwork-omarchy-mac-arm64 on Apple Silicon." >&2
  exit 1
fi

command -v git >/dev/null 2>&1 || { echo "Install Git with this OS's package manager first." >&2; exit 1; }
if [[ $prepare_only -eq 0 ]] && ! command -v chezmoi >/dev/null 2>&1; then
  echo "Install chezmoi first using https://www.chezmoi.io/install/; then rerun this entry point." >&2
  exit 1
fi

engine_dir=${GROUNDWORK_ENGINE_DIR:-$HOME/code/groundwork-mac}
engine_url=${GROUNDWORK_REPO_URL:-https://github.com/jasondockery/groundwork-mac.git}
if [[ -e $engine_dir ]]; then
  [[ $(git -C "$engine_dir" rev-parse --show-toplevel) == "$engine_dir" ]] || {
    echo "The engine path must be its own Git checkout: $engine_dir" >&2; exit 1;
  }
  [[ $(git -C "$engine_dir" remote get-url origin) == "$engine_url" ]] || {
    echo "The engine origin differs from the selected URL; inspect it before continuing." >&2; exit 1;
  }
  if ! engine_status=$(git -C "$engine_dir" status --porcelain); then
    echo "Cannot inspect the engine's Git status. Repair it before setup." >&2
    exit 1
  fi
  if [[ "$engine_status" == "?? $ENGINE_DESKTOP_HOOK" ]]; then
    ignore_engine_desktop_hook
    echo "Groundwork: ignoring the local Linux desktop engine hook so the engine checkout stays clean."
    if ! engine_status=$(git -C "$engine_dir" status --porcelain); then
      echo "Cannot inspect the engine's Git status. Repair it before setup." >&2
      exit 1
    fi
  fi
  [[ -z $engine_status ]] || {
    echo "The engine has local edits. Preserve and reconcile them before setup." >&2; exit 1;
  }
else
  mkdir -p "$(dirname "$engine_dir")"
  git clone "$engine_url" "$engine_dir"
fi

if [[ $prepare_only -eq 1 ]]; then
  printf 'Prepared engine at %s. No configuration was applied.\n' "$engine_dir"
  printf 'Read docs/migration.md, then initialize, preview, and apply that source explicitly.\n'
  exit 0
fi

# Opt-in only: a default run never installs git-filter-repo. The helper installs per
# user with no root and never runs a history rewrite. See docs/git-filter-repo.md.
if [[ $with_git_filter_repo -eq 1 ]]; then
  bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install-git-filter-repo.sh"
fi

# git clone does not initialize the engine's pinned core submodule. Check it out
# before chezmoi apply when the engine provides checkout-core.sh (matching bootstrap-mac.sh).
core_checkout="${engine_dir}/home/dot_local/share/groundwork/lib/checkout-core.sh"
if [[ -f "$core_checkout" ]]; then
  bash "$core_checkout" "$engine_dir"
fi

# Register the desktop hook before apply so this run and later update-all runs
# execute it. chezmoi apply is what update-all uses for declared tools.
install_linux_desktop_apps
exec chezmoi --source "$engine_dir" init --apply
