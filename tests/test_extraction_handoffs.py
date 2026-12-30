"""The extraction handoffs agree with each other and with the tools.

The extraction standard and the ingestion skill say who writes what between the sweep, distillation and the card
writer. Each instruction check reads the shipped files; beside it stands a case that puts the old conflict back
into a copy of the text and expects the check to fail. The tool checks run the shipped scripts on a synthetic
world in a temporary folder. Expected results are constants here.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_check_sheets import BARE_SHEET, EXTRACTION, RULES, SHEET, sized
from test_export_field_agreement import changed, flat, paragraph, read, section

import check_sheets

SCRIPTS = Path(__file__).resolve().parent.parent / 'scripts'


def standard_text():
    return read('skills', 'source-extraction-standard.md')


def ingestion_text():
    return read('skills', 'worldbuilder-source-ingestion', 'SKILL.md')


def without_sentence(text, opening):
    """A copy of `text` without the sentence that starts with `opening`."""
    found = re.search(re.escape(opening) + r'.*?\.(?:\s|$)', text)
    assert found, 'no sentence opening %r' % opening
    return text.replace(found.group(0), '', 1)


class InstructionCheck(unittest.TestCase):
    def assert_fails(self, check, *args):
        with self.assertRaises(AssertionError):
            check(*args)


# --- one writer for the source map ----------------------------------------------------------------------------

WRITER = 'The session that runs the sweep writes the source map'
LATE_FILE = 'A stray file found after extraction has started'


def check_source_map_writer(standard, ingestion):
    text = flat(section(standard, '## The source map'))
    assert WRITER + ' before any sweep worker starts, and only it changes the map afterwards.' in text
    assert 'A sweep worker writes its own reference documents and nothing else' in text
    assert 'its asset inventory rows and any stray file it met in its reply, and the session adds them' in text
    assert LATE_FILE + ' is recorded in the map by the session at once' in text
    assert 'does not count as complete until the file is extracted or the map records it as left out' in text
    parallel = paragraph(section(ingestion, '### Exploring the source'), 'For sources with many independent files')
    assert '`../source-extraction-standard.md`, The source map' in parallel
    assert 'do not collide' not in parallel


class SourceMapWriter(InstructionCheck):
    def test_one_session_writes_the_map_and_the_inventory(self):
        standard, ingestion = standard_text(), ingestion_text()
        check_source_map_writer(standard, ingestion)
        for opening in (WRITER, LATE_FILE):
            with self.subTest(removed=opening):
                self.assert_fails(check_source_map_writer, without_sentence(standard, opening), ingestion)


# --- the card writer and the sheet ----------------------------------------------------------------------------

# Step 2 of the gap rule names these in this order.
GAP_ORDER = ["add the row to the character's extraction file", 'write the sheet line',
             'the counts of the `Facts:` line', 'the number of the `Sheet size:` line', 'run the sheet tool on the sheet']


def check_card_writer(standard):
    card = paragraph(section(standard, '## Stages'), '**Card writing.**')
    assert 'reads the sheet and does not distil it' in card
    assert 'does not build it' not in card
    step = [l for l in section(standard, '## The gap rule').splitlines() if l.startswith('2. ')]
    assert len(step) == 1
    assert 'Record anything found in the sheet with its provenance' in step[0]
    missing = [words for words in GAP_ORDER if words not in step[0]]
    assert not missing, missing
    places = [step[0].index(words) for words in GAP_ORDER]
    assert places == sorted(places), places
    # a row takes the batch of the heading above it, a launch batch as well as a sweep batch
    assert ('under a heading that carries the kind and the number of the batch that covers its source, '
            '`### Launch batch <n>` or `### Sweep batch <n>`') in step[0]
    assert 'add that heading again at the end of the section when another batch stands last' in step[0]
    # only a completed run lets the writer go on
    assert 'go on only when the run completes with exit code 0 and prints no FAIL line' in step[0]
    assert 'Exit code 2 means that the run did not finish, so it gives no result to go on with' in step[0]
    assert 'checked nothing' not in step[0]
    assert 'A `HOLD` line is an open contradiction, which stays `OPEN` for the human' in step[0]


class CardWriter(InstructionCheck):
    def test_the_card_writer_may_add_to_the_sheet_in_the_stated_order(self):
        standard = standard_text()
        check_card_writer(standard)
        for copy in (changed(standard, 'does not distil it', 'does not build it'),
                     without_sentence(standard, "First add the row to the character's extraction file"),
                     without_sentence(standard, 'Then correct the two figures'),
                     without_sentence(standard, 'So write it under a heading'),
                     changed(standard, 'under a heading that carries the kind and the number of the batch that covers '
                                       'its source, `### Launch batch <n>` or `### Sweep batch <n>`',
                             'under a `### Sweep batch <n>` heading for the sweep batch that covers its source'),
                     changed(standard, 'the run did not finish, so it gives no result to go on with',
                             'the run checked nothing'),
                     changed(standard, 'go on only when the run completes with exit code 0 and prints no FAIL line',
                             'go on only when it prints no FAIL line'),
                     without_sentence(standard, 'Exit code 2 means'),
                     without_sentence(standard, 'A `HOLD` line')):
            self.assert_fails(check_card_writer, copy)


# The sheet tool on the whole addition: the passing pair of a world with no settings file, then one more fact.
FACT_END = '(source: raw/alpha/log/4.txt) [F0004]\n'
NEW_LINE = '- 「Good night」 — Ann — says good night (source: raw/alpha/log/4.txt) [F0005]\n'
# A line with no extraction row, its text taken from a row the file holds, so the id is its only fault.
UNKNOWN_LINE = '- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt) [F0005]\n'
ROW_END = '- 「Over here」 — narration — she is here (source: raw/alpha/log/4.txt)\n'
NEW_ROW = '- 「Good night」 — Ann — says good night (source: raw/alpha/log/4.txt)\n'


def put(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def command(script, *args):
    return [sys.executable, '-X', 'utf8', str(SCRIPTS / script)] + [str(a) for a in args]


def end(process):
    """Kill a process that still runs, then collect it and close its pipes."""
    if process.poll() is None:
        process.kill()
    process.wait()
    for pipe in (process.stdout, process.stderr):
        pipe.close()


def launch(test, argv):
    """A started process that `test` ends and collects on every path."""
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding='utf-8', env=dict(os.environ, PYTHONUTF8='1'))
    test.addCleanup(end, process)
    return process


def start(test, script, *args):
    return launch(test, command(script, *args))


def finish(process, timeout=120):
    out, err = process.communicate(timeout=timeout)
    return process.returncode, out, err


def fail_lines(out):
    return [l for l in out.splitlines() if l.startswith('  FAIL ')]


class SheetToolOnTheAddition(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def run_sheet(self, sheet):
        path = put(self.root, 'reference/sheets/ann.md', sheet)
        return finish(start(self, 'check_sheets.py', path, '--world-root', self.root))

    def test_the_addition_passes_only_with_the_row_and_both_provenance_figures(self):
        base = sized(BARE_SHEET)
        put(self.root, 'reference/extraction/ann.md', EXTRACTION)
        code, out, err = self.run_sheet(base)
        self.assertEqual(code, 0, out + err)

        # a fact line with no extraction row
        code, out, err = self.run_sheet(sized(changed(BARE_SHEET, FACT_END, FACT_END + UNKNOWN_LINE)))
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(fail_lines(out)), 1, out)
        self.assertIn('F0005', fail_lines(out)[0])
        line_added = changed(base, FACT_END, FACT_END + NEW_LINE)

        # the row and the line, with both figures left as they were
        put(self.root, 'reference/extraction/ann.md', changed(EXTRACTION, ROW_END, ROW_END + NEW_ROW))
        code, out, err = self.run_sheet(line_added)
        self.assertEqual(code, 1, out + err)
        fails = fail_lines(out)
        self.assertEqual(len(fails), 2, out)
        self.assertEqual(sum('the `Facts:` line does not give the counts 5 facts and 0 lower-confidence facts' in l
                             for l in fails), 1, out)
        self.assertEqual(sum('provenance: the `Sheet size:` line says' in l for l in fails), 1, out)

        # both figures corrected
        corrected = changed(changed(BARE_SHEET, FACT_END, FACT_END + NEW_LINE),
                            'Facts: 4 facts;', 'Facts: 5 facts;')
        code, out, err = self.run_sheet(sized(corrected))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out.startswith('OK ann: '), out)
        self.assertIn('1 sheet(s) checked, 0 FAIL line(s), 0 open contradiction(s)', out)


# A fact recovered from a source of sweep batch 004, which the fixture's rules module calls lower confidence.
RECOVERED_ROW = '- 「Good night」 — Ann — says good night (source: raw/alpha/log/3.txt)\n'
RECOVERED_LINE = ('- 「Good night」 — Ann — says good night (source: raw/alpha/log/3.txt) '
                  '[batch 004, lower confidence] [F0005]\n')


class RecoveredFactKeepsItsBatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        put(self.root, 'reference/source-checks.json', '{"rules_module": "rules/world_rules.py"}')
        put(self.root, 'rules/world_rules.py', RULES)
        sheet = changed(SHEET, 'Ruled gaps: none\n', '')
        sheet = changed(sheet, FACT_END, FACT_END + RECOVERED_LINE)
        self.marked = sized(changed(sheet, 'Facts: 4 facts; 1 lower-confidence', 'Facts: 5 facts; 2 lower-confidence'))
        unmarked = changed(sheet, ' [batch 004, lower confidence] [F0005]', ' [F0005]')
        self.unmarked = sized(changed(unmarked, 'Facts: 4 facts; 1 lower-confidence',
                                      'Facts: 5 facts; 1 lower-confidence'))

    def run_sheet(self, extraction, sheet):
        put(self.root, 'reference/extraction/ann.md', extraction)
        path = put(self.root, 'reference/sheets/ann.md', sheet)
        return finish(start(self, 'check_sheets.py', path, '--world-root', self.root))

    def test_a_row_under_its_own_heading_keeps_the_batch(self):
        extraction = changed(EXTRACTION, '## Occupations',
                             '### Sweep batch 004\n\n' + RECOVERED_ROW + '\n## Occupations')
        code, out, err = self.run_sheet(extraction, self.marked)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out.startswith('OK ann: '), out)
        code, out, err = self.run_sheet(extraction, self.unmarked)
        self.assertEqual(code, 1, out + err)
        self.assertIn('the line has no lower-confidence mark', out)

    def test_a_row_under_the_last_heading_loses_the_batch(self):
        extraction = changed(EXTRACTION, ROW_END, ROW_END + RECOVERED_ROW)
        code, out, err = self.run_sheet(extraction, self.marked)
        self.assertEqual(code, 1, out + err)
        self.assertIn('carries a lower-confidence mark but none of its batches is lower confidence', out)
        # and the wrong attribution passes without a mark
        code, out, err = self.run_sheet(extraction, self.unmarked)
        self.assertEqual(code, 0, out + err)

    def test_a_row_from_a_launch_batch_goes_under_a_launch_heading(self):
        sheet = changed(SHEET, 'Ruled gaps: none\n', '')
        row = '- 「Good night」 — Ann — says good night (source: raw/alpha/log/1.txt)'
        sheet = changed(sheet, FACT_END, FACT_END + row + ' [F0005]\n')
        unmarked = sized(changed(sheet, 'Facts: 4 facts; 1 lower-confidence', 'Facts: 5 facts; 1 lower-confidence'))
        sheet = changed(sheet, ' [F0005]', ' [batch 03, lower confidence] [F0005]')
        marked = sized(changed(sheet, 'Facts: 4 facts; 1 lower-confidence', 'Facts: 5 facts; 2 lower-confidence'))

        def under(heading):
            return changed(EXTRACTION, '## Occupations', '### %s\n\n%s\n\n## Occupations' % (heading, row))

        code, out, err = self.run_sheet(under('Launch batch 03'), unmarked)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out.startswith('OK ann: '), out)
        # under a sweep heading of the same number the launch fact is recorded as a sweep fact, and that passes
        code, out, err = self.run_sheet(under('Sweep batch 03'), marked)
        self.assertEqual(code, 0, out + err)


# --- the asset inventory --------------------------------------------------------------------------------------

INVENTORY_FILE = "- The sweep's asset inventory: `reference/Asset inventory — <source label>.md`"


def check_inventory_format(standard):
    files = section(standard, '## Where files live').splitlines()
    assert any(l.startswith(INVENTORY_FILE) for l in files), 'no inventory file line'
    text = flat(section(standard, '## The asset inventory'))
    named = re.search(r'the columns `(\w+)`, `(\w+)` and `(\w+)`', text)
    assert named, 'no column names'
    assert list(named.groups()) == check_sheets.COLUMNS['Asset inventory'] == ['Set', 'File', 'Hash']
    assert 'one heading per folder of the source' in text
    assert "into the `## Asset inventory` section of that character's sheet" in text


class AssetInventory(InstructionCheck):
    def test_the_stage_one_inventory_has_a_file_and_the_sheet_columns(self):
        standard = standard_text()
        check_inventory_format(standard)
        line = [l for l in standard.splitlines() if l.startswith(INVENTORY_FILE)][0]
        self.assert_fails(check_inventory_format, changed(standard, line + '\n', ''))


# --- entity placement -----------------------------------------------------------------------------------------

def check_entity_placement(ingestion):
    for sentence in re.split(r'(?<=\.)\s+', flat(ingestion)):
        if '`notes/`' in sentence:
            assert re.search(r'\bnever\b|\bno entity note\b', sentence), sentence
    text = flat(section(ingestion, '## Reference Document Structure'))
    assert 'Ingestion writes no entity note in `notes/` and does not decide which kind of note a source becomes' in text
    assert 'stays in type-level reference documents in `reference/`' in text
    assert 'the entity skill that later writes the location, faction, event or concept note decides the kind' in text


class EntityPlacement(InstructionCheck):
    def test_ingestion_writes_only_reference_documents(self):
        ingestion = ingestion_text()
        check_entity_placement(ingestion)
        old = ('**Entity placement:** when the source does not map to an obvious entity note type:\n'
               '- Describes a place or space → a location note in `notes/`\n'
               '- Describes a temporal event or story progression → an event note in `notes/`\n'
               '- Describes a group identity or social structure → a faction note in `notes/`\n'
               '- Everything else → a concept note in `notes/`\n\n')
        self.assert_fails(check_entity_placement,
                          changed(ingestion, '**Multi-entity sources:**', old + '**Multi-entity sources:**'))


# --- parallel results -----------------------------------------------------------------------------------------

WORKERS = ('one', 'two')
GOOD = {'one': 'The gate opens at dawn.', 'two': 'The bell rings twice.'}
BAD = {'one': 'The gate opens at noon.', 'two': 'The bell rings thrice.'}


def bullet(worker, quote):
    return '- 「%s」 — keeper — note (source: raw/%s.txt)' % (quote, worker)


def fact_list(worker):
    return ('## Characters\n\n%s\n%s\n\n## Connections\n\n| Kind | From | To | Fact | Source |\n|---|---|---|---|---|\n\n'
            '## Within-batch discrepancies\n\nNone found.\n\n## Coverage\n\n| Source | Facts recorded |\n|---|---|\n'
            '| raw/%s.txt | 2 |\n') % (bullet(worker, GOOD[worker]), bullet(worker, BAD[worker]), worker)


def named(text, name):
    """A copy of a sheet or extraction file for the character `name`."""
    return text.replace('title: "ann"', 'title: "%s"' % name).replace('ann.md', name + '.md')


# sheet name: (exit code, status word, summary line)
SHEETS = {
    'ann': (0, 'OK', '1 sheet(s) checked, 0 FAIL line(s), 0 open contradiction(s)'),
    'ben': (0, 'HOLD', '1 sheet(s) checked, 0 FAIL line(s), 1 open contradiction(s)'),
    'cas': (1, 'FAIL', '1 sheet(s) checked, 2 FAIL line(s), 0 open contradiction(s)'),
}


def synthetic_world(root):
    put(root, 'reference/Source map.md', '# Source map\n\n- raw/one.txt\n- raw/two.txt\n')
    put(root, 'reference/raw/one.txt', GOOD['one'] + '\n')
    put(root, 'reference/raw/two.txt', GOOD['two'] + '\n')
    for worker in WORKERS:
        put(root, 'reference/Fact list — %s.md' % worker, fact_list(worker))
    open_row = changed(BARE_SHEET, '| Both stand |', '| OPEN |')
    swapped = changed(BARE_SHEET, 'raw/alpha/log/4.txt) [F0004]', 'raw/alpha/log/99.txt) [F0004]')
    for name, sheet in (('ann', BARE_SHEET), ('ben', open_row), ('cas', swapped)):
        put(root, 'reference/extraction/%s.md' % name, named(EXTRACTION, name))
        put(root, 'reference/sheets/%s.md' % name, sized(named(sheet, name)))


def contents(root, rel):
    return (Path(root) / rel).read_bytes()


class ParallelResults(unittest.TestCase):
    KEPT = ['reference/Source map.md', 'reference/raw/one.txt', 'reference/raw/two.txt']

    def world(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        synthetic_world(tmp.name)
        return tmp.name

    def quote_runs(self, root, together):
        args = [('check_quotes.py', Path(root) / ('reference/Fact list — %s.md' % w), '--world-root', root, '--remove')
                for w in WORKERS]
        if together:
            running = [start(self, *a) for a in args]
            return [finish(p) for p in running]
        return [finish(start(self, *a)) for a in args]

    def test_two_workers_lists_give_the_same_result_together_and_in_sequence(self):
        for together in (True, False):
            with self.subTest(together=together):
                root = self.world()
                kept = [contents(root, rel) for rel in self.KEPT]
                for worker, (code, out, err) in zip(WORKERS, self.quote_runs(root, together)):
                    self.assertEqual(code, 0, out + err)
                    self.assertIn('removed 1 lines', out.splitlines())
                for worker in WORKERS:
                    listed = contents(root, 'reference/Fact list — %s.md' % worker).decode('utf-8').splitlines()
                    removed = contents(root, 'reference/Removed — %s.md' % worker).decode('utf-8')
                    expected = fact_list(worker).replace(bullet(worker, BAD[worker]) + '\n', '')
                    expected = expected.replace('| raw/%s.txt | 2 |' % worker, '| raw/%s.txt | 1 |' % worker)
                    self.assertEqual(listed, expected.splitlines())
                    self.assertEqual(removed.count(bullet(worker, BAD[worker])), 1, removed)
                    self.assertEqual(removed.count('- removed ('), 1, removed)
                self.assertEqual([contents(root, rel) for rel in self.KEPT], kept)

    def test_each_sheet_gives_the_same_result_together_and_in_sequence(self):
        for together in (True, False):
            with self.subTest(together=together):
                root = self.world()
                args = [('check_sheets.py', Path(root) / ('reference/sheets/%s.md' % n), '--world-root', root)
                        for n in SHEETS]
                if together:
                    running = [start(self, *a) for a in args]
                    results = [finish(p) for p in running]
                else:
                    results = [finish(start(self, *a)) for a in args]
                for (name, (exit_code, status, summary)), (code, out, err) in zip(SHEETS.items(), results):
                    self.assertEqual(code, exit_code, out + err)
                    self.assertTrue(out.startswith('%s %s: ' % (status, name)), out)
                    self.assertIn(summary, out.splitlines())
                    fails = fail_lines(out)
                    if status != 'FAIL':
                        self.assertEqual(fails, [], out)
                        continue
                    self.assertEqual(len(fails), 2, out)
                    self.assertEqual(sum('cites raw/alpha/log/99.txt, which is not in the extraction file' in l
                                         for l in fails), 1, out)
                    self.assertEqual(sum('the line does not cite raw/alpha/log/4.txt' in l for l in fails), 1, out)


SLEEPER = [sys.executable, '-c', 'import time; time.sleep(60)']
# The same, with standard output closed first, so the pipe ends while the process still runs.
CLOSED_STDOUT_SLEEPER = [sys.executable, '-c', 'import os, time; os.close(1); time.sleep(60)']


class StartedProcesses(unittest.TestCase):
    def owner(self):
        """A test that never runs, whose cleanups the running test is sure to run."""
        class Runs(unittest.TestCase):
            def runTest(self):
                pass

        owner = Runs()
        self.addCleanup(owner.doCleanups)
        return owner

    def test_a_failed_collection_leaves_no_process_running(self):
        owner = self.owner()
        running = [launch(owner, SLEEPER) for _ in range(2)]
        with self.assertRaises(subprocess.TimeoutExpired):
            finish(running[0], timeout=0.2)
        owner.doCleanups()
        self.assertEqual([p.poll() is None for p in running], [False, False])

    def test_a_process_that_closed_its_output_and_still_runs_is_ended(self):
        owner = self.owner()
        process = launch(owner, CLOSED_STDOUT_SLEEPER)
        self.addCleanup(process.kill)
        with self.assertRaises(subprocess.TimeoutExpired):
            finish(process, timeout=5)
        self.assertTrue(process.stdout.closed, 'the case needs a closed pipe')
        owner.doCleanups()
        self.assertIsNotNone(process.poll())

    def test_a_second_launch_that_fails_leaves_no_process_running(self):
        started, real = [], launch
        self.addCleanup(lambda: [end(p) for p in started])

        def only_one(test, argv):
            if started:
                raise OSError('no second process')
            started.append(real(test, argv))
            return started[0]

        result = unittest.TestResult()
        with mock.patch.object(sys.modules[__name__], 'launch', only_one):
            StartedProcesses('test_a_failed_collection_leaves_no_process_running').run(result)
        self.assertEqual(len(result.errors), 1, result.failures)
        self.assertIn('no second process', result.errors[0][1])
        self.assertIsNotNone(started[0].poll())


# --- an absent source -----------------------------------------------------------------------------------------

class AbsentSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_a_fact_list_citing_a_source_file_that_does_not_exist_fails_and_names_it(self):
        synthetic_world(self.root)
        text = fact_list('one').replace(bullet('one', BAD['one']) + '\n', '').replace('raw/one.txt | 2', 'raw/gone.txt | 1')
        path = put(self.root, 'reference/Fact list — gone.md', text.replace('raw/one.txt', 'raw/gone.txt'))
        code, out, err = finish(start(self, 'check_quotes.py', path, '--world-root', self.root))
        self.assertEqual(code, 1, out + err)
        self.assertIn('unmatched lines: 1', out.splitlines())
        self.assertIn('raw/gone.txt', out)

    def test_an_export_check_of_a_world_with_no_sheets_folder_fails(self):
        put(self.root, 'notes/.keep', '')
        world = put(self.root, 'world.json', '{"characters": []}')
        code, out, err = finish(start(self, 'check_coverage.py', 'export', '--world-root', self.root,
                                      '--world-json', world))
        self.assertEqual(code, 1, out + err)
        self.assertTrue(any('reference/sheets/ does not exist' in l for l in out.splitlines()), out)


if __name__ == '__main__':
    unittest.main()
