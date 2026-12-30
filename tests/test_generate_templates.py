"""Tests for generate_templates.py. Run: python tests/test_generate_templates.py

The generator reads the plugin's own `defaults/types.json` — there is no
per-project config path and no `--config` argument. These tests therefore
assert against the shipped roster itself, which is the single source of
truth for worldbuilder's types and status tags.
"""
import contextlib
import importlib.util
import io
import json
import re
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'generate_templates.py')
_SPEC = importlib.util.spec_from_file_location('generate_templates', SCRIPT)
GEN = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(GEN)
TYPES_JSON = os.path.join(ROOT, 'defaults', 'types.json')
TEMPLATE_DIR = os.path.join(ROOT, 'defaults', 'templates')


def load_roster():
    with open(TYPES_JSON, encoding='utf-8') as f:
        return json.load(f)


class RosterTests(unittest.TestCase):
    """The plugin-internal roster is the config source: pin the members
    generate_templates.py consumes."""

    def setUp(self):
        self.roster = load_roster()

    def test_roster_has_types_and_tags_only(self):
        self.assertEqual(set(self.roster), {'types', 'tags'})
        # enforced_paths is retired with the registry — scope is scraibe's
        # reserved-space exclusion rule now, not a per-project path list.
        self.assertNotIn('enforced_paths', self.roster)

    def test_every_type_carries_a_fields_map(self):
        for name, spec in self.roster['types'].items():
            self.assertIsInstance(spec.get('fields'), dict,
                                  f'{name} has no fields map')

    # Every type's fields map and template_file association, exactly as
    # the retired okf.base.json carried them. The seam's contract is that
    # nothing generate_templates.py consumes changed in the move, so all
    # ten types are pinned — not a sample.
    EXPECTED = {
        'character': ({'factions': {'type': 'list'},
                       'sex': {'type': 'text'}}, 'character.md'),
        'location': ({'region': {'type': 'text'},
                      'function': {'type': 'text'},
                      'primary-characters': {'type': 'list'}}, 'location.md'),
        'faction': ({'members': {'type': 'list'},
                     'function': {'type': 'text'}}, 'faction.md'),
        'event': ({'characters': {'type': 'list'},
                   'location': {'type': 'text'},
                   'layer': {'type': 'text'}}, 'event.md'),
        'concept': ({'layer': {'type': 'text'},
                     'keywords': {'type': 'list', 'required': False}},
                    'concept.md'),
        'story': ({'scope': {'type': 'text', 'required': True},
                   'up': {'type': 'text'}}, 'story.md'),
        'foundation': ({}, 'foundation.md'),
        'plan': ({}, 'plan.md'),
        'direction': ({}, None),
        'reference': ({}, None),
    }

    def test_field_maps_preserved_from_the_registry(self):
        types = self.roster['types']
        self.assertEqual(set(types), set(self.EXPECTED),
                         'roster type set changed')
        for name, (fields, _) in self.EXPECTED.items():
            self.assertEqual(types[name]['fields'], fields,
                             f'{name}: fields map changed')

    def test_template_file_associations_preserved(self):
        types = self.roster['types']
        for name, (_, ref) in self.EXPECTED.items():
            self.assertEqual(types[name].get('template_file'), ref,
                             f'{name}: template_file association changed')

    def test_template_file_references_resolve(self):
        refs = 0
        for name, spec in self.roster['types'].items():
            ref = spec.get('template_file')
            if ref is None:
                # A type may ship an inline empty body instead.
                self.assertEqual(spec.get('template', ''), '',
                                 f'{name}: inline body but no template_file')
                continue
            refs += 1
            self.assertTrue(os.path.isfile(os.path.join(TEMPLATE_DIR, ref)),
                            f'{name}: missing template file {ref}')
        self.assertGreater(refs, 0)

    def test_status_tag_vocabulary_preserved(self):
        status = self.roster['tags']['status']
        self.assertEqual(status['values'],
                         ['complete', 'deprecated', 'abandoned', 'archived'])
        self.assertNotIn('open', status)
        self.assertNotIn('closed', status)


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_gen(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, '--out', self.dir, *args],
            capture_output=True, text=True)

    def read(self, rel):
        with open(os.path.join(self.dir, rel), encoding='utf-8') as f:
            return f.read()

    def test_no_config_argument(self):
        """The per-project config path is gone: --config is not accepted."""
        r = self.run_gen('--config', os.path.join(self.dir, 'okf.json'))
        self.assertEqual(r.returncode, 2)
        self.assertIn('--config', r.stderr)

    def test_type_template_skeleton(self):
        r = self.run_gen('--dir', 'notes/=character,event')
        self.assertEqual(r.returncode, 0, r.stderr)
        t = self.read('_templates/type-character.md')
        self.assertIn('type: character', t)
        self.assertIn('title: <% tp.file.title %>', t)
        self.assertIn(chr(10) + 'tags: []' + chr(10), t)           # born open: no closure tag
        # The birth date is `created`, a date-LINK; `modified` is left to
        # the frontmatter-modified-date plugin, so no template stamps it.
        self.assertIn('created: "[[<% moment.utc().format("YYYY-MM-DD") %>]]"', t)
        self.assertNotIn('timestamp:', t)
        self.assertNotIn('\ndate:', t)
        self.assertIn('sex: ""', t)               # text field -> ""
        self.assertIn('factions: []', t)           # list field -> []
        self.assertNotIn('aliases', t)             # optional universal skipped
        self.assertNotIn('human-ready', t)

    def test_template_file_body_is_embedded(self):
        """The compilation contract absorbed from build-okf.py: a type's
        `template_file` body reaches the generated Templater template.

        Covers every type carrying a reference, so a swapped or wrong
        reference fails here and not only in the roster assertions."""
        roster = load_roster()['types']
        refs = {n: s['template_file'] for n, s in roster.items()
                if s.get('template_file')}
        self.assertTrue(refs)
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stderr)
        for tname, ref in refs.items():
            with open(os.path.join(TEMPLATE_DIR, ref), encoding='utf-8') as f:
                body = f.read().strip()
            generated = self.read(f'_templates/type-{tname}.md')
            self.assertIn(body, generated,
                          f'{tname}: body of {ref} not embedded')

    def test_text_field_and_empty_body(self):
        self.run_gen('--dir', 'notes/=event', '--dir', 'project/=direction')
        e = self.read('_templates/type-event.md')
        self.assertIn('layer: ""', e)              # text field -> ""
        self.assertIn('characters: []', e)         # list field -> []
        d = self.read('_templates/type-direction.md')
        self.assertTrue(d.rstrip().endswith('---'))  # empty body tolerated

    def test_picker_for_mixed_dir_only(self):
        self.run_gen('--dir', 'notes/=character,event',
                     '--dir', 'project/=plan')
        picker = self.read('_templates/new-notes.md')
        self.assertIn('"character"', picker)
        self.assertIn('"event"', picker)
        self.assertIn('tp.system.suggester', picker)
        self.assertIn('tp.file.include', picker)
        self.assertIn('tp.system.prompt', picker)   # name prompt
        self.assertIn('tp.file.rename', picker)     # rename before include
        self.assertIn('let content = await tp.file.include(tmpl);', picker)
        self.assertIn(
            r'content = content.replace(/^title: [^\r\n]*/m, () => "title: " + quoted);',
            picker)
        self.assertIn('if (!type) { return; }', picker)
        self.assertIn('try { await tp.file.rename(name); }', picker)
        self.assertIn('tR += content;', picker)
        entry = self.read('_templates/new-project.md')
        self.assertNotIn('tp.system.suggester', entry)  # single type: no picker
        self.assertIn('tp.system.prompt', entry)
        self.assertIn('tp.file.rename', entry)
        self.assertIn('"_templates/type-plan"', entry)

    def test_obsidian_config_written_and_merged(self):
        cfgdir = os.path.join(self.dir, '.obsidian', 'plugins',
                              'templater-obsidian')
        os.makedirs(cfgdir)
        with open(os.path.join(cfgdir, 'data.json'), 'w') as f:
            json.dump({"command_timeout": 5}, f)
        self.run_gen('--dir', 'notes/=character,event',
                     '--dir', 'project/=plan', '--obsidian')
        data = json.loads(self.read('.obsidian/plugins/templater-obsidian/data.json'))
        self.assertEqual(data['command_timeout'], 5)          # merged, not clobbered
        self.assertEqual(data['templates_folder'], '_templates')
        self.assertEqual(data['trigger_on_file_creation_mode'], 'folder')
        self.assertIs(data['trigger_on_file_creation'], True)   # 2.20.x boolean key
        self.assertIs(data['enable_folder_templates'], True)    # 2.20.x boolean key
        self.assertIn({'folder': 'notes', 'template': '_templates/new-notes.md'},
                      data['folder_templates'])
        self.assertIn({'folder': 'project', 'template': '_templates/new-project.md'},
                      data['folder_templates'])

    def test_unknown_type_fails(self):
        r = self.run_gen('--dir', 'notes/=dragon')
        self.assertEqual(r.returncode, 2)
        self.assertIn('dragon', r.stderr)

    def test_default_all_types_one_picker(self):
        """No --dir: every roster type, one picker. With enforced_paths
        retired there is no path list to fan out over."""
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stderr)
        picker = self.read('_templates/new-note.md')
        for t in load_roster()['types']:
            self.assertIn(f'"{t}"', picker)

    def test_empty_type_list_fails(self):
        r = self.run_gen('--dir', 'notes/=')
        self.assertEqual(r.returncode, 2)
        self.assertIn('no types', r.stderr)


