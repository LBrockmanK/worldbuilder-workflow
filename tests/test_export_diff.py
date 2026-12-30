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


class _Project(unittest.TestCase):
    """A synthetic project in a temporary folder, with helpers that compare bytes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.project = os.path.join(self.root, 'project')
        self.exports = os.path.join(self.root, 'exports', 'ainime')
        os.makedirs(self.project)
        os.makedirs(self.exports)
        self.world_path = os.path.join(self.exports, 'world.json')
        self.foundation = os.path.join(self.project, 'foundation.md')
        self.direction = os.path.join(self.project, 'direction.md')
        self.write(self.foundation, FOUNDATION)
        self.world({'settingSummary': 'A new summary of the world.',
                    'communityDescription': 'A new community blurb.'})

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)

    def read(self, path=None):
        with open(path or self.world_path, 'rb') as f:
            return f.read()

    def world(self, value, path=None):
        self.write(path or self.world_path, json.dumps(value, indent=2))

    def value(self):
        return json.loads(self.read())

    def run_diff(self, *args):
        return subprocess.run([sys.executable, SCRIPT, self.root, *args],
                              capture_output=True, text=True)

    def ok(self, *args):
        r = self.run_diff(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def refused(self, names, *args):
        before = self.read()
        r = self.run_diff(*args)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn('Traceback', r.stderr)
        for name in names:
            self.assertIn(name, r.stderr)
        self.assertEqual(self.read(), before)
        return r

    def load_module(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('export_diff', SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class ListChangeTests(_Project):

    def lists(self, old, new):
        self.write(self.foundation, '# F\n\n## Inspirations\n\n'
                   + ''.join(f'- {x}\n' for x in new))
        self.world({'inspirations': old})

    def assert_shown_and_applied(self, old, new):
        self.lists(old, new)
        self.assertIn('-- inspirations --', self.ok())
        self.ok('--apply', 'inspirations')
        self.assertEqual(self.value()['inspirations'], new)
        self.assertIn('No differences', self.ok())

    def test_a_reordered_list_is_a_difference(self):
        self.assert_shown_and_applied(['Alder', 'Birch'], ['Birch', 'Alder'])

    def test_a_lost_repeat_is_a_difference(self):
        self.assert_shown_and_applied(['Alder', 'Alder', 'Birch'], ['Alder', 'Birch'])

    def test_a_new_repeat_is_a_difference(self):
        self.assert_shown_and_applied(['Alder', 'Birch'], ['Alder', 'Alder', 'Birch'])

    def test_control_equal_lists_give_no_difference(self):
        self.lists(['Alder', 'Birch'], ['Alder', 'Birch'])
        self.assertIn('No differences', self.ok())

    def test_control_an_added_item_is_shown(self):
        self.lists(['Alder'], ['Alder', 'Birch'])
        self.assertIn('+ Birch', self.ok())


class ProjectFolderTests(_Project):

    def nest(self, name):
        self.write(os.path.join(self.root, name, 'project', 'foundation.md'), FOUNDATION)

    def setUp(self):
        super().setUp()
        os.remove(self.foundation)
        os.rmdir(self.project)
        self.world({'settingSummary': 'old'})

    def test_two_nested_projects_are_refused(self):
        self.nest('alpha')
        self.nest('beta')
        self.refused(['alpha', 'beta'], '--apply', 'settingSummary')

    def test_a_nested_project_with_its_own_world_file_is_refused(self):
        self.nest('alpha')
        own = os.path.join(self.root, 'alpha', 'exports', 'ainime', 'world.json')
        self.world({'settingSummary': 'own'}, own)
        before = self.read(own)
        self.refused(['alpha'], '--apply', 'settingSummary')
        self.assertEqual(self.read(own), before)

    def test_the_pair_is_printed(self):
        self.nest('alpha')
        out = self.ok()
        line = [x for x in out.splitlines() if 'alpha' in x and self.world_path in x]
        self.assertEqual(len(line), 1, out)


class DirectionDocumentTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'settingSummary': 'A new summary of the world.',
                    'communityDescription': 'A new community blurb.',
                    'arcManagerGuidance': 'Hand written.'})

    def guidance(self):
        self.ok('--apply', 'arcManagerGuidance')
        return self.value()['arcManagerGuidance']

    def assert_no_text(self):
        before = self.read()
        out = self.ok('--apply-all')
        self.assertIn('clear', out)
        self.assertIn('Skipping arcManagerGuidance', out)
        self.assertEqual(self.read(), before)

    def test_control_a_missing_document_is_not_compared(self):
        before = self.read()
        self.ok('--apply-all')
        self.assertEqual(self.read(), before)

    def test_control_plain_text_is_the_candidate_as_it_is(self):
        self.write(self.direction, 'Slow burn.\n\nNo sudden turns.\n')
        self.assertEqual(self.guidance(), 'Slow burn.\n\nNo sudden turns.')

    def test_a_missing_document_is_said_in_one_line(self):
        out = self.ok()
        self.assertEqual(len([x for x in out.splitlines() if 'direction.md' in x]), 1, out)

    def test_an_emptied_document_clears_only_by_name(self):
        for text in ('', '\n \n\n'):
            self.write(self.direction, text)
            self.assert_no_text()
        self.assertEqual(self.guidance(), '')

    def test_a_filled_document_gives_its_body(self):
        self.write(self.direction, '---\ntitle: World Direction\n---\n\n# World Direction\n\nSlow burn.\n')
        self.assertEqual(self.guidance(), 'Slow burn.')
        self.assertIn('No differences', self.ok())

    def test_a_block_that_never_closes_is_refused(self):
        self.write(self.direction, '---\ntitle: X\n\nSlow burn.\n')
        self.refused(['direction.md'], '--apply-all')

    def test_a_changed_heading_is_kept(self):
        front = '---\ntitle: World Direction\n---\n\n'
        self.write(self.direction, front + '# Tone rules\n\nSlow burn.\n')
        self.assertEqual(self.guidance(), '# Tone rules\n\nSlow burn.')
        self.world({'arcManagerGuidance': 'Hand written.'})
        self.write(self.foundation, '# F\n')
        self.write(self.direction, front + '# Tone rules\n')
        self.assert_no_text()

    def test_a_heading_without_frontmatter_is_kept(self):
        self.write(self.direction, '# World Direction\n\nSlow burn.\n')
        self.assertEqual(self.guidance(), '# World Direction\n\nSlow burn.')
        self.world({'arcManagerGuidance': 'Hand written.'})
        self.write(self.foundation, '# F\n')
        self.write(self.direction, '# World Direction\n')
        self.assert_no_text()


class SetupMadeDirectionTests(_Project):
    """A direction document made by the document script, for five names."""

    LONG = 'The Very Long Chronicle of the Seven Lantern Harbours and the Quiet Orchard Kingdom Beyond the Western Sea'
    NAMES = [('Emberfall', False), ('Emberfall: Rising', False), ("North: South's", True),
             (LONG, True), ('Ember\tfall', True)]

    def make(self, name):
        for doc in os.listdir(self.project):
            os.remove(os.path.join(self.project, doc))
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'create_project_docs.py'),
                            '--project-root', self.root, '--name', name],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.write(self.foundation, FOUNDATION)
        with open(self.direction, encoding='utf-8') as f:
            return f.read()

    def test_a_new_document_never_replaces_guidance(self):
        for name, _ in self.NAMES:
            with self.subTest(name=name):
                self.world({'settingSummary': 'A new summary of the world.',
                            'communityDescription': 'A new community blurb.',
                            'arcManagerGuidance': 'Hand written.'})
                self.write(self.foundation, FOUNDATION)
                self.make(name)
                before = self.read()
                out = self.ok('--apply-all')
                self.assertIn('Skipping arcManagerGuidance', out)
                self.assertEqual(self.read(), before)

    def test_one_line_of_guidance_is_the_candidate(self):
        for name, heading_stays in self.NAMES:
            with self.subTest(name=name):
                self.world({'arcManagerGuidance': 'Hand written.'})
                self.write(self.foundation, FOUNDATION)
                text = self.make(name)
                if name == "North: South's":
                    self.assertIn("title: 'North: South''s ", text)
                self.write(self.direction, text.rstrip('\n') + '\n\nKeep it gentle.\n')
                heading = [x for x in text.split('\n') if x.startswith('# ')][0]
                self.ok('--apply', 'arcManagerGuidance')
                expected = heading + '\n\nKeep it gentle.' if heading_stays else 'Keep it gentle.'
                self.assertEqual(self.value()['arcManagerGuidance'], expected)


class FoundationSectionTests(_Project):

    def test_an_empty_section_is_a_clearing_and_not_the_next_section(self):
        self.write(self.foundation, '# F\n\n## Setting Summary\n\n## Community\n\nA new community blurb.\n')
        before = self.read()
        out = self.ok('--apply-all')
        self.assertIn('Skipping settingSummary', out)
        self.assertEqual(self.read(), before)
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], '')
        self.assertEqual(self.value()['communityDescription'], 'A new community blurb.')

    def test_text_on_the_line_after_the_heading_is_read(self):
        self.write(self.foundation, '# F\n\n## Setting Summary\nTight text.\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], 'Tight text.')


class WorldFileShapeTests(_Project):

    def setUp(self):
        super().setUp()
        self.write(self.foundation, '# F\n\n## Era\n\nThe age of sail.\n\n## Community\n\nNew.\n')

    def test_a_missing_parent_is_created(self):
        self.world({})
        self.ok('--apply', 'calendarConfig.eraReminder')
        self.assertEqual(self.value(), {'calendarConfig': {'eraReminder': 'The age of sail.'}})

    def test_control_a_present_parent_takes_the_field(self):
        self.world({'calendarConfig': {'other': 1}})
        self.ok('--apply', 'calendarConfig.eraReminder')
        self.assertEqual(self.value()['calendarConfig'], {'other': 1, 'eraReminder': 'The age of sail.'})

    def test_a_parent_that_is_a_text_is_refused(self):
        self.world({'calendarConfig': 'text'})
        self.refused(['calendarConfig'], '--apply-all')

    def test_a_list_at_the_top_is_refused(self):
        self.world([1])
        self.refused(['world.json'], '--apply-all')

    def test_a_file_that_is_not_json_is_refused(self):
        self.write(self.world_path, '{not json')
        self.refused(['world.json'])

    def test_a_repeated_key_is_refused_in_every_run(self):
        self.write(self.world_path, '{"characters": [{"mood": "calm", "mood": "wild"}], "communityDescription": "Old."}')
        for args in ((), ('--apply', 'communityDescription')):
            r = self.refused(['mood'], *args)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)


class TwoRunTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'settingSummary': 'old'})
        self.lock = self.world_path + '.apply-lock'

    def test_a_second_writer_is_not_overwritten(self):
        from unittest import mock
        mod = self.load_module()
        real = mod.set_nested
        other = b'{"settingSummary": "written by the second writer"}'
        reached = []

        def second_writer(*args):
            with open(self.world_path, 'wb') as f:
                f.write(other)
            reached.append(True)
            return real(*args)

        with mock.patch.object(mod, 'set_nested', second_writer), \
                mock.patch.object(mod.sys, 'argv', ['export_diff.py', self.root, '--apply', 'settingSummary']):
            with self.assertRaises(SystemExit) as stop:
                mod.main()
        self.assertTrue(reached)
        self.assertNotIn(stop.exception.code, (0, None))
        self.assertEqual(self.read(), other)
        self.assertEqual(os.listdir(self.exports), ['world.json'])

    def test_an_existing_lock_stops_an_applying_run(self):
        self.write(self.lock, '')
        self.refused(['world.json.apply-lock'], '--apply', 'settingSummary')
        self.assertTrue(os.path.exists(self.lock))
        self.ok()

    def test_control_one_run_applies_and_leaves_no_lock(self):
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], 'A new summary of the world.')
        self.assertEqual(os.listdir(self.exports), ['world.json'])


class UnrecognisedListTests(_Project):
    """A list section is compared only when each nonblank line is a list item."""

    def section(self, body, old=('Alder', 'Birch')):
        self.write(self.foundation, '# F\n\n## Inspirations\n\n' + body)
        self.world({'inspirations': list(old)})

    def test_every_list_marker_is_read(self):
        self.section('- One\n*   Two\n  + Three\n1. Four\n12) Five\n')
        self.ok('--apply', 'inspirations')
        self.assertEqual(self.value()['inspirations'], ['One', 'Two', 'Three', 'Four', 'Five'])

    def test_a_section_with_other_text_is_not_compared(self):
        for body, first in (('- One\n  wrapped on\n- Two\n', 'wrapped on'),
                            ('Some prose.\n', 'Some prose.'),
                            ('- One\n-Two\n', '-Two')):
            with self.subTest(body=body):
                self.section(body)
                before = self.read()
                out = self.ok('--apply-all')
                line = [x for x in out.splitlines() if 'Inspirations' in x and 'not compared' in x]
                self.assertEqual(len(line), 1, out)
                self.assertIn(first, line[0])
                self.assertNotIn('-- inspirations --', out)
                self.assertNotIn('No differences between source documents and world.json', out)
                out = self.ok('--apply', 'inspirations')
                self.assertNotIn('no difference found', out)
                self.assertEqual(self.read(), before)

    def test_control_an_empty_section_is_still_a_clearing(self):
        self.section('')
        self.ok('--apply', 'inspirations')
        self.assertEqual(self.value()['inspirations'], [])


class HeadingFormTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'settingSummary': 'old', 'communityDescription': 'old'})

    def summary(self, text):
        self.write(self.foundation, text)
        self.ok('--apply', 'settingSummary')
        return self.value()['settingSummary']

    def test_a_following_heading_ends_the_section(self):
        for heading in ('##\tCommunity', '##  Community', '   ## Community ##'):
            with self.subTest(heading=heading):
                self.world({'settingSummary': 'old'})
                self.assertEqual(self.summary(f'## Setting Summary\n\n{heading}\n\nBlurb.\n'), '')

    def test_the_requested_heading_is_found(self):
        for heading in ('## Setting Summary  ', '##\tSetting Summary', '  ## Setting Summary ##  '):
            with self.subTest(heading=heading):
                self.world({'settingSummary': 'old'})
                self.assertEqual(self.summary(f'{heading}\n\nText.\n'), 'Text.')

    def test_a_heading_in_a_fenced_block_is_text(self):
        for fence in ('```', '~~~~'):
            with self.subTest(fence=fence):
                body = f'{fence}md\n## Community\n{fence}\n\nAfter.'
                text = f'{fence}\n## Setting Summary\nNot this.\n{fence}\n\n## Setting Summary\n\n{body}\n'
                self.assertEqual(self.summary(text), body)

    def test_control_a_deeper_heading_stays_in_the_section(self):
        self.assertEqual(self.summary('## Setting Summary\n\n### Part\n\nText.\n'), '### Part\n\nText.')


class NumberTests(_Project):

    def test_a_number_the_rewrite_would_change_is_refused(self):
        for number in ('0.1000000000000000000001', '1e400', '1e-400', 'NaN', 'Infinity', '-Infinity'):
            for args in ((), ('--apply', 'communityDescription')):
                with self.subTest(number=number, args=args):
                    self.write(self.world_path, '{"communityDescription": "Old.", "n": %s}' % number)
                    r = self.refused([number], *args)
                    self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_control_a_number_that_only_changes_its_spelling_passes(self):
        self.write(self.world_path, '{"communityDescription": "Old.", "n": [1.0, 1.00, 1e2, 0.1, -0.0]}')
        self.ok('--apply', 'communityDescription')
        self.assertEqual(self.value()['n'], [1.0, 1.0, 100.0, 0.1, -0.0])


class ParentShapeTests(_Project):

    def test_a_parent_that_is_no_object_stops_every_run(self):
        for parent in (False, None, [], 'text'):
            for era, args in (('Sail.', ()), ('', ('--apply-all',)), ('Sail.', ('--apply', 'communityDescription'))):
                with self.subTest(parent=parent, args=args):
                    self.write(self.foundation, f'# F\n\n## Era\n\n{era}\n\n## Community\n\nNew.\n')
                    self.world({'calendarConfig': parent, 'communityDescription': 'Old.'})
                    r = self.refused(['calendarConfig'], *args)
                    self.assertNotIn('differ', r.stdout)

    def test_control_no_candidate_under_the_parent_is_no_stop(self):
        self.world({'calendarConfig': None, 'communityDescription': 'Old.'})
        self.ok('--apply', 'communityDescription')


class ApplyAllWordingTests(_Project):

    def test_the_help_names_the_exception(self):
        help_text = ' '.join(subprocess.run([sys.executable, SCRIPT, '--help'],
                                            capture_output=True, text=True).stdout.split())
        self.assertNotIn('# everything', help_text)
        self.assertIn('except one that the source would clear', help_text)


class SectionBoundaryTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'settingSummary': 'old'})

    def test_any_first_or_second_level_heading_ends_the_section(self):
        for after in ('# Appendix\n\nA.', '##\n\nA.', '#\n\nA.', 'Appendix\n===\n\nA.', 'Appendix\n---\n\nA.'):
            with self.subTest(after=after):
                self.write(self.foundation, f'## Setting Summary\n\n{after}\n')
                before = self.read()
                self.ok('--apply-all')
                self.assertEqual(self.read(), before)

    def test_control_a_thematic_break_stays_in_a_text_section(self):
        self.write(self.foundation, '## Setting Summary\n\nOne.\n\n---\n\nTwo.\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], 'One.\n\n---\n\nTwo.')

    def test_control_a_rule_under_list_quote_or_table_text_underlines_nothing(self):
        for body in ('- item\n\n  more\n---', '- item\nlazy\n---', '> quote\n---', '| a |\n|---|\n---'):
            with self.subTest(body=body):
                self.world({'settingSummary': 'old'})
                self.write(self.foundation, f'## Setting Summary\n\n{body}\n\nEnd.\n')
                self.ok('--apply', 'settingSummary')
                self.assertEqual(self.value()['settingSummary'], f'{body}\n\nEnd.')

    def test_a_section_that_reaches_a_hyphen_underlined_heading_is_not_compared(self):
        for heading, field, old, body, above in (
                ('Setting Summary', 'settingSummary', 'old', 'One.\n\nLast paragraph.\n---', 'Last paragraph.'),
                ('Setting Summary', 'settingSummary', 'old', 'Only paragraph.\n---\n\nAfter.', 'Only paragraph.'),
                ('Inspirations', 'inspirations', ['old'], '- One\n\nLast words\n---\n\n- Two', 'Last words')):
            with self.subTest(body=body):
                self.write(self.foundation, f'## {heading}\n\n{body}\n')
                self.world({field: old})
                before = self.read()
                out = self.ok('--apply-all')
                [line] = [x for x in out.splitlines() if 'not compared' in x and field in x
                          and 'No differences' not in x]
                self.assertIn(f'"{heading}"', line)
                self.assertIn(repr(above), line)
                self.assertEqual(self.read(), before)
                self.ok('--apply', field)
                self.assertEqual(self.read(), before)

    def test_control_an_underlined_requested_heading_keeps_its_section(self):
        self.write(self.foundation, 'Setting Summary\n---\n\nText.\n\nCommunity\n---\n\nBlurb.\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], 'Text.')

    def test_control_an_equals_underlined_heading_still_ends_the_section(self):
        self.write(self.foundation, '## Setting Summary\n\nText.\n\nAppendix\n===\n\nA.\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], 'Text.')

    def test_a_section_that_stands_twice_is_not_compared(self):
        for heading, field, old in (('Setting Summary', 'settingSummary', 'old'),
                                    ('Inspirations', 'inspirations', ['old'])):
            for second in (f'## {heading}', f'## {heading} ##', f'{heading}\n---'):
                with self.subTest(second=second):
                    self.write(self.foundation, f'## {heading}\n\n- One\n\n{second}\n\n- Two\n')
                    self.world({field: old})
                    before = self.read()
                    out = self.ok('--apply-all')
                    line = [x for x in out.splitlines() if 'not compared' in x and heading in x]
                    self.assertEqual(len(line), 1, out)
                    self.assertIn(field, line[0])
                    self.ok('--apply', field)
                    self.assertEqual(self.read(), before)

    def test_a_list_section_with_a_break_fence_or_heading_is_not_compared(self):
        for middle in ('* * *', '- - -', '___', '  ***', '```\n- x\n```', '- ```\n- x\n- ```',
                       '### Part', '- ## Part'):
            with self.subTest(middle=middle):
                self.write(self.foundation, f'## Inspirations\n\n- One\n{middle}\n- Two\n')
                self.world({'inspirations': ['old']})
                before = self.read()
                out = self.ok('--apply-all')
                self.assertIn('inspirations is not compared', out)
                self.assertEqual(self.read(), before)


class SetextDirectionTests(_Project):

    def apply_direction(self, text):
        self.write(self.direction, text)
        self.world({'arcManagerGuidance': 'By hand.', 'settingSummary': 'A new summary of the world.',
                    'communityDescription': 'A new community blurb.'})
        self.ok('--apply-all')
        return self.value()['arcManagerGuidance']

    def test_one_first_level_setext_heading_is_no_text(self):
        for text in ('Direction\n===\n', ' Direction\n =\n\n', '# Direction #\n'):
            with self.subTest(text=text):
                self.assertEqual(self.apply_direction(text), 'By hand.')

    def test_a_setext_title_line_is_left_out(self):
        for head in ('Direction\n===', '# Direction #'):
            with self.subTest(head=head):
                self.assertEqual(self.apply_direction(f'---\ntitle: Direction\n---\n{head}\n\nGo.\n'), 'Go.')

    def test_control_a_second_level_heading_is_text(self):
        self.assertEqual(self.apply_direction('Direction\n---\n'), 'Direction\n---')


class UnwritableWorldTests(_Project):

    def test_a_number_decimal_refuses_is_refused(self):
        self.write(self.world_path, '{"communityDescription": "Old.", "n": 1e-999999999999999999999999}')
        r = self.refused(['1e-999999999999999999999999'], '--apply', 'communityDescription')
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_text_that_cannot_be_written_is_refused(self):
        self.write(self.world_path, '{"communityDescription": "Old.", "n": "\\ud800"}')
        r = self.refused(['nothing was written'], '--apply', 'communityDescription')
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertEqual(os.listdir(self.exports), ['world.json'])


class CodePageOutputTests(_Project):

    def test_authored_text_outside_the_code_page_prints(self):
        self.write(self.foundation, '# F\n\n## Community\n\nA \u2192 B \u6751.\n')
        r = subprocess.run([sys.executable, SCRIPT, self.root, '--apply', 'communityDescription'],
                           capture_output=True, env=dict(os.environ, PYTHONIOENCODING='cp1252'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.value()['communityDescription'], 'A \u2192 B \u6751.')


def load_script(name):
    import importlib.util
    path = os.path.join(ROOT, 'scripts', name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# name -> Markdown; every reader of headings must give what check_notes.scan gives
HEADING_SAMPLES = {
    'comment after a title': '## Soul\n\na\n\n## Soul <!-- revision -->\n\nb\n',
    'comment over lines': 'a\n<!--\n## Community\n-->\n## Soul\n',
    'comment closed before a heading': '<!-- a\nb --> ## Not\n## Yes\n',
    'comment mark in code span': 'Use `<!--` here.\n\n## Community\n',
    'underline after removed comment': 'Title <!-- x -->\n---\n\n## Soul\n',
    'fence on a list line': '- ```\n  ## Not\n  ```\n\n## Soul\n',
    'fence under a list item': '- item\n\n  ```\n  x\n    ```\n\n## Soul\n',
    'fence four in under a list item': '1. item\n\n    ~~~\n    ## Not\n    ~~~\n## Soul\n',
    'backtick run that is inline code': '``` a ` b\n## Soul\n',
    'closing hashes': '## Soul ##\n\n# T #\n\n##\n',
    'both heading forms': 'One\n===\n\nTwo\nmore\n---\n\n### Three\n',
    'title with a bar': '| Blue Skies\n===\n',
    'title with other marks': '"Quoted"\n===\n\n*Stars*\n---\n\n<b>Tag</b>\n---\n',
    'list, quote and table': '- item\n---\n\n> quote\n---\n\n| a |\n|---|\n---\n',
    'numbers that interrupt': 'text\n2. not a list\n---\n\ntext\n1. a list\n---\n',
    'indented code': '    ## Not\n    code\n---\n\n## Soul\n',
    'thematic breaks': 'a\n\n***\n---\n- - -\n___\n## Soul\n',
}


class SharedHeadingReaderTests(unittest.TestCase):

    def test_both_readers_give_the_headings_of_check_notes(self):
        sys.path.insert(0, os.path.join(ROOT, 'scripts'))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, 'scripts'))
        notes = load_script('check_notes')
        readers = {name: load_script(name) for name in ('export_diff', 'check_coverage')}
        for sample, text in HEADING_SAMPLES.items():
            lines = text.split('\n')
            wanted = [(first, level, title, last + 1)
                      for first, level, title, last in notes.scan(lines, 0)[2]]
            for name, mod in readers.items():
                with self.subTest(sample=sample, reader=name):
                    self.assertEqual(mod.headings(lines), wanted)


class CommentAndListTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'inspirations': ['old']})

    def not_applied(self, text):
        self.write(self.foundation, text)
        before = self.read()
        out = self.ok('--apply', 'inspirations')
        self.assertIn('inspirations is not compared', out)
        self.assertEqual(self.read(), before)

    def test_a_repeated_heading_with_a_comment_is_not_compared(self):
        self.not_applied('## Inspirations\n\n- One\n\n## Inspirations <!-- more -->\n\n- Two\n')

    def test_a_heading_in_a_comment_is_no_boundary(self):
        self.world({'settingSummary': 'old'})
        text = '## Setting Summary\n\nOne.\n<!--\n## Community\n-->\nTwo.'
        self.write(self.foundation, text + '\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], text.split('\n\n', 1)[1])

    def test_a_fence_under_a_list_item_hides_no_later_heading(self):
        self.world({'settingSummary': 'old'})
        body = '- item\n\n  ```\n  x\n    ```'
        self.write(self.foundation, f'## Setting Summary\n\n{body}\n\n## Community\n\nBlurb.\n')
        self.ok('--apply', 'settingSummary')
        self.assertEqual(self.value()['settingSummary'], body)

    def test_a_byte_order_mark_hides_no_first_heading(self):
        self.not_applied('\ufeff## Inspirations\n\n- One\n\n## Inspirations\n\n- Two\n')

    def test_a_bar_title_is_a_first_level_title(self):
        self.write(self.direction, '| Blue Skies\n===\n')
        self.world({'arcManagerGuidance': 'By hand.'})
        self.ok('--apply-all')
        self.assertEqual(self.value()['arcManagerGuidance'], 'By hand.')

    def test_a_list_section_with_anything_but_plain_items_is_not_compared(self):
        for body in ('    - code\n', '\n    - code\n', '12345678901. Year\n', '- One\n+ ***\n- Two\n',
                     '- One\n- * * *\n', '- One\n\n      - code\n', '-     code\n', '\t- code\n'):
            with self.subTest(body=body):
                self.not_applied('## Inspirations\n\n' + body)

    def test_control_nested_and_indented_items_are_read(self):
        self.write(self.foundation, '## Inspirations\n\n  - One\n      - Two\n\n  - Three\n'
                                    '123456789. Four\n')
        self.ok('--apply', 'inspirations')
        self.assertEqual(self.value()['inspirations'], ['One', 'Two', 'Three', 'Four'])

    def test_a_short_hyphen_underline_withholds_nothing(self):
        for under in ('-', '--'):
            with self.subTest(under=under):
                self.world({'settingSummary': 'old'})
                self.write(self.foundation, f'## Setting Summary\n\nOne.\n\nCommunity\n{under}\n\nBlurb.\n')
                self.ok('--apply', 'settingSummary')
                self.assertEqual(self.value()['settingSummary'], 'One.')


class TempAndLockTests(_Project):

    def setUp(self):
        super().setUp()
        self.world({'settingSummary': 'old'})
        self.lock = self.world_path + '.apply-lock'

    def apply_in_process(self, mod):
        from unittest import mock
        argv = ['export_diff.py', self.root, '--apply', 'settingSummary']
        with mock.patch.object(mod.sys, 'argv', argv):
            mod.main()

    def test_a_changed_temporary_file_is_not_published(self):
        from unittest import mock
        mod = self.load_module()
        real = mod.read_bytes
        before = self.read()
        reached = []

        def change_temp(path):
            data = real(path)
            temps = [n for n in os.listdir(self.exports) if n.endswith('.tmp')]
            if path == self.world_path and temps:  # the final comparison
                self.write(os.path.join(self.exports, temps[0]), 'not json')
                reached.append(True)
            return data

        with mock.patch.object(mod, 'read_bytes', change_temp):
            with self.assertRaises(SystemExit) as stop:
                self.apply_in_process(mod)
        self.assertTrue(reached)
        self.assertIn('temporary file changed', str(stop.exception.code))
        self.assertEqual(self.read(), before)
        self.assertEqual(os.listdir(self.exports), ['world.json'])

    def test_a_lock_of_another_run_is_left(self):
        import contextlib
        import io
        from unittest import mock
        mod = self.load_module()
        real = mod.set_nested
        reached = []

        def replace_lock(*args):
            os.remove(self.lock)
            self.write(self.lock, '')
            os.utime(self.lock, ns=(1, 1))  # tell it apart where a file number is reused
            reached.append(True)
            return real(*args)

        errors = io.StringIO()
        with mock.patch.object(mod, 'set_nested', replace_lock), contextlib.redirect_stderr(errors):
            self.apply_in_process(mod)
        self.assertTrue(reached)
        self.assertTrue(os.path.exists(self.lock))
        self.assertIn('left in place', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
