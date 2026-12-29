"""Tests for install_chrome.py. Run: python tests/test_install_chrome.py

The script installs the Obsidian settings, the dashboard note, the Bases,
the empty folders and the git ignore lines of a new project. These tests
run it against a temporary project, with an invented folder standing in for
the scraibe plugin, and compare bytes where nothing may be lost.
"""
import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'install_chrome.py')
WORLDVAULT = os.path.join(ROOT, 'skills', 'worldbuilder-setup', 'worldvault')

IGNORE_LINES = [b'exports/releases/', b'exports/trial/',
                b'exports/ainime/extract-*/',
                b'exports/ainime/assets-pruned-*/']
FOUR = b''.join(line + b'\n' for line in IGNORE_LINES)

# Runs the script in a child process with one step replaced, so a test can
# fail or end the run exactly there. reached() proves the step was run.
DRIVER = '''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('target', sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def reached():
    print('REACHED', file=sys.stderr, flush=True)
{fault}
sys.argv = sys.argv[1:]
sys.exit(m.main())
'''


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def tree(root):
    """Every folder and every file with its bytes."""
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs:
            found[os.path.relpath(os.path.join(folder, name), root)] = None
        for name in files:
            path = os.path.join(folder, name)
            found[os.path.relpath(path, root)] = read(path)
    return found


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, 'my world')
        os.makedirs(self.root)
        self.scraibe = os.path.join(tmp.name, 'stand in')
        defaults = os.path.join(self.scraibe, 'defaults', 'obsidian')
        write(os.path.join(defaults, 'app.json'), b'{"from": "stand-in"}\n')
        write(os.path.join(defaults, 'appearance.json'), b'{}\r\n')
        write(os.path.join(defaults, 'plugins', 'invented', 'main.js'),
              b'// invented\n')

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def args(self, *extra):
        return ['--project-root', self.root, '--name', 'Quill Harbor',
                '--scraibe', self.scraibe, *extra]

    def run_script(self, *extra):
        return subprocess.run([sys.executable, SCRIPT, *self.args(*extra)],
                              capture_output=True, text=True)

    def run_faulted(self, fault, *extra):
        r = subprocess.run(
            [sys.executable, '-c', DRIVER.replace('{fault}', fault), SCRIPT,
             *self.args(*extra)], capture_output=True, text=True)
        self.assertIn('REACHED', r.stderr, r.stderr)
        return r

    def assert_no_temporary(self):
        self.assertEqual([p for p in tree(self.root) if p.endswith('.tmp')], [])