SETTINGS = '.obsidian/plugins/templater-obsidian/data.json'
SHIPPED_SETTINGS = os.path.join(
    ROOT, 'skills', 'worldbuilder-setup', 'worldvault', '.obsidian',
    'plugins', 'templater-obsidian', 'data.json')
EDITED = b'---\ntype: character\n---\nmy own heading\n'
NO_LINKS = 'no hard links on this volume'


class PreservationTests(unittest.TestCase):
    """A run never loses an existing template or settings value."""

    DIRS = ('--dir', 'notes=character', '--dir', 'reference=reference')

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    # -- helpers
    def path(self, rel):
        return os.path.join(self.dir, *rel.split('/'))

    def put(self, rel, data):
        os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        with open(self.path(rel), 'wb') as f:
            f.write(data if isinstance(data, bytes)
                    else json.dumps(data).encode('utf-8'))

    def get(self, rel):
        with open(self.path(rel), 'rb') as f:
            return f.read()

    def files(self):
        return sorted(
            os.path.relpath(os.path.join(d, n), self.dir).replace(os.sep, '/')
            for d, _, names in os.walk(self.dir) for n in names)

    def replaced_folders(self):
        return [n for n in os.listdir(self.dir)
                if n.startswith('_templates-replaced-')]

    def run_gen(self, *args, dirs=None):
        return subprocess.run(
            [sys.executable, SCRIPT, '--out', self.dir,
             *(self.DIRS if dirs is None else dirs), *args],
            capture_output=True, text=True)

    def run_in_process(self, *args, dirs=None):
        """Run main() here, so that a step of it can be wrapped."""
        argv = [SCRIPT, '--out', self.dir,
                *(self.DIRS if dirs is None else dirs), *args]
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.object(sys, 'argv', argv), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                GEN.main()
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    # -- templates
    def test_control_empty_folder_gets_every_template(self):
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ('type-character', 'type-reference', 'new-notes',
                     'new-reference'):
            self.assertTrue(os.path.isfile(self.path(f'_templates/{name}.md')))

    def test_edited_template_stops_the_default_run(self):
        self.put('_templates/type-character.md', EDITED)
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('type-character.md', r.stderr)
        self.assertEqual(self.get('_templates/type-character.md'), EDITED)
        self.assertEqual(self.files(), ['_templates/type-character.md'])

    def test_keep_existing_keeps_and_writes_the_missing(self):
        self.put('_templates/type-character.md', EDITED)
        r = self.run_gen('--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('type-character.md', r.stdout)
        self.assertEqual(self.get('_templates/type-character.md'), EDITED)
        self.assertIn('_templates/new-notes.md', self.files())

    def test_replace_existing_moves_the_old_file_aside(self):
        self.put('_templates/type-character.md', EDITED)
        r = self.run_gen('--replace-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        [folder] = self.replaced_folders()
        self.assertEqual(self.get(f'{folder}/type-character.md'), EDITED)
        self.assertIn(b'title: <% tp.file.title %>',
                      self.get('_templates/type-character.md'))
        self.assertEqual([n for n in self.files() if n.endswith('.tmp')], [])

    def test_check_writes_nothing_and_gives_the_runs_code(self):
        self.put('_templates/type-character.md', EDITED)
        r = self.run_gen('--check', '--obsidian')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('type-character.md', r.stdout)
        self.assertEqual(self.files(), ['_templates/type-character.md'])
        self.assertIn('would write', r.stdout)
        # After a completed run, a check reports each file as left.
        self.assertEqual(self.run_gen('--keep-existing').returncode, 0)
        r = self.run_gen('--check')
        self.assertIn('would leave', r.stdout)
        self.assertNotIn('would write', r.stdout)
        for other in ('--keep-existing', '--replace-existing'):
            self.assertEqual(self.run_gen('--check', other).returncode, 2)

    # -- settings file
    OWN = {'templates_folder': 'mine',
           'folder_templates': [{'folder': 'diary', 'template': 'mine/d.md'}]}
    OWN_ENTRY = {'folder': 'diary', 'template': 'mine/d.md'}

    def test_own_settings_stop_the_default_run(self):
        self.put(SETTINGS, self.OWN)
        before = self.get(SETTINGS)
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('templates_folder', r.stderr)
        self.assertEqual(self.get(SETTINGS), before)
        self.assertEqual(self.files(), [SETTINGS])

    def test_own_settings_under_keep_existing(self):
        self.put(SETTINGS, self.OWN)
        r = self.run_gen('--obsidian', '--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(self.get(SETTINGS))
        self.assertEqual(data['templates_folder'], 'mine')
        self.assertIs(data['enable_folder_templates'], True)
        self.assertEqual(data['folder_templates'][0], self.OWN_ENTRY)
        self.assertIn({'folder': 'reference',
                       'template': '_templates/new-reference.md'},
                      data['folder_templates'])

    def test_own_settings_under_replace_existing(self):
        self.put(SETTINGS, self.OWN)
        before = self.get(SETTINGS)
        r = self.run_gen('--obsidian', '--replace-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(self.get(SETTINGS))
        self.assertEqual(data['templates_folder'], '_templates')
        self.assertIn(self.OWN_ENTRY, data['folder_templates'])
        [folder] = self.replaced_folders()
        self.assertEqual(self.get(f'{folder}/data.json'), before)

    def test_shipped_settings_merge_without_conflict(self):
        with open(SHIPPED_SETTINGS, 'rb') as f:
            self.put(SETTINGS, f.read())
        r = self.run_gen('--obsidian', dirs=(
            '--dir', 'notes=character,location,faction,event,concept,story',
            '--dir', 'project=foundation,plan,direction',
            '--dir', 'reference=reference'))
        self.assertEqual(r.returncode, 0, r.stderr)
        folders = [e['folder'] for e in
                   json.loads(self.get(SETTINGS))['folder_templates']]
        self.assertEqual(folders, ['notes', 'project', 'reference'])

    def test_the_setup_command_keeps_the_shipped_connections_unchanged(self):
        with open(SHIPPED_SETTINGS, 'rb') as f:
            raw = f.read()
        shipped = json.loads(raw)['folder_templates']
        self.assertEqual([e['folder'] for e in shipped], ['notes', 'project'])
        with open(os.path.join(ROOT, 'skills', 'worldbuilder-setup',
                               'SKILL.md'), encoding='utf-8') as f:
            [line] = [li for li in f if 'generate_templates.py' in li
                      and '--check' not in li]
        self.check_setup_command(line, raw)
        # Without the option, or without the folders of the shipped
        # connections, the same check fails.
        for wrong in ('--dir "notes/=character" --dir "project/=plan" '
                      '--dir "reference/=reference"',
                      '--dir "reference/=reference" --obsidian'):
            shutil.rmtree(self.dir)
            os.mkdir(self.dir)
            with self.assertRaises(AssertionError):
                self.check_setup_command(
                    f'python "x/generate_templates.py" --out "p" {wrong}', raw)

    def check_setup_command(self, line, raw):
        """Run the command with its own options, on the shipped settings."""
        options = shlex.split(line)[2:]
        del options[options.index('--out'):options.index('--out') + 2]
        self.put(SETTINGS, raw)
        r = self.run_gen(*options, dirs=())
        self.assertEqual(r.returncode, 0, r.stderr)
        connections = json.loads(self.get(SETTINGS))['folder_templates']
        self.assertEqual(
            connections,
            json.loads(raw)['folder_templates']
            + [{'folder': 'reference',
                'template': '_templates/new-reference.md'}])
        for entry in connections:
            self.assertTrue(os.path.isfile(self.path(entry['template'])),
                            entry)

    def assert_settings_refused(self, raw, *modes, say=''):
        self.put(SETTINGS, raw)
        for mode in modes or ((),):
            with self.subTest(raw=raw, mode=mode):
                r = self.run_gen('--obsidian', *mode)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(say, r.stderr)
                self.assertNotIn('Traceback', r.stderr)
                self.assertEqual(self.get(SETTINGS), raw)
                self.assertEqual(self.files(), [SETTINGS])

    def test_wrong_shape_of_the_folder_list_is_refused(self):
        entry = b'{"folder": "notes", "template": "a.md"}'
        for value in (b'null', b'"text"', b'[{"template": "a.md"}]',
                      b'[' + entry + b', ' + entry + b']'):
            self.assert_settings_refused(
                b'{"folder_templates": ' + value + b'}')

    def test_unreadable_settings_are_refused(self):
        for raw in (b'{not json', b'[]', b'\xff\xfe'):
            self.assert_settings_refused(raw)

    def test_repeated_keys_are_refused_in_every_mode(self):
        modes = ((), ('--keep-existing',), ('--replace-existing',),
                 ('--check',))
        self.assert_settings_refused(
            b'{"folder_templates": [], "folder_templates": []}', *modes,
            say='folder_templates')
        self.assert_settings_refused(
            b'{"folder_templates": [{"folder": "a", "folder": "b", '
            b'"template": "t.md"}]}', *modes, say="'folder'")

    def test_settings_changed_during_the_run_are_not_replaced(self):
        self.put(SETTINGS, {'command_timeout': 5})
        theirs = b'{"command_timeout": 9}'
        real, reached = getattr(GEN, 'publish_new', None), []

        def change(temp, final):
            real(temp, final)
            reached.append(final)
            self.put(SETTINGS, theirs)

        with mock.patch.object(GEN, 'publish_new', change):
            code, _, err = self.run_in_process('--obsidian')
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        self.assertIn('changed during the run', err)
        self.assertEqual(self.get(SETTINGS), theirs)
        self.assertEqual([n for n in self.files() if n.endswith('.tmp')], [])
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        self.assertEqual(json.loads(self.get(SETTINGS))['command_timeout'], 9)

    def test_missing_settings_are_created_whole(self):
        r = self.run_gen('--obsidian', '--check')
        self.assertIn('data.json', r.stdout)
        real, reached = getattr(GEN, 'publish_new', None), []

        def watch(temp, final):
            reached.append(os.path.basename(final))
            real(temp, final)

        with mock.patch.object(GEN, 'publish_new', watch):
            code, _, err = self.run_in_process('--obsidian')
        self.assertEqual(code, 0, err)
        self.assertEqual(reached[-1], 'data.json')
        data = json.loads(self.get(SETTINGS))
        self.assertEqual(len(data), 5)
        self.assertEqual(len(data['folder_templates']), 2)

    def test_settings_appearing_during_the_run_are_kept(self):
        theirs = b'{"command_timeout": 9}'
        real, reached = getattr(GEN, 'publish_new', None), []

        def appear(temp, final):
            if final.endswith('data.json'):
                reached.append(final)
                self.put(SETTINGS, theirs)
            real(temp, final)

        with mock.patch.object(GEN, 'publish_new', appear):
            code, _, err = self.run_in_process('--obsidian')
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        self.assertIn('appeared during the run', err)
        self.assertEqual(self.get(SETTINGS), theirs)
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        self.assertEqual(json.loads(self.get(SETTINGS))['command_timeout'], 9)

    # -- publication
    def test_template_name_taken_during_the_run(self):
        real, reached = getattr(GEN, 'publish_new', None), []

        def take(temp, final):
            if not reached:
                reached.append(final)
                with open(final, 'wb') as f:
                    f.write(EDITED)
            real(temp, final)

        with mock.patch.object(GEN, 'publish_new', take):
            code, _, err = self.run_in_process()
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        with open(reached[0], 'rb') as f:
            self.assertEqual(f.read(), EDITED)
        self.assertEqual([n for n in self.files() if n.endswith('.tmp')], [])

    def test_volume_without_hard_links_publishes_nothing(self):
        with mock.patch.object(os, 'link',
                               side_effect=OSError(NO_LINKS)) as link:
            code, _, err = self.run_in_process('--obsidian')
        self.assertTrue(link.called)
        self.assertEqual(code, 2, err)
        self.assertIn(NO_LINKS, err)
        self.assertEqual(self.files(), [])

    def test_volume_without_hard_links_moves_nothing(self):
        self.put('_templates/type-character.md', EDITED)
        self.put(SETTINGS, self.OWN)
        before = self.get(SETTINGS)
        real, reached = getattr(GEN, 'probe_publish', None), []

        def probe(folder):
            reached.append(folder)
            real(folder)

        with mock.patch.object(GEN, 'probe_publish', probe), \
                mock.patch.object(os, 'link', side_effect=OSError(NO_LINKS)):
            code, _, err = self.run_in_process('--obsidian',
                                               '--replace-existing')
            self.assertTrue(reached)
            self.assertEqual(code, 2, err)
            self.assertEqual(self.files(),
                             [SETTINGS, '_templates/type-character.md'])
            self.assertEqual(self.replaced_folders(), [])
            self.assertEqual(self.get('_templates/type-character.md'), EDITED)
            self.assertEqual(self.get(SETTINGS), before)
            # A check writes nothing, so it cannot see the volume.
            code, out, err = self.run_in_process('--obsidian', '--check')
        self.assertEqual(code, 1, err)
        self.assertIn('type-character.md', out)
        self.assertEqual(self.files(),
                         [SETTINGS, '_templates/type-character.md'])

    def test_interrupted_run_is_completed_by_a_second_run(self):
        real, calls = getattr(GEN, 'publish_new', None), []

        def stop(temp, final):
            calls.append(final)
            if len(calls) == 3:
                raise KeyboardInterrupt
            real(temp, final)

        with mock.patch.object(GEN, 'publish_new', stop):
            with self.assertRaises(KeyboardInterrupt):
                self.run_in_process('--obsidian')
        self.assertEqual(len(calls), 3)
        published = {name: self.get(name) for name in self.files()}
        self.assertEqual(len(published), 2)
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 0, r.stderr)
        completed = {name: self.get(name) for name in self.files()}
        self.assertEqual(len(completed), 5)
        for name, data in published.items():
            self.assertEqual(completed[name], data, name)
        # The same bytes as a run that nothing stopped.
        shutil.rmtree(self.dir)
        os.mkdir(self.dir)
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        self.assertEqual({n: self.get(n) for n in self.files()}, completed)

    # -- folders and picker names
    def test_one_folder_named_twice_is_refused(self):
        for second in ('notes/=character', 'notes/=event'):
            r = self.run_gen('--obsidian', dirs=(
                '--dir', 'notes=character', '--dir', second))
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(self.files(), [])

    def test_two_pickers_with_one_name_and_different_text_are_refused(self):
        for first, second in (('a/b', 'a-b'), ('A/b', 'a-b')):
            r = self.run_gen('--obsidian', dirs=(
                '--dir', f'{first}=character', '--dir', f'{second}=event'))
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(self.files(), [])

    def test_two_pickers_with_one_name_and_one_text_share_it(self):
        for first, second in (('a/b', 'a-b'), ('A/b', 'a-b')):
            with self.subTest(first=first):
                shutil.rmtree(self.dir)
                os.mkdir(self.dir)
                r = self.run_gen('--obsidian', dirs=(
                    '--dir', f'{first}=character',
                    '--dir', f'{second}=character'))
                self.assertEqual(r.returncode, 0, r.stderr)
                name = 'new-' + first.replace('/', '-') + '.md'
                self.assertEqual(
                    [n for n in os.listdir(self.path('_templates'))
                     if n.startswith('new-')], [name])
                self.assertEqual(
                    json.loads(self.get(SETTINGS))['folder_templates'],
                    [{'folder': f, 'template': f'_templates/{name}'}
                     for f in (first, second)])


class ReviewFindingTests(unittest.TestCase):
    """Losses and unclear failures that a review of the generator found."""

    DIRS = PreservationTests.DIRS
    setUp = PreservationTests.setUp
    path = PreservationTests.path
    put = PreservationTests.put
    get = PreservationTests.get
    files = PreservationTests.files
    replaced_folders = PreservationTests.replaced_folders
    run_gen = PreservationTests.run_gen
    run_in_process = PreservationTests.run_in_process
    assert_settings_refused = PreservationTests.assert_settings_refused
    ALL_MODES = ((), ('--check',), ('--keep-existing',),
                 ('--replace-existing',))

    def test_a_number_a_rewrite_would_change_is_refused(self):
        for number in (b'0.123456789012345678', b'1e400', b'NaN',
                       b'-Infinity'):
            self.assert_settings_refused(
                b'{"x": ' + number + b'}', *self.ALL_MODES,
                say=number.decode())

    def test_control_a_number_that_only_changes_spelling_passes(self):
        self.put(SETTINGS, b'{"a": 1.00, "b": 1e2, "c": 0.1, "d": -0.0}')
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_picker_name_that_is_not_one_file_name_is_refused(self):
        self.put('project/plan.md', EDITED)
        for folder in ('org\\..\\..\\project\\plan', 'a:b', 'a?b', 'a\tb'):
            with self.subTest(folder=folder):
                r = self.run_gen('--replace-existing', dirs=(
                    '--dir', f'{folder}=character,location'))
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn('not a plain file name', r.stderr)
                self.assertEqual(self.get('project/plan.md'), EDITED)
                self.assertEqual(self.files(), ['project/plan.md'])

    def test_a_taken_name_in_the_replaced_folder_is_not_overwritten(self):
        self.put('_templates/type-character.md', EDITED)
        real, reached = GEN.make_replaced_folder, []

        def take(root):
            folder = real(root)
            reached.append(os.path.join(folder, 'type-character.md'))
            with open(reached[0], 'wb') as f:
                f.write(b'theirs')
            return folder

        with mock.patch.object(GEN, 'make_replaced_folder', take), \
                mock.patch.object(os, 'rename', os.replace):
            code, _, err = self.run_in_process('--replace-existing')
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        with open(reached[0], 'rb') as f:
            self.assertEqual(f.read(), b'theirs')
        self.assertEqual(self.get('_templates/type-character.md'), EDITED)

    def assert_link_refused(self, raw):
        for mode in ((), ('--check',), ('--keep-existing',),
                     ('--replace-existing',)):
            with self.subTest(mode=mode):
                code, _, err = self.run_in_process('--obsidian', *mode)
                self.assertEqual(code, 2, err)
                self.assertIn('is a symbolic link to', err)
                self.assertEqual(self.get(SETTINGS), raw)
                self.assertEqual(self.files(), [SETTINGS])

    def test_a_linked_settings_file_that_must_change_is_refused(self):
        # A stand-in for the link test, so that machines without the right
        # to make links test the refusal too.
        self.put(SETTINGS, b'{}')
        with mock.patch.object(os.path, 'islink',
                               lambda p: str(p).endswith('data.json')):
            self.assert_link_refused(b'{}')

    def test_a_real_settings_link_is_refused(self):
        self.put('elsewhere.json', b'{}')
        os.makedirs(os.path.dirname(self.path(SETTINGS)))
        try:
            os.symlink(self.path('elsewhere.json'), self.path(SETTINGS))
        except OSError as e:
            self.skipTest(f'cannot make a symbolic link here: {e}')
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('elsewhere.json', r.stderr)
        self.assertEqual(self.get('elsewhere.json'), b'{}')

    def test_control_a_linked_settings_file_needing_no_change_passes(self):
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        with mock.patch.object(os.path, 'islink',
                               lambda p: str(p).endswith('data.json')):
            code, _, err = self.run_in_process('--obsidian')
        self.assertEqual(code, 0, err)

    def test_replace_backs_up_the_settings_for_an_addition_only_merge(self):
        self.put(SETTINGS, b'{}')
        r = self.run_gen('--obsidian', '--replace-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        [folder] = self.replaced_folders()
        self.assertEqual(self.get(f'{folder}/data.json'), b'{}')

    def test_a_folder_spelling_the_plugin_cannot_match_is_a_conflict(self):
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        data = json.loads(self.get(SETTINGS))
        data['folder_templates'][0]['folder'] = 'notes/'
        self.put(SETTINGS, data)
        before = self.get(SETTINGS)
        r = self.run_gen('--obsidian')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('notes/', r.stderr)
        r = self.run_gen('--obsidian', '--keep-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('notes/', r.stdout)
        self.assertEqual(self.get(SETTINGS), before)
        r = self.run_gen('--obsidian', '--replace-existing')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            [e['folder'] for e in
             json.loads(self.get(SETTINGS))['folder_templates']],
            ['notes', 'reference'])

    def test_an_unreadable_input_is_one_error_and_exit_2(self):
        for target, error in (
                ('character.md', PermissionError('denied')),
                ('character.md', UnicodeDecodeError('utf-8', b'\xff', 0, 1,
                                                    'bad byte')),
                ('types.json', PermissionError('denied'))):
            real, reached = open, []

            def fake(path, *args, **kwargs):
                if str(path).endswith(os.sep + target):
                    reached.append(path)
                    raise error
                return real(path, *args, **kwargs)

            with self.subTest(target=target, error=error), \
                    mock.patch.object(GEN, 'open', fake, create=True):
                code, _, err = self.run_in_process('--check')
                self.assertTrue(reached)
                self.assertEqual(code, 2, err)
                self.assertEqual(len(err.splitlines()), 1, err)

    def test_a_failed_close_leaves_no_temporary_file(self):
        real, reached = open, []

        def fake(path, mode='r', *args, **kwargs):
            f = real(path, mode, *args, **kwargs)
            if mode == 'xb' and 'probe' not in path:
                close = f.close

                def fail_close():
                    close()
                    if not reached:
                        reached.append(path)
                        raise OSError('disk full')

                wrapper = mock.MagicMock(wraps=f)
                wrapper.close = fail_close
                wrapper.__enter__.return_value = wrapper
                wrapper.__exit__.side_effect = lambda *a: fail_close()
                return wrapper
            return f

        with mock.patch.object(GEN, 'open', fake, create=True):
            code, _, err = self.run_in_process()
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        self.assertEqual(self.files(), [])

    def test_a_target_that_is_not_a_usable_file_is_refused(self):
        for rel in ('_templates/type-character.md', SETTINGS):
            for mode in self.ALL_MODES:
                with self.subTest(rel=rel, mode=mode):
                    shutil.rmtree(self.dir)
                    os.makedirs(self.path(rel))
                    r = self.run_gen('--obsidian', *mode)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertIn('is not a file', r.stderr)
                    self.assertEqual(self.files(), [])

    def test_a_backup_that_changed_keeps_the_live_settings(self):
        real = GEN.publish_new
        for change in ('other bytes', 'removed'):
            with self.subTest(change=change):
                shutil.rmtree(self.dir)
                self.put(SETTINGS, b'{}')
                reached = []

                def publish(temp, final):
                    real(temp, final)
                    if os.path.basename(final).startswith('type-'):
                        [folder] = self.replaced_folders()
                        copy = f'{folder}/data.json'
                        if not reached and change == 'removed':
                            os.remove(self.path(copy))
                        elif not reached:
                            self.put(copy, b'theirs')
                        reached.append(final)

                with mock.patch.object(GEN, 'publish_new', publish):
                    code, _, err = self.run_in_process('--obsidian',
                                                       '--replace-existing')
                self.assertTrue(reached)
                self.assertEqual(code, 1, err)
                self.assertIn('data.json', err)
                self.assertEqual(self.get(SETTINGS), b'{}')
                self.assertEqual(
                    [n for n in self.files() if n.endswith('.tmp')], [])

    def assert_untouched_refusal(self, say, is_link):
        before = {name: self.get(name) for name in self.files()}
        for mode in self.ALL_MODES:
            with self.subTest(mode=mode):
                # os.walk asks islink too, so files are listed outside it.
                with mock.patch.object(os.path, 'islink', is_link):
                    code, _, err = self.run_in_process('--obsidian', *mode)
                self.assertEqual(code, 2, err)
                self.assertIn(say, err)
                self.assertEqual(
                    {name: self.get(name) for name in self.files()}, before)

    def test_a_linked_template_that_differs_is_refused(self):
        self.put('_templates/type-character.md', EDITED)
        self.assert_untouched_refusal(
            'is a symbolic link',
            lambda p: str(p).endswith('type-character.md'))

    def test_a_linked_folder_above_a_file_to_change_is_refused(self):
        for name in ('_templates', '.obsidian', 'templater-obsidian'):
            with self.subTest(folder=name):
                shutil.rmtree(self.dir)
                self.put('_templates/type-character.md', EDITED)
                self.put(SETTINGS, b'{}')
                self.assert_untouched_refusal(
                    'is a symbolic link',
                    lambda p: os.path.basename(str(p)) == name)

    def test_a_real_linked_folder_is_refused(self):
        self.put('elsewhere/type-character.md', EDITED)
        try:
            os.symlink(self.path('elsewhere'), self.path('_templates'),
                       target_is_directory=True)
        except OSError as e:
            self.skipTest(f'cannot make a symbolic link here: {e}')
        r = self.run_gen('--replace-existing')
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('is a symbolic link', r.stderr)
        self.assertEqual(os.listdir(self.path('elsewhere')),
                         ['type-character.md'])

    def test_a_folder_junction_above_a_file_to_change_is_refused(self):
        # A stand-in: os.path.islink is false for a Windows junction.
        self.put('_templates/type-character.md', EDITED)
        before = self.files()
        with mock.patch.object(
                os.path, 'isjunction', create=True,
                new=lambda p: os.path.basename(str(p)) == '_templates'):
            code, _, err = self.run_in_process('--replace-existing')
        self.assertEqual(code, 2, err)
        self.assertIn('is a symbolic link', err)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.get('_templates/type-character.md'), EDITED)

    @unittest.skipUnless(os.name == 'nt', 'junctions exist only on Windows')
    def test_a_real_folder_junction_is_refused(self):
        self.put('elsewhere/type-character.md', EDITED)
        link = self.path('_templates')
        made = subprocess.run(
            ['cmd', '/c', 'mklink', '/J', link, self.path('elsewhere')],
            capture_output=True, text=True)
        if made.returncode:
            self.skipTest(f'cannot make a junction here: {made.stderr}')
        try:
            r = self.run_gen('--replace-existing')
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn('is a symbolic link', r.stderr)
            self.assertEqual(os.listdir(self.path('elsewhere')),
                             ['type-character.md'])
            self.assertEqual(self.get('elsewhere/type-character.md'), EDITED)
        finally:
            os.rmdir(link)  # removes the junction, not what it leads to

    def test_control_links_over_unchanged_files_and_out_itself_pass(self):
        self.assertEqual(self.run_gen('--obsidian').returncode, 0)
        for is_link in (lambda p: True if str(p) != self.dir else False,
                        lambda p: str(p) == self.dir):
            with mock.patch.object(os.path, 'islink', is_link):
                code, _, err = self.run_in_process('--obsidian')
            self.assertEqual(code, 0, err)

    def test_a_file_where_a_folder_is_needed_is_refused(self):
        for blocker, out in (('out', 'out'), ('out', 'out/deeper'),
                             ('p/_templates', 'p'), ('p/.obsidian', 'p')):
            for mode in self.ALL_MODES:
                with self.subTest(blocker=blocker, out=out, mode=mode):
                    shutil.rmtree(self.dir)
                    self.put(blocker, b'mine')
                    r = subprocess.run(
                        [sys.executable, SCRIPT, '--out', self.path(out),
                         *self.DIRS, '--obsidian', *mode],
                        capture_output=True, text=True)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertIn('is not a folder', r.stderr)
                    self.assertEqual(self.files(), [blocker])

    def test_a_malformed_roster_is_one_error_and_exit_2(self):
        one = {'character': None}
        for roster in ([], {}, {'types': None}, {'types': []},
                       {'types': 'character'}, {'types': one},
                       {'types': {'character': {'template_file': 5}}},
                       {'types': {'character': {'template': 5}}},
                       {'types': {'character': {'fields': ['a']}}},
                       {'types': {'character': {'fields': {'a': 'text'}}}},
                       {'types': {}}, {'types': ''},
                       {'types': {'character': {'template_file': 0}}},
                       {'types': {'character': {'template_file': ''}}},
                       {'types': {'character': {'template_file': None}}},
                       {'types': {'character': {'template_file': []}}}):
            self.put('roster.json', roster)
            for dirs in (('--dir', 'notes=character'), ()):
                with self.subTest(roster=roster, dirs=dirs), \
                        mock.patch.object(GEN, 'TYPES_JSON',
                                          self.path('roster.json')):
                    code, _, err = self.run_in_process('--check', dirs=dirs)
                    self.assertEqual(code, 2, err)
                    self.assertEqual(len(err.splitlines()), 1, err)

    def test_the_root_folder_is_written_as_a_slash(self):
        self.assertEqual(self.run_gen('--obsidian', dirs=()).returncode, 0)
        data = json.loads(self.get(SETTINGS))
        self.assertEqual([e['folder'] for e in data['folder_templates']], ['/'])
        data['folder_templates'][0]['folder'] = ''
        self.put(SETTINGS, data)
        r = self.run_gen('--obsidian', dirs=())
        self.assertEqual(r.returncode, 1, r.stderr)
        r = self.run_gen('--obsidian', '--replace-existing', dirs=())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            [e['folder'] for e in
             json.loads(self.get(SETTINGS))['folder_templates']], ['/'])

    def test_a_name_outside_the_output_code_page_prints(self):
        out = self.path(chr(0x6708))
        env = dict(os.environ, PYTHONIOENCODING='cp1252')
        for mode in (('--check',), ()):
            with self.subTest(mode=mode):
                r = subprocess.run(
                    [sys.executable, SCRIPT, '--out', out, *self.DIRS, *mode],
                    capture_output=True, env=env)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_number_decimal_refuses_is_refused(self):
        for number in (b'1e-999999999999999999999999',
                       b'0.0e-999999999999999999999999'):
            self.assert_settings_refused(
                b'{"x": ' + number + b'}', *self.ALL_MODES,
                say=number.decode())


class LastReviewTests(unittest.TestCase):
    """Faults that the last review of the generator found."""

    DIRS = PreservationTests.DIRS
    setUp = PreservationTests.setUp
    path = PreservationTests.path
    put = PreservationTests.put
    get = PreservationTests.get
    files = PreservationTests.files
    replaced_folders = PreservationTests.replaced_folders
    run_gen = PreservationTests.run_gen
    run_in_process = PreservationTests.run_in_process

    def test_a_changed_temporary_file_does_not_replace_the_settings(self):
        self.put(SETTINGS, b'{}')
        real, reached = GEN.write_temp, []

        def change(path, data):
            temp = real(path, data)
            if path.endswith('data.json') and os.path.exists(path):
                reached.append(temp)
                with open(temp, 'wb') as f:
                    f.write(b'not json')
            return temp

        with mock.patch.object(GEN, 'write_temp', change):
            code, _, err = self.run_in_process('--obsidian')
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        self.assertIn('temporary file', err)
        self.assertIn('written: ', err)
        self.assertEqual(self.get(SETTINGS), b'{}')

    def test_a_backup_that_became_a_link_keeps_the_live_settings(self):
        self.put(SETTINGS, b'{}')
        reached = []

        def is_link(path):
            found = ('_templates-replaced-' in str(path)
                     and str(path).endswith('data.json'))
            if found:
                reached.append(path)
            return found

        with mock.patch.object(os.path, 'islink', is_link):
            code, _, err = self.run_in_process('--obsidian',
                                               '--replace-existing')
        self.assertTrue(reached)
        self.assertEqual(code, 1, err)
        self.assertIn('the backup', err)
        self.assertEqual(self.get(SETTINGS), b'{}')

    def test_type_names_that_differ_only_in_case_are_refused(self):
        self.put('roster.json', {'types': {'Plan': {}, 'plan': {}}})
        for dirs in (('--dir', 'a=Plan', '--dir', 'b=plan'),
                     ('--dir', 'a=Plan,plan'), ()):
            with self.subTest(dirs=dirs), \
                    mock.patch.object(GEN, 'TYPES_JSON',
                                      self.path('roster.json')):
                code, _, err = self.run_in_process(dirs=dirs)
                self.assertEqual(code, 2, err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(self.files(), ['roster.json'])

    @unittest.skipUnless(os.name == 'nt', 'junctions exist only on Windows')
    def test_a_junction_is_refused_without_isjunction(self):
        self.put('elsewhere/type-character.md', EDITED)
        link = self.path('_templates')
        made = subprocess.run(
            ['cmd', '/c', 'mklink', '/J', link, self.path('elsewhere')],
            capture_output=True, text=True)
        if made.returncode:
            self.skipTest(f'cannot make a junction here: {made.stderr}')
        try:
            # As before Python 3.12: the attribute is absent.
            with mock.patch.object(os.path, 'isjunction', None, create=True):
                del os.path.isjunction
                self.assertFalse(hasattr(os.path, 'isjunction'))
                code, _, err = self.run_in_process('--replace-existing')
            self.assertEqual(code, 2, err)
            self.assertIn('is a symbolic link', err)
            self.assertEqual(self.get('elsewhere/type-character.md'), EDITED)
        finally:
            os.rmdir(link)

    def assert_published_is_reported(self, failures):
        real, reached = os.remove, []

        def remove(path):
            final = str(path).rsplit('.', 2)[0]
            if (str(path).endswith('.tmp') and final.endswith('.md')
                    and os.path.exists(final) and len(reached) < failures):
                reached.append(path)
                raise PermissionError('held by another program')
            real(path)

        with mock.patch.object(os, 'remove', remove):
            code, out, err = self.run_in_process()
        self.assertTrue(reached)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            len([n for n in self.files() if n.endswith('.md')]), 4)
        return err

    def test_a_temporary_name_removed_on_retry_is_not_a_failure(self):
        self.assert_published_is_reported(1)
        self.assertEqual([n for n in self.files() if n.endswith('.tmp')], [])

    def test_a_temporary_name_that_stays_is_named(self):
        err = self.assert_published_is_reported(2)
        self.assertIn('left the temporary file', err)

    def test_settings_unreadable_at_the_last_comparison_are_a_late_failure(
            self):
        self.put(SETTINGS, b'{}')
        real, reached = open, []

        def fake(path, mode='r', *args, **kwargs):
            if str(path).endswith('data.json') and mode == 'rb':
                reached.append(path)
                if len(reached) > 1:
                    raise PermissionError('denied')
            return real(path, mode, *args, **kwargs)

        with mock.patch.object(GEN, 'open', fake, create=True):
            code, _, err = self.run_in_process('--obsidian')
        self.assertEqual(len(reached), 2)
        self.assertEqual(code, 1, err)
        self.assertIn('written: ', err)
        self.assertIn('type-character.md', err)
        self.assertIn('not written: ', err)
        self.assertEqual(self.get(SETTINGS), b'{}')


class OpenViewTests(unittest.TestCase):
    """Each of the eight setup bases has an Open view that excludes exactly
    the four closure tags and nothing else."""

    CLOSURE = {'complete', 'deprecated', 'abandoned', 'archived'}
    BASES = os.path.join(ROOT, 'skills', 'worldbuilder-setup', 'worldvault',
                         '_bases')

    def test_every_base_open_view_excludes_exactly_the_closure_tags(self):
        names = sorted(n for n in os.listdir(self.BASES)
                       if n.endswith('.base'))
        self.assertEqual(len(names), 8, names)
        for name in names:
            with open(os.path.join(self.BASES, name), encoding='utf-8') as f:
                base = yaml.safe_load(f)
            views = [v for v in base['views'] if v.get('name') == 'Open']
            self.assertEqual(len(views), 1, name)
            clauses = views[0]['filters']['and']
            excluded = set()
            for c in clauses:
                m = re.fullmatch(r'!tags\.contains\("([a-z]+)"\)', c)
                self.assertIsNotNone(m, f'{name}: unexpected filter {c}')
                excluded.add(m.group(1))
            self.assertEqual(excluded, self.CLOSURE, name)
            self.assertEqual(len(clauses), 4, name)

    def test_every_base_has_the_same_three_views_and_complete_filter(self):
        """A guard: the eight copies agree today."""
        filters = {}
        for name in sorted(os.listdir(self.BASES)):
            if not name.endswith('.base'):
                continue
            with open(os.path.join(self.BASES, name), encoding='utf-8') as f:
                views = yaml.safe_load(f)['views']
            self.assertEqual([v.get('name') for v in views],
                             ['All', 'Open', 'Complete'], name)
            filters[name] = views[2].get('filters')
        self.assertEqual(len(filters), 8, filters)
        self.assertEqual(set(map(str, filters.values())),
                         {'tags.contains("complete")'}, filters)


class TemplateStructureTests(unittest.TestCase):
    """Presets (the note templates) carry headings and empty placeholders
    only. Rules live in the format documents, stated once (the content
    doctrine's criterion 5).

    Part 1 covers character, location, faction, event and concept. The
    story template joins when the story framework lands.

    An "empty placeholder" is one of the following, and nothing else is
    allowed outside headings:
      * a blank line;
      * a bare list marker (a line that is only `-`), the empty entry
        slot the character template uses;
      * a table row (the empty coverage-ledger table: header and
        separator, no data rows);
      * the opening `> For future agents:` line, which may only name the
        note type and the skill to use (the PREAMBLE pattern), plus the
        character template's pointer to card-format.md; it carries no rule;
      * in the character template only, a pointer line: an italic line
        (`_..._`) naming the governing document that holds the rule
        (`card-format.md`, or `source-extraction-standard.md` for the
        coverage ledger).
    """

    IN_SCOPE = ['character', 'location', 'faction', 'event', 'concept',
                'story']
    POINTER = re.compile(
        r'^_[^_].*`[^`]*(card-format|source-extraction-standard)\.md`.*_$')

    # The opening line names the note type and the skill to use, plus in
    # the character template one pointer to card-format.md. Nothing else.
    PREAMBLE = re.compile(
        r'^> For future agents: this is an? [a-z]+ note\. '
        r'Use `worldbuilder-[a-z]+` to build it out\.$')
    CHARACTER_PREAMBLE = re.compile(
        r'^> For future agents: this is an? [a-z]+ note\. '
        r'Use `worldbuilder-[a-z]+` to build it out\. '
        r'Card format defined in '
        r'`skills/worldbuilder-character/card-format\.md`\.$')

    def read_template(self, name):
        path = os.path.join(TEMPLATE_DIR, f'{name}.md')
        with open(path, encoding='utf-8') as f:
            return f.read().splitlines()

    def test_every_in_scope_template_has_design_notes(self):
        for name in self.IN_SCOPE:
            self.assertIn('## Design Notes', self.read_template(name), name)

    def test_templates_hold_headings_and_empty_placeholders_only(self):
        for name in self.IN_SCOPE:
            for i, line in enumerate(self.read_template(name), start=1):
                text = line.strip()
                if (not text or text.startswith('#') or text == '-'
                        or text.startswith('|')
                        or (self.CHARACTER_PREAMBLE if name == 'character'
                            else self.PREAMBLE).match(text)):
                    continue
                if name == 'character' and self.POINTER.match(text):
                    continue
                self.fail(f'{name}.md line {i} is not a heading or an '
                          f'empty placeholder: {text[:80]!r}')

    def test_only_the_character_template_carries_pointer_lines(self):
        for name in self.IN_SCOPE:
            if name == 'character':
                continue
            for line in self.read_template(name):
                self.assertFalse(self.POINTER.match(line.strip()), name)


class UniversalKeyTests(unittest.TestCase):
    """The generator's UNIVERSAL_ORDER is the one list of universal keys.
    Each test changes the list in a copy of the plugin and runs both
    scripts on the copy."""

    # Isolated mode, which puts no script folder on the module search path.
    # It also hides the user's packages, where PyYAML may live.
    BOOT = ('import runpy, site, sys; '
            'site.addsitedir(site.getusersitepackages()); '
            'del sys.argv[0]; '
            'runpy.run_path(sys.argv[0], run_name="__main__")')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = temp.name
        self.plugin = os.path.join(self.tmp, 'plugin')
        self.scripts = os.path.join(self.plugin, 'scripts')
        os.makedirs(self.scripts)
        for name in ('generate_templates.py', 'create_project_docs.py'):
            shutil.copy(os.path.join(ROOT, 'scripts', name), self.scripts)
        shutil.copytree(os.path.join(ROOT, 'defaults'),
                        os.path.join(self.plugin, 'defaults'))
        self.work = os.path.join(self.tmp, 'work')
        os.mkdir(self.work)

    def replace_list(self, keys):
        path = os.path.join(self.scripts, 'generate_templates.py')
        with open(path, encoding='utf-8') as f:
            text, count = re.subn(r'(?m)^UNIVERSAL_ORDER = \([^)]*\)',
                                  f'UNIVERSAL_ORDER = {tuple(keys)!r}', f.read())
        self.assertEqual(count, 1)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def run_script(self, script, *args):
        return subprocess.run(
            [sys.executable, '-I', '-c', self.BOOT,
             os.path.join(self.scripts, script), *args],
            cwd=self.work, capture_output=True, text=True)

    def both_runs(self):
        return (
            self.run_script('generate_templates.py', '--out', 'templates'),
            self.run_script('create_project_docs.py', '--project-root',
                            'docs', '--name', 'Demo'))

    def keys(self, *path):
        with open(os.path.join(self.work, *path), encoding='utf-8') as f:
            frontmatter = f.read().split('---\n')[1]
        return re.findall(r'(?m)^([A-Za-z_-]+):', frontmatter)

    def test_both_scripts_follow_the_one_list(self):
        order = list(reversed(GEN.UNIVERSAL_ORDER))
        self.replace_list(order)
        for result in self.both_runs():
            self.assertEqual(result.returncode, 0, result.stderr)
        templates = os.listdir(os.path.join(self.work, 'templates',
                                            '_templates'))
        typed = [n for n in templates if n.startswith('type-')]
        self.assertEqual(len(typed), len(load_roster()['types']))
        for name in typed:
            self.assertEqual(
                self.keys('templates', '_templates', name)[:len(order)],
                order, name)
        for doc in ('foundation', 'plan', 'direction'):
            self.assertEqual(self.keys('docs', 'project', f'{doc}.md'), order,
                             doc)

    def test_both_scripts_write_the_six_keys_and_their_values(self):
        for result in self.both_runs():
            self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.work, 'templates', '_templates',
                               'type-character.md'), encoding='utf-8') as f:
            lines = f.read().split('---\n')[1].splitlines()
        self.assertEqual(lines[:6], [
            'type: character', 'title: <% tp.file.title %>', 'description: ""',
            'tags: []', 'created: "[[<% moment.utc().format("YYYY-MM-DD") %>]]"',
            'resources: []'])
        with open(os.path.join(self.work, 'docs', 'project', 'plan.md'),
                  encoding='utf-8') as f:
            written = yaml.safe_load(f.read().split('---\n')[1])
        self.assertRegex(written['created'], r'^\[\[\d{4}-\d\d-\d\d\]\]$')
        self.assertEqual(list(written.items()), [
            ('type', 'plan'), ('title', 'Demo Worldbuilding Plan'),
            ('description', 'Cast plan for Demo'), ('tags', []),
            ('created', written['created']), ('resources', [])])

    def test_a_listed_key_with_no_value_fails_both_scripts(self):
        self.replace_list([*GEN.UNIVERSAL_ORDER, 'unvalued'])
        for result in self.both_runs():
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn('unvalued', result.stderr)
        self.assertEqual(os.listdir(self.work), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
