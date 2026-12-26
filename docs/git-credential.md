# GitHub HTTPS credentials and `gh` wrapper on Linux

Non-Omarchy Linux machines wire groundwork-core's owner-routed GitHub HTTPS credential scripts (`core/git-credential/setup-github-https.sh`, `core/git-credential/check-github-https.sh`, and `core/git-credential/gh-owner-wrapper.sh`) through `install-git-credential.sh`. The helper and wrapper logic live in [groundwork-core `git-credential/README.md`](https://github.com/jasondockery/groundwork-core/blob/main/git-credential/README.md); this repository calls them without duplicating them.

## Owner map

When run with no `--map` flags (including from the apply hook), `install-git-credential.sh` resolves the owner map in this order:

1. `~/.config/groundwork/github-https-accounts.conf` (one `OWNER=ACCOUNT` per line; blank lines, `#` comments, and whitespace around `=` ignored; later lines for the same owner override earlier ones; overlays `jasondockery=jasondockery`) if present — matching the shared `groundwork-mac` engine's per-machine accounts file.
2. Existing `[ghaccount]` mappings in `~/.config/groundwork/github-https.gitconfig` if present, so hook reruns do not clobber custom `--map` selections.
3. Default personal map: `jasondockery=jasondockery`.

Pass one or more `--map OWNER=ACCOUNT` arguments to override the map when running `install-git-credential.sh` directly.

## How it runs

`bash bootstrap.sh` checks out the shared `groundwork-mac` engine's pinned `core` submodule via `home/dot_local/share/groundwork/lib/checkout-core.sh` when present (matching `bootstrap-mac.sh`), stages `install-git-credential.sh` and `core/git-credential/` into `~/.local/lib/groundwork-linux/`, and invokes `install-git-credential.sh` from the local `chezmoi apply` hook (`home/run_after_33-groundwork-linux-desktop-apps.sh`). Both `update-all` and `groundwork-update` run that hook. The local `run_after_33` hook defers to the shared engine's `home/run_after_25-github-https-credentials.sh.tmpl` (or `.sh`) only when the engine's `core/git-credential/gh-owner-wrapper.sh` is checked out and the engine installer passes `--install-gh-wrapper`; otherwise `run_after_33` runs `install-git-credential.sh` (which is idempotent) so `~/.local/bin/gh` is still installed when the engine checkout is on an older `core` pin or its `core` submodule is absent.

- **Logged-out accounts or missing `gh`:** Before calling core's setup script, `install-git-credential.sh` checks that `gh` is available and that each mapped account has a token via `gh auth token -h github.com -u <account>`. Any account without a token is reported and skipped so the owner helper is never left active for a logged-out owner (which would return `quit=1` and stop `git`). If no mapped accounts are logged in (or `gh` is missing), any stale `~/.config/groundwork/github-https.gitconfig` is removed and the helper exits 0 so setup, `update-all`, and `groundwork-update` continue.
- **Managed `~/.gitconfig` and rollback on failure:** When `~/.gitconfig` is managed by `chezmoi` or is a symlink and does not yet include `~/.config/groundwork/github-https.gitconfig`, or if core's setup fails verification for any reason, `install-git-credential.sh` restores any prior `github-https.gitconfig` (or removes the unverified new file), warns, and exits 0 so `chezmoi apply` is not aborted and existing pushes keep working.
- **Owner-routed `gh` wrapper (`~/.local/bin/gh`):** `install-git-credential.sh` passes `--install-gh-wrapper ~/.local/bin` to `setup-github-https.sh`, installing `core/git-credential/gh-owner-wrapper.sh` atomically at `~/.local/bin/gh` (mode `0755`). Setup is idempotent, refuses to overwrite an existing non-Groundwork `~/.local/bin/gh` file or symlink (surfacing core's message and letting the rest of `chezmoi apply` continue), and still records the real `gh` binary in `github-https.gitconfig`. Existing `gh auth ...` commands and explicit `GH_TOKEN`/`GITHUB_TOKEN` values pass through unchanged.
- **`PATH` ordering:** `~/.local/bin` is the standard Linux user binary directory placed on `PATH` by Ubuntu/Debian/WSL `~/.profile` (ahead of `/usr/local/bin` and `/usr/bin`) and by the shared `groundwork-mac` engine's `~/.zprofile` and `~/.zshrc` for both interactive shells and non-interactive agent sessions. If a tool manager such as `mise` manages `gh` and prepends `~/.local/share/mise/shims` ahead of `~/.local/bin`, `--doctor` reports that shadowing so `~/.local/bin` can be placed earlier on `PATH`.
- **No `insteadOf` rewrites:** Setup never writes `url.*.insteadOf` or `url.*.pushInsteadOf` rewrites. Existing SSH remotes stay untouched.

## Verification (`--doctor`)

Run read-only verification without mutating git config:

```sh
bash install-git-credential.sh --doctor
```

(`--verify` is an alias for `--doctor`.) It calls `core/git-credential/check-github-https.sh` with `--root` for existing `~/code` and `~/worktrees` directories (or explicit `--root DIR` flags) — checking each repository against its own GitHub owner's mapped account — and verifies that the Groundwork `gh` wrapper is installed at `~/.local/bin/gh` and is the first `gh` on `PATH`.

## Removal

Delete `~/.config/groundwork/github-https.gitconfig`, remove its `include.path` line (`git config --global --unset include.path "$HOME/.config/groundwork/github-https.gitconfig"`), delete `~/.local/share/groundwork/git-credential/owner-credential-helper.sh`, and delete `~/.local/bin/gh` (if it is the Groundwork wrapper). To stop future applies from running it, remove `~/.local/lib/groundwork-linux/install-git-credential.sh`.
