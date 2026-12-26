# GitHub HTTPS credentials on Linux

Non-Omarchy Linux machines wire groundwork-core's owner-routed GitHub HTTPS credential scripts (`core/git-credential/setup-github-https.sh` and `core/git-credential/check-github-https.sh`) through `install-git-credential.sh`. The helper logic lives in [groundwork-core `git-credential/README.md`](https://github.com/jasondockery/groundwork-core/blob/main/git-credential/README.md); this repository calls it without duplicating it.

## Default owner map

Personal non-Omarchy Linux machines default to `--map jasondockery=jasondockery`. Pass one or more `--map OWNER=ACCOUNT` arguments to override the map when running `install-git-credential.sh` directly.

## How it runs

`bash bootstrap.sh` stages `install-git-credential.sh` and `core/git-credential/` into `~/.local/lib/groundwork-linux/` and invokes `install-git-credential.sh` from the local `chezmoi apply` hook (`home/run_after_33-groundwork-linux-desktop-apps.sh`). Both `update-all` and `groundwork-update` run that hook.

- **Logged-out accounts or missing `gh`:** Before calling core's setup script, `install-git-credential.sh` checks that `gh` is available and that each mapped account has a token via `gh auth token -h github.com -u <account>`. Any account without a token is reported and skipped so the owner helper is never left active for a logged-out owner (which would return `quit=1` and stop `git`). If no mapped accounts are logged in (or `gh` is missing), any stale `~/.config/groundwork/github-https.gitconfig` is removed and the helper exits 0 so setup, `update-all`, and `groundwork-update` continue.
- **Managed `~/.gitconfig`:** When `~/.gitconfig` is managed by `chezmoi` or is a symlink and does not yet include `~/.config/groundwork/github-https.gitconfig`, core's setup prints the `[include]` block to add to the source (see "Managed gitconfigs" in groundwork-core's `git-credential/README.md`) without editing `~/.gitconfig`. `install-git-credential.sh` warns and continues so `chezmoi apply` is not aborted.
- **No `insteadOf` rewrites:** Setup never writes `url.*.insteadOf` or `url.*.pushInsteadOf` rewrites. Existing SSH remotes stay untouched.

## Verification (`--doctor`)

Run read-only verification without mutating git config:

```sh
bash install-git-credential.sh --doctor
```

(`--verify` is an alias for `--doctor`.) It calls `core/git-credential/check-github-https.sh` with `--root` for existing `~/code` and `~/worktrees` directories (or explicit `--root DIR` flags).

## Removal

Delete `~/.config/groundwork/github-https.gitconfig`, remove its `include.path` line (`git config --global --unset include.path "$HOME/.config/groundwork/github-https.gitconfig"`), and delete `~/.local/share/groundwork/git-credential/owner-credential-helper.sh`. To stop future applies from running it, remove `~/.local/lib/groundwork-linux/install-git-credential.sh`.
