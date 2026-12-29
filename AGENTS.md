# Agents

Universal engineering invariants live in `.compass/COMPASS.md`, with on-demand procedures in `skills/`. Verify the Compass projection with `node .compass/check-compass.mjs`.

## Ownership and Boundaries

- This repo owns the non-Omarchy Linux entry point and OS-specific guidance. **Never apply this environment to Omarchy.**
- The shared provisioning engine lives in `groundwork-mac`; change managed files there instead of copying them here.
- Shared operational docs and tailnet policy live in [groundwork-core](https://github.com/jasondockery/groundwork-core) (`core/` submodule). Keep original `groundwork` unchanged for curriculum and historical context.
- Commit identity guard: `install-commit-guard.sh` delegates to `core/commit-guard/install-commit-guard.sh` (never duplicate hook dispatch or `includeIf` logic), and `run_after_33` defers when `groundwork-mac` owns `run_after_24-commit-identity-guard`. Docs: `docs/commit-identity.md`.

## Desktop and Migration Invariants

- **Brave browser:** Install from this repo using `core/browser/brave.json` as the single source of truth for browser choice, policy overrides, and extension offers (render that file; do not keep a second copy). Brave becomes the default browser once, automatically, after a throwaway-profile launch check passes, only when the current default is unset or the distro's stock browser (`core/docs/browser.md`, "Setting the default"). Any other default only gets the offer; saved decline and `brave-default-set` are respected; no desktop session defers. Do not return to offer-only.
- **Conventions and tools:** Follow Omarchy keybindings and conventions where they fit. Keep T3 Code Nightly and Herdr available through the shared engine with local provider authentication. Do not restore old Groundwork shortcuts from historical docs.
- **CLI and migration safety:** Parse arguments before side effects (`--help` and invalid input must not mutate anything). Preserve local configuration, SSH credentials, Git identities, and old checkouts during migration.

## Verification and CI Budget

- Run locally:
  - `bash -n bootstrap.sh install-*.sh engine-hooks/run_after_33-groundwork-linux-desktop-apps.sh`
  - `python3 -B -m unittest discover -s tests -v`
  - `node .compass/check-compass.mjs`
- Never claim native desktop, package, or cross-machine acceptance from fixtures.
- The blocking CI tier (`CI` / `wrapper`) has a 5-minute wall-clock budget; if it approaches or exceeds budget, shard by measured duration, select affected tests, or slim the suite (see `skills/verification/SKILL.md`) rather than raising the budget or job timeout.
