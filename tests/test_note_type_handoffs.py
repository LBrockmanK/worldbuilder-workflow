"""Each note type's shipped template and format document agree with the note checker.

The checker is `scripts/check_notes.py`. A note built from the headings of the shipped template passes it, and every
name the checker demands of the type stands in the type's format document. The checker demands no section of a story
note, so the three story sections are tested against the format document directly.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from test_export_field_agreement import ROOT, changed, read, section

CHECKER = os.path.join(ROOT, 'scripts', 'check_notes.py')
PASSED = '1 note(s) checked, 0 failure(s), 0 skipped'

# type -> its format document under skills/
FORMAT_DOCUMENTS = {
    'character': ('worldbuilder-character', 'card-format.md'),
    'concept': ('worldbuilder-concept', 'note-format.md'),
    'event': ('worldbuilder-event', 'note-format.md'),
    'faction': ('worldbuilder-faction', 'note-format.md'),
    'location': ('worldbuilder-location', 'note-format.md'),
    'story': ('worldbuilder-story', 'note-format.md'),
}
# The fixed synthetic properties of each type's note, beside `type`.
PROPERTIES = {
    'character': {},
    'concept': {'layer': 'surface', 'aliases': '[the tide bell]', 'description': 'A bell that marks the tide.'},
    'event': {},
    'faction': {},
    'location': {},
    'story': {'scope': 'arc', 'up': '"[Direction](../project/direction.md)"'},
}
ENTRY = '- Fixed entry: a synthetic line.'
ENTRIES = {'Story Seeds': '- Introduction: a synthetic first meeting.'}
# What the checker demands of each type, by the form the format document gives it.
SECTIONS = {'character': ['Background', 'Body', 'Soul', 'Story Seeds'], 'event': ['Scene Effects'],
            'location': ['Form & History', 'Presence']}
PROPERTY_NAMES = {'concept': ['layer', 'aliases', 'description'], 'story': ['scope', 'up']}
WORDS = {'character': ['Introduction entry']}
STORY_SECTIONS = ['Design Notes', 'Situation', 'Story Possibilities']


def template(note_type):
    return read('defaults', 'templates', note_type + '.md')


def format_text(note_type):
    return read('skills', *FORMAT_DOCUMENTS[note_type])


def headings(text, levels='{2,4}'):
    return [m.group(2) for m in re.finditer(r'^(#%s) (.+?)[ \t]*$' % levels, text, re.MULTILINE)]


def note_from(note_type, template_text, properties=None):
    """A note with the template's headings and one fixed entry under each."""
    lines = ['---', 'type: ' + note_type]
    lines += [f'{key}: {value}' for key, value in (PROPERTIES[note_type] if properties is None else properties).items()]
    lines.append('---')
    for line in template_text.splitlines():
        if re.match(r'#{2,4} ', line):
            lines += ['', line, '', ENTRIES.get(line.lstrip('# '), ENTRY)]
    return '\n'.join(lines) + '\n'


def missing_names(note_type, document):
    """The names the checker demands of the type that the document does not give."""
    missing = [name for name in SECTIONS.get(note_type, []) if name not in headings(document)]
    missing += [name for name in PROPERTY_NAMES.get(note_type, []) if f'`{name}`' not in document]
    missing += [words for words in WORDS.get(note_type, []) if words not in document]
    return missing


def structure_sections(document):
    """The sections the "Note structure" table of a format document lists."""
    table = section(document, '## Note structure').split('\n###')[0]
    cells = [line.split('|')[1].strip() for line in table.splitlines() if line.startswith('|')]
    return [cell for cell in cells if cell != 'Section' and not set(cell) <= set('-: ')]


class CheckerCase(unittest.TestCase):
    def check_note(self, note):
        """(exit code, output) of the checker on `note` in a synthetic world root."""
        with tempfile.TemporaryDirectory() as root:
            for folder in ('project', 'notes'):
                os.makedirs(os.path.join(root, folder))
            for path, text in (('project/direction.md', '# Direction\n'), ('notes/Sample.md', note)):
                with open(os.path.join(root, path), 'w', encoding='utf-8') as handle:
                    handle.write(text)
            run = subprocess.run([sys.executable, CHECKER, '--world-root', root,
                                  os.path.join(root, 'notes', 'Sample.md')],
                                 capture_output=True, text=True, encoding='utf-8')
        return run.returncode, run.stdout

    def check_passes(self, note):
        code, out = self.check_note(note)
        self.assertEqual((code, out.splitlines()[-1]), (0, PASSED), out)


