"""GitHub HTTPS credential wrapper tests using real git, temp HOME, and fake gh.

Never touches the real HOME or the network (every proxy points at a closed local port).
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'install-git-credential.sh'
HOOK = REPO / 'engine-hooks' / 'run_after_33-groundwork-linux-desktop-apps.sh'
DEAD = 'http://127.0.0.1:9'

# Fake gh matching groundwork-core's git-credential contract.
FAKE_GH = r'''#!/bin/sh
case "$1 $2" in
  "auth token")
    u=; while [ $# -gt 0 ]; do case "$1" in -u|--user) u=$2 ;; esac; shift; done
    case " $FAKE_GH_ACCOUNTS " in *" $u "*) echo "tok-$u" ;; *) exit 1 ;; esac ;;
  "auth status")
    for a in $FAKE_GH_ACCOUNTS; do
      echo "  ✓ Logged in to github.com account $a (keyring)"
    done ;;
  "auth check-env"|"pr view")
    printf 'GH_TOKEN=%s|GITHUB_TOKEN=%s\n' "${GH_TOKEN:-}" "${GITHUB_TOKEN:-}" ;;
  "auth git-credential")
    [ "$3" = get ] || exit 0
    cat >/dev/null
    set -- $FAKE_GH_ACCOUNTS
    [ $# -gt 0 ] || exit 0
    printf 'username=%s\npassword=tok-%s\n' "$1" "$1" ;;
  "config get")
    [ "$3" = git_protocol ] && [ -f "$FAKE_GH_STATE/proto" ] && cat "$FAKE_GH_STATE/proto" || exit 1 ;;
  "config set")
    shift 2
    echo "$2" > "$FAKE_GH_STATE/proto" ;;
  *) exit 2 ;;
esac
'''

# Fake fallback credential helper representing a user's existing git credential setup.
FAKE_EXISTING_HELPER = r'''#!/bin/sh
[ "$1" = get ] || exit 0
cat >/dev/null
printf 'username=existing-user\npassword=tok-existing\n'
'''


class GitCredentialWrapperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='groundwork-git-cred-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        # Symlink only the standard tools we need so a host /usr/bin/omarchy
        # binary cannot leak onto PATH during local test runs.
        for tool in (
            'bash', 'sh', 'git', 'uname', 'dirname', 'tr', 'sed', 'cut',
            'sort', 'od', 'cmp', 'mv', 'rm', 'ln', 'mkdir', 'cat', 'chmod',
            'mktemp', 'find', 'env', 'head', 'grep', 'printf', 'dd',
        ):
            src = shutil.which(tool, path='/usr/bin:/bin')
            if src:
                (self.bin / tool).symlink_to(src)
        self.gh = self.bin / 'gh'
        self.gh.write_text(FAKE_GH)
        self.gh.chmod(0o755)
        self.existing_helper = self.bin / 'existing-helper'
        self.existing_helper.write_text(FAKE_EXISTING_HELPER)
        self.existing_helper.chmod(0o755)
        # chezmoi exits 1 by default: global gitconfig is unmanaged.
        self.chezmoi = self.bin / 'chezmoi'
        self.chezmoi.write_text('#!/bin/sh\nexit 1\n')
        self.chezmoi.chmod(0o755)
        self.gitconfig = self.root / 'gitconfig'
        self.sysconfig = self.root / 'sysconfig'
        self.sysconfig.write_text('')
        self.owned = self.root / 'config' / 'groundwork' / 'github-https.gitconfig'
        self.local_bin = self.root / '.local' / 'bin'
        self.wrapper = self.local_bin / 'gh'
        self.env = {
            'PATH': f'{self.local_bin}:{self.bin}',
            'HOME': str(self.root),
            'XDG_CONFIG_HOME': str(self.root / 'config'),
            'XDG_DATA_HOME': str(self.root / 'data'),
            'GNUPGHOME': str(self.root / 'gnupg'),
            'TMPDIR': str(self.root),
            'GIT_CONFIG_GLOBAL': str(self.gitconfig),
            'GIT_CONFIG_SYSTEM': str(self.sysconfig),
            'GIT_CONFIG_PARAMETERS': f"'http.proxy={DEAD}' 'https.proxy={DEAD}'",
            'HTTPS_PROXY': DEAD,
            'HTTP_PROXY': DEAD,
            'ALL_PROXY': DEAD,
            'NO_PROXY': '',
            'GIT_TERMINAL_PROMPT': '0',
            'GROUNDWORK_OMARCHY_DIR': str(self.root / 'not-omarchy'),
            # Isolate from host /usr/bin/gh and /opt/homebrew/bin/gh while
            # letting self.gh stand in for the trusted system gh binary.
            'GROUNDWORK_GH_TRUSTED_PATHS': str(self.gh),
            'FAKE_GH_STATE': str(self.root),
            'FAKE_GH_ACCOUNTS': 'jasondockery',
        }

    def run_script(self, *args, status=0, script=None, env=None):
        target = script or SCRIPT
        result = subprocess.run(
            ['/usr/bin/bash', str(target), *args],
            env=env or self.env,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def git(self, *args, input_text=None, cwd=None, env=None):
        return subprocess.run(
            ['git', *args],
            env=env or self.env,
            cwd=cwd or self.root,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def fill(self, path, cwd=None):
        return self.git(
            'credential', 'fill',
            cwd=cwd,
            input_text=f'protocol=https\nhost=github.com\npath={path}\n\n',
        )

    def assert_no_instead_of(self):
        cfg = self.git('config', '--global', '--includes', '--list')
        self.assertNotIn('insteadof', cfg.stdout.lower(), cfg.stdout)
        if self.owned.exists():
            self.assertNotIn('insteadof', self.owned.read_text().lower())

    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(SCRIPT)], check=True)

    def test_help_and_invalid_input_have_no_side_effects(self):
        helped = self.run_script('--help')
        self.assertIn('jasondockery=jasondockery', helped.stdout)
        self.assertIn('--doctor', helped.stdout)
        self.run_script('-h')
        self.run_script('--typo', status=64)
        self.run_script('--map', status=64)
        self.run_script('--map', 'missing-equals', status=64)
        self.run_script('--map', 'jasondockery=', status=64)
        self.run_script('--map', '=jasondockery', status=64)
        self.run_script('--map', '123=jasondockery', status=64)
        self.run_script('--map', 'jasondockery=-bad', status=64)
        self.run_script('--map', 'a=b=c', status=64)
        self.run_script('--map', 'jasondockery=jasondockery', '--map', 'JASONDOCKERY=jasondockery', status=64)
        self.run_script('--root', status=64)
        self.run_script('--root', str(self.root / 'code'), status=64)
        self.run_script('--doctor', '--map', 'jasondockery=jasondockery', status=64)
        self.run_script('unexpected-arg', status=64)
        self.assertFalse(self.owned.exists())
        self.assertFalse(self.gitconfig.exists())

    def test_invalid_cli_args_do_not_delete_existing_owned_file(self):
        self.run_script()
        self.assertTrue(self.owned.is_file())
        before = self.owned.read_text()

        for bad_args in (
            ('--map', 'jasondockery='),
            ('--map', '=jasondockery'),
            ('--map', '123=jasondockery'),
            ('--map', 'jasondockery=-bad'),
            ('--map', 'jasondockery=jasondockery', '--map', 'JASONDOCKERY=jasondockery'),
            ('--root', str(self.root / 'code')),
            ('--doctor', '--map', 'jasondockery=jasondockery'),
        ):
            with self.subTest(bad_args=bad_args):
                self.run_script(*bad_args, status=64)
                self.assertTrue(self.owned.is_file())
                self.assertEqual(self.owned.read_text(), before)

    def test_other_os_and_omarchy_are_refused_before_writes(self):
        uname = self.bin / 'uname'
        real_uname = uname.resolve()
        uname.unlink()
        uname.write_text('#!/bin/sh\necho Darwin\n')
        uname.chmod(0o755)
        res = self.run_script(status=1)
        self.assertIn('on Linux', res.stderr)
        uname.unlink()
        uname.symlink_to(real_uname)

        omarchy = self.bin / 'omarchy'
        omarchy.write_text('#!/bin/sh\nexit 0\n')
        omarchy.chmod(0o755)
        res = self.run_script(status=1)
        self.assertIn('Omarchy', res.stderr)
        omarchy.unlink()

        share = self.root / 'omarchy-share'
        share.mkdir()
        self.env['GROUNDWORK_OMARCHY_DIR'] = str(share)
        res = self.run_script(status=1)
        self.assertIn('Omarchy', res.stderr)
        self.assertFalse(self.owned.exists())

    def test_setup_and_doctor_happy_path_with_no_insteadof(self):
        repo = self.root / 'code' / 'groundwork-linux'
        self.git('init', '-q', str(repo))
        self.git('-C', str(repo), 'remote', 'add', 'origin', 'https://github.com/jasondockery/groundwork-linux.git')

        setup = self.run_script()
        self.assertTrue(self.owned.is_file(), setup.stdout + setup.stderr)
        self.assertTrue(self.wrapper.is_file(), setup.stdout + setup.stderr)
        self.assertTrue(os.access(self.wrapper, os.X_OK))
        self.assertIn('# groundwork-gh-owner-wrapper', self.wrapper.read_text())
        self.assertIn(f'!{self.gh} auth git-credential', self.owned.read_text())
        self.assertNotIn(str(self.wrapper), self.owned.read_text())
        self.assertNotIn('tok-', setup.stdout + setup.stderr)
        self.assertEqual((self.root / 'proto').read_text().strip(), 'https')
        self.assert_no_instead_of()

        filled = self.fill('jasondockery/groundwork-linux.git', cwd=repo)
        self.assertEqual(filled.returncode, 0, filled.stderr)
        creds = dict(line.split('=', 1) for line in filled.stdout.splitlines() if '=' in line)
        self.assertEqual(creds.get('username'), 'jasondockery')
        self.assertEqual(creds.get('password'), 'tok-jasondockery')

        # Second run is idempotent even with the wrapper already first on PATH.
        again = self.run_script()
        self.assertIn('nothing changed', again.stdout)

        # Doctor passes, scans ~/code automatically, and confirms the gh wrapper is first on PATH.
        doctor = self.run_script('--doctor')
        self.assertIn('ok: jasondockery uses jasondockery', doctor.stdout)
        self.assertIn(f'ok: Groundwork gh wrapper is installed at {self.wrapper}', doctor.stdout)
        self.assertIn(f'ok: Groundwork gh wrapper is first on PATH ({self.wrapper})', doctor.stdout)
        self.assertIn(str(repo), doctor.stdout)
        self.assertNotIn('tok-', doctor.stdout + doctor.stderr)

        # --verify alias also works with explicit --root.
        verify = self.run_script('--verify', '--root', str(self.root / 'code'))
        self.assertIn('ok: jasondockery is logged in to gh', verify.stdout)

    def test_not_logged_in_account_skips_cleanly_without_breaking_existing_pushes(self):
        # User already has a working credential helper; gh is not logged in as jasondockery.
        self.gitconfig.write_text(f'[credential]\n\thelper = {self.existing_helper}\n')
        self.env['FAKE_GH_ACCOUNTS'] = ''

        res = self.run_script()
        self.assertIn('skipping GitHub HTTPS credential mapping jasondockery -> jasondockery', res.stderr)
        self.assertIn('not logged in to gh', res.stderr)
        self.assertIn('rest of the apply continues', res.stderr)
        self.assertFalse(self.owned.exists())
        self.assert_no_instead_of()

        # Existing git credential fill must keep working and NOT fail with quit=1.
        filled = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(filled.returncode, 0, filled.stderr)
        self.assertNotIn('told us to quit', filled.stderr)
        creds = dict(line.split('=', 1) for line in filled.stdout.splitlines() if '=' in line)
        self.assertEqual(creds.get('username'), 'existing-user')

    def test_logout_after_prior_setup_removes_stale_owned_file_so_pushes_keep_working(self):
        self.gitconfig.write_text(f'[credential]\n\thelper = {self.existing_helper}\n')
        self.run_script()
        self.assertTrue(self.owned.is_file())

        # Later, jasondockery is logged out and apply/update reruns.
        self.env['FAKE_GH_ACCOUNTS'] = ''
        res = self.run_script()
        self.assertIn('removed stale', res.stderr)
        self.assertFalse(self.owned.exists())

        # git silently ignores the missing include target; existing helper still works, no quit=1.
        filled = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(filled.returncode, 0, filled.stderr)
        self.assertNotIn('told us to quit', filled.stderr)
        creds = dict(line.split('=', 1) for line in filled.stdout.splitlines() if '=' in line)
        self.assertEqual(creds.get('username'), 'existing-user')

    def test_missing_gh_skips_cleanly_and_removes_stale_owned_file(self):
        self.gitconfig.write_text(f'[credential]\n\thelper = {self.existing_helper}\n')
        # First configure while gh is present, then remove gh and rerun.
        self.run_script()
        self.assertTrue(self.owned.is_file())
        self.gh.unlink()

        res = self.run_script()
        self.assertIn('gh is not installed', res.stderr)
        self.assertIn('removed stale', res.stderr)
        self.assertFalse(self.owned.exists())
        self.assert_no_instead_of()

        # Existing git credential fill continues to work without quit=1.
        filled = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(filled.returncode, 0, filled.stderr)
        self.assertNotIn('told us to quit', filled.stderr)
        self.assertIn('username=existing-user', filled.stdout)

    def test_partial_login_configures_logged_in_owner_and_skips_logged_out_owner(self):
        self.env['FAKE_GH_ACCOUNTS'] = 'jasondockery'
        res = self.run_script('--map', 'jasondockery=jasondockery', '--map', 'other-org=other-acct')
        self.assertIn('skipping GitHub HTTPS credential mapping other-org -> other-acct', res.stderr)
        self.assertTrue(self.owned.is_file())
        owned_text = self.owned.read_text()
        self.assertIn('jasondockery = jasondockery', owned_text)
        self.assertNotIn('other-org', owned_text)
        self.assert_no_instead_of()

        # Logged-in owner routes to jasondockery.
        filled_ok = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(filled_ok.returncode, 0, filled_ok.stderr)
        self.assertIn('username=jasondockery', filled_ok.stdout)

        # Unmapped (skipped) owner does NOT get quit=1; falls through to active gh account.
        filled_other = self.fill('other-org/repo.git')
        self.assertEqual(filled_other.returncode, 0, filled_other.stderr)
        self.assertNotIn('told us to quit', filled_other.stderr)
        self.assertIn('username=jasondockery', filled_other.stdout)

    def test_managed_gitconfig_without_include_warns_and_does_not_abort_apply(self):
        # Simulate chezmoi-managed ~/.gitconfig without the include line.
        self.chezmoi.write_text('#!/bin/sh\necho /fake/source/dot_gitconfig.tmpl\nexit 0\n')
        self.chezmoi.chmod(0o755)
        self.gitconfig.write_text('[user]\n\tname = Test\n')

        res = self.run_script()
        self.assertIn('is managed (symlink or chezmoi)', res.stderr)
        self.assertIn('restored previous state', res.stderr)
        self.assertIn('rest of the apply continues', res.stderr)
        self.assertEqual(self.gitconfig.read_text(), '[user]\n\tname = Test\n')
        # Unverified newly written owned file must not be left behind on disk.
        self.assertFalse(self.owned.exists())
        self.assert_no_instead_of()

    def test_failed_setup_verification_rolls_back_owned_file_so_pushes_keep_working(self):
        # Reproduce dot_gitconfig.tmpl include order: github-https.gitconfig then ~/.gitconfig.local
        # where .gitconfig.local overrides ghaccount.jasondockery to a logged-out account.
        local_cfg = self.root / '.gitconfig.local'
        local_cfg.write_text('[ghaccount]\n\tjasondockery = logged-out-account\n')
        self.gitconfig.write_text(
            f'[credential]\n\thelper = {self.existing_helper}\n'
            f'[include]\n\tpath = {self.owned}\n'
            f'[include]\n\tpath = {local_cfg}\n'
        )
        # Before setup: credential fill works via existing helper.
        before = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(before.returncode, 0, before.stderr)

        res = self.run_script()
        self.assertIn('verification failed', res.stderr)
        self.assertIn('restored previous state', res.stderr)
        self.assertFalse(self.owned.exists())

        # After failed setup: owned file was rolled back, so credential fill still succeeds (no quit=1).
        after = self.fill('jasondockery/groundwork-linux.git')
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertNotIn('told us to quit', after.stderr)
        self.assertIn('username=existing-user', after.stdout)

    def test_no_arg_rerun_preserves_custom_maps_and_reads_accounts_conf(self):
        # 1. Machine logged in ONLY as work-account (not jasondockery): explicit --map
        #    configures example-org=work-account, and a subsequent no-arg hook rerun keeps it.
        self.env['FAKE_GH_ACCOUNTS'] = 'work-account'
        self.run_script('--map', 'example-org=work-account')
        self.assertTrue(self.owned.is_file())
        self.assertIn('example-org = work-account', self.owned.read_text())

        rerun = self.run_script()
        self.assertTrue(self.owned.is_file())
        self.assertIn('example-org = work-account', self.owned.read_text())
        self.assertIn('nothing changed', rerun.stdout)

        # 2. Persistent ~/.config/groundwork/github-https-accounts.conf overlays jasondockery=jasondockery,
        #    trims whitespace around '=', and lets later lines for the same owner win.
        self.env['FAKE_GH_ACCOUNTS'] = 'jasondockery work-account second-account'
        conf = self.root / 'config' / 'groundwork' / 'github-https-accounts.conf'
        conf.write_text(
            '# machine-local owner map\n'
            'example-org = work-account\n'
            'example-org = second-account\n'
        )
        self.run_script()
        owned_text = self.owned.read_text()
        self.assertIn('jasondockery = jasondockery', owned_text)
        self.assertIn('example-org = second-account', owned_text)
        self.assertNotIn('example-org = work-account', owned_text)

    def test_lock_contention_does_not_roll_back_or_delete_owned_file(self):
        # Set up an existing valid owned file, then simulate another setup holding core's .lock.
        self.run_script()
        self.assertTrue(self.owned.is_file())
        before = self.owned.read_text()
        lock = Path(f'{self.owned}.lock')
        lock.write_text('held-by-other-process\n')
        try:
            res = self.run_script()
            self.assertIn('lock exists', res.stderr)
            self.assertIn('skipping rollback', res.stderr)
            # Existing owned file must remain completely untouched.
            self.assertTrue(self.owned.is_file())
            self.assertEqual(self.owned.read_text(), before)
            self.assertTrue(lock.is_file())
        finally:
            lock.unlink(missing_ok=True)

    def test_utf8_locale_rejects_non_ascii_maps_and_handles_duplicate_owned_keys(self):
        # Configure a valid owned file first.
        self.run_script()
        self.assertTrue(self.owned.is_file())
        before = self.owned.read_text()

        # Under a UTF-8 locale, non-ASCII CLI --map args must exit 64 without deleting owned_file.
        utf8_env = dict(self.env, LC_ALL='en_US.utf8', LANG='en_US.utf8')
        for bad in ('jasondockery=ébad', 'éowner=jasondockery'):
            with self.subTest(bad=bad):
                self.run_script('--map', bad, status=64, env=utf8_env)
                self.assertTrue(self.owned.is_file())
                self.assertEqual(self.owned.read_text(), before)

        # Non-ASCII entry in github-https-accounts.conf must warn and exit 0 (not abort apply with 64).
        conf = self.root / 'config' / 'groundwork' / 'github-https-accounts.conf'
        conf.write_text('éowner=jasondockery\n')
        res = self.run_script(env=utf8_env)
        self.assertIn('has invalid entries', res.stderr)
        self.assertTrue(self.owned.is_file())
        self.assertEqual(self.owned.read_text(), before)
        conf.unlink()

        # Hand-edited duplicate ghaccount.<owner> keys in github-https.gitconfig must deduplicate
        # cleanly on no-arg reruns instead of aborting apply with exit 64.
        self.owned.write_text(before + '\tjasondockery = jasondockery\n')
        rerun = self.run_script(env=utf8_env)
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertEqual(self.owned.read_text().count('jasondockery = jasondockery'), 1)

    def test_doctor_when_skipped_hints_install_git_credential(self):
        res = self.run_script('--doctor', status=1)
        self.assertIn('install-git-credential.sh', res.stderr)
        self.assertIn('FAIL:', res.stdout)

    def test_engine_hook_invokes_git_credential_helper_and_skips_when_missing(self):
        # Missing helpers all warn and skip cleanly.
        missing = self.run_script(script=HOOK)
        self.assertIn('only skips GitHub HTTPS credentials', missing.stderr)

        # Point hook at install-git-credential.sh and pass --help (no side effects).
        env = dict(self.env, GROUNDWORK_LINUX_GIT_CREDENTIAL=str(SCRIPT))
        helped = self.run_script('--help', script=HOOK, env=env)
        self.assertIn('jasondockery=jasondockery', helped.stdout)
        self.assertFalse(self.owned.exists())

        # When the shared engine has run_after_25, run_after_33 defers ONLY when
        # the engine's core/git-credential/gh-owner-wrapper.sh is checked out AND
        # the engine installer passes --install-gh-wrapper.
        fake_engine_root = self.root / 'fake-engine'
        fake_engine_home = fake_engine_root / 'home'
        fake_engine_lib = fake_engine_home / 'dot_local' / 'share' / 'groundwork' / 'lib'
        fake_engine_core = fake_engine_root / 'core' / 'git-credential'
        fake_engine_lib.mkdir(parents=True)
        (fake_engine_home / 'run_after_25-github-https-credentials.sh.tmpl').write_text('#!/bin/sh\n')
        installer = fake_engine_lib / 'github-https-install.sh'
        installer.write_text('#!/bin/sh\n# v0.15.0 installer without wrapper flag\n')

        base_engine_env = dict(
            env,
            CHEZMOI_SOURCE_DIR=str(fake_engine_home),
            CHEZMOI_WORKING_TREE=str(fake_engine_root),
        )

        # (a) Engine on v0.15.0 (no core gh-owner-wrapper.sh and no --install-gh-wrapper):
        # run_after_33 runs install-git-credential.sh and installs ~/.local/bin/gh.
        v15_res = self.run_script(script=HOOK, env=base_engine_env)
        self.assertNotIn('skipping local GitHub HTTPS credential hook', v15_res.stdout)
        self.assertTrue(self.wrapper.is_file())
        self.wrapper.unlink()
        self.owned.unlink()

        # (b) Engine installer has --install-gh-wrapper, but engine core submodule is not checked out:
        # run_after_33 still runs install-git-credential.sh.
        installer.write_text('#!/bin/sh\nsetup-github-https.sh --install-gh-wrapper "$HOME/.local/bin"\n')
        no_core_res = self.run_script(script=HOOK, env=base_engine_env)
        self.assertNotIn('skipping local GitHub HTTPS credential hook', no_core_res.stdout)
        self.assertTrue(self.wrapper.is_file())
        self.wrapper.unlink()
        self.owned.unlink()

        # (c) Engine core/git-credential/gh-owner-wrapper.sh exists, but installer has no --install-gh-wrapper:
        # run_after_33 still runs install-git-credential.sh.
        fake_engine_core.mkdir(parents=True)
        (fake_engine_core / 'gh-owner-wrapper.sh').write_text('#!/usr/bin/env bash\n# groundwork-gh-owner-wrapper\n')
        installer.write_text('#!/bin/sh\n# no wrapper flag\n')
        no_flag_res = self.run_script(script=HOOK, env=base_engine_env)
        self.assertNotIn('skipping local GitHub HTTPS credential hook', no_flag_res.stdout)
        self.assertTrue(self.wrapper.is_file())
        self.wrapper.unlink()
        self.owned.unlink()

        # (d) Both engine core gh-owner-wrapper.sh AND --install-gh-wrapper are present:
        # run_after_33 defers to run_after_25.
        installer.write_text('#!/bin/sh\nsetup-github-https.sh --install-gh-wrapper "$HOME/.local/bin"\n')
        deferred = self.run_script(script=HOOK, env=base_engine_env)
        self.assertIn('shared engine owns run_after_25-github-https-credentials', deferred.stdout)
        self.assertFalse(self.owned.exists())
        self.assertFalse(self.wrapper.exists())

    def test_gh_wrapper_routes_by_owner_and_preserves_auth_and_env_tokens(self):
        self.env['FAKE_GH_ACCOUNTS'] = 'jasondockery work-acct'
        self.run_script(
            '--map', 'jasondockery=jasondockery',
            '--map', 'work-org=work-acct',
            '--map', 'work-acct=work-acct',
        )
        work_repo = self.root / 'code' / 'work-org-app'
        self.git('init', '-q', str(work_repo))
        self.git('-C', str(work_repo), 'remote', 'add', 'origin', 'https://github.com/work-org/app.git')

        unmapped_repo = self.root / 'code' / 'unmapped-repo'
        self.git('init', '-q', str(unmapped_repo))
        self.git('-C', str(unmapped_repo), 'remote', 'add', 'origin', 'https://github.com/other-org/repo.git')

        local_repo = self.root / 'code' / 'no-github-remote'
        self.git('init', '-q', str(local_repo))

        def run_gh(*args, cwd=work_repo, extra_env=None):
            env = dict(self.env)
            if extra_env:
                env.update(extra_env)
            return subprocess.run(
                ['gh', *args],
                env=env,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=20,
            )

        # Repo-scoped gh command routes by origin owner.
        by_origin = run_gh('pr', 'view')
        self.assertEqual(by_origin.returncode, 0, by_origin.stderr)
        self.assertEqual(by_origin.stdout.strip(), 'GH_TOKEN=tok-work-acct|GITHUB_TOKEN=')

        # Explicit -R overrides origin owner.
        by_flag = run_gh('pr', 'view', '-R', 'jasondockery/groundwork-linux')
        self.assertEqual(by_flag.returncode, 0, by_flag.stderr)
        self.assertEqual(by_flag.stdout.strip(), 'GH_TOKEN=tok-jasondockery|GITHUB_TOKEN=')

        # gh auth ... always passes through without token injection.
        auth_pass = run_gh('auth', 'check-env')
        self.assertEqual(auth_pass.returncode, 0, auth_pass.stderr)
        self.assertEqual(auth_pass.stdout.strip(), 'GH_TOKEN=|GITHUB_TOKEN=')

        # Explicit GH_TOKEN and GITHUB_TOKEN are preserved intact.
        with_gh_token = run_gh('pr', 'view', extra_env={'GH_TOKEN': 'explicit-tok'})
        self.assertEqual(with_gh_token.returncode, 0, with_gh_token.stderr)
        self.assertEqual(with_gh_token.stdout.strip(), 'GH_TOKEN=explicit-tok|GITHUB_TOKEN=')

        with_github_token = run_gh('pr', 'view', extra_env={'GITHUB_TOKEN': 'explicit-gh-tok'})
        self.assertEqual(with_github_token.returncode, 0, with_github_token.stderr)
        self.assertEqual(with_github_token.stdout.strip(), 'GH_TOKEN=|GITHUB_TOKEN=explicit-gh-tok')

        # Doctor checks each repo against its own owner and skips unmapped / non-GitHub repos.
        doctor = self.run_script('--doctor')
        self.assertIn(f'ok: work-org uses work-acct ({work_repo})', doctor.stdout)
        self.assertIn(f'ok: unmapped GitHub owner other-org (skipped) ({unmapped_repo})', doctor.stdout)
        self.assertIn(f'ok: no GitHub remote (skipped) ({local_repo})', doctor.stdout)

    def test_non_groundwork_gh_in_local_bin_is_not_overwritten_and_apply_continues(self):
        self.local_bin.mkdir(parents=True)
        custom = '#!/bin/sh\necho custom-gh\n'
        self.wrapper.write_text(custom)
        self.wrapper.chmod(0o755)

        res = self.run_script()
        self.assertIn('refusing to overwrite existing non-Groundwork file', res.stderr)
        self.assertIn('rest of the apply continues', res.stderr)
        self.assertEqual(self.wrapper.read_text(), custom)
        self.assertFalse(self.owned.exists())

        doctor = self.run_script('--doctor', status=1)
        self.assertIn(f'FAIL: {self.wrapper} is not the Groundwork gh wrapper', doctor.stdout)
        self.assertIn('fix:', doctor.stdout)

        # A symlink to another binary (or even to gh-owner-wrapper.sh itself) is never
        # overwritten, and doctor fails both the install check and the PATH check consistently.
        self.wrapper.unlink()
        self.wrapper.symlink_to(REPO / 'core' / 'git-credential' / 'gh-owner-wrapper.sh')
        sym_res = self.run_script()
        self.assertIn('refusing to overwrite existing non-Groundwork file', sym_res.stderr)
        self.assertTrue(self.wrapper.is_symlink())
        sym_doctor = self.run_script('--doctor', status=1)
        self.assertIn(f'FAIL: {self.wrapper} is not the Groundwork gh wrapper', sym_doctor.stdout)
        self.assertIn(f'FAIL: first gh on PATH is a symlink ({self.wrapper})', sym_doctor.stdout)
        self.assertNotIn('ok: Groundwork gh wrapper is first on PATH', sym_doctor.stdout)

    def test_doctor_fails_when_gh_wrapper_is_missing_or_shadowed_on_path(self):
        self.run_script()
        self.assertTrue(self.wrapper.is_file())

        # Shadow ~/.local/bin with self.bin first on PATH.
        shadow_env = dict(self.env, PATH=f'{self.bin}:{self.local_bin}')
        shadowed = self.run_script('--doctor', status=1, env=shadow_env)
        self.assertIn(f'ok: Groundwork gh wrapper is installed at {self.wrapper}', shadowed.stdout)
        self.assertIn(f'FAIL: first gh on PATH is {self.gh}, not the Groundwork gh wrapper', shadowed.stdout)
        self.assertIn(f'fix: put {self.local_bin} ahead of {self.bin} on PATH', shadowed.stdout)

        # Remove the wrapper and verify doctor reports both missing wrapper and wrong first gh.
        self.wrapper.unlink()
        missing = self.run_script('--doctor', status=1)
        self.assertIn(f'FAIL: Groundwork gh wrapper is missing or not executable at {self.wrapper}', missing.stdout)
        self.assertIn(f'FAIL: first gh on PATH is {self.gh}, not the Groundwork gh wrapper', missing.stdout)

    def test_staged_lib_layout_finds_git_credential_scripts(self):
        # Mirror what bootstrap.sh copies into ~/.local/lib/groundwork-linux/.
        lib = self.root / '.local' / 'lib' / 'groundwork-linux'
        staged_dir = lib / 'git-credential'
        staged_dir.mkdir(parents=True)
        staged_script = lib / 'install-git-credential.sh'
        shutil.copy2(SCRIPT, staged_script)
        for name in (
            'setup-github-https.sh',
            'check-github-https.sh',
            'owner-credential-helper.sh',
            'gh-owner-wrapper.sh',
            'github-https-lib.sh',
        ):
            shutil.copy2(REPO / 'core' / 'git-credential' / name, staged_dir / name)

        self.run_script(script=staged_script)
        self.assertTrue(self.owned.is_file())
        self.assertTrue(self.wrapper.is_file())
        doctor = self.run_script('--doctor', script=staged_script)
        self.assertIn('ok: jasondockery uses jasondockery', doctor.stdout)
        self.assertIn(f'ok: Groundwork gh wrapper is first on PATH ({self.wrapper})', doctor.stdout)

    def test_fresh_install_finds_gh_after_wrapper_dir_without_trusted_paths(self):
        # With GROUNDWORK_GH_TRUSTED_PATHS empty and no wrapper installed yet,
        # install-git-credential.sh must pass --after-dir "$wrapper_dir" so
        # core's forward-only PATH scan finds gh after ~/.local/bin.
        env = dict(self.env, GROUNDWORK_GH_TRUSTED_PATHS='')
        setup = self.run_script(env=env)
        self.assertTrue(self.owned.is_file(), setup.stdout + setup.stderr)
        self.assertTrue(self.wrapper.is_file(), setup.stdout + setup.stderr)
        self.assertIn(f'!{self.gh} auth git-credential', self.owned.read_text())

        filled = self.git(
            'credential', 'fill',
            env=env,
            input_text='protocol=https\nhost=github.com\npath=jasondockery/groundwork-linux.git\n\n',
        )
        self.assertEqual(filled.returncode, 0, filled.stderr)
        self.assertIn('username=jasondockery', filled.stdout)
        self.assertIn('password=tok-jasondockery', filled.stdout)

        doctor = self.run_script('--doctor', env=env)
        self.assertIn('ok: jasondockery uses jasondockery', doctor.stdout)
        self.assertIn(f'ok: Groundwork gh wrapper is first on PATH ({self.wrapper})', doctor.stdout)


if __name__ == '__main__':
    unittest.main()
