"""Tests for the commands of the setup skill. Run:
python tests/test_setup_commands.py

The tests read the command lines out of the skill's text and run each one,
unchanged but for its placeholders, through every shell the machine has, on
a synthetic project whose path holds a space. An invented folder stands in
for the scraibe plugin. Step 7 runs a scraibe script, which is not part of
this repository, so only the form of its command is checked.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, 'skills', 'worldbuilder-setup', 'SKILL.md')
NAME = 'Invented World'
SCRIPTS = ['install_chrome.py', 'create_project_docs.py',
           'generate_templates.py']
SETTINGS = os.path.join('.obsidian', 'plugins', 'templater-obsidian',
                        'data.json')
OWN_TEXT = b'# Invented World\r\n\r\nMy own invented words.\r\n'

SHELLS = ('powershell', 'cmd') if os.name == 'nt' else ('sh',)

# Step 6 as it stood before each command took one line.
OLD_STEP_6 = '''
    python <worldbuilder>/scripts/generate_templates.py --out . \\
      --dir "notes/=character,location,faction,event,concept,story" \\
      --dir "project/=foundation,plan,direction" \\
      --dir "reference/=reference" \\
      --obsidian
'''


def skill_text():
    with open(SKILL, encoding='utf-8') as f:
        return f.read()


def step_commands(text, number):
    """The command lines of one step, as written, without their indent."""
    match = re.search(r'^### Step %d:.*?(?=^##|\Z)' % number, text,
                      re.MULTILINE | re.DOTALL)
    return [line.strip() for line in match.group(0).splitlines()
            if line.strip().startswith('python ')]


def form_problems(command):
    """What would keep a command from working in every shell."""
    problems = []
    if command.endswith('\\'):
        problems.append('continued with a backslash')
    unquoted = re.sub(r'"[^"]*"', '""', command)
    if re.search(r'<[^>]*>|\.py\b', unquoted):
        problems.append('a path is not quoted')
    if '.' in unquoted.split():
        problems.append('the project root is not written out')
    return problems


def tree(root):
    """Every folder and every file with its bytes."""
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs:
            found[os.path.relpath(os.path.join(folder, name), root)] = None
        for name in files:
            path = os.path.join(folder, name)
            with open(path, 'rb') as f:
                found[os.path.relpath(path, root)] = f.read()
    return found


class FormTests(unittest.TestCase):
    def test_the_three_checks_come_before_every_other_command(self):
        text = skill_text()
        commands = [c for step in (4, 5, 6) for c in step_commands(text, step)]
        checks, rest = commands[:3], commands[3:]
        self.assertEqual(
            [[s for s in SCRIPTS if s in c] for c in checks],
            [[s] for s in SCRIPTS])
        for command in checks:
            self.assertIn(' --check', command)
        self.assertEqual(len(rest), 3, rest)
        for command in rest:
            self.assertNotIn('--check', command)

    def test_every_command_is_one_line_with_quoted_paths(self):
        text = skill_text()
        for step in (4, 5, 6, 7):
            commands = step_commands(text, step)
            self.assertTrue(commands, 'Step %d has no command' % step)
            for command in commands:
                self.assertEqual(form_problems(command), [], command)

    def test_the_checker_rejects_the_old_step_6_text(self):
        copy = re.sub(r'(?ms)^(### Step 6:[^\n]*\n).*?(?=^### )',
                      lambda m: m.group(1) + OLD_STEP_6 + '\n', skill_text())
        problems = form_problems(step_commands(copy, 6)[0])
        self.assertEqual(len(problems), 3, problems)

    def test_control_the_quoted_step_2_command_is_accepted(self):
        commands = step_commands(skill_text(), 2)
        self.assertEqual(len(commands), 1)
        self.assertEqual(form_problems(commands[0]), [])


class MissingShellTests(unittest.TestCase):
    def test_each_missing_shell_is_a_skip_that_names_it(self):
        spec = importlib.util.spec_from_file_location('no_shells', __file__)
        module = importlib.util.module_from_spec(spec)
        with mock.patch('shutil.which', return_value=None):
            spec.loader.exec_module(module)
        reasons = [getattr(c, '__unittest_skip_why__', '')
                   for c in vars(module).values() if isinstance(c, type)]
        for shell in SHELLS:
            self.assertTrue(any(shell in r for r in reasons), shell)


class ShellCases:
    """The cases of one shell; each shell has its own class below."""

    shell = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.scraibe = os.path.join(self.tmp, 'stand in')
        defaults = os.path.join(self.scraibe, 'defaults', 'obsidian')
        os.makedirs(defaults)
        with open(os.path.join(defaults, 'appearance.json'), 'wb') as f:
            f.write(b'{}\n')
        # "python" in a command is the interpreter that runs this test.
        self.env = dict(os.environ)
        self.env['PATH'] = (os.path.dirname(sys.executable) + os.pathsep
                            + self.env.get('PATH', ''))

    def run_line(self, shell, line):
        """Run one line from a script file; return (exit code, output)."""
        suffix = {'powershell': '.ps1', 'cmd': '.bat', 'sh': '.sh'}[shell]
        script = os.path.join(self.tmp, 'one line' + suffix)
        with open(script, 'w', encoding='utf-8') as f:
            f.write(line + '\n')
        if shell == 'powershell':
            argv = ['powershell', '-NoProfile', '-NonInteractive',
                    '-ExecutionPolicy', 'Bypass', '-Command',
                    "& '%s'; exit $LASTEXITCODE" % script]
        elif shell == 'cmd':
            argv = ['cmd', '/d', '/c', script]
        else:
            argv = ['sh', script]
        done = subprocess.run(argv, cwd=self.tmp, env=self.env,
                              capture_output=True, timeout=120)
        return done.returncode, (done.stdout + done.stderr).decode(
            'utf-8', 'replace')

    def new_project(self, shell, label='my world'):
        """Prove the way of running through the shell; make a project."""
        code, out = self.run_line(shell, 'python -c "raise SystemExit(2)"')
        self.assertEqual(code, 2, out)
        project = os.path.join(self.tmp, shell + ' ' + label)
        os.makedirs(project)
        return project

    def commands(self, project):
        """The check lines and the writing lines, placeholders filled in."""
        text = skill_text()
        lines = [c for step in (4, 5, 6) for c in step_commands(text, step)]
        for old, new in (('<worldbuilder>', ROOT), ('<scraibe>', self.scraibe),
                         ('<project>', project), ('<Name>', NAME)):
            lines = [c.replace(old, new) for c in lines]
        checks = [c for c in lines if ' --check' in c]
        writes = [c for c in lines if ' --check' not in c]
        self.assertEqual((len(checks), len(writes)), (3, 3), lines)
        return checks, writes

    def run_all(self, shell, lines, expected):
        outputs = []
        for line, code in zip(lines, expected):
            got, out = self.run_line(shell, line)
            self.assertEqual(got, code, line + '\n' + out)
            outputs.append(out)
        return outputs

    def with_own_document(self, project):
        os.makedirs(os.path.join(project, 'project'))
        with open(os.path.join(project, 'project', 'foundation.md'),
                  'wb') as f:
            f.write(OWN_TEXT)

    def test_the_way_of_running_keeps_the_exit_code(self):
        self.new_project(self.shell)

    def test_a_complete_setup_and_a_second_run(self):
        shell = self.shell
        project = self.new_project(shell)
        checks, writes = self.commands(project)
        self.run_all(shell, checks + writes, [0] * 6)
        before = tree(project)
        self.assertIn(SETTINGS, before)
        self.assertIn('Home.md', before)
        outputs = self.run_all(shell, writes, [1, 1, 0])
        differs = [line.strip() for line in outputs[0].splitlines()
                   if line.startswith('Differs ')]
        self.assertEqual(len(differs), 1, outputs[0])
        self.assertTrue(
            differs[0].replace('\\', '/').endswith(
                SETTINGS.replace('\\', '/')), differs[0])
        self.assertEqual(tree(project), before)

    def test_an_existing_document_is_found_before_anything_is_installed(self):
        project = self.new_project(self.shell)
        self.with_own_document(project)
        checks, _ = self.commands(project)
        before = tree(project)
        outputs = self.run_all(self.shell, checks, [0, 1, 0])
        self.assertIn('foundation.md', outputs[1])
        self.assertEqual(tree(project), before)

    def test_an_error_beside_a_refusal(self):
        project = self.new_project(self.shell)
        self.with_own_document(project)
        os.makedirs(os.path.dirname(os.path.join(project, SETTINGS)))
        with open(os.path.join(project, SETTINGS), 'wb') as f:
            f.write(b'not JSON {')
        checks, _ = self.commands(project)
        before = tree(project)
        self.run_all(self.shell, checks, [1, 1, 2])
        self.assertEqual(tree(project), before)

    def test_keep_and_complete(self):
        shell = self.shell
        complete = self.new_project(shell, 'complete world')
        self.run_all(shell, self.commands(complete)[1], [0] * 3)
        project = self.new_project(shell)
        self.with_own_document(project)
        _, writes = self.commands(project)
        self.run_all(shell, [c + ' --keep-existing' for c in writes], [0] * 3)
        after = tree(project)
        self.assertEqual(
            after[os.path.join('project', 'foundation.md')], OWN_TEXT)
        self.assertEqual(set(after), set(tree(complete)))


def shell_case(shell):
    """The cases of one shell, skipped by name when it is missing."""
    name = shell.capitalize() + 'Tests'
    case = type(name, (ShellCases, unittest.TestCase), {'shell': shell})
    if not shutil.which(shell):
        case = unittest.skip(f'the shell {shell} is not on this machine')(case)
    globals()[name] = case


for _shell in SHELLS:
    shell_case(_shell)


if __name__ == '__main__':
    unittest.main()