class NoteTypes(CheckerCase):
    def check_names_given(self, note_type, document):
        self.assertEqual(missing_names(note_type, document), [], note_type)

    def test_a_note_from_each_shipped_template_passes(self):
        for note_type in FORMAT_DOCUMENTS:
            with self.subTest(note_type=note_type):
                self.check_passes(note_from(note_type, template(note_type)))

    def test_each_format_document_gives_what_the_checker_demands(self):
        for note_type in FORMAT_DOCUMENTS:
            with self.subTest(note_type=note_type):
                self.check_names_given(note_type, format_text(note_type))

    def test_a_template_with_a_demanded_heading_renamed_fails(self):
        for note_type, names in SECTIONS.items():
            for name in names:
                copy = changed(template(note_type), f'## {name}\n', f'## Other {name}\n')
                with self.subTest(note_type=note_type, name=name), self.assertRaises(AssertionError):
                    self.check_passes(note_from(note_type, copy))

    def test_a_note_without_a_demanded_property_fails(self):
        for note_type, names in PROPERTY_NAMES.items():
            for name in names:
                properties = {k: v for k, v in PROPERTIES[note_type].items() if k != name}
                with self.subTest(note_type=note_type, name=name), self.assertRaises(AssertionError):
                    self.check_passes(note_from(note_type, template(note_type), properties))

    def test_a_format_document_without_a_demanded_name_fails(self):
        for note_type in FORMAT_DOCUMENTS:
            for name in SECTIONS.get(note_type, []) + PROPERTY_NAMES.get(note_type, []) + WORDS.get(note_type, []):
                copy = format_text(note_type).replace(name, 'other')
                with self.subTest(note_type=note_type, name=name), self.assertRaises(AssertionError):
                    self.check_names_given(note_type, copy)

    def check_no_storylines(self, template_text, document):
        listed = structure_sections(document)
        self.assertIn('Design Notes', listed)  # the table is found
        structure = section(document, '## Note structure')
        for names in (headings(template_text, '{1,6}'), headings(structure, '{1,6}'), listed):
            self.assertNotIn('storylines', [h.casefold() for h in names])

    def test_the_faction_template_and_structure_hold_no_storylines_heading(self):
        self.check_no_storylines(template('faction'), format_text('faction'))

    def test_a_faction_table_with_a_storylines_row_fails(self):
        document = format_text('faction')
        copy = changed(document, '| Collective Behavior |', '| Storylines | Arcs |\n| Collective Behavior |')
        with self.assertRaises(AssertionError):
            self.check_no_storylines(template('faction'), copy)

    def test_a_faction_template_with_a_storylines_heading_fails(self):
        with self.assertRaises(AssertionError):
            self.check_passes(note_from('faction', template('faction') + '\n## Storylines\n'))


class StorySections(CheckerCase):
    """The checker demands no story section: the format document and the template are compared directly."""

    def check_structure(self, document, template_text):
        self.assertEqual(structure_sections(document), STORY_SECTIONS)
        self.assertEqual(headings(template_text, '{2}'), STORY_SECTIONS)

    def test_the_table_and_the_template_hold_the_three_sections(self):
        self.check_structure(format_text('story'), template('story'))

    def test_a_template_without_situation_fails_the_comparison_and_passes_the_checker(self):
        copy = changed(template('story'), '## Situation\n', '')
        with self.assertRaises(AssertionError):
            self.check_structure(format_text('story'), copy)
        self.check_passes(note_from('story', copy))

    def test_a_fourth_section_fails_the_checker(self):
        with self.assertRaises(AssertionError):
            self.check_passes(note_from('story', template('story') + '\n## Arc\n'))

    def test_a_table_without_the_situation_row_fails_the_comparison(self):
        copy = re.sub(r'(?m)^\| Situation \|.*\n', '', format_text('story'))
        self.assertNotEqual(copy, format_text('story'))
        with self.assertRaises(AssertionError):
            self.check_structure(copy, template('story'))


if __name__ == '__main__':
    unittest.main()
