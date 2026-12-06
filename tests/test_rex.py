"""Rex installer fixtures. Uses stubbed curl, sudo, systemctl, and rex, not the host."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
INSTALLER_URL = 'https://pkgs.superlogical.com/rex/install.sh'

STUB = '''#!/usr/bin/python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ['WRAPPER_FIXTURE'])
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with (root / 'calls').open('a') as log:
    log.write(json.dumps([name, *args]) + '\\n')

if name == 'uname':
    print(os.environ.get('FIXTURE_OS', 'Linux') if args == ['-s'] else 'unexpected')
elif name == 'id':
    print(os.environ.get('FIXTURE_UID', '1000') if args == ['-u'] else '1000')
elif name == 'sudo':
    if args == ['-n', 'true']:
        raise SystemExit(0 if os.environ.get('FIXTURE_SUDO_NOPASSWD') == '1' else 1)
    raise SystemExit(0)
elif name == 'systemctl':
    if args[:2] == ['--user', 'is-active']:
        raise SystemExit(0 if os.environ.get('FIXTURE_SERVER_ACTIVE') == '1' else 3)
    raise SystemExit(0)
elif name == 'curl':
    if os.environ.get('FIXTURE_CURL_FAIL') == '1':
        raise SystemExit(22)
    out = None
    for i, a in enumerate(args):
        if a == '-o' and i + 1 < len(args):
            out = pathlib.Path(args[i + 1])
    body_mode = os.environ.get('FIXTURE_CURL_BODY', 'valid')
    if out is None:
        raise SystemExit('curl expected -o')
    if body_mode == 'empty':
        out.write_text('')
    elif body_mode == 'html':
        out.write_text('<html><body>502 Bad Gateway</body></html>\\n')
    else:
        fail_code = os.environ.get('FIXTURE_INSTALLER_EXIT', '0')
        script_lines = [
            '#!/bin/sh',
            'python3 - "$@" << "PYEOF"',
            'import json, os, pathlib, sys',
            'p = pathlib.Path(os.environ["WRAPPER_FIXTURE"]) / "installer_runs"',
            'with p.open("a") as f:',
            '    f.write(json.dumps(sys.argv[1:]) + chr(10))',
            'PYEOF',
            'if [ "${1:-}" = "--user" ]; then',
            '  mkdir -p "$HOME/.local/bin"',
            '  ln -sf "$WRAPPER_FIXTURE/bin/stub" "$HOME/.local/bin/rex"',
            'else',
            '  ln -sf "$WRAPPER_FIXTURE/bin/stub" "$WRAPPER_FIXTURE/bin/rex"',
            'fi',
            f'exit {fail_code}',
        ]
        out.write_text('\\n'.join(script_lines) + '\\n')
elif name == 'rex':
    if args == ['--version']:
        print('rex 0.4.0')
    elif args == ['config', 'check']:
        raise SystemExit(1 if os.environ.get('FIXTURE_CONFIG_CHECK_FAIL') == '1' else 0)
    elif args == ['server', 'install']:
        raise SystemExit(1 if os.environ.get('FIXTURE_SERVER_INSTALL_FAIL') == '1' else 0)
    elif args == ['server', 'status']:
        raise SystemExit(0 if os.environ.get('FIXTURE_SERVER_ACTIVE') == '1' else 1)
    else:
        raise SystemExit(f'Unexpected rex args: {args}')
elif name == 'omarchy':
    raise SystemExit(0)
else:
    raise SystemExit(f'Unexpected command: {name}')
'''


class RexInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='groundwork-rex-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.tmpdir = self.root / 'tmp'
        self.tmpdir.mkdir()
        stub = self.bin / 'stub'
        stub.write_text(STUB)
        stub.chmod(0o755)
        for name in ('uname', 'id', 'curl', 'systemctl'):
            (self.bin / name).symlink_to(stub)
        for name in ('bash', 'sh', 'mktemp', 'rm', 'mkdir', 'cat', 'chmod', 'dirname', 'head', 'ln'):
            src = shutil.which(name, path='/usr/bin:/bin')
            self.assertIsNotNone(src, f'missing {name}')
            (self.bin / name).symlink_to(src)
        (self.bin / 'python3').symlink_to('/usr/bin/python3')
        self.systemd_dir = self.root / 'run-systemd'
        self.systemd_dir.mkdir()
        self.env = {
            'WRAPPER_FIXTURE': str(self.root),
            'PATH': str(self.bin),
            'HOME': str(self.root),
            'TMPDIR': str(self.tmpdir),
            'GROUNDWORK_OMARCHY_DIR': str(self.root / 'not-omarchy'),
            'GROUNDWORK_SYSTEMD_RUN_DIR': str(self.systemd_dir),
            'GROUNDWORK_DOCKERENV_FILE': str(self.root / 'no-dockerenv'),
            'GROUNDWORK_CONTAINERENV_FILE': str(self.root / 'no-containerenv'),
        }

    def run_installer(self, *args, status=0, script=None):
        target = script or (REPO / 'install-rex.sh')
        result = subprocess.run(['/usr/bin/bash', str(target), *args], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def calls(self):
        log = self.root / 'calls'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def installer_runs(self):
        log = self.root / 'installer_runs'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def rex_calls(self):
        return [call[1:] for call in self.calls() if call[0] == 'rex']

    def config_file(self):
        return self.root / '.config' / 'rex' / 'init.lua'

    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(REPO / 'install-rex.sh')], check=True)

    def test_help_and_invalid_input_have_no_external_effects(self):
        helped = self.run_installer('--help')
        self.assertIn(INSTALLER_URL, helped.stdout)
        self.assertIn('--doctor', helped.stdout)
        self.run_installer('-h')
        self.run_installer('--typo', status=64)
        self.run_installer('install', status=64)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.config_file().exists())

    def test_other_os_and_omarchy_are_refused_before_install(self):
        self.env['FIXTURE_OS'] = 'Darwin'
        result = self.run_installer(status=1)
        self.assertIn('on Linux', result.stderr)
        self.env['FIXTURE_OS'] = 'Linux'
        (self.bin / 'omarchy').symlink_to(self.bin / 'stub')
        result = self.run_installer(status=1)
        self.assertIn('Omarchy', result.stderr)
        (self.bin / 'omarchy').unlink()
        share = self.root / 'omarchy-share'
        share.mkdir()
        self.env['GROUNDWORK_OMARCHY_DIR'] = str(share)
        result = self.run_installer(status=1)
        self.assertIn('Omarchy', result.stderr)
        self.assertEqual(self.installer_runs(), [])
        self.assertFalse(self.config_file().exists())

    def test_system_install_when_sudo_available_and_systemd_active(self):
        (self.bin / 'sudo').symlink_to(self.bin / 'stub')
        self.env['FIXTURE_SUDO_NOPASSWD'] = '1'
        result = self.run_installer()
        self.assertIn('Superlogical', result.stdout)
        self.assertIn('wrote default Rex config', result.stdout)
        self.assertIn('rex server install', result.stdout)
        self.assertEqual(self.installer_runs(), [[]])
        self.assertIn(['server', 'install'], self.rex_calls())
        self.assertTrue(self.config_file().is_file())
        mode = stat.S_IMODE(self.config_file().stat().st_mode)
        self.assertEqual(mode, 0o644)
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_user_fallback_without_sudo_or_in_containers_or_with_flag(self):
        # 1. No sudo binary on PATH -> --user fallback
        result = self.run_installer()
        self.assertIn('for this user', result.stdout)
        self.assertEqual(self.installer_runs(), [['--user']])
        self.assertTrue((self.root / '.local' / 'bin' / 'rex').is_symlink())
        self.assertIn(['server', 'install'], self.rex_calls())

        # 2. Container marker forces --user even with passwordless sudo
        (self.root / '.local' / 'bin' / 'rex').unlink()
        (self.root / 'installer_runs').unlink()
        (self.bin / 'sudo').symlink_to(self.bin / 'stub')
        self.env['FIXTURE_SUDO_NOPASSWD'] = '1'
        dockerenv = self.root / 'dockerenv'
        dockerenv.write_text('')
        self.env['GROUNDWORK_DOCKERENV_FILE'] = str(dockerenv)
        self.run_installer()
        self.assertEqual(self.installer_runs(), [['--user']])

        # 3. Explicit --user flag forces --user even outside container with sudo
        dockerenv.unlink()
        (self.root / '.local' / 'bin' / 'rex').unlink()
        (self.root / 'installer_runs').unlink()
        self.run_installer('--user')
        self.assertEqual(self.installer_runs(), [['--user']])

    def test_headless_and_wsl_still_install_rex(self):
        config = self.root / '.config' / 'chezmoi'
        config.mkdir(parents=True)
        (config / 'chezmoi.toml').write_text('[data]\nheadless = true\n')
        self.env['WSL_DISTRO_NAME'] = 'Ubuntu'
        result = self.run_installer()
        self.assertIn('installed or updated Rex', result.stdout)
        self.assertEqual(self.installer_runs(), [['--user']])
        self.assertTrue(self.config_file().is_file())

    def test_existing_init_lua_is_never_overwritten(self):
        xdg = self.root / 'custom-xdg'
        self.env['XDG_CONFIG_HOME'] = str(xdg)
        cfg = xdg / 'rex' / 'init.lua'
        cfg.parent.mkdir(parents=True)
        user_content = '-- my personal rex config\nrex.set("resume.trust.codex", true)\n'
        cfg.write_text(user_content)
        result = self.run_installer()
        self.assertIn('keeping existing Rex config', result.stdout)
        self.assertEqual(cfg.read_text(), user_content)

    def test_systemd_missing_skips_server_install_and_prints_manual_command(self):
        self.systemd_dir.rmdir()
        result = self.run_installer()
        self.assertIn('systemd is not running', result.stdout)
        self.assertIn('rex server start', result.stdout)
        self.assertNotIn(['server', 'install'], self.rex_calls())

    def test_server_install_failure_warns_and_continues(self):
        self.env['FIXTURE_SERVER_INSTALL_FAIL'] = '1'
        result = self.run_installer()
        self.assertIn("'rex server install' did not complete", result.stderr)
        self.assertIn(['server', 'install'], self.rex_calls())

    def test_configuration_scope_keeps_installed_rex_and_maintenance_updates_user_install(self):
        # First install in user mode
        self.run_installer()
        self.assertEqual(len(self.installer_runs()), 1)

        # Configuration-only apply keeps installed Rex without re-running installer
        self.env['GROUNDWORK_UPDATE_SCOPE'] = 'configuration'
        cfg_run = self.run_installer()
        self.assertIn('Configuration-only apply: keeping the installed Rex', cfg_run.stdout)
        self.assertEqual(len(self.installer_runs()), 1)

        # Maintenance apply updates user-installed ~/.local/bin/rex
        self.env['GROUNDWORK_UPDATE_SCOPE'] = 'maintenance'
        maint_run = self.run_installer()
        self.assertIn('installed or updated Rex for this user', maint_run.stdout)
        self.assertEqual(len(self.installer_runs()), 2)

        # System-installed rex is kept during maintenance apply
        (self.root / '.local' / 'bin' / 'rex').unlink()
        (self.bin / 'rex').symlink_to(self.bin / 'stub')
        sys_run = self.run_installer()
        self.assertIn('keeping system-installed Rex', sys_run.stdout)
        self.assertEqual(len(self.installer_runs()), 2)

    def test_missing_curl_fails_before_config_write(self):
        (self.bin / 'curl').unlink()
        result = self.run_installer(status=1)
        self.assertIn('needs curl', result.stderr)
        self.assertFalse(self.config_file().exists())

    def test_download_or_installer_failures_continue_apply_and_clean_tmp(self):
        scenarios = [
            ('curl_fail', {'FIXTURE_CURL_FAIL': '1'}),
            ('empty_body', {'FIXTURE_CURL_BODY': 'empty'}),
            ('html_body', {'FIXTURE_CURL_BODY': 'html'}),
            ('installer_exit', {'FIXTURE_INSTALLER_EXIT': '1'}),
        ]
        for label, extra in scenarios:
            with self.subTest(label=label):
                for key in ('FIXTURE_CURL_FAIL', 'FIXTURE_CURL_BODY', 'FIXTURE_INSTALLER_EXIT'):
                    self.env.pop(key, None)
                self.env.update(extra)
                user_rex = self.root / '.local' / 'bin' / 'rex'
                if user_rex.exists() or user_rex.is_symlink():
                    user_rex.unlink()
                result = self.run_installer()
                self.assertIn("Rex wasn't installed or updated", result.stderr)
                self.assertIn('rest of the apply continues', result.stderr)
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_doctor_is_read_only_and_reports_health_and_failures(self):
        # Missing rex -> fails without mutating anything
        missing = self.run_installer('--doctor', status=1)
        self.assertIn('rex is not installed', missing.stderr)
        self.assertFalse(self.config_file().exists())
        self.assertEqual(self.installer_runs(), [])

        # Installed rex + config + active server -> passes
        (self.bin / 'rex').symlink_to(self.bin / 'stub')
        self.config_file().parent.mkdir(parents=True)
        self.config_file().write_text('-- ok\n')
        self.env['FIXTURE_SERVER_ACTIVE'] = '1'
        ok = self.run_installer('--verify')
        self.assertIn('rex 0.4.0', ok.stdout)
        self.assertIn("'rex config check' passed", ok.stdout)
        self.assertIn('systemd user server is active', ok.stdout)

        # Invalid config -> fails
        self.env['FIXTURE_CONFIG_CHECK_FAIL'] = '1'
        bad = self.run_installer('--doctor', status=1)
        self.assertIn("'rex config check' failed", bad.stderr)

    def test_engine_hook_runs_rex_and_skips_missing_helper(self):
        hook = REPO / 'engine-hooks/run_after_33-groundwork-linux-desktop-apps.sh'
        missing = self.run_installer(script=hook)
        self.assertIn('only skips Rex', missing.stderr)

        self.env['GROUNDWORK_LINUX_REX'] = str(REPO / 'install-rex.sh')
        helped = self.run_installer('--help', script=hook)
        self.assertIn(INSTALLER_URL, helped.stdout)
        self.assertEqual(self.installer_runs(), [])


if __name__ == '__main__':
    unittest.main()
