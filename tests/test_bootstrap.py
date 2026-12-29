"""Wrapper fixtures; successful paths run on a non-Omarchy Linux proof host."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
STUB = '''#!/usr/bin/env python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ['WRAPPER_FIXTURE'])
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with (root / 'calls').open('a') as log:
    log.write(json.dumps([name, *args]) + '\\n')
if name == 'uname':
    print(os.environ.get('FIXTURE_OS', 'Linux') if args == ['-s'] else os.environ.get('FIXTURE_KERNEL', '6.1.0-microsoft-standard-WSL2'))
elif name == 'chezmoi':
    (root / 'applied').write_text('applied')
elif name == 'git':
    if args[0] == 'clone':
        dest = pathlib.Path(args[-1]); dest.mkdir(parents=True)
        (dest / 'bootstrap-mac.sh').write_text('printf applied > "$WRAPPER_FIXTURE/applied"\\n')
    elif args[-2:] == ['rev-parse', '--show-toplevel']:
        print(args[1])
    elif args[-3:] == ['remote', 'get-url', 'origin']:
        print(os.environ.get('FIXTURE_ORIGIN', 'https://github.com/jasondockery/groundwork-mac.git'))
    elif args[-2:] == ['status', '--porcelain']:
        if os.environ.get('FIXTURE_STATUS_FAILURE'):
            raise SystemExit(128)
        print(os.environ.get('FIXTURE_DIRTY', ''), end='')
    else:
        raise SystemExit('Unexpected Git command')
'''


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='groundwork-wrapper-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'; self.bin.mkdir()
        stub = self.bin / 'stub'; stub.write_text(STUB); stub.chmod(0o755)
        for name in ('uname', 'git', 'chezmoi'):
            (self.bin / name).symlink_to(stub)
        # Built from scratch so XDG_CONFIG_HOME, CLAUDE_CONFIG_DIR, GIT_CONFIG_* and the like
        # never reach the real config.
        self.env = {'WRAPPER_FIXTURE': str(self.root), 'PATH': f'{self.bin}:/usr/bin:/bin',
                    'HOME': str(self.root), 'GROUNDWORK_ENGINE_DIR': str(self.root / 'engine')}

    def run_wrapper(self, *args, status=0):
        result = subprocess.run(['bash', str(REPO / 'bootstrap.sh'), *args], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def calls(self):
        log = self.root / 'calls'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def helper_path(self):
        return self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-desktop-apps.sh'

    def hook_path(self, engine=None):
        root = engine or (self.root / 'engine')
        return root / 'home' / 'run_after_33-groundwork-linux-desktop-apps.sh'

    def test_help_and_invalid_input_have_no_external_effects(self):
        self.run_wrapper('--help')
        self.run_wrapper('--typo', status=64)
        self.run_wrapper('unexpected', status=64)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.helper_path().exists())
        self.assertFalse((self.root / 'engine').exists())

    def test_other_os_is_refused_before_git(self):
        self.env['FIXTURE_OS'] = 'Darwin'
        self.run_wrapper(status=1)
        self.assertTrue(all(call[0] == 'uname' for call in self.calls()))

    def test_omarchy_is_refused_before_git(self):
        (self.bin / 'omarchy').symlink_to(self.bin / 'stub')
        self.run_wrapper(status=1)
        self.assertTrue(all(call[0] == 'uname' for call in self.calls()))

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_prepare_then_apply_and_reject_dirty_engine(self):
        prepared = self.run_wrapper('--prepare-only')
        self.assertNotIn('Registered the Linux desktop apply hook', prepared.stdout)
        self.assertFalse((self.root / 'applied').exists())
        self.assertFalse(self.helper_path().exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-brave.sh').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-easyeffects.sh').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-rex.sh').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-git-credential.sh').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-commit-guard.sh').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'brave.json').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'git-credential').exists())
        self.assertFalse((self.root / '.local' / 'lib' / 'groundwork-linux' / 'commit-guard').exists())
        self.assertFalse(self.hook_path().exists())
        result = self.run_wrapper()
        self.assertIn('Registered the Linux desktop apply hook', result.stdout)
        self.assertEqual((self.root / 'applied').read_text(), 'applied')
        self.assertEqual(self.helper_path().read_text(), (REPO / 'install-desktop-apps.sh').read_text())
        self.assertTrue(os.access(self.helper_path(), os.X_OK))
        brave_helper = self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-brave.sh'
        easyeffects_helper = self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-easyeffects.sh'
        rex_helper = self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-rex.sh'
        git_cred_helper = self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-git-credential.sh'
        commit_guard_helper = self.root / '.local' / 'lib' / 'groundwork-linux' / 'install-commit-guard.sh'
        brave_spec = self.root / '.local' / 'lib' / 'groundwork-linux' / 'brave.json'
        git_cred_dir = self.root / '.local' / 'lib' / 'groundwork-linux' / 'git-credential'
        commit_guard_dir = self.root / '.local' / 'lib' / 'groundwork-linux' / 'commit-guard'
        self.assertEqual(brave_helper.read_text(), (REPO / 'install-brave.sh').read_text())
        self.assertTrue(os.access(brave_helper, os.X_OK))
        self.assertEqual(easyeffects_helper.read_text(), (REPO / 'install-easyeffects.sh').read_text())
        self.assertTrue(os.access(easyeffects_helper, os.X_OK))
        self.assertEqual(rex_helper.read_text(), (REPO / 'install-rex.sh').read_text())
        self.assertTrue(os.access(rex_helper, os.X_OK))
        self.assertEqual(git_cred_helper.read_text(), (REPO / 'install-git-credential.sh').read_text())
        self.assertTrue(os.access(git_cred_helper, os.X_OK))
        self.assertEqual(commit_guard_helper.read_text(), (REPO / 'install-commit-guard.sh').read_text())
        self.assertTrue(os.access(commit_guard_helper, os.X_OK))
        self.assertEqual(brave_spec.read_text(), (REPO / 'core' / 'browser' / 'brave.json').read_text())
        self.assertFalse(os.access(brave_spec, os.X_OK))
        for name, executable in (
            ('setup-github-https.sh', True),
            ('check-github-https.sh', True),
            ('owner-credential-helper.sh', True),
            ('gh-owner-wrapper.sh', True),
            ('github-https-lib.sh', False),
        ):
            staged = git_cred_dir / name
            self.assertEqual(staged.read_text(), (REPO / 'core' / 'git-credential' / name).read_text())
            self.assertEqual(os.access(staged, os.X_OK), executable)
        for name, executable in (
            ('install-commit-guard.sh', True),
            ('commit-identity-guard.sh', True),
            ('owner-remote-patterns', False),
        ):
            staged = commit_guard_dir / name
            self.assertEqual(staged.read_text(), (REPO / 'core' / 'commit-guard' / name).read_text())
            self.assertEqual(os.access(staged, os.X_OK), executable)
        self.assertEqual(self.hook_path().read_text(),
                         (REPO / 'engine-hooks/run_after_33-groundwork-linux-desktop-apps.sh').read_text())
        self.assertTrue(os.access(self.hook_path(), os.X_OK))
        marker = 'home/run_after_33-groundwork-linux-desktop-apps.sh'
        exclude = self.root / 'engine' / '.git' / 'info' / 'exclude'
        self.assertEqual(exclude.read_text().count(marker), 1)
        (self.root / 'applied').unlink()
        self.env['FIXTURE_DIRTY'] = ' M user-file'
        dirty = self.run_wrapper(status=1)
        self.assertIn('local edits', dirty.stderr)
        self.assertFalse((self.root / 'applied').exists())

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_unreadable_engine_status_stops_before_apply(self):
        self.run_wrapper('--prepare-only')
        self.env['FIXTURE_STATUS_FAILURE'] = '1'
        result = self.run_wrapper(status=1)
        self.assertIn('Cannot inspect', result.stderr)
        self.assertFalse((self.root / 'applied').exists())
        self.assertTrue((self.root / 'engine').exists())
        self.assertFalse(self.hook_path().exists())
        self.assertFalse(self.helper_path().exists())

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_existing_ssh_origin_requires_explicit_selection_and_is_preserved(self):
        (self.root / 'engine').mkdir()
        ssh_origin = 'git@github-my-account:jasondockery/groundwork-mac.git'
        self.env['FIXTURE_ORIGIN'] = ssh_origin
        result = self.run_wrapper('--prepare-only', status=1)
        self.assertIn('origin differs', result.stderr)
        self.env['GROUNDWORK_REPO_URL'] = ssh_origin
        self.run_wrapper('--prepare-only')
        self.assertFalse((self.root / 'applied').exists())
        self.assertFalse(any(call[1:2] == ['clone'] for call in self.calls()))
        self.assertFalse(any('set-url' in call for call in self.calls()))

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_wrong_engine_origin_is_preserved(self):
        self.run_wrapper('--prepare-only')
        self.env['FIXTURE_ORIGIN'] = 'git@github.com:someone/unrelated.git'
        self.run_wrapper(status=1)
        self.assertFalse((self.root / 'applied').exists())
        self.assertFalse(self.hook_path().exists())

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_apply_registers_hook_without_dirtying_engine(self):
        engine = (self.root / 'real-engine').resolve()
        engine.mkdir()
        subprocess.run(['git', 'init', '-b', 'main', str(engine)], check=True, capture_output=True, text=True)
        subprocess.run(['git', '-C', str(engine), 'remote', 'add', 'origin',
                        'https://github.com/jasondockery/groundwork-mac.git'], check=True)
        home = engine / 'home'
        home.mkdir()
        (home / 'README').write_text('tracked\n')
        subprocess.run(['git', '-C', str(engine), 'add', 'home/README'], check=True)
        subprocess.run(['git', '-C', str(engine),
                        '-c', 'user.email=groundwork-test@example.com',
                        '-c', 'user.name=Groundwork Test',
                        '-c', 'commit.gpgsign=false',
                        'commit', '-m', 'track engine home'],
                       check=True, capture_output=True, text=True)
        bindir = self.root / 'realbin'
        bindir.mkdir()
        for name in ('uname', 'chezmoi'):
            (bindir / name).symlink_to(self.bin / 'stub')
        self.env['PATH'] = f'{bindir}:/usr/bin:/bin'
        self.env['GROUNDWORK_ENGINE_DIR'] = str(engine)
        for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
            self.env.pop(key, None)
        self.run_wrapper()
        self.run_wrapper()
        marker = 'home/run_after_33-groundwork-linux-desktop-apps.sh'
        exclude = engine / '.git' / 'info' / 'exclude'
        self.assertEqual(exclude.read_text().count(marker), 1)
        self.assertTrue(os.access(self.hook_path(engine), os.X_OK))
        status = subprocess.run(['git', '-C', str(engine), 'status', '--porcelain'],
                                check=True, capture_output=True, text=True)
        self.assertEqual(status.stdout, '')
        text = exclude.read_text().replace(marker + '\n', '')
        exclude.write_text(text)
        dirty = subprocess.run(['git', '-C', str(engine), 'status', '--porcelain'],
                               check=True, capture_output=True, text=True)
        self.assertEqual(dirty.stdout, f'?? {marker}\n')
        repaired = self.run_wrapper('--prepare-only')
        self.assertIn('ignoring the local Linux desktop engine hook', repaired.stdout)
        self.assertIn('No configuration was applied', repaired.stdout)
        status = subprocess.run(['git', '-C', str(engine), 'status', '--porcelain'],
                                check=True, capture_output=True, text=True)
        self.assertEqual(status.stdout, '', status.stdout)
        self.assertEqual(exclude.read_text().count(marker), 1)

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_checkout_core_helper_runs_before_apply_when_present(self):
        engine = self.root / 'engine'
        checkout_core = engine / 'home' / 'dot_local' / 'share' / 'groundwork' / 'lib' / 'checkout-core.sh'
        checkout_core.parent.mkdir(parents=True)
        marker_file = self.root / 'core-checked-out'
        checkout_core.write_text(
            f'#!/usr/bin/env bash\n'
            f'printf "%s\\n" "$1" > "{marker_file}"\n'
            f'test ! -e "{self.root / "applied"}"\n'
        )
        checkout_core.chmod(0o755)

        self.run_wrapper('--prepare-only')
        self.assertFalse(marker_file.exists())

        self.run_wrapper()
        self.assertTrue(marker_file.exists())
        self.assertEqual(marker_file.read_text().strip(), str(engine))
        self.assertEqual((self.root / 'applied').read_text(), 'applied')

    @unittest.skipIf(Path('/usr/share/omarchy').exists(), 'positive wrapper boundary requires a non-Omarchy host; covered in CI')
    def test_sentinel_config_dirs_stay_empty(self):
        xdg = self.root / 'sentinel-xdg'
        claude = self.root / 'sentinel-claude'
        xdg.mkdir(); claude.mkdir()
        self.env.update(XDG_CONFIG_HOME=str(xdg), CLAUDE_CONFIG_DIR=str(claude),
                        GROUNDWORK_COMMIT_DENYLIST=str(self.root / 'sentinel-denylist'))
        self.run_wrapper()
        self.assertEqual(list(xdg.iterdir()), [])
        self.assertEqual(list(claude.iterdir()), [])
        self.assertFalse((self.root / 'sentinel-denylist').exists())
        self.assertFalse((self.root / '.config').exists())


if __name__ == '__main__':
    unittest.main()
