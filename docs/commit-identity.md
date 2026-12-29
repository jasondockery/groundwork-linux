# Commit identity guard on Linux

Non-Omarchy Linux machines wire groundwork-core's commit identity guard installer (`core/commit-guard/install-commit-guard.sh`) through `install-commit-guard.sh`. The contract and canonical implementation live in [groundwork-core `docs/commit-identity.md`](https://github.com/jasondockery/groundwork-core/blob/main/docs/commit-identity.md) and [`commit-guard/README.md`](https://github.com/jasondockery/groundwork-core/blob/main/commit-guard/README.md); this repository delegates to them without duplicating hook dispatch or `includeIf` logic.

## Usage

Run `install-commit-guard.sh` directly with one or more GitHub owners (or an `--accounts-file` + `--account` pair):

```sh
bash install-commit-guard.sh \
  --owner example-user \
  --accounts-file ~/.config/groundwork/github-https-accounts.conf \
  --account example-user \
  --user-email alice@example.com \
  --user-name "Alice Example" \
  --claude-attribution
```

Supported options (forwarded to `core/commit-guard/install-commit-guard.sh`):

- `--owner OWNER` (repeatable): GitHub owner to guard.
- `--accounts-file PATH --account ACCOUNT`: parse `OWNER=ACCOUNT` lines and guard every owner mapped to `ACCOUNT`.
- `--guard PATH`: absolute path to `commit-identity-guard.sh` (defaults to the staged `~/.local/lib/groundwork-linux/commit-guard/commit-identity-guard.sh` when executable, falling back to the checkout's `core/commit-guard/commit-identity-guard.sh`).
- `--user-email EMAIL` / `--user-name NAME`: write `[user]` alongside `[core] hooksPath` in `~/.config/groundwork/commit-guard.gitconfig`.
- `--claude-attribution` / `--no-claude-attribution`: default ensures Claude Code `attribution.commit` and `attribution.pr` are empty strings; pass `--no-claude-attribution` to skip Claude Code settings.
- `--doctor` / `--check` / `--verify`: read-only verification of git >= 2.36, hook dispatcher and symlinks, `commit-guard.gitconfig`, scoped `includeIf` rules, absence of conflicting global `core.hooksPath`, Claude Code attribution, and denylist status.

## Non-interactive bootstrap and engine ownership

`bash bootstrap.sh` stages `install-commit-guard.sh` and `core/commit-guard/` into `~/.local/lib/groundwork-linux/` and invokes `install-commit-guard.sh` from the local `chezmoi apply` hook (`home/run_after_33-groundwork-linux-desktop-apps.sh`). Both `update-all` and `groundwork-update` run that hook.

- **Shared engine deferral and coexistence:** When the shared `groundwork-mac` engine checkout provides `home/run_after_24-commit-identity-guard*` (invoking `commit-identity-install.sh`, `commit-identity-guard.sh`, or `install-commit-guard.sh`) alongside `core/commit-guard/commit-identity-guard.sh`, or when `~/.config/groundwork/commit-guard.gitconfig` sets `core.hooksPath` to `~/.config/groundwork/git-hooks` (or `~/.config/groundwork/git-hooks/pre-commit` / `commit-identity-guard.sh` is active without a standalone `~/.config/groundwork/hooks/dispatch`), `run_after_33` defers to `run_after_24` so two installers never fight over hooks or `includeIf` entries. Running `install-commit-guard.sh` directly on a `groundwork-mac`-managed host soft-skips cleanly (exit 0) in non-interactive flagless setup mode and refuses (exit 1) with a message pointing to `chezmoi` / `groundwork-update` and `groundwork-doctor --commit-identity` in explicit CLI setup or `--doctor` mode (unless `~/.config/groundwork/hooks/dispatch` targets the engine's `core/commit-guard/commit-identity-guard.sh` and the engine provides an executable `core/commit-guard/install-commit-guard.sh`, in which case `--doctor` delegates to it).
- **Safe soft-skip when unconfigured:** When `install-commit-guard.sh` runs without `--owner` or `--accounts-file`/`--account`, it reads optional machine-local settings from `~/.config/groundwork/commit-guard.conf` (`owner=`, `accounts_file=`, `account=`, `guard=`, `user_email=`, `user_name=`, `claude_attribution=true|false`). If no owner or accounts are configured yet, setup prints a notice and exits 0 so fresh non-interactive `bootstrap.sh` runs never break.
- **Opt-out:** Create `~/.config/groundwork/commit-guard-off` to opt out persistently (or set `GROUNDWORK_COMMIT_GUARD=off` for a single git command).

## Verification (`--doctor`)

Run read-only verification without mutating git config:

```sh
bash install-commit-guard.sh --owner example-user --doctor
```

When `~/.config/groundwork/commit-guard.conf` is configured, `bash install-commit-guard.sh --doctor` (or `--check` / `--verify`) reads it automatically.

## Removal

Delete `~/.config/groundwork/commit-guard.gitconfig` and `~/.config/groundwork/hooks`, remove any `includeIf "hasconfig:remote.*.url:..."` entries pointing at `~/.config/groundwork/commit-guard.gitconfig` from your global git config, and remove `~/.config/groundwork/commit-guard.conf` if present. To stop future applies from running the local wrapper, remove `~/.local/lib/groundwork-linux/install-commit-guard.sh`.
