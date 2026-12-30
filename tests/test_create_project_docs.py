"""Tests for create_project_docs.py. Run: python tests/test_create_project_docs.py

The script lays down a new worldbuilder project: the three project
documents under `project/`. These tests run it against a
temporary project root and assert on what lands there.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

from fixture import run_main

import create_project_docs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'create_project_docs.py')
DOCUMENTS = ('foundation', 'plan', 'direction')


def run(project_root):
    return subprocess.run(
        [sys.executable, SCRIPT, '--project-root', project_root,
         '--name', 'Test World'],
        capture_output=True, text=True)


def split_front_matter(text):
    _, front, body = text.split('---', 2)
    return yaml.safe_load(front), body.lstrip('\n')


class ProjectRootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.result = run(self.root)

    def test_the_run_succeeds(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_the_root_holds_only_what_the_script_declares(self):
        self.assertEqual(set(os.listdir(self.root)),
                         {'project'})

    def test_the_three_project_documents_are_written(self):
        self.assertEqual(
            set(os.listdir(os.path.join(self.root, 'project'))),
            {'foundation.md', 'plan.md', 'direction.md'})

    def test_the_project_documents_are_born_with_empty_tags(self):
        for name in ('foundation', 'plan', 'direction'):
            with open(os.path.join(self.root, 'project', f'{name}.md'),
                      encoding='utf-8') as f:
                front, _ = split_front_matter(f.read())
            self.assertEqual(front['tags'], [], name)

    def test_the_plan_keeps_its_cast_plan_and_has_no_phase_status(self):
        with open(os.path.join(self.root, 'project', 'plan.md'),
                  encoding='utf-8') as f:
            text = f.read()
        self.assertIn('## Cast Plan', text)
        self.assertNotIn('## Phase Status', text)

    def write_sentinels(self):
        paths = {name: os.path.join(self.root, 'project', f'{name}.md')
                 for name in DOCUMENTS}
        for name, path in paths.items():
            with open(path, 'wb') as f:
                f.write(f'sentinel of {name}'.encode())
        return paths

    def check_sentinels(self, paths):
        for name, path in paths.items():
            with open(path, 'rb') as f:
                self.assertEqual(f.read(), f'sentinel of {name}'.encode(),
                                 name)

    def changed_documents(self, paths):
        found = []
        for name, path in paths.items():
            with open(path, 'rb') as f:
                if f.read() != f'sentinel of {name}'.encode():
                    found.append(name)
        return found

    def test_a_second_run_refuses_rather_than_overwriting(self):
        """Each document holds a sentinel; after the second run it holds
        the same bytes, and the run has refused."""
        paths = self.write_sentinels()
        self.assertEqual(run(self.root).returncode, 1)
        self.check_sentinels(paths)

    def test_the_second_run_check_fails_on_a_script_that_overwrites(self):
        # The script renders each document before it looks whether the file
        # exists, so a stand-in that overwrites there leaves the script's
        # own refusal, and its exit code 1, in place.
        real_render = create_project_docs.render_doc
        for overwritten in (DOCUMENTS, ('foundation',), ('plan',),
                            ('direction',)):
            reached = []

            def render_doc(doc_type, *rest):
                reached.append(doc_type)
                if doc_type in overwritten:
                    path = os.path.join(self.root, 'project', f'{doc_type}.md')
                    with open(path, 'w', encoding='utf-8') as f:
                        f.write('overwritten')
                return real_render(doc_type, *rest)

            with self.subTest(overwritten=overwritten), mock.patch.object(
                    create_project_docs, 'render_doc', render_doc):
                paths = self.write_sentinels()
                code = run_main(create_project_docs, '--project-root',
                                self.root, '--name', 'Test World')[0]
                self.assertEqual(reached, list(DOCUMENTS))
                self.assertEqual(self.changed_documents(paths),
                                 list(overwritten))
                self.assertEqual(code, 1)
                with self.assertRaises(AssertionError):
                    self.check_sentinels(paths)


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

DOCS = ('foundation.md', 'plan.md', 'direction.md')
YAML_LINE = ('ERROR PyYAML is not installed; install it with: '
             'python -m pip install --user pyyaml')


class SafeWriteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.root = os.path.join(tmp.name, 'my world')
        os.makedirs(self.root)

    def doc(self, name):
        return os.path.join(self.root, 'project', name)

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    def read(self, path):
        with open(path, 'rb') as f:
            return f.read()

    def listing(self):
        project = os.path.join(self.root, 'project')
        return sorted(os.listdir(project)) if os.path.isdir(project) else []

    def run_script(self, *extra, name='Test World', env=None):
        return subprocess.run(
            [sys.executable, SCRIPT, '--project-root', self.root,
             '--name', name, *extra],
            capture_output=True, text=True, env=env)

    def run_faulted(self, fault, *extra):
        r = subprocess.run(
            [sys.executable, '-c', DRIVER.replace('{fault}', fault), SCRIPT,
             '--project-root', self.root, '--name', 'Test World', *extra],
            capture_output=True, text=True)
        self.assertIn('REACHED', r.stderr, r.stderr)
        return r

    def test_an_existing_document_stops_the_run_before_any_write(self):
        self.write(self.doc('plan.md'), b'my own plan\n')
        r = self.run_script()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.listing(), ['plan.md'])
        self.assertEqual(self.read(self.doc('plan.md')), b'my own plan\n')
        for name in DOCS:
            self.assertIn(name, r.stdout + r.stderr)

    def test_keep_existing_creates_only_the_missing_documents(self):
        self.write(self.doc('plan.md'), b'my own plan\n')
        r = self.run_script('--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.listing(), sorted(DOCS))
        self.assertEqual(self.read(self.doc('plan.md')), b'my own plan\n')
        self.assertIn('Kept ', r.stdout)

    def test_check_writes_nothing(self):
        r = self.run_script('--check')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(self.root), [])
        self.write(self.doc('plan.md'), b'my own plan\n')
        r = self.run_script('--check')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('plan.md', r.stdout + r.stderr)
        self.assertEqual(self.listing(), ['plan.md'])

    def test_the_two_options_exclude_each_other(self):
        r = self.run_script('--check', '--keep-existing')
        self.assertEqual(r.returncode, 2)
        self.assertIn('not allowed with', r.stderr)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_write_cut_short_leaves_no_document(self):
        # A killed run may leave its temporary file; a run that ends by
        # itself adds nothing.
        for fault, code, added in (
                ('os._exit(7)', 7, 1),
                ("raise OSError(28, 'disk full')", 2, 0)):
            with self.subTest(fault=fault):
                before = self.listing()
                r = self.run_faulted(f'''
def publish_new(temp, final):
    reached()
    {fault}
m.publish_new = publish_new
''')
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertEqual(
                    [n for n in self.listing() if n in DOCS], [])
                self.assertEqual(len(self.listing()), len(before) + added)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(set(DOCS) <= set(self.listing()))

    def test_a_run_ended_after_one_document_is_completed_later(self):
        r = self.run_faulted('''
real = m.publish_new
count = []
def publish_new(temp, final):
    count.append(1)
    if len(count) == 2:
        reached()
        os._exit(7)
    real(temp, final)
m.publish_new = publish_new
''')
        self.assertEqual(r.returncode, 7)
        first = self.read(self.doc('foundation.md'))
        r = self.run_script('--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(self.doc('foundation.md')), first)
        self.assertTrue(set(DOCS) <= set(self.listing()))

    def test_a_name_taken_before_publication_keeps_its_bytes(self):
        r = self.run_faulted('''
real = m.publish_new
def publish_new(temp, final):
    if os.path.basename(final) == 'plan.md':
        with open(final, 'wb') as f:
            f.write(b'arrived late')
        reached()
    real(temp, final)
m.publish_new = publish_new
''')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.read(self.doc('plan.md')), b'arrived late')
        self.assertEqual(self.listing(), ['foundation.md', 'plan.md'])
        self.assertIn('Not written', r.stderr)

    def test_a_volume_without_hard_links_publishes_nothing(self):
        r = self.run_faulted('''
def link(*a, **k):
    reached()
    raise OSError(1, 'Incorrect function')
os.link = link
''')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('Incorrect function', r.stderr)
        self.assertEqual(self.listing(), [])

    def test_a_missing_body_template_stops_before_any_write(self):
        empty = os.path.join(self.tmp, 'no templates')
        os.makedirs(empty)
        for extra in ((), ('--check',)):
            r = self.run_faulted(f'm.TEMPLATES_DIR = {empty!r}\nreached()',
                                 *extra)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn('ERROR', r.stderr)
            self.assertEqual(os.listdir(self.root), [])

    def test_the_refusal_says_which_documents_exist_and_which_are_missing(
            self):
        self.write(self.doc('plan.md'), b'my own plan\n')
        r = self.run_script()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stderr.splitlines(), [
            f'Already exists: {self.doc("plan.md")}',
            f'Missing: {self.doc("foundation.md")}',
            f'Missing: {self.doc("direction.md")}'])

    def test_a_later_template_that_fails_stops_before_the_first_document(self):
        # The first document's template is good, so a script that reads and
        # writes one document after another would leave that document behind.
        folder = os.path.join(self.tmp, 'templates')
        self.write(os.path.join(folder, 'foundation.md'), self.read(
            os.path.join(ROOT, 'defaults', 'templates', 'foundation.md')))
        plan = os.path.join(folder, 'plan.md')
        fault = f'm.TEMPLATES_DIR = {folder!r}\nreached()'
        for state in ('missing', 'a folder'):
            with self.subTest(plan_template=state):
                if state == 'a folder':
                    os.makedirs(plan)
                r = self.run_faulted(fault)
                self.assertEqual(r.returncode, 2, r.stderr)
                [error] = [li for li in r.stderr.splitlines()
                           if li != 'REACHED']
                self.assertTrue(error.startswith('ERROR'), error)
                self.assertIn('plan.md', error)
                self.assertEqual(os.listdir(self.root), [])
        os.rmdir(plan)
        self.write(plan, b'## Cast Plan\n')
        r = self.run_faulted(fault)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.listing(), sorted(DOCS))

    def assert_name_refused(self, name):
        for extra in ((), ('--check',)):
            r = self.run_script(*extra, name=name)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
            self.assertIn('line break', r.stderr)
            self.assertEqual(os.listdir(self.root), [])

    def test_a_name_with_a_line_feed_is_refused(self):
        self.assert_name_refused('Quill' + chr(10) + 'Harbor')

    def test_a_name_with_a_carriage_return_is_refused(self):
        self.assert_name_refused('Quill' + chr(13) + 'Harbor')

    def test_control_an_ordinary_name_is_the_heading(self):
        r = self.run_script(name='Quill Harbor: the 2nd')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'# Quill Harbor: the 2nd World Foundation',
                      self.read(self.doc('foundation.md')))

    def yaml_env(self, module):
        stand_in = os.path.join(self.tmp, 'stand in')
        self.write(os.path.join(stand_in, f'{module}.py'),
                   b"raise ImportError('not installed')\n")
        return dict(os.environ, PYTHONPATH=stand_in)

    def test_a_missing_pyyaml_is_one_line(self):
        r = self.run_script(env=self.yaml_env('yaml'))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual((r.stdout + r.stderr).strip(), YAML_LINE)
        self.assertEqual(os.listdir(self.root), [])

    def test_control_another_broken_module_changes_nothing(self):
        r = self.run_script(env=self.yaml_env('invented_module'))
        self.assertEqual(r.returncode, 0, r.stderr)


class UnusableTargetTests(unittest.TestCase):
    def test_a_target_that_is_not_a_usable_file_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, 'project', 'plan.md'))
            for mode in ((), ('--check',), ('--keep-existing',)):
                with self.subTest(mode=mode):
                    r = subprocess.run(
                        [sys.executable, SCRIPT, '--project-root', root,
                         '--name', 'Test World', *mode],
                        capture_output=True, text=True)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertIn('is not a file', r.stderr)
                    self.assertEqual(os.listdir(os.path.join(root, 'project')),
                                     ['plan.md'])


class DocumentFailureTests(unittest.TestCase):
    setUp = SafeWriteTests.setUp
    write = SafeWriteTests.write
    run_faulted = SafeWriteTests.run_faulted

    def test_a_malformed_roster_is_one_error_and_exit_2(self):
        path = os.path.join(self.tmp, 'roster.json')
        for roster in (b'[]', b'{}', b'{"types": null}', b'{"types": []}',
                       b'{"types": {"plan": null}}',
                       b'{"types": {"plan": {"template_file": 5}}}',
                       b'{"types": {}}',
                       b'{"types": {"plan": {"template_file": 0}}}',
                       b'{"types": {"plan": {"template_file": ""}}}',
                       b'{"types": {"plan": {"template_file": null}}}',
                       b'{"types": {"plan": {"template_file": []}}}'):
            with self.subTest(roster=roster):
                self.write(path, roster)
                r = self.run_faulted(f'm.TYPES_FILE = {path!r}\nreached()')
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertNotIn('Traceback', r.stderr)
                self.assertEqual(os.listdir(self.root), [])

    def test_a_name_outside_the_output_code_page_prints(self):
        root = os.path.join(self.tmp, chr(0x6708))
        env = dict(os.environ, PYTHONIOENCODING='cp1252')
        # A check, a run that writes, and a run that finds the documents.
        for mode, code in ((('--check',), 0), ((), 0), ((), 1)):
            with self.subTest(mode=mode, code=code):
                r = subprocess.run(
                    [sys.executable, SCRIPT, '--project-root', root,
                     '--name', 'Test World', *mode],
                    capture_output=True, env=env)
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertNotIn(b'Traceback', r.stderr)

    def test_a_published_document_is_reported_when_its_temporary_name_stays(
            self):
        r = self.run_faulted('''
real = os.remove
def remove(path):
    if 'plan.md.' in path:
        reached()
        raise PermissionError('held by another program')
    real(path)
os.remove = remove
''')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('plan.md', r.stdout)
        self.assertIn('left the temporary file', r.stderr)

    def test_a_file_above_the_project_root_is_refused(self):
        blocker = os.path.join(self.tmp, 'blocker')
        self.write(blocker, b'mine')
        for mode in ((), ('--check',)):
            with self.subTest(mode=mode):
                r = subprocess.run(
                    [sys.executable, SCRIPT, '--project-root',
                     os.path.join(blocker, 'world'), '--name', 'Test World',
                     *mode], capture_output=True, text=True)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn('is not a folder', r.stderr)


class ExportDiffLookupTests(unittest.TestCase):
    """export_diff.py needs a world.json to get any further, so these tests
    check the foundation lookup, the narrowest point a small fixture
    reaches: with project/foundation.md the run gets past it and stops at
    the missing world.json; with only project/seed.md it stops at the
    lookup and names foundation.md."""

    EXPORT_DIFF = os.path.join(ROOT, 'scripts', 'export_diff.py')

    def run_diff(self, filename):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = os.path.join(tmp.name, 'world', 'project')
        os.makedirs(project)
        os.makedirs(os.path.join(tmp.name, 'exports', 'ainime'))
        with open(os.path.join(project, filename), 'w',
                  encoding='utf-8') as f:
            f.write('# Foundation' + chr(10))
        return subprocess.run([sys.executable, self.EXPORT_DIFF, tmp.name],
                              capture_output=True, text=True)

    def test_foundation_md_passes_the_lookup(self):
        r = self.run_diff('foundation.md')
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('foundation.md not found', r.stderr)
        self.assertIn('world.json', r.stderr)

    def test_only_seed_md_fails_naming_foundation_md(self):
        r = self.run_diff('seed.md')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('foundation.md not found', r.stderr)


if __name__ == '__main__':
    unittest.main()
