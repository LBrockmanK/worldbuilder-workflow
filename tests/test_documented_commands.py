"""The commands the skills document are commands the scripts accept.

Every place under `skills/` where `python` runs a script is collected and compared with a constant list, and each
command of this plugin is given to the script's own argument parser, which is stopped right after parsing, so that no
command does any work. Forms named only in prose are a second constant list. The last tests run the documented
`script --file` audit with a `config.json` beside the world file.
"""
import argparse
import contextlib
import glob
import importlib
import io
import itertools
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fixture import SEGMENTS, clean_world_json, run_main
from test_export_field_agreement import ROOT, changed, flat, read

import audit_world

SKILLS = os.path.join(ROOT, 'skills')

STEP = 'creative-step.md'
STANDARD = 'source-extraction-standard.md'
SKILL = 'worldbuilder-ainime-export/SKILL.md'
CARDS = 'worldbuilder-ainime-export/build-from-cards.md'
PROCEDURE = 'worldbuilder-ainime-export/export-procedure.md'
RELEASE = 'worldbuilder-ainime-export/release-procedure.md'
SETUP = 'worldbuilder-setup/SKILL.md'
REVIEW = 'worldbuilder-review/SKILL.md'
STANDARDS = 'worldbuilder-ainime-export/standards.md'

PY = 'python "<worldbuilder>/scripts/'
ISOLATED = 'python -I "<worldbuilder>/scripts/'
UTF8 = 'python -X utf8 "<worldbuilder>/scripts/'

# The three writing commands of setup steps 4 to 6; each also stands with `--check`.
INSTALL = PY + 'install_chrome.py" --project-root "<project>" --name "<Name>" --scraibe "<scraibe>"'
DOCS = PY + 'create_project_docs.py" --project-root "<project>" --name "<Name>"'
TEMPLATES_RUN = (PY + 'generate_templates.py" --out "<project>" '
                 '--dir "notes/=character,location,faction,event,concept,story" '
                 '--dir "project/=foundation,plan,direction" --dir "reference/=reference" --obsidian')

