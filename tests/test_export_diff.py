"""Tests for export_diff.py: the diff workflow over the versioned world.json.

The project keeps world.json under exports/ainime/ and builds the .sbworld
archive from it with the release command (world_release.py build). export_diff.py reads and writes the
versioned world.json only and never touches an archive.
Run: python -m pytest tests/test_export_diff.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

from fixture import run_main

import export_diff

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'export_diff.py')
FOUNDATION_SKILL = os.path.join(ROOT, 'skills',
                                'worldbuilder-world-foundation', 'SKILL.md')

FOUNDATION = (
    '# Foundation\n\n'
    '## Setting Summary\n\nA new summary of the world.\n\n'
    '## Community\n\nA new community blurb.\n'
)

# The sections of the foundation document, as the foundation skill spells
# them, each with the key of world.json its value must reach.
SECTION_KEYS = (
    ('Setting Summary', 'settingSummary'),
    ('Genre and Tone', 'genre'),
    ('Inspirations', 'inspirations'),
    ('Tonal Inspirations', 'tonalInspirations'),
    ('Key Tropes and Themes', 'keyTropesAndThemes'),
    ('Community', 'communityDescription'),
    ('World Introduction', 'introText'),
    ('Opening Situation', 'initialStoryArc'),
)
LIST_KEYS = ('inspirations', 'tonalInspirations', 'keyTropesAndThemes')
# The ninth entry of the skill's list says what the document does not hold.
NOT_A_SECTION = 'Story Direction note'
# Headings the script reads that the skill's list does not name.
UNLISTED_HEADINGS = {'Era', 'Daily Directive'}

# Started as its own process by the archive test: an audit hook cannot be
# removed again. It keeps the path of every file the process opens, puts the
# named stand-in in the place of `save_world`, runs the script and prints the
# paths.
RECORDER = r'''
import importlib.util, json, os, pathlib, sys, zipfile

opened = []


def hook(event, args):
    if event == 'open' and not isinstance(args[0], int):
        opened.append(os.fsdecode(args[0]))


sys.addaudithook(hook)
script, fault, root = sys.argv[1:4]
spec = importlib.util.spec_from_file_location('export_diff', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
real_save = module.save_world


def save_world(world_path, *rest):
    real_save(world_path, *rest)
    archive = os.path.join(os.path.dirname(world_path), 'World.sbworld')
    if fault == 'add':
        with zipfile.ZipFile(archive, 'a') as z:
            z.writestr('added.txt', 'added')
    elif fault == 'open':
        open(archive, 'rb').close()
    elif fault == 'Path.open':
        pathlib.Path(archive).open('rb').close()
    elif fault == 'os.open':
        os.close(os.open(archive, os.O_RDONLY))
    elif fault == 'zipfile.ZipFile':
        zipfile.ZipFile(archive).close()


if fault != 'none':
    module.save_world = save_world
sys.argv = [script, root, '--apply-all']
module.main()
print('OPENED ' + json.dumps(opened))
'''


class ExportDiffApplyTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        project = os.path.join(self.root, 'world', 'project')
        os.makedirs(project)
        with open(os.path.join(project, 'foundation.md'), 'w',
                  encoding='utf-8', newline='\n') as f:
            f.write(FOUNDATION)
        self.exports = os.path.join(self.root, 'exports', 'ainime')
        os.makedirs(self.exports)
        self.world_path = os.path.join(self.exports, 'world.json')
        self.world = {
            'settingSummary': 'An old summary.',
            'communityDescription': 'An old blurb.',
            'characters': [{'name': 'Adeline', 'baseProfile': 'kept'}],
        }
        self.write_world(self.world)

    def write_world(self, world, eol='\r\n', trailing=False):
        text = json.dumps(world, indent=2, ensure_ascii=False)
        if trailing:
            text += '\n'
        with open(self.world_path, 'wb') as f:
            f.write(text.replace('\n', eol).encode('utf-8'))

    def read_world_bytes(self):
        with open(self.world_path, 'rb') as f:
            return f.read()

    def run_diff(self, *args):
        return subprocess.run([sys.executable, SCRIPT, self.root, *args],
                              capture_output=True, text=True)

    def test_diff_alone_writes_nothing(self):
        before = self.read_world_bytes()
        r = self.run_diff()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('settingSummary', r.stdout)
        self.assertEqual(self.read_world_bytes(), before)

    def test_apply_changes_only_the_named_field(self):
        r = self.run_diff('--apply', 'settingSummary')
        self.assertEqual(r.returncode, 0, r.stderr)
        after = json.loads(self.read_world_bytes())
        self.assertEqual(after['settingSummary'], 'A new summary of the world.')
        self.assertEqual(after['communityDescription'], 'An old blurb.')
        self.assertEqual(after['characters'], self.world['characters'])

    def test_apply_keeps_line_endings_and_trailing_newline(self):
        self.write_world(self.world, eol='\r\n', trailing=False)
        self.run_diff('--apply', 'settingSummary')
        raw = self.read_world_bytes()
        self.assertIn(b'\r\n', raw)
        self.assertFalse(raw.endswith(b'\n'))
        self.write_world(self.world, eol='\n', trailing=True)
        self.run_diff('--apply', 'settingSummary')
        raw = self.read_world_bytes()
        self.assertNotIn(b'\r', raw)
        self.assertTrue(raw.endswith(b'\n'))

    def test_apply_writes_no_sbworld_and_leaves_an_existing_one_alone(self):
        archive = os.path.join(self.exports, 'World.sbworld')
        with open(archive, 'wb') as f:
            f.write(b'an archive this script must not touch')
        r = self.run_diff('--apply-all')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(archive, 'rb') as f:
            self.assertEqual(f.read(), b'an archive this script must not touch')
        self.assertEqual(sorted(os.listdir(self.exports)),
                         ['World.sbworld', 'world.json'])

    def test_missing_world_json_fails_naming_it(self):
        os.remove(self.world_path)
        r = self.run_diff()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('world.json', r.stderr)

    def apply_all_recorded(self, fault):
        """(archive bytes before, after, files of the folder before, after,
        paths the process opened) of one recorded `--apply-all` run."""
        archive = os.path.join(self.exports, 'World.sbworld')
        self.write_world(self.world)
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('world.json', '{}')
        with open(archive, 'rb') as f:
            before = f.read()
        files = sorted(os.listdir(self.exports))
        r = subprocess.run(
            [sys.executable, '-c', RECORDER, SCRIPT, fault, self.root],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        opened = json.loads(r.stdout.splitlines()[-1].split(' ', 1)[1])
        with open(archive, 'rb') as f:
            after = f.read()
        return before, after, files, sorted(os.listdir(self.exports)), opened

    def archives(self, opened):
        return [p for p in opened if p.lower().endswith('.sbworld')]

    def test_the_script_does_not_import_zipfile(self):
        before, after, files, files_after, opened = \
            self.apply_all_recorded('none')
        self.assertEqual(after, before)
        self.assertEqual(files_after, files)
        self.assertEqual(self.archives(opened), [])
        # the record is live: it holds a file the run is known to read
        self.assertTrue([p for p in opened if p.endswith('foundation.md')])

    def test_the_archive_checks_fail_on_a_script_that_changes_or_opens_one(
            self):
        before, after, _, _, _ = self.apply_all_recorded('add')
        self.assertNotEqual(after, before)
        for way in ('open', 'Path.open', 'os.open', 'zipfile.ZipFile'):
            with self.subTest(way=way):
                opened = self.apply_all_recorded(way)[4]
                self.assertTrue(self.archives(opened))

    def test_a_second_apply_all_finds_nothing_and_writes_nothing(self):
        first = self.run_diff('--apply-all')
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.read_world_bytes()
        second = self.run_diff('--apply-all')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn('No differences between source documents and world.json.',
                      second.stdout)
        self.assertEqual(self.read_world_bytes(), before)



class ExportDiffDurabilityAndLayoutTests(unittest.TestCase):

    def make_root(self, nested):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        base = os.path.join(root, 'world') if nested else root
        os.makedirs(os.path.join(base, 'project'))
        with open(os.path.join(base, 'project', 'foundation.md'), 'w',
                  encoding='utf-8', newline='\n') as f:
            f.write(FOUNDATION)
        exports = os.path.join(root, 'exports', 'ainime')
        os.makedirs(exports)
        with open(os.path.join(exports, 'world.json'), 'w',
                  encoding='utf-8') as f:
            json.dump({'settingSummary': 'old'}, f, indent=2)
        return root, exports

    def run_diff(self, root, *args):
        return subprocess.run([sys.executable, SCRIPT, root, *args],
                              capture_output=True, text=True)

    def test_project_directly_under_the_root_is_found(self):
        root, exports = self.make_root(nested=False)
        r = self.run_diff(root, '--apply', 'settingSummary')
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(exports, 'world.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['settingSummary'],
                             'A new summary of the world.')

    def check_applied_summary(self, exports):
        with open(os.path.join(exports, 'world.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['settingSummary'],
                             'A new summary of the world.')

    def test_nested_project_is_the_fallback(self):
        root, exports = self.make_root(nested=True)
        r = self.run_diff(root, '--apply', 'settingSummary')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.check_applied_summary(exports)

    def test_the_nested_check_fails_on_a_script_that_writes_nothing(self):
        root, exports = self.make_root(nested=True)
        with mock.patch.object(export_diff, 'save_world') as save:
            code, out = run_main(export_diff, root, '--apply',
                                 'settingSummary')
        # the run is otherwise whole, so only the summary is at fault
        self.assertEqual(code, 0, out)
        save.assert_called_once()
        with self.assertRaises(AssertionError):
            self.check_applied_summary(exports)

    def test_a_failed_replace_leaves_the_original_and_no_temp_file(self):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location('export_diff', SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        root, exports = self.make_root(nested=False)
        path = os.path.join(exports, 'world.json')
        with open(path, 'rb') as f:
            before = f.read()
        with mock.patch.object(mod.os, 'replace', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                mod.save_world(path, {'settingSummary': 'new'}, '\n', False)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(exports), ['world.json'])

    def test_a_colliding_temp_name_is_left_alone(self):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location('export_diff', SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        root, exports = self.make_root(nested=False)
        path = os.path.join(exports, 'world.json')
        other = os.path.join(exports, 'world.json.tmp')
        with open(other, 'wb') as f:
            f.write(b'another run')
        with mock.patch.object(mod.os, 'replace', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                mod.save_world(path, {'a': 1}, chr(10), False)
        with open(other, 'rb') as f:
            self.assertEqual(f.read(), b'another run')
        mod.save_world(path, {'a': 1}, chr(10), False)
        with open(other, 'rb') as f:
            self.assertEqual(f.read(), b'another run')


class FoundationHandoffTests(unittest.TestCase):
    """Every section the foundation skill asks for reaches its key of
    world.json. The list sections are written here with "- " bullets, and
    this covers the bulleted form only: the script reads no other line of a
    list section."""

    def check_handoff(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, 'project'))
        exports = os.path.join(tmp.name, 'exports', 'ainime')
        os.makedirs(exports)
        expected, text = {}, '# Foundation\n'
        for heading, key in SECTION_KEYS:
            value = f'The value of {heading}.'
            expected[key] = [value] if key in LIST_KEYS else value
            body = f'- {value}' if key in LIST_KEYS else value
            text += f'\n## {heading}\n\n{body}\n'
        with open(os.path.join(tmp.name, 'project', 'foundation.md'), 'w',
                  encoding='utf-8', newline='\n') as f:
            f.write(text)
        world_path = os.path.join(exports, 'world.json')
        with open(world_path, 'w', encoding='utf-8') as f:
            json.dump({}, f)
        code, out = run_main(export_diff, tmp.name, '--apply-all')
        self.assertEqual(code, 0, out)
        with open(world_path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), expected)

    def test_the_skill_names_the_eight_sections(self):
        with open(FOUNDATION_SKILL, encoding='utf-8') as f:
            listed = f.read().split('### Sections\n')[1].split('\n### ')[0]
        self.assertEqual(
            sorted(re.findall(r'^\*\*(.+)\*\*$', listed, re.MULTILINE)),
            sorted([heading for heading, _ in SECTION_KEYS]
                   + [NOT_A_SECTION]))

    def test_the_script_reads_the_eight_sections_and_two_more(self):
        read = {heading for heading, _ in export_diff.FOUNDATION_TEXT_FIELDS
                + export_diff.FOUNDATION_LIST_FIELDS}
        named = {heading for heading, _ in SECTION_KEYS}
        self.assertLessEqual(named, read)
        self.assertEqual(read - named, UNLISTED_HEADINGS)

    def test_each_section_reaches_its_key(self):
        self.check_handoff()

    def test_a_renamed_heading_in_the_script_fails_the_handoff(self):
        renamed = [('Public Blurb' if heading == 'Community' else heading, key)
                   for heading, key in export_diff.FOUNDATION_TEXT_FIELDS]
        with mock.patch.object(export_diff, 'FOUNDATION_TEXT_FIELDS', renamed):
            with self.assertRaises(AssertionError):
                self.check_handoff()


class DailyDirectiveTests(unittest.TestCase):
    """The foundation document's Daily Directive section is compared with the top-level key dailyPlannerDirective, the
    key the platform reads; the same key under calendarConfig is never read."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, 'project'))
        os.makedirs(os.path.join(self.root, 'exports', 'ainime'))
        self.world_path = os.path.join(self.root, 'exports', 'ainime', 'world.json')

    def run_diff(self, foundation, world):
        with open(os.path.join(self.root, 'project', 'foundation.md'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(foundation)
        with open(self.world_path, 'w', encoding='utf-8') as f:
            json.dump(world, f)
        r = subprocess.run([sys.executable, SCRIPT, self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_matching_directive_gives_no_finding(self):
        out = self.run_diff('# F\n\n## Daily Directive\n\nPlan the day.\n', {'dailyPlannerDirective': 'Plan the day.'})
        self.assertNotIn('dailyPlannerDirective', out)

    def test_a_different_directive_is_a_finding(self):
        out = self.run_diff('# F\n\n## Daily Directive\n\nPlan the day.\n', {'dailyPlannerDirective': 'Another.'})
        self.assertIn('-- dailyPlannerDirective --', out)

    def test_a_foundation_without_the_section_gives_no_finding(self):
        out = self.run_diff('# F\n\n## Community\n\nA blurb.\n', {'dailyPlannerDirective': 'Anything.', 'communityDescription': 'A blurb.'})
        self.assertNotIn('dailyPlannerDirective', out)

    def test_values_in_both_places_are_compared_by_the_top_level_one(self):
        world = {'dailyPlannerDirective': 'Plan the day.', 'calendarConfig': {'dailyPlannerDirective': 'Stale nested.'}}
        out = self.run_diff('# F\n\n## Daily Directive\n\nPlan the day.\n', world)
        self.assertNotIn('dailyPlannerDirective', out)
        world = {'dailyPlannerDirective': 'Old top.', 'calendarConfig': {'dailyPlannerDirective': 'Plan the day.'}}
        out = self.run_diff('# F\n\n## Daily Directive\n\nPlan the day.\n', world)
        self.assertIn('-- dailyPlannerDirective --', out)

    def test_a_key_only_under_calendar_config_is_reported_as_lacking_the_field(self):
        world = {'calendarConfig': {'dailyPlannerDirective': 'Plan the day.'}}
        out = self.run_diff('# F\n\n## Daily Directive\n\nPlan the day.\n', world)
        self.assertIn('-- dailyPlannerDirective --', out)
        self.assertIn('world.json: None', out)


if __name__ == '__main__':
    unittest.main()
