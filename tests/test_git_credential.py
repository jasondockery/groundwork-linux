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
    u=; while [ $# -gt 0 ]; do [ "$1" = -u ] && u=$2; shift; done
    case " $FAKE_GH_ACCOUNTS " in *" $u "*) echo "tok-$u" ;; *) exit 1 ;; esac ;;
  "auth status")
    for a in $FAKE_GH_ACCOUNTS; do
      echo "  ✓ Logged in to github.com account $a (keyring)"
    done ;;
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
            'mktemp', 'find', 'env', 'head', 'grep', 'printf',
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
        self.env = {
            'PATH': str(self.bin),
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
        self.run_script('--root', status=64)
        self.run_script('unexpected-arg', status=64)
        self.assertFalse(self.owned.exists())
        self.assertFalse(self.gitconfig.exists())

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
        self.assertNotIn('tok-', setup.stdout + setup.stderr)
        self.assertEqual((self.root / 'proto').read_text().strip(), 'https')
        self.assert_no_instead_of()

        filled = self.fill('jasondockery/groundwork-linux.git', cwd=repo)
        self.assertEqual(filled.returncode, 0, filled.stderr)
        creds = dict(line.split('=', 1) for line in filled.stdout.splitlines() if '=' in line)
        self.assertEqual(creds.get('username'), 'jasondockery')
        self.assertEqual(creds.get('password'), 'tok-jasondockery')

        # Second run is idempotent.
        again = self.run_script()
        self.assertIn('nothing changed', again.stdout)

        # Doctor passes and scans ~/code automatically.
        doctor = self.run_script('--doctor')
        self.assertIn('ok: jasondockery uses jasondockery', doctor.stdout)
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

    def test_missing_gh_skips_cleanly_and_never_aborts(self):
        self.gitconfig.write_text(f'[credential]\n\thelper = {self.existing_helper}\n')
        self.gh.unlink()

        res = self.run_script()
        self.assertIn('gh is not installed', res.stderr)
        self.assertFalse(self.owned.exists())
        self.assert_no_instead_of()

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
        self.assertIn('rest of the apply continues', res.stderr)
        self.assertEqual(self.gitconfig.read_text(), '[user]\n\tname = Test\n')
        self.assert_no_instead_of()

    def test_engine_hook_invokes_git_credential_helper_and_skips_when_missing(self):
        # Missing helpers all warn and skip cleanly.
        missing = self.run_script(script=HOOK)
        self.assertIn('only skips GitHub HTTPS credentials', missing.stderr)

        # Point hook at install-git-credential.sh and pass --help (no side effects).
        env = dict(self.env, GROUNDWORK_LINUX_GIT_CREDENTIAL=str(SCRIPT))
        helped = self.run_script('--help', script=HOOK, env=env)
        self.assertIn('jasondockery=jasondockery', helped.stdout)
        self.assertFalse(self.owned.exists())

    def test_staged_lib_layout_finds_git_credential_scripts(self):
        # Mirror what bootstrap.sh copies into ~/.local/lib/groundwork-linux/.
        lib = self.root / '.local' / 'lib' / 'groundwork-linux'
        staged_dir = lib / 'git-credential'
        staged_dir.mkdir(parents=True)
        staged_script = lib / 'install-git-credential.sh'
        shutil.copy2(SCRIPT, staged_script)
        for name in ('setup-github-https.sh', 'check-github-https.sh', 'owner-credential-helper.sh', 'github-https-lib.sh'):
            shutil.copy2(REPO / 'core' / 'git-credential' / name, staged_dir / name)

        self.run_script(script=staged_script)
        self.assertTrue(self.owned.is_file())
        doctor = self.run_script('--doctor', script=staged_script)
        self.assertIn('ok: jasondockery uses jasondockery', doctor.stdout)


if __name__ == '__main__':
    unittest.main()