# Every command that names a script of the plugin, as its document writes it.
COMMANDS = [
    (STEP, UTF8 + 'check_notes.py" --world-root <world root> [--type <type>] [--waive <check>]... NOTE...'),
    (STANDARD, UTF8 + 'check_quotes.py" "<fact list>" --world-root <world root>'),
    (STANDARD, UTF8 + 'check_sheets.py" [SHEET ...] --world-root <world root> [--complete]'),
    (SKILL, PY + 'export_diff.py" "<project-root>"'),
    (SKILL, PY + 'export_diff.py" "<project-root>" --apply communityDescription arcManagerGuidance'),
    (SKILL, PY + 'export_diff.py" "<project-root>" --apply-all'),
    (SKILL, PY + 'world_release.py" build --world "<project-root>" --content main --pictures packed --tag <tag>'),
    (CARDS, ISOLATED + 'build_world.py" --world "<world folder>" [--game <game>] [--check]'),
    (CARDS, ISOLATED + 'audit_world.py" script --world "<world folder>" [--game <game>]'),
    (CARDS, ISOLATED + 'audit_world.py" model-read --world "<world folder>" [--game <game>] --fleet "<fleet>"'),
    (CARDS, ISOLATED + 'audit_world.py" check-model --world "<world folder>" [--game <game>]'),
    (CARDS, ISOLATED + 'style_collage.py" --world "<world folder>" [--game <game>]'),
    (CARDS, ISOLATED + 'compare_packages.py" checkouts --old "<world folder>" --new "<world folder>" '
            '[--old-plugin "<plugin folder>"] [--new-plugin "<plugin folder>"] [--game <game>]'),
    (CARDS, ISOLATED + 'compare_packages.py" archives "<old archive>" "<new archive>"'),
    (CARDS, PY + 'world_release.py" build --world "<world folder>" --content <name> --pictures packed --tag <tag>'),
    (PROCEDURE, ISOLATED + 'audit_world.py" ...'),
    (PROCEDURE, PY + 'sbworld_tool.py" extract <archive> --into exports/ainime/extract-<name>/'),
    (PROCEDURE, PY + 'check_coverage.py" export --world-root "<project-root>" '
                '--world-json "<project-root>/exports/ainime/world.json"'),
    (PROCEDURE, ISOLATED + 'audit_world.py" script --file "<project-root>/exports/ainime/world.json" '
                '--segments <the names from calendarConfig.daySegments> '
                '[--patterns "<file of exact strings to flag, one per line>"]'),
    (PROCEDURE, ISOLATED + 'audit_world.py" model-read --file "<project-root>/exports/ainime/world.json" '
                '--fleet "<fleet>"'),
    (PROCEDURE, ISOLATED + 'audit_world.py" check-model --file "<project-root>/exports/ainime/world.json"'),
    (PROCEDURE, PY + 'world_release.py" build --world "<project-root>" --content main --pictures packed --tag <tag>'),
    (RELEASE, PY + 'world_release.py" readme --world <world>'),
    (RELEASE, PY + 'world_release.py" pictures --world <world>'),
    (SETUP, PY + 'check_enablement.py" --session-root "<session-root>" scraibe worldbuilder-workflow'),
    (SETUP, INSTALL + ' --check'),
    (SETUP, DOCS + ' --check'),
    (SETUP, TEMPLATES_RUN + ' --check'),
    (SETUP, INSTALL),
    (SETUP, DOCS),
    (SETUP, TEMPLATES_RUN),
]
# The one command that names a script and no full argument list, and the sub-commands its sentence names.
GENERIC = (PROCEDURE, ISOLATED + 'audit_world.py" ...')
GENERIC_COMMANDS = ['script', 'model-read', 'check-model']
# How every script of the plugin is called: no script is named.
TEMPLATES = [
    (CARDS, ISOLATED + '<name>.py"'),
    (PROCEDURE, PY + '<name>.py"'),
]
# `python` lines of other programs.
OTHER_PYTHON = [
    (RELEASE, 'python -m pip install --user huggingface_hub Pillow'),
    (SETUP, 'python "<scraibe>/scripts/validate.py" project --root "<project>" --format human'),
]
# Every command of another program, `python` or not, that a document hands on.
OTHER_PROGRAMS = [
    (SETUP, 'scripts/validate.py'),
    (PROCEDURE, 'scripts/role_runner.py'),
    (REVIEW, 'codex exec --sandbox read-only'),
    (RELEASE, 'python -m pip install'),
]
# Shortened forms and forms named only in prose: the document, the words it holds, the script, and the arguments those
# words stand for.
PROSE = [
    (SKILL, '`sbworld_tool.py extract`', 'sbworld_tool', 'extract <archive>'),
    (PROCEDURE, '`sbworld_tool.py prune --apply`', 'sbworld_tool',
     'prune --world <world.json> --manifest <manifest.json> --assets <folder> --apply'),
    (PROCEDURE, 'with `--in-place` it replaces the manifest', 'sbworld_tool',
     'prune --world <world.json> --manifest <manifest.json> --assets <folder> --apply --in-place'),
    (SKILL, 'only `--apply <field>` does that', 'export_diff', '"<project-root>" --apply <field>'),
    (SETUP, 'with `--keep-existing` added to each', 'install_chrome',
     '--project-root "<project>" --name "<Name>" --scraibe "<scraibe>" --keep-existing'),
    (SETUP, 'with `--keep-existing` added to each', 'create_project_docs',
     '--project-root "<project>" --name "<Name>" --keep-existing'),
    (SETUP, 'with `--keep-existing` added to each', 'generate_templates',
     '--out "<project>" --dir "notes/=character" --obsidian --keep-existing'),
    (SETUP, 'add `--replace-existing` to this command', 'generate_templates',
     '--out "<project>" --dir "notes/=character" --obsidian --replace-existing'),
    (CARDS, 'compare_packages.py pictures --world "<world folder>" --game <game>', 'compare_packages',
     'pictures --world "<world folder>" --game <game>'),
    (CARDS, 'build_world.py --check', 'build_world', '--world "<world folder>" --check'),
    (RELEASE, 'build --world <world> --content <name> --pictures linked --tag v1', 'world_release',
     'build --world <world> --content <name> --pictures linked --tag v1'),
    (RELEASE, 'tag-source --world <world> --tag v1', 'world_release', 'tag-source --world <world> --tag v1'),
    (RELEASE, 'publish --world <world> --tag v1', 'world_release', 'publish --world <world> --tag v1'),
    (RELEASE, '`readme --apply`', 'world_release', 'readme --world <world> --apply'),
    (RELEASE, '`pictures --apply --override ADDRESS=FILE`', 'world_release',
     'pictures --world <world> --apply --override ADDRESS=FILE'),
    (RELEASE, 'Add `--unconverted` to a packed build', 'world_release',
     'build --world <world> --content <name> --pictures packed --tag v1 --unconverted'),
    (RELEASE, 'build --world <world> --content <name> --pictures packed --characters ID ... --locations SLUG ... '
              '[--fleet <fleet plugin folder>]', 'world_release',
     'build --world <world> --content <name> --pictures packed --characters ID1 ID2 --locations SLUG1 SLUG2 '
     '[--fleet "<fleet plugin folder>"]'),
    (STANDARD, '`--remove` moves', 'check_quotes', '"<fact list>" --world-root <world root> --remove'),
    (STANDARD, '`--settings` names', 'check_quotes', '"<fact list>" --world-root <world root> --settings <file>'),
    (STANDARD, '`--settings` names', 'check_sheets', '--world-root <world root> --settings <file>'),
    (STANDARD, '`world` mode', 'check_coverage', 'world --world-root <world root>'),
    (STANDARD, '`export` mode', 'check_coverage', 'export --world-root <world root> --world-json <world.json>'),
    (PROCEDURE, '`--config` names another file', 'audit_world',
     'script --file "<world file>" --config "<settings file>"'),
    (CARDS, '`--without-model-read "<reason>"` records', 'world_release',
     'build --world <world> --content <name> --pictures packed --tag v1 --without-model-read "<reason>"'),
    (PROCEDURE, '`build --without-model-read "<reason>"`', 'world_release',
     'build --world <world> --content <name> --pictures packed --tag v1 --without-model-read "<reason>"'),
    (RELEASE, '`--without-model-read "<reason>"` builds', 'world_release',
     'build --world <world> --content <name> --pictures packed --tag v1 --without-model-read "<reason>"'),
    (STANDARDS, '`--without-model-read "<reason>"`', 'world_release',
     'build --world <world> --content <name> --pictures packed --tag v1 --without-model-read "<reason>"'),
]

