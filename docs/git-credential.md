# GitHub HTTPS credentials on Linux

Non-Omarchy Linux machines wire groundwork-core's owner-routed GitHub HTTPS credential scripts (`core/git-credential/setup-github-https.sh` and `core/git-credential/check-github-https.sh`) through `install-git-credential.sh`. The helper logic lives in [groundwork-core `git-credential/README.md`](https://github.com/jasondockery/groundwork-core/blob/main/git-credential/README.md); this repository calls it without duplicating it.

## Owner map

When run with no `--map` flags (including from the apply hook), `install-git-credential.sh` resolves the owner map in this order:

1. `~/.config/groundwork/github-https-accounts.conf` (one `OWNER=ACCOUNT` per line; blank lines, `#` comments, and whitespace around `=` ignored; later lines for the same owner override earlier ones; overlays `jasondockery=jasondockery`) if present — matching the shared `groundwork-mac` engine's per-machine accounts file.
2. Existing `[ghaccount]` mappings in `~/.config/groundwork/github-https.gitconfig` if present, so hook reruns do not clobber custom `--map` selections.
3. Default personal map: `jasondockery=jasondockery`.

Pass one or more `--map OWNER=ACCOUNT` arguments to override the map when running `install-git-credential.sh` directly.

## How it runs

`bash bootstrap.sh` stages `install-git-credential.sh` and `core/git-credential/` into `~/.local/lib/groundwork-linux/` and invokes `install-git-credential.sh` from the local `chezmoi apply` hook (`home/run_after_33-groundwork-linux-desktop-apps.sh`). Both `update-all` and `groundwork-update` run that hook. When the shared `groundwork-mac` engine itself provides `home/run_after_25-github-https-credentials.sh.tmpl` (or `.sh`), the local `run_after_33` hook defers to the engine so two hooks never fight over `github-https.gitconfig` or `owner-credential-helper.sh`.

- **Logged-out accounts or missing `gh`:** Before calling core's setup script, `install-git-credential.sh` checks that `gh` is available and that each mapped account has a token via `gh auth token -h github.com -u <account>`. Any account without a token is reported and skipped so the owner helper is never left active for a logged-out owner (which would return `quit=1` and stop `git`). If no mapped accounts are logged in (or `gh` is missing), any stale `~/.config/groundwork/github-https.gitconfig` is removed and the helper exits 0 so setup, `update-all`, and `groundwork-update` continue.
- **Managed `~/.gitconfig` and rollback on failure:** When `~/.gitconfig` is managed by `chezmoi` or is a symlink and does not yet include `~/.config/groundwork/github-https.gitconfig`, or if core's setup fails verification for any reason, `install-git-credential.sh` restores any prior `github-https.gitconfig` (or removes the unverified new file), warns, and exits 0 so `chezmoi apply` is not aborted and existing pushes keep working.
- **No `insteadOf` rewrites:** Setup never writes `url.*.insteadOf` or `url.*.pushInsteadOf` rewrites. Existing SSH remotes stay untouched.

## Verification (`--doctor`)

Run read-only verification without mutating git config:

```sh
bash install-git-credential.sh --doctor
```

(`--verify` is an alias for `--doctor`.) It calls `core/git-credential/check-github-https.sh` with `--root` for existing `~/code` and `~/worktrees` directories (or explicit `--root DIR` flags).

## Removal

Delete `~/.config/groundwork/github-https.gitconfig`, remove its `include.path` line (`git config --global --unset include.path "$HOME/.config/groundwork/github-https.gitconfig"`), and delete `~/.local/share/groundwork/git-credential/owner-credential-helper.sh`. To stop future applies from running it, remove `~/.local/lib/groundwork-linux/install-git-credential.sh`.
