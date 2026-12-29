"""Run the generated pickers in Node with a stand-in for Templater's `tp`.

The stand-in cannot show what Obsidian does when a name is already taken;
only a rename that raises an error is covered. Skipped where Node is not
installed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'generate_templates.py')
NODE = shutil.which('node')

HARNESS = r'''
const fs = require('fs');
const path = require('path');
const [out, picker, renameFails, noticeForm] =
  process.argv.slice(2);
const notices = [];
const asked = [];
class Notice { constructor(text) { notices.push(text); } }
const tp = {
  system: {
    prompt: async () => 'Mira Vale',
    suggester: async (labels, values) => { asked.push(values); return values[0]; },
  },
  file: {
    rename: async () => {
      if (renameFails === '1') { throw new Error('illegal character'); }
    },
    find_tfile: (p) => p,
    include: async (p) => fs.readFileSync(path.join(out, p + '.md'), 'utf8')
      .replace('<% tp.file.title %>', 'Untitled'),
  },
};
if (noticeForm === 'module') { tp.obsidian = { Notice }; }
else { globalThis.Notice = Notice; }
const source = fs.readFileSync(path.join(out, '_templates', picker), 'utf8')
  .replace(/^<%\*/, '').replace(/%>\s*$/, '');
const Run = Object.getPrototypeOf(async function () {}).constructor;
new Run('tp', 'let tR = "";\n' + source + '\nreturn tR;')(tp).then((text) => {
  process.stdout.write(JSON.stringify({ text, notices, asked }));
});
'''

PICKERS = (('new-project.md', False), ('new-notes.md', True))


@unittest.skipUnless(NODE, 'Node is not installed')
class PickerTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        r = subprocess.run(
            [sys.executable, SCRIPT, '--out', self.dir,
             '--dir', 'notes=character,event', '--dir', 'project=plan'],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.harness = os.path.join(self.dir, 'harness.js')
        with open(self.harness, 'w', encoding='utf-8') as f:
            f.write(HARNESS)

    def run_picker(self, picker, rename_fails, notice_form):
        r = subprocess.run(
            [NODE, self.harness, self.dir, picker,
             '1' if rename_fails else '0', notice_form],
            capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_failed_rename_keeps_the_real_title_and_says_so(self):
        for picker, _ in PICKERS:
            for notice_form in ('module', 'global'):
                with self.subTest(picker=picker, notice=notice_form):
                    result = self.run_picker(picker, True, notice_form)
                    self.assertIn('title: Untitled', result['text'])
                    self.assertNotIn('Mira Vale', result['text'])
                    self.assertEqual(len(result['notices']), 1)
                    self.assertIn('illegal character', result['notices'][0])

    def test_control_a_successful_rename_stamps_the_name(self):
        for picker, mixed in PICKERS:
            with self.subTest(picker=picker):
                result = self.run_picker(picker, False, 'module')
                self.assertIn('title: "Mira Vale"', result['text'])
                self.assertEqual(result['notices'], [])
                # One allowed type: written into the note with no question.
                self.assertEqual(bool(result['asked']), mixed)
                self.assertIn('type: character' if mixed else 'type: plan',
                              result['text'])


if __name__ == '__main__':
    unittest.main()