SEGMENT_NAMES = '<the names from calendarConfig.daySegments>'
PYTHON_LINE = re.compile(r'\bpython3?[ \t]+(?=[-"<])[^`\n]*')
INTERPRETER_ONLY = re.compile(r'python3?( -\w)*')
SCRIPT_CALL =re.compile(r'/scripts/(<name>|\w+)\.py"?[ \t]*(.*)$')
OPTIONAL = re.compile(r'\[([^\[\]]*)\](\.\.\.)?')


# --- reading the commands -------------------------------------------------------------------------------------

def skill_documents():
    paths = glob.glob(os.path.join(SKILLS, '**', '*.md'), recursive=True)
    return {os.path.relpath(p, SKILLS).replace(os.sep, '/'): read(p) for p in paths}


def python_lines(documents):
    """(document, command) of every `python` command line, a command over several lines joined into one."""
    found = []
    for name, text in documents.items():
        joined = re.sub(r'[ \t]*\\\n[ \t]*', ' ', text)
        found += [(name, m.group().rstrip()) for m in PYTHON_LINE.finditer(joined)]
    # "run with `python -I`" runs nothing: it names the interpreter and its flag only
    return sorted((name, command) for name, command in found if not INTERPRETER_ONLY.fullmatch(command))


def script_and_arguments(command):
    return SCRIPT_CALL.search(command).groups()