class InstallTests(Base):
    def test_a_first_run_installs_everything(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        # the plugin's settings lie over the stand-in's
        self.assertEqual(
            read(self.path('.obsidian', 'app.json')),
            read(os.path.join(WORLDVAULT, '.obsidian', 'app.json')))
        self.assertEqual(read(self.path('.obsidian', 'appearance.json')),
                         b'{}\r\n')
        self.assertEqual(
            read(self.path('.obsidian', 'plugins', 'invented', 'main.js')),
            b'// invented\n')
        self.assertEqual(
            read(self.path('Home.md')),
            read(os.path.join(WORLDVAULT, 'Home.md')).replace(
                b'{{PROJECT_NAME}}', b'Quill Harbor'))
        for name in os.listdir(os.path.join(WORLDVAULT, '_bases')):
            self.assertEqual(read(self.path('_bases', name)),
                             read(os.path.join(WORLDVAULT, '_bases', name)))
        for folder in ('notes', 'project', 'reference', '_attachments'):
            self.assertEqual(os.listdir(self.path(folder)), [], folder)
        self.assertEqual(read(self.path('.gitignore')), FOUR)
        self.assert_no_temporary()

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(self.run_script().returncode, 0)
        before = tree(self.root)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(tree(self.root), before)

    def assert_edit_is_kept(self, *parts):
        self.assertEqual(self.run_script().returncode, 0)
        write(self.path(*parts), b'the human wrote this\n')
        os.remove(self.path('.obsidian', 'appearance.json'))
        before = tree(self.root)

        r = self.run_script()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(parts[-1], r.stdout + r.stderr)
        self.assertEqual(tree(self.root), before)

        r = self.run_script('--check')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(tree(self.root), before)

        r = self.run_script('--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(parts[-1], r.stdout)
        self.assertEqual(read(self.path(*parts)), b'the human wrote this\n')
        self.assertEqual(read(self.path('.obsidian', 'appearance.json')),
                         b'{}\r\n')

    def test_an_edited_home_note_is_kept(self):
        self.assert_edit_is_kept('Home.md')

    def test_an_edited_base_is_kept(self):
        self.assert_edit_is_kept('_bases', 'characters.base')

    def test_check_on_an_empty_project_writes_nothing(self):
        r = self.run_script('--check')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Home.md', r.stdout)
        self.assertEqual(os.listdir(self.root), [])

    def test_the_two_options_exclude_each_other(self):
        r = self.run_script('--check', '--keep-existing')
        self.assertEqual(r.returncode, 2)
        self.assertIn('not allowed with', r.stderr)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_folder_that_is_not_scraibe_is_refused(self):
        self.scraibe = self.path('nowhere')
        r = self.run_script()
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('ERROR', r.stderr)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_file_where_a_folder_belongs_is_refused_before_any_write(self):
        write(self.path('_bases'), b'mine\n')
        before = tree(self.root)
        r = self.run_script()
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('ERROR', r.stderr)
        self.assertEqual(tree(self.root), before)


class FailureTests(Base):
    def test_a_run_ended_after_some_files_is_completed_by_a_second(self):
        r = self.run_faulted('''
real = m.publish_new
count = []
def publish_new(temp, final):
    count.append(1)
    if len(count) == 3:
        reached()
        os._exit(7)
    real(temp, final)
m.publish_new = publish_new
''')
        self.assertEqual(r.returncode, 7)
        published = {p: d for p, d in tree(self.root).items()
                     if d is not None and not p.endswith('.tmp')}
        self.assertEqual(len(published), 2)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        after = tree(self.root)
        for path, data in published.items():
            self.assertEqual(after[path], data, path)
        self.assertIn('Home.md', after)

    def test_a_name_taken_before_publication_keeps_its_bytes(self):
        r = self.run_faulted('''
real = m.publish_new
def publish_new(temp, final):
    if os.path.basename(final) == 'Home.md':
        with open(final, 'wb') as f:
            f.write(b'arrived late')
        reached()
    real(temp, final)
m.publish_new = publish_new
''')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(read(self.path('Home.md')), b'arrived late')
        self.assertIn('Not written', r.stderr)
        self.assert_no_temporary()

    def test_a_volume_without_hard_links_publishes_nothing(self):
        r = self.run_faulted('''
def link(*a, **k):
    reached()
    raise OSError(1, 'Incorrect function')
os.link = link
''')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('Incorrect function', r.stderr)
        self.assertEqual([p for p, d in tree(self.root).items()
                          if d is not None], [])


class ReviewFindingTests(Base):
    def load(self):
        spec = importlib.util.spec_from_file_location('chrome', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_in_process(self, module, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', [SCRIPT, *self.args(*extra)]), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = module.main()
        return code, err.getvalue()

    def test_a_linked_ignore_file_that_must_change_is_refused(self):
        write(self.path('.gitignore'), b'mine\n')
        before = tree(self.root)
        with mock.patch.object(os.path, 'islink',
                               lambda p: str(p).endswith('.gitignore')):
            for mode in ((), ('--check',), ('--keep-existing',)):
                with self.subTest(mode=mode):
                    code, err = self.run_in_process(self.load(), *mode)
                    self.assertEqual(code, 2, err)
                    self.assertIn('is a symbolic link to', err)
                    self.assertEqual(tree(self.root), before)

    def test_control_a_linked_ignore_file_needing_no_change_passes(self):
        write(self.path('.gitignore'), FOUR)
        with mock.patch.object(os.path, 'islink',
                               lambda p: str(p).endswith('.gitignore')):
            code, err = self.run_in_process(self.load())
        self.assertEqual(code, 0, err)

    def test_a_target_that_is_not_a_usable_file_is_refused(self):
        os.makedirs(self.path('Home.md'))
        before = tree(self.root)
        for mode in ((), ('--check',), ('--keep-existing',)):
            with self.subTest(mode=mode):
                r = self.run_script(*mode)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn('is not a file', r.stderr)
                self.assertEqual(tree(self.root), before)

    def test_a_name_outside_the_output_code_page_prints(self):
        self.root = os.path.join(self.root, chr(0x6708))
        env = dict(os.environ, PYTHONIOENCODING='cp1252')
        for mode in (('--check',), (), ()):
            with self.subTest(mode=mode):
                r = subprocess.run(
                    [sys.executable, SCRIPT, *self.args(*mode)],
                    capture_output=True, env=env)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_file_above_the_project_root_is_refused(self):
        write(self.path('blocker'), b'mine')
        self.root = self.path('blocker', 'world')
        for mode in ((), ('--check',), ('--keep-existing',)):
            with self.subTest(mode=mode):
                r = self.run_script(*mode)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn('is not a folder', r.stderr)

    def test_an_unlistable_source_folder_is_an_error(self):
        module = self.load()
        real, reached = os.scandir, []

        def deny(path='.'):
            if str(path).startswith(self.scraibe):
                reached.append(path)
                raise PermissionError('denied')
            return real(path)

        with mock.patch.object(os, 'scandir', deny):
            code, err = self.run_in_process(module)
        self.assertTrue(reached)
        self.assertEqual(code, 2, err)
        self.assertEqual(tree(self.root), {})


class LastReviewTests(Base):
    def test_a_changed_temporary_file_does_not_replace_the_ignore_file(self):
        write(self.path('.gitignore'), b'first\n')
        r = self.run_faulted('''
real = m.write_temporary
def write_temporary(path, data):
    temp = real(path, data)
    if path.endswith('.gitignore'):
        with open(temp, 'wb') as f:
            f.write(b'substituted')
        reached()
    return temp
m.write_temporary = write_temporary
''')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(read(self.path('.gitignore')), b'first\n')
        self.assertIn('temporary file', r.stderr)
        self.assertIn('Not written', r.stderr)
        self.assert_no_temporary()

    def test_a_published_file_is_reported_when_its_temporary_name_stays(self):
        r = self.run_faulted('''
real = os.remove
def remove(path):
    if '.gitignore.' not in path and 'Home.md.' in path:
        reached()
        raise PermissionError('held by another program')
    real(path)
os.remove = remove
''')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Home.md', r.stdout)
        self.assertIn('left the temporary file', r.stderr)
        self.assertEqual(read(self.path('.gitignore')), FOUR)


class IgnoreFileTests(Base):
    def assert_ignore(self, before, after):
        write(self.path('.gitignore'), before)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(self.path('.gitignore')), after)
        self.assert_no_temporary()

    def test_a_last_line_without_a_break_is_not_joined(self):
        self.assert_ignore(b'secret.txt', b'secret.txt\n' + FOUR)

    def test_half_an_ignore_line_at_the_end_is_kept(self):
        self.assert_ignore(b'exports/rele', b'exports/rele\n' + FOUR)

    def test_windows_line_ends_stay(self):
        before = b'secret.txt\r\nexports/trial/  \r\n'
        lacking = [IGNORE_LINES[0], IGNORE_LINES[2], IGNORE_LINES[3]]
        self.assert_ignore(
            before, before + b''.join(line + b'\r\n' for line in lacking))

    def test_a_complete_ignore_file_is_not_written(self):
        write(self.path('.gitignore'), b'mine\n' + FOUR)
        stamp = os.stat(self.path('.gitignore')).st_mtime_ns
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(self.path('.gitignore')), b'mine\n' + FOUR)
        self.assertEqual(os.stat(self.path('.gitignore')).st_mtime_ns, stamp)

    def test_a_change_by_another_writer_is_not_replaced(self):
        write(self.path('.gitignore'), b'first\n')
        r = self.run_faulted('''
real = m.replace_if_unchanged
def replace_if_unchanged(path, old, new):
    with open(path, 'wb') as f:
        f.write(b'another writer')
    reached()
    real(path, old, new)
m.replace_if_unchanged = replace_if_unchanged
''')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(read(self.path('.gitignore')), b'another writer')
        self.assertIn('changed during the run', r.stderr)
        self.assert_no_temporary()


if __name__ == '__main__':
    unittest.main()
