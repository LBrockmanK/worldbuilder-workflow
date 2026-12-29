"""The plugin's packaging holds what an installer reads, and the setup skill's steps run as it documents them."""
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

from test_export_field_agreement import ROOT, changed, read, section

SETUP = ('skills', 'worldbuilder-setup')
VAULT = os.path.join(ROOT, *SETUP, 'worldvault')
# What setup step 4 names under worldvault/.
STEP_4_NAMES = ['worldvault/.obsidian/', 'worldvault/Home.md', 'worldvault/_bases/']
VENDORED_PLUGINS = ['templater-obsidian']
PROJECT_DOCUMENTS =['direction.md', 'foundation.md', 'plan.md']
TYPE_TEMPLATES = sorted(f'type-{name}.md' for name in (
    'character', 'location', 'faction', 'event', 'concept', 'story', 'foundation', 'plan', 'direction', 'reference'))


def skill_text():
    return read(*SETUP, 'SKILL.md')


def manifest():
    return json.loads(read('.claude-plugin', 'plugin.json'))


def named_vault_paths(skill):
    step = section(skill, '### Step 4: Install the chrome')
    return sorted(set(re.findall(r'`(worldvault/[^`]+)`', step)))


def missing_vault_paths(skill):
    return [name for name in named_vault_paths(skill)
            if not os.path.exists(os.path.join(ROOT, *SETUP, *name.rstrip('/').split('/')))]


def documented_command(step, project):
    """The command of one setup step, as it runs: the plugin's folder and the world's name filled in."""
    text = re.sub(r'[ \t]*\\\n[ \t]*', ' ', section(skill_text(), step))
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith('python ')]
    assert len(lines) == 1, f'{step}: {lines}'
    words = [word.replace('<worldbuilder>', ROOT).replace('<Name>', 'Test World')
             for word in shlex.split(lines[0])]
    return subprocess.run([sys.executable, *words[1:]], cwd=project, capture_output=True, text=True)


class Packaging(unittest.TestCase):
    def check_manifest(self, data):
        self.assertEqual(data['name'], 'worldbuilder-workflow')
        self.assertTrue(data['description'].strip())
        self.assertTrue(data['author']['name'].strip())

    def test_the_manifest_names_the_plugin(self):
        self.check_manifest(manifest())

    def test_a_manifest_with_another_name_fails(self):
        with self.assertRaises(AssertionError):
            self.check_manifest({**manifest(), 'name': 'worldbuilder'})

    def test_every_settings_file_of_the_vault_parses(self):
        paths = glob.glob(os.path.join(glob.escape(os.path.join(VAULT, '.obsidian')), '**', '*.json'),
                          recursive=True)
        self.assertEqual(sorted(os.path.basename(p) for p in paths),
                         ['app.json', 'community-plugins.json', 'core-plugins.json', 'data.json', 'manifest.json'])
        for path in paths:
            with self.subTest(path=path), open(path, encoding='utf-8') as handle:
                json.load(handle)

    def test_templater_is_shipped_and_the_other_plugin_comes_from_scraibe_unchecked(self):
        """Two community plugins are registered. This plugin ships Templater, and its files are checked here. The other,
        frontmatter-modified-date, comes from scraibe's chrome: this test does not check that it is there or works."""
        registered = json.loads(read(VAULT, '.obsidian', 'community-plugins.json'))
        self.assertEqual(registered, ['frontmatter-modified-date', 'templater-obsidian'])
        # step 4 copies scraibe's chrome first
        self.assertIn('`<scraibe>/defaults/obsidian/`', section(skill_text(), '### Step 4: Install the chrome'))
        for plugin in VENDORED_PLUGINS:
            self.assertIn(plugin, registered)
            folder = os.path.join(VAULT, '.obsidian', 'plugins', plugin)
            self.assertEqual(json.loads(read(folder, 'manifest.json'))['id'], plugin)
            self.assertTrue(os.path.isfile(os.path.join(folder, 'main.js')))

    def test_the_home_note_holds_the_placeholder_step_4_replaces(self):
        self.assertIn('{{PROJECT_NAME}}', read(VAULT, 'Home.md'))
        self.assertIn('{{PROJECT_NAME}}', section(skill_text(), '### Step 4: Install the chrome'))

    def test_every_path_step_4_names_exists(self):
        self.assertEqual(named_vault_paths(skill_text()), STEP_4_NAMES)
        self.assertEqual(missing_vault_paths(skill_text()), [])

    def test_a_step_that_names_a_missing_file_fails(self):
        copy = changed(skill_text(), '`worldvault/Home.md`', '`worldvault/Missing.md`')
        self.assertEqual(missing_vault_paths(copy), ['worldvault/Missing.md'])


class Setup(unittest.TestCase):
    """Steps 5 and 6 on an empty project root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = tmp.name

    def run_step(self, step, code=0):
        result = documented_command(step, self.project)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def documents(self):
        found = {}
        for name in PROJECT_DOCUMENTS:
            with open(os.path.join(self.project, 'project', name), 'rb') as handle:
                found[name] = handle.read()
        return found

    def test_the_two_steps_write_the_documents_and_the_templates(self):
        self.run_step('### Step 5: Create the project documents')
        self.run_step('### Step 6: Generate the creation templates')
        self.assertEqual(sorted(os.listdir(os.path.join(self.project, 'project'))), PROJECT_DOCUMENTS)
        self.assertIn(b'## Cast Plan', self.documents()['plan.md'])
        templates = os.listdir(os.path.join(self.project, '_templates'))
        self.assertEqual(sorted(t for t in templates if t.startswith('type-')), TYPE_TEMPLATES)

    def test_a_second_run_of_step_5_refuses_and_changes_nothing(self):
        self.run_step('### Step 5: Create the project documents')
        before = self.documents()
        self.run_step('### Step 5: Create the project documents', code=1)
        self.assertEqual(self.documents(), before)


if __name__ == '__main__':
    unittest.main()