def forms(arguments):
    """The argument lists a documented form stands for: every optional group left out and present, every repeated
    form in each number it names."""
    choices, end = [], 0
    for group in OPTIONAL.finditer(arguments):
        choices.append([arguments[end:group.start()]])
        inner, repeated = group.group(1), group.group(2)
        if inner.endswith(' ...'):
            one = inner[:-4]
            choices.append(['', f'{one}1 {one}2'])
        elif repeated:
            choices.append(['', inner, f'{inner} {inner}'])
        else:
            choices.append(['', inner])
        end = group.end()
    tail = arguments[end:]
    if tail.endswith(' NOTE...'):
        choices += [[tail[:-len('NOTE...')]], ['NOTE', 'NOTE NOTE2']]
    else:
        choices.append([tail])
    found = []
    for parts in itertools.product(*choices):
        text = ''.join(parts).replace(SEGMENT_NAMES,' '.join(SEGMENTS))
        found.append(shlex.split(re.sub(r'<[^<>]+>', 'value', text)))
    return found


# --- the scripts' own parsers ---------------------------------------------------------------------------------

class Parsed(Exception):
    pass


def parse(script, argv):
    """(the script's parser, whether it accepts `argv`). The script's `main` is stopped right after parsing."""
    module = importlib.import_module(script)
    seen = {}
    original = argparse.ArgumentParser.parse_args

    def stop(parser, args=None, namespace=None):
        seen['parser'] = parser
        original(parser, args, namespace)
        raise Parsed

    out = io.StringIO()
    with mock.patch.object(argparse.ArgumentParser, 'parse_args', stop), \
            mock.patch.object(sys, 'argv', [script, *argv]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            module.main()
        except Parsed:
            return seen['parser'], True
        except SystemExit:
            pass
    return seen['parser'], False


def sub_commands(script):
    parser = parse(script, [])[0]
    return [name for action in parser._actions if isinstance(action, argparse._SubParsersAction)
            for name in action.choices]


class Commands(unittest.TestCase):
    def check_listed(self, documents, expected):
        self.assertEqual(python_lines(documents), sorted(expected))

    def check_accepted(self, command):
        script, arguments = script_and_arguments(command)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, 'scripts', script + '.py')), script)
        for argv in forms(arguments):
            self.assertTrue(parse(script, argv)[1], f'{script} refuses {argv}')

    def test_every_python_line_of_the_skills_is_listed_once(self):
        self.assertEqual((len(COMMANDS), len(TEMPLATES)), (31, 2))
        self.check_listed(skill_documents(), COMMANDS + TEMPLATES + OTHER_PYTHON)

    def test_every_full_command_is_accepted_by_its_script(self):
        full = [command for document, command in COMMANDS if (document, command) != GENERIC]
        self.assertEqual(len(full), 30)
        for command in full:
            with self.subTest(command=command):
                self.check_accepted(command)

    def test_the_generic_command_has_the_sub_commands_its_sentence_names(self):
        self.assertIn('with the commands `script`, `model-read` and `check-model`', flat(read(SKILLS, PROCEDURE)))
        self.assertEqual(sub_commands('audit_world'), GENERIC_COMMANDS)

    def test_each_template_leaves_the_script_name_open(self):
        for document, template in TEMPLATES:
            self.assertIn(template, read(SKILLS, document))
            self.assertEqual(script_and_arguments(template), ('<name>', ''))

    def test_each_command_of_another_program_still_stands(self):
        for document, words in OTHER_PROGRAMS:
            self.assertIn(words, read(SKILLS, document), document)

    def test_each_form_named_in_prose_still_stands_and_is_accepted(self):
        for document, words, script, arguments in PROSE:
            with self.subTest(document=document, words=words):
                self.assertIn(words, flat(read(SKILLS, document)))
                for argv in forms(arguments):
                    self.assertTrue(parse(script, argv)[1], f'{script} refuses {argv}')

    def test_a_command_with_an_unknown_option_fails(self):
        with self.assertRaises(AssertionError):
            self.check_accepted(COMMANDS[3][1] + ' --no-such-option')

    def test_a_document_with_one_more_command_line_fails_the_list(self):
        documents = skill_documents()
        documents[SKILL] += '\n`' + PY + 'export_diff.py" "<project-root>"`\n'
        with self.assertRaises(AssertionError):
            self.check_listed(documents, COMMANDS + TEMPLATES + OTHER_PYTHON)

    def test_a_list_with_one_entry_removed_fails(self):
        with self.assertRaises(AssertionError):
            self.check_listed(skill_documents(), COMMANDS[1:] + TEMPLATES + OTHER_PYTHON)

    def test_a_document_with_a_changed_command_fails_the_list(self):
        documents = skill_documents()
        documents[SKILL] = changed(documents[SKILL], '"<project-root>" --apply-all', '"<project-root>" --apply-every')
        with self.assertRaises(AssertionError):
            self.check_listed(documents, COMMANDS + TEMPLATES + OTHER_PYTHON)


