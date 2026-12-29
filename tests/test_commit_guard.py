"""Commit identity guard wrapper tests using real git and isolated temp HOME.

Never touches the real HOME, real git config, or the network.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'install-commit-guard.sh'
HOOK = REPO / 'engine-hooks' / 'run_after_33-groundwork-linux-desktop-apps.sh'


class CommitGuardWrapperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='groundwork-commit-guard-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        # Symlink only standard tools needed by the wrapper and core installer,
        # isolating from any host omarchy binary and overriding uname to Linux.
        search_path = '/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin'
        for tool in (
            'bash', 'sh', 'git', 'dirname', 'basename', 'tr', 'sed', 'grep',
            'cmp', 'mv', 'rm', 'ln', 'mkdir', 'cat', 'chmod', 'mktemp',
            'readlink', 'printf', 'python3', 'env', 'awk',
        ):
            src = shutil.which(tool, path=search_path)
            if src:
                (self.bin / tool).symlink_to(src)
        self.uname = self.bin / 'uname'
        self.uname.write_text('#!/bin/sh\necho Linux\n')
        self.uname.chmod(0o755)

        self.gitconfig = self.root / 'gitconfig'
        self.sysconfig = self.root / 'sysconfig'
        self.sysconfig.write_text('')
        self.xdg_config = self.root / 'config'
        self.gw_dir = self.xdg_config / 'groundwork'
        self.include_file = self.gw_dir / 'commit-guard.gitconfig'
        self.hooks_dir = self.gw_dir / 'hooks'
        self.claude_dir = self.root / 'claude'
        self.denylist = self.gw_dir / 'commit-denylist'
        self.env = {
            'PATH': str(self.bin),
            'HOME': str(self.root),
            'XDG_CONFIG_HOME': str(self.xdg_config),
            'CLAUDE_CONFIG_DIR': str(self.claude_dir),
            'GROUNDWORK_COMMIT_DENYLIST': str(self.denylist),
            'TMPDIR': str(self.root),
            'GIT_CONFIG_GLOBAL': str(self.gitconfig),
            'GIT_CONFIG_SYSTEM': str(self.sysconfig),
            'GIT_TERMINAL_PROMPT': '0',
            'GROUNDWORK_OMARCHY_DIR': str(self.root / 'not-omarchy'),
        }

    def run_script(self, *args, status=0, script=None, env=None):
        target = script or SCRIPT
        bash_bin = str(self.bin / 'bash')
        result = subprocess.run(
            [bash_bin, str(target), *args],
            env=env or self.env,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def git(self, *args, cwd=None, env=None):
        return subprocess.run(
            ['git', *args],
            env=env or self.env,
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(SCRIPT)], check=True)

    def test_help_and_invalid_input_have_no_side_effects(self):
        helped = self.run_script('--help')
        self.assertIn('--owner', helped.stdout)
        self.assertIn('--accounts-file', helped.stdout)
        self.assertIn('--doctor', helped.stdout)
        self.run_script('-h')
        self.run_script('--typo', status=64)
        self.run_script('--owner', status=64)
        self.run_script('--accounts-file', status=64)
        self.run_script('--account', status=64)
        self.run_script('--accounts-file', str(self.root / 'accounts.conf'), status=64)
        self.run_script('--account', 'example-acct', status=64)
        self.run_script('--user-email', status=64)
        self.run_script('--user-name', status=64)
        self.run_script('--guard', status=64)
        self.run_script('unexpected-positional', status=64)
        self.assertFalse(self.include_file.exists())
        self.assertFalse(self.gitconfig.exists())
        self.assertFalse(self.claude_dir.exists())

    def test_other_os_and_omarchy_are_refused_before_writes(self):
        self.uname.write_text('#!/bin/sh\necho Darwin\n')
        res = self.run_script('--owner', 'example-user', status=1)
        self.assertIn('on Linux', res.stderr)
        self.uname.write_text('#!/bin/sh\necho Linux\n')

        omarchy = self.bin / 'omarchy'
        omarchy.write_text('#!/bin/sh\nexit 0\n')
        omarchy.chmod(0o755)
        res = self.run_script('--owner', 'example-user', status=1)
        self.assertIn('Omarchy', res.stderr)
        omarchy.unlink()

        share = self.root / 'omarchy-share'
        share.mkdir()
        self.env['GROUNDWORK_OMARCHY_DIR'] = str(share)
        res = self.run_script('--owner', 'example-user', status=1)
        self.assertIn('Omarchy', res.stderr)
        self.assertFalse(self.include_file.exists())

    def test_unconfigured_setup_soft_skips_and_doctor_reports_unconfigured(self):
        res = self.run_script()
        self.assertIn('skipping commit-identity guard setup', res.stderr)
        self.assertIn('rest of the apply continues', res.stderr)
        self.assertFalse(self.include_file.exists())
        self.assertFalse(self.gitconfig.exists())

        doc = self.run_script('--doctor', status=1)
        self.assertIn('FAIL: no commit-guard owner or accounts configured', doc.stdout)
        self.assertIn('install-commit-guard.sh', doc.stdout)

    def test_explicit_owner_user_email_claude_attribution_and_doctor_happy_path(self):
        self.gitconfig.write_text('[user]\n\tname = Work Name\n\temail = work@corp.example\n')
        setup = self.run_script(
            '--owner', 'example-user',
            '--user-email', 'alice@example.com',
            '--user-name', 'Alice Example',
            '--claude-attribution',
        )
        self.assertTrue(self.include_file.is_file(), setup.stdout + setup.stderr)
        self.assertTrue((self.hooks_dir / 'dispatch').is_file())
        self.assertTrue(os.access(self.hooks_dir / 'dispatch', os.X_OK))
        self.assertTrue((self.hooks_dir / 'commit-msg').is_symlink())
        self.assertEqual(os.readlink(self.hooks_dir / 'commit-msg'), 'dispatch')

        inc_text = self.include_file.read_text()
        self.assertIn('alice@example.com', inc_text)
        self.assertIn('Alice Example', inc_text)

        claude_settings = self.claude_dir / 'settings.json'
        self.assertTrue(claude_settings.is_file())
        data = json.loads(claude_settings.read_text())
        self.assertEqual(data['attribution']['commit'], '')
        self.assertEqual(data['attribution']['pr'], '')

        # Idempotent rerun produces no output.
        again = self.run_script(
            '--owner', 'example-user',
            '--user-email', 'alice@example.com',
            '--user-name', 'Alice Example',
            '--claude-attribution',
        )
        self.assertEqual(again.stdout.strip(), '')

        # --doctor, --check, and --verify all pass.
        for flag in ('--doctor', '--check', '--verify'):
            doc = self.run_script(
                '--owner', 'example-user',
                '--user-email', 'alice@example.com',
                '--user-name', 'Alice Example',
                flag,
            )
            self.assertIn('ok: all 28 git hook symlinks point to dispatch', doc.stdout)
            self.assertIn('ok: Claude Code attribution commit and pr are empty', doc.stdout)

        # Real git commit inside a matching repo gets personal email and blocks Co-authored-by.
        repo = self.root / 'code' / 'demo'
        self.git('init', '-q', '-b', 'main', str(repo))
        self.git('-C', str(repo), 'remote', 'add', 'origin', 'https://github.com/example-user/demo.git')
        (repo / 'README.md').write_text('hello\n')
        self.git('-C', str(repo), 'add', 'README.md')
        bad = self.git('-C', str(repo), '-c', 'commit.gpgsign=false', 'commit', '-m', 'test\n\nCo-authored-by: Bot <bot@example.com>')
        self.assertNotEqual(bad.returncode, 0)
        good = self.git('-C', str(repo), '-c', 'commit.gpgsign=false', 'commit', '-m', 'feat: initial commit')
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        ident = self.git('-C', str(repo), 'log', '-1', '--format=%ae|%ce')
        self.assertEqual(ident.stdout.strip(), 'alice@example.com|alice@example.com')

    def test_accounts_file_and_account_filtering(self):
        accounts_file = self.gw_dir / 'github-https-accounts.conf'
        accounts_file.parent.mkdir(parents=True, exist_ok=True)
        accounts_file.write_text(
            '# owner map\n'
            'example-user = personal-acct\n'
            'oss-org = personal-acct\n'
            'other-org = other-acct\n'
        )
        self.run_script(
            '--accounts-file', str(accounts_file),
            '--account', 'personal-acct',
            '--no-claude-attribution',
        )
        cfg_text = self.gitconfig.read_text()
        self.assertIn('[eE][xX][aA][mM][pP][lL][eE]-[uU][sS][eE][rR]', cfg_text)
        self.assertIn('[oO][sS][sS]-[oO][rR][gG]', cfg_text)
        self.assertNotIn('[oO][tT][hH][eE][rR]-[oO][rR][gG]', cfg_text)
        self.assertFalse((self.claude_dir / 'settings.json').exists())

        doc = self.run_script(
            '--accounts-file', str(accounts_file),
            '--account', 'personal-acct',
            '--no-claude-attribution',
            '--doctor',
        )
        self.assertIn('for 2 owner(s)', doc.stdout)

    def test_commit_guard_conf_auto_loads_and_invalid_conf_soft_skips(self):
        self.gw_dir.mkdir(parents=True, exist_ok=True)
        conf = self.gw_dir / 'commit-guard.conf'
        conf.write_text(
            '# local commit guard settings\n'
            'owner = example-user\n'
            'user_email = alice@example.com\n'
            'claude_attribution = false\n'
        )
        self.run_script()
        self.assertTrue(self.include_file.is_file())
        self.assertIn('alice@example.com', self.include_file.read_text())
        self.assertFalse((self.claude_dir / 'settings.json').exists())

        doc = self.run_script('--doctor')
        self.assertIn('ok: all 28 git hook symlinks point to dispatch', doc.stdout)

        # Invalid commit-guard.conf soft-skips in setup mode without clobbering existing config,
        # and fails in --doctor mode.
        before = self.include_file.read_text()
        conf.write_text('bad_key = value\n')
        res = self.run_script()
        self.assertIn('has invalid entries', res.stderr)
        self.assertEqual(self.include_file.read_text(), before)
        self.run_script('--doctor', status=1)

    def test_opt_out_file_skips_setup_and_passes_doctor(self):
        self.gw_dir.mkdir(parents=True, exist_ok=True)
        (self.gw_dir / 'commit-guard-off').write_text('')
        res = self.run_script('--owner', 'example-user')
        self.assertEqual(res.stdout, '')
        self.assertFalse(self.include_file.exists())

        doc = self.run_script('--doctor')
        self.assertIn('commit-guard opt-out active', doc.stdout)

    def test_staged_lib_layout_finds_commit_guard_scripts_and_repo_doctor_matches(self):
        lib = self.root / '.local' / 'lib' / 'groundwork-linux'
        staged_dir = lib / 'commit-guard'
        staged_dir.mkdir(parents=True)
        staged_script = lib / 'install-commit-guard.sh'
        shutil.copy2(SCRIPT, staged_script)
        for name in ('install-commit-guard.sh', 'commit-identity-guard.sh', 'owner-remote-patterns'):
            shutil.copy2(REPO / 'core' / 'commit-guard' / name, staged_dir / name)

        self.run_script('--owner', 'example-user', '--no-claude-attribution', script=staged_script)
        self.assertTrue(self.include_file.is_file())
        staged_doc = self.run_script('--owner', 'example-user', '--no-claude-attribution', '--doctor', script=staged_script)
        self.assertIn('ok: guard executable at', staged_doc.stdout)
        self.assertIn(str(staged_dir / 'commit-identity-guard.sh'), staged_doc.stdout)

        # Running --doctor from the repository checkout agrees on the exact staged guard= path.
        repo_doc = self.run_script('--owner', 'example-user', '--no-claude-attribution', '--doctor', script=SCRIPT)
        self.assertIn('ok: guard executable at', repo_doc.stdout)
        self.assertIn(str(staged_dir / 'commit-identity-guard.sh'), repo_doc.stdout)

    def test_groundwork_mac_coexistence_protects_legacy_git_hooks_and_gitconfig(self):
        legacy_hooks = self.gw_dir / 'git-hooks'
        legacy_hooks.mkdir(parents=True, exist_ok=True)
        pre_commit = legacy_hooks / 'pre-commit'
        pre_commit.write_text('#!/bin/sh\n# groundwork-mac hook\n')
        pre_commit.chmod(0o755)
        legacy_cfg = f'[core]\n\thooksPath = {legacy_hooks}\n'
        self.include_file.write_text(legacy_cfg)
        orig_gitconfig = '[user]\n\tname = Chezmoi User\n\temail = chezmoi@example.com\n'
        self.gitconfig.write_text(orig_gitconfig)
        (self.gw_dir / 'commit-guard.conf').write_text('owner = example-user\nclaude_attribution = false\n')

        # Non-interactive setup mode soft-skips (exit 0) without mutating anything.
        non_int = self.run_script()
        self.assertIn('managed by groundwork-mac', non_int.stderr)
        self.assertIn('groundwork-doctor --commit-identity', non_int.stderr)
        self.assertEqual(self.include_file.read_text(), legacy_cfg)
        self.assertEqual(self.gitconfig.read_text(), orig_gitconfig)
        self.assertFalse((self.hooks_dir / 'dispatch').exists())

        # Explicit CLI setup mode refuses (exit 1) without mutating anything.
        cli = self.run_script('--owner', 'example-user', '--user-email', 'alice@example.com', status=1)
        self.assertIn('managed by groundwork-mac', cli.stderr)
        self.assertIn('chezmoi', cli.stderr)
        self.assertIn('groundwork-doctor --commit-identity', cli.stderr)
        self.assertEqual(self.include_file.read_text(), legacy_cfg)
        self.assertEqual(self.gitconfig.read_text(), orig_gitconfig)
        self.assertFalse((self.hooks_dir / 'dispatch').exists())

        # --doctor mode refuses (exit 1) pointing to groundwork-doctor --commit-identity.
        doc = self.run_script('--doctor', status=1)
        self.assertIn('managed by groundwork-mac', doc.stderr)
        self.assertIn('groundwork-doctor --commit-identity', doc.stderr)

        # Also detected via shared chezmoi engine run_after_24 even without legacy git-hooks files.
        pre_commit.unlink()
        legacy_hooks.rmdir()
        self.include_file.unlink()
        share_engine_home = self.root / '.local' / 'share' / 'groundwork' / 'engine' / 'home'
        share_engine_home.mkdir(parents=True)
        (share_engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').write_text(
            '#!/bin/sh\n"$HOME/.local/share/groundwork/lib/commit-identity-install.sh" --guard "$CORE/core/commit-guard/commit-identity-guard.sh"\n'
        )
        non_int_engine = self.run_script()
        self.assertIn('managed by groundwork-mac', non_int_engine.stderr)
        self.assertFalse(self.include_file.exists())
        cli_engine = self.run_script('--owner', 'example-user', status=1)
        self.assertIn('managed by groundwork-mac', cli_engine.stderr)
        self.assertFalse(self.include_file.exists())
        doc_engine = self.run_script('--owner', 'example-user', '--doctor', status=1)
        self.assertIn('groundwork-doctor --commit-identity', doc_engine.stderr)

    def test_groundwork_mac_engine_dispatch_delegates_doctor(self):
        engine_root = self.root / 'code' / 'groundwork-mac'
        engine_home = engine_root / 'home'
        engine_core = engine_root / 'core' / 'commit-guard'
        engine_home.mkdir(parents=True)
        engine_core.mkdir(parents=True)
        (engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').write_text(
            '#!/bin/sh\nbash "$CORE/core/commit-guard/install-commit-guard.sh" --owner example-user\n'
        )
        for name in ('install-commit-guard.sh', 'commit-identity-guard.sh', 'owner-remote-patterns'):
            shutil.copy2(REPO / 'core' / 'commit-guard' / name, engine_core / name)

        # Simulate engine-installed hooks/dispatch targeting engine's commit-identity-guard.sh.
        subprocess.run(
            [str(self.bin / 'bash'), str(engine_core / 'install-commit-guard.sh'),
             '--owner', 'example-user', '--no-claude-attribution'],
            env=self.env,
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertTrue((self.hooks_dir / 'dispatch').is_file())

        # Setup still soft-skips (non-interactive) and refuses (explicit CLI),
        # while --doctor delegates cleanly to the engine's core installer.
        non_int = self.run_script()
        self.assertIn('managed by groundwork-mac', non_int.stderr)
        self.run_script('--owner', 'example-user', status=1)
        doc = self.run_script('--owner', 'example-user', '--no-claude-attribution', '--doctor')
        self.assertIn('ok: guard executable at', doc.stdout)
        self.assertIn(str(engine_core / 'commit-identity-guard.sh'), doc.stdout)

    def test_engine_hook_invokes_commit_guard_and_defers_when_engine_owns_it(self):
        missing = self.run_script(script=HOOK)
        self.assertIn('only skips commit-identity guard', missing.stderr)

        env = dict(self.env, GROUNDWORK_LINUX_COMMIT_GUARD=str(SCRIPT))
        helped = self.run_script('--help', script=HOOK, env=env)
        self.assertIn('--owner', helped.stdout)
        self.assertFalse(self.include_file.exists())

        fake_engine_root = self.root / 'fake-engine'
        fake_engine_home = fake_engine_root / 'home'
        fake_engine_core = fake_engine_root / 'core' / 'commit-guard'
        fake_engine_home.mkdir(parents=True)
        (fake_engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').write_text(
            '#!/bin/sh\n# legacy engine hook without core commit-identity-guard.sh\n'
        )

        # Configure commit-guard.conf so we can tell whether run_after_33 ran it.
        self.gw_dir.mkdir(parents=True, exist_ok=True)
        (self.gw_dir / 'commit-guard.conf').write_text('owner = example-user\nclaude_attribution = false\n')

        base_engine_env = dict(
            env,
            CHEZMOI_SOURCE_DIR=str(fake_engine_home),
            CHEZMOI_WORKING_TREE=str(fake_engine_root),
        )

        # (a) Engine lacks core/commit-guard/commit-identity-guard.sh: run_after_33 runs local helper.
        res_legacy = self.run_script(script=HOOK, env=base_engine_env)
        self.assertNotIn('skipping local commit-identity guard hook', res_legacy.stdout)
        self.assertTrue(self.include_file.is_file())
        self.include_file.unlink()
        shutil.rmtree(self.hooks_dir)

        # (b) Real groundwork-mac run_after_24 invoking commit-identity-install.sh --guard
        # .../core/commit-guard/commit-identity-guard.sh (no install-commit-guard.sh):
        # run_after_33 defers to run_after_24.
        fake_engine_core.mkdir(parents=True)
        (fake_engine_core / 'commit-identity-guard.sh').write_text('#!/usr/bin/env bash\n')
        (fake_engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').write_text(
            '#!/bin/sh\n'
            '"$HOME/.local/share/groundwork/lib/commit-identity-install.sh" \\\n'
            '  --guard "{{ .chezmoi.workingTree }}/core/commit-guard/commit-identity-guard.sh"\n'
        )
        deferred_real = self.run_script(script=HOOK, env=base_engine_env)
        self.assertIn('shared engine owns run_after_24-commit-identity-guard', deferred_real.stdout)
        self.assertFalse(self.include_file.exists())

        # (c) Engine run_after_24 invoking install-commit-guard.sh also defers.
        (fake_engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').write_text(
            '#!/bin/sh\nbash "$CORE/core/commit-guard/install-commit-guard.sh" --owner example-user\n'
        )
        deferred_core = self.run_script(script=HOOK, env=base_engine_env)
        self.assertIn('shared engine owns run_after_24-commit-identity-guard', deferred_core.stdout)
        self.assertFalse(self.include_file.exists())

        # (d) Even without engine run_after_24, legacy groundwork-mac git-hooks config defers.
        (fake_engine_home / 'run_after_24-commit-identity-guard.sh.tmpl').unlink()
        legacy_hooks = self.gw_dir / 'git-hooks'
        legacy_hooks.mkdir(parents=True, exist_ok=True)
        (legacy_hooks / 'pre-commit').write_text('#!/bin/sh\n')
        deferred_hooks = self.run_script(script=HOOK, env=base_engine_env)
        self.assertIn('shared engine owns run_after_24-commit-identity-guard', deferred_hooks.stdout)
        self.assertFalse(self.include_file.exists())
        (legacy_hooks / 'pre-commit').unlink()
        legacy_hooks.rmdir()

        self.include_file.write_text(f'[core]\n\thooksPath = {legacy_hooks}\n')
        deferred_cfg = self.run_script(script=HOOK, env=base_engine_env)
        self.assertIn('shared engine owns run_after_24-commit-identity-guard', deferred_cfg.stdout)


if __name__ == '__main__':
    unittest.main()
