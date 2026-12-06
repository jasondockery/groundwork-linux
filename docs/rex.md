# Rex on Linux

Non-Omarchy Linux machines install [Rex](https://www.superlogical.com/rex), Superlogical's persistent client-server terminal multiplexer built on `libghostty`, using Superlogical's official Linux installer (`https://pkgs.superlogical.com/rex/install.sh`). Unlike the desktop-only Flatpak/browser helpers, Rex installs on Linux desktops, headless servers, and WSL. Omarchy keeps its own package path and is refused here.

## How it installs

`bash bootstrap.sh` copies `install-rex.sh` to `~/.local/lib/groundwork-linux/install-rex.sh` and invokes it from the local `chezmoi apply` hook (`home/run_after_33-groundwork-linux-desktop-apps.sh`). Both `update-all` and `groundwork-update` run that hook.

- **Native package repository (default when root or `sudo` is available on a non-container host):** `install-rex.sh` downloads Superlogical's official `install.sh` to a temporary file, verifies that it is a shell script, and runs it so your distribution's package manager (`apt`, `dnf`, `pacman`, `zypper`, or `apk`) adds Superlogical's repository and installs `rex`. Future updates arrive through your distribution's normal updater.
- **`--user` fallback (unprivileged, no `sudo`, non-interactive without passwordless `sudo`, or inside containers):** `install-rex.sh` passes `--user` to Superlogical's installer, which places `rex` (and `rex-open`) in `~/.local/bin` without root. You can also request this explicitly with `bash install-rex.sh --user`.
- **Update scopes:**
  - `update-all` (`GROUNDWORK_UPDATE_SCOPE=maintenance`) installs Rex when missing, updates a `~/.local/bin/rex` user install, and leaves a system-package install to your distribution's updater.
  - `groundwork-update` (`GROUNDWORK_UPDATE_SCOPE=configuration`) installs Rex when missing and leaves an existing install unchanged.
- **Failure handling:** If downloading or running the upstream installer fails, the helper prints a warning and exits 0 so the rest of `chezmoi apply` continues. The next `update-all` retries Rex. A missing `curl` command still fails before any write.

## Persistent server (`rex server install`)

When systemd is running (`/run/systemd/system` exists and `systemctl` is on `PATH`), `install-rex.sh` runs `rex server install` so your per-user Rex server starts at boot and persistent sessions survive logout and reboot.

When systemd is not running (such as most containers or WSL without systemd), `install-rex.sh` skips `rex server install` and prints the manual command:

```sh
rex server start
```

Connect from a Rex client (macOS, iOS, or another Linux machine) over SSH or Tailscale:

```sh
rex -S ssh://<user>@<host>
```

## Configuration (`~/.config/rex/init.lua`)

`install-rex.sh` creates a clean default `$XDG_CONFIG_HOME/rex/init.lua` (default `~/.config/rex/init.lua`) only when the file does not already exist. Existing user configuration is never overwritten.

After editing `init.lua`, validate and reload it on the host running the Rex server:

```sh
rex config check
rex config reload
```

## Verification (`--doctor`)

Run read-only health checks without mutating the machine:

```sh
bash install-rex.sh --doctor
```

(`--verify` is an alias for `--doctor`.) It checks that `rex` is on `PATH` (or in `~/.local/bin`), prints its version, verifies `~/.config/rex/init.lua` with `rex config check`, and reports whether the systemd user server is active.

## What the fixture tests do not prove

`tests/test_rex.py` stubs `curl`, `sh`, `sudo`, `systemctl`, and `rex`. It does not prove live downloads from `pkgs.superlogical.com`, native `apt`/`dnf`/`pacman`/`apk` package installation, or a live systemd user unit surviving reboot. On a real Linux host, still verify `rex --version`, `rex config check`, and `rex server status` (or `systemctl --user status`) after setup.

## Removal

Groundwork does not uninstall Rex. Remove a system install with your distribution's package manager (`apt`/`dnf`/`pacman`/`apk`), or remove a `--user` install by deleting `~/.local/bin/rex` and `~/.local/bin/rex-open`. To remove the systemd user service first, run `rex server uninstall`. To skip Rex on future applies without removing the hook, delete `~/.local/lib/groundwork-linux/install-rex.sh`.