# --- the settings file beside a world file given by path (`--config`'s default) ---------------------------------

def with_addition(world):
    world['settingSummary'] += ' The widget is described.'
    return world


def with_alternate_greeting(world):
    world['initialStoryArc'] = 'Play the scene as her alternate greeting sets it.'
    return world


ADDITION = {'phrases': ['widget']}
EXEMPTION = {'exempt_phrases': ['alternate greeting', 'greeting']}
OTHER_SEGMENTS = SEGMENTS[:-1] + ['Night']


class SettingsBesideTheFile(unittest.TestCase):
    def check_run(self, world, settings, code, result):
        """`script --file`, with `settings` as the config.json beside the file and no --segments."""
        with tempfile.TemporaryDirectory() as tmp:
            # the tool looks for art settings beside the file and one folder up: both belong to the fixture
            folder = Path(tmp) / 'world'
            folder.mkdir()
            path = folder / 'world.json'
            path.write_text(json.dumps(world), encoding='utf-8')
            (folder / 'config.json').write_text(json.dumps(settings), encoding='utf-8')
            found, out = run_main(audit_world, 'script', '--file', str(path))
        self.assertEqual(found, code, out)
        self.assertIn(result, out)

    def check_addition(self):
        world = with_addition(clean_world_json())
        self.check_run(world, {'segments': SEGMENTS}, 0, 'RESULT: PASS')
        self.check_run(world, {'segments': SEGMENTS, 'audit': ADDITION}, 1, 'RESULT: FAIL (check 2)')

    def check_exemption(self):
        world = with_alternate_greeting(clean_world_json())
        self.check_run(world, {'segments': SEGMENTS}, 1, 'RESULT: FAIL (check 2)')
        self.check_run(world, {'segments': SEGMENTS, 'audit': EXEMPTION}, 0, 'RESULT: PASS')

    def test_a_run_reads_no_file_of_the_shared_temporary_folder(self):
        with tempfile.TemporaryDirectory() as shared:
            (Path(shared) / 'art.json').write_text('{"sprite_type": "full_body"}', encoding='utf-8')
            with mock.patch.object(tempfile, 'tempdir', shared):
                self.check_run(clean_world_json(), {'segments': SEGMENTS}, 0, 'RESULT: PASS')

    def test_the_segments_reach_the_calendar_check(self):
        self.check_run(clean_world_json(), {'segments': SEGMENTS}, 0, 'RESULT: PASS')
        self.check_run(clean_world_json(), {'segments': OTHER_SEGMENTS}, 1, 'RESULT: FAIL (check 5)')

    def test_an_added_phrase_changes_the_result(self):
        self.check_addition()

    def test_an_exempted_phrase_changes_the_result(self):
        self.check_exemption()

    def test_a_tool_that_drops_the_audit_block_fails_both_pairs(self):
        real = audit_world.script_checks

        def without_audit(world, config, *args, **kwargs):
            return real(world, {**config, 'audit': {}}, *args, **kwargs)

        with mock.patch.object(audit_world, 'script_checks', without_audit):
            for check in (self.check_addition, self.check_exemption):
                with self.subTest(check=check.__name__), self.assertRaises(AssertionError):
                    check()


if __name__ == '__main__':
    unittest.main()
