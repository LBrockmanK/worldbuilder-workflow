"""Tests for check_quotes.py (the quote tool). Run: python -m pytest tests -q

Every input is a small world written in a temporary folder, with invented names and lines. Japanese text
appears only where a test is about Japanese handling (the corner brackets and the ellipsis).
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import check_quotes as cq  # noqa: E402

SCRIPT = SCRIPTS / 'check_quotes.py'

SRC1 = 'raw/alpha/log/1.txt'
SRC2 = 'raw/alpha/log/2.txt'
# (speaker, text) rows of two source files; each file starts with one line that holds no source text.
ROWS1 = [('Ann', 'I will win  the race!'), ('Narrator', 'First half. Then second half.'), ('Chief', 'Sir……！')]
ROWS2 = [('Bo', 'Nobody beats Bo, ever.'), ('Narrator', 'The second log.')]

SETTINGS = {
    'source_prefix': 'raw/',
    'source_suffix': '.txt',
    'source_header_lines': 1,
    'source_text_after_tab': True,
    'batch_files': {'list_name': r'^Fact list — batch (\d+(?:-\d+)?)\.md$',
                    'path': 'reference/batches/b-{batch}.tsv'},
}

FACT1 = '- 「I will win the race!」 — Ann — She will win. (source: %s)' % SRC1
FACT2 = '- 「Nobody beats Bo, ever.」 — Bo — Boasts. (source: %s)' % SRC2
ROW_OK = '| Result | 「I will win the race!」 (Ann) | %s | 「Nobody beats Bo, ever.」 (Bo) | %s |' % (SRC1, SRC2)
ROW_SWAPPED = '| Result | 「I will win the race!」 (Ann) | %s | 「Nobody beats Bo, ever.」 (Bo) | %s |' % (SRC2, SRC1)
DISC_HEAD = ['| Fact | Side A | Source A | Side B | Source B |', '|---|---|---|---|---|']


def build(facts=(FACT1, FACT2), conns=(), disc=('None found.',), coverage=None):
    cov = coverage if coverage is not None else [(SRC1, 1), (SRC2, 1)]
    out = ['---', 'type: reference', '---', '', '## Characters', '', '### 1 Ann', '', '#### Facts', '']
    out += list(facts)
    out += ['', '## Connections', '', '| Kind | From | To | Fact | Source |', '|---|---|---|---|---|'] + list(conns)
    out += ['', '## Within-batch discrepancies', ''] + list(disc)
    out += ['', '## Coverage', '', '| Source | Facts recorded |', '|---|---|']
    out += ['| %s | %s |' % c for c in cov]
    return '\n'.join(out) + '\n'


def write_world(tmp, list_text, name='Fact list — batch 001.md', batch_paths=(SRC1, SRC2), settings=SETTINGS):
    w = Path(tmp)
    t = w / 'reference' / 'raw' / 'alpha' / 'log'
    t.mkdir(parents=True)
    for n, rows in (('1', ROWS1), ('2', ROWS2)):
        (t / (n + '.txt')).write_text('https://example.invalid/%s\n' % n + ''.join('%s\t%s\n' % r for r in rows), encoding='utf-8')
    b = w / 'reference' / 'batches'
    b.mkdir(parents=True)
    (b / 'b-001.tsv').write_text(''.join('%s\tpage\t1\n' % p for p in batch_paths), encoding='utf-8')
    (w / 'reference' / 'lists').mkdir()
    if settings is not None:
        (w / 'reference' / 'source-checks.json').write_text(json.dumps(settings), encoding='utf-8')
    p = w / 'reference' / 'lists' / name
    p.write_text(list_text, encoding='utf-8')
    return w, p


def run(w, p, *extra):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cq.main([str(p), '--world-root', str(w)] + list(extra))
    return code, out.getvalue()


class DiscrepancyRowTests(unittest.TestCase):
    def test_a_row_whose_sides_are_each_in_their_own_source_passes(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [ROW_OK], coverage=[(SRC1, 2), (SRC2, 2)]))
            r = cq.analyze(w, p)
            self.assertEqual(r['unmatched'], [])
            self.assertEqual(r['structure'], [])

    def test_the_same_row_with_the_sources_swapped_fails_on_both_sides(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [ROW_SWAPPED], coverage=[(SRC1, 2), (SRC2, 2)]))
            r = cq.analyze(w, p)
            self.assertEqual(len(r['unmatched']), 1)  # one line
            self.assertEqual(sorted(r['unmatched'][0]['quotes']), ['I will win the race!', 'Nobody beats Bo, ever.'])
            self.assertEqual(len(r['unmatched'][0]['sources']), 2)

    def test_a_discrepancy_side_without_a_quote_is_a_structure_failure_naming_its_line(self):
        row = '| Result | I will win the race! (Ann) | %s | 「Nobody beats Bo, ever.」 | %s |' % (SRC1, SRC2)
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [row], coverage=[(SRC1, 2), (SRC2, 2)]))
            r = cq.analyze(w, p)
            self.assertEqual(r['unmatched'], [])
            self.assertEqual(len(r['structure']), 1)
            self.assertIn('Side A', r['structure'][0]['problem'])
            self.assertEqual(p.read_text(encoding='utf-8').splitlines()[r['structure'][0]['line'] - 1], row)

    def test_a_discrepancy_side_without_a_source_path_is_a_structure_failure(self):
        row = '| Result | 「I will win the race!」 | none | 「Nobody beats Bo, ever.」 | %s |' % SRC2
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [row], coverage=[(SRC1, 1), (SRC2, 2)]))
            self.assertTrue(any('Side A has no source path' in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_a_row_with_the_wrong_number_of_cells_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + ['| Result | 「I will win the race!」 | %s |' % SRC1], coverage=[(SRC1, 2), (SRC2, 1)]))
            self.assertTrue(any('cells' in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_an_empty_discrepancy_table_without_none_found_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD))
            self.assertTrue(any('no rows' in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_none_found_in_place_of_a_table_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=['None found.']))
            self.assertEqual(cq.analyze(w, p)['structure'], [])

    def test_an_escaped_pipe_stays_inside_its_cell(self):
        self.assertEqual(cq.split_row('| a \\| b | c |'), ['a | b', 'c'])


class QuoteSpanTests(unittest.TestCase):
    def test_a_quote_cut_with_an_ellipsis_that_drops_words_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「First…second half」 — Narrator — Two parts. (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            r = cq.analyze(w, p)
            self.assertEqual(r['unmatched'], [])
            self.assertEqual(len(r['structure']), 1)
            self.assertIn('ellipsis', r['structure'][0]['problem'])

    def test_three_dots_that_drop_words_are_the_same_failure(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「First...second half」 — Narrator — Two parts. (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            self.assertIn('ellipsis', cq.analyze(w, p)['structure'][0]['problem'])

    def test_an_ellipsis_the_source_line_itself_holds_is_part_of_one_contiguous_span_and_passes(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「Sir……！」 — Chief — Says sir. (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            r = cq.analyze(w, p)
            self.assertEqual((r['unmatched'], r['structure']), ([], []))

    def test_a_quote_found_ignoring_whitespace_and_brackets_matches_and_a_missing_one_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(cq.norm('「a 『b』\tc」'), 'abc')
            fact = '- 「No such quote」 — Ann — Not there. (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            bad = cq.check_list(w, p)
            self.assertEqual([b['quotes'] for b in bad], [['No such quote']])

    def test_a_bullet_with_no_readable_source_file_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            (w / 'reference' / 'raw' / 'alpha' / 'log' / '1.txt').unlink()
            self.assertEqual(len(cq.check_list(w, p)), 1)

    def test_a_quote_must_be_in_every_source_the_bullet_cites(self):
        with tempfile.TemporaryDirectory() as d:
            fact = FACT1.replace('(source: %s)' % SRC1, '(source: %s; %s)' % (SRC1, SRC2))
            w, p = write_world(d, build(facts=(fact, FACT2), coverage=[(SRC1, 1), (SRC2, 2)]))
            bad = cq.check_list(w, p)
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0]['sources'], [SRC2])

    def test_a_line_with_two_unmatched_quotes_counts_as_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「none one」 and 「none two」 — x — y (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            self.assertEqual(len(cq.check_list(w, p)), 1)
            code, out = run(w, p)
            self.assertEqual(code, 1)
            self.assertIn('unmatched lines: 1', out)

    def test_the_corner_bracket_pattern_reads_one_quote_at_a_time(self):
        self.assertEqual(cq.QUOTE.findall('「あ」と「い」'), ['あ', 'い'])


class LineBoundaryTests(unittest.TestCase):
    def test_a_quote_made_of_the_end_of_one_source_line_and_the_start_of_the_next_fails(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「race!First half」 — x — y (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            self.assertEqual([b['quotes'] for b in cq.check_list(w, p)], [['race!First half']])

    def test_a_quote_inside_one_line_still_passes_and_the_two_ends_with_an_ellipsis_are_still_an_elision(self):
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「race!…First half」 — x — y (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            r = cq.analyze(w, p)
            self.assertEqual(r['unmatched'], [])
            self.assertIn('ellipsis', r['structure'][0]['problem'])


class MalformedCountTests(unittest.TestCase):
    def test_a_missing_or_non_numeric_coverage_count_is_a_structure_failure_never_zero(self):
        for bad in ('many', '', 'x3'):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as d:
                w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1), (SRC2, bad)]))
                self.assertEqual(cq.declared_coverage(p.read_text(encoding='utf-8'))[1], (SRC2, None))
                self.assertTrue(any('not a whole number' in s['problem'] and SRC2 in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_a_coverage_row_with_no_count_cell_at_all_is_a_structure_failure_and_fix_coverage_repairs_it(self):
        text = build(facts=(FACT1,), coverage=[(SRC1, 1)]) + '| %s |\n' % SRC2   # the row has no second cell
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, text)
            s = cq.Settings.load(w)
            self.assertEqual(cq.declared_coverage(text)[-1], (SRC2, None))
            self.assertTrue(any('not a whole number' in x['problem'] and SRC2 in x['problem'] for x in cq.analyze(w, p)['structure']))
            self.assertEqual(cq.fix_coverage(p, s), [(SRC2, None, 0)])     # no IndexError
            self.assertEqual(cq.analyze(w, p)['structure'], [])
            self.assertIn('| %s | 0 (no usable facts) |' % SRC2, p.read_text(encoding='utf-8'))

    def test_a_count_with_a_note_is_still_a_number(self):
        self.assertEqual(cq.parse_count('0 (no usable facts after removal)'), 0)
        self.assertEqual(cq.parse_count('12'), 12)
        self.assertIsNone(cq.parse_count('12x'))

    def test_fix_coverage_replaces_a_malformed_count_with_the_derived_one(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1), (SRC2, 'many')]))
            self.assertEqual(cq.fix_coverage(p, cq.Settings.load(w)), [(SRC2, None, 0)])
            self.assertEqual(cq.analyze(w, p)['structure'], [])


class CoverageTests(unittest.TestCase):
    def test_a_coverage_table_missing_a_batch_path_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 1)]))
            self.assertTrue(any('missing' in s['problem'] and SRC2 in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_a_coverage_table_with_a_path_outside_the_batch_is_a_structure_failure(self):
        extra = 'raw/alpha/log/3.txt'
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 1), (SRC2, 1), (extra, 0)]))
            self.assertTrue(any('not in the batch' in s['problem'] and extra in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_a_coverage_count_one_higher_than_the_rows_derive_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 2), (SRC2, 1)]))
            s = cq.analyze(w, p)['structure']
            self.assertEqual(len(s), 1)
            self.assertIn('Coverage', s[0]['problem'])
            self.assertIn(SRC1, s[0]['problem'])

    def test_a_source_with_no_rows_and_a_coverage_zero_passes(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1), (SRC2, 0)]))
            self.assertEqual(cq.analyze(w, p)['structure'], [])

    def test_a_source_with_no_rows_and_a_nonzero_count_fails(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1), (SRC2, 1)]))
            self.assertEqual(len(cq.analyze(w, p)['structure']), 1)

    def test_the_count_includes_connection_rows_and_discrepancy_rows_that_cite_the_source(self):
        conn = '| friend | A | B | 「I will win the race!」 fact | %s |' % SRC1
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(conns=[conn], disc=DISC_HEAD + [ROW_OK], coverage=[(SRC1, 3), (SRC2, 2)]))
            self.assertEqual(cq.analyze(w, p)['structure'], [])
            self.assertEqual(cq.derived_counts(p.read_text(encoding='utf-8'), cq.Settings.load(w)), {SRC1: 3, SRC2: 2})

    def test_a_bullet_citing_a_source_twice_counts_once_for_it(self):
        fact = FACT1.replace('(source: %s)' % SRC1, '(source: %s; %s)' % (SRC1, SRC1))
        self.assertEqual(cq.derived_counts(build(facts=(fact,)), cq.Settings(**SETTINGS))[SRC1], 1)

    def test_a_list_whose_name_does_not_match_the_batch_pattern_is_not_compared_with_a_batch_file(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 1), (SRC2, 1)]), name='Fact list — other 01.md')
            self.assertEqual(cq.analyze(w, p)['structure'], [])

    def test_a_batch_list_whose_batch_file_is_missing_is_a_structure_failure(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(), name='Fact list — batch 077.md')
            self.assertTrue(any('batch file reference/batches/b-077.tsv not found' in s['problem'] for s in cq.analyze(w, p)['structure']))

    def test_a_sub_batch_list_reads_its_own_batch_file(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1)]), name='Fact list — batch 001-2.md')
            (w / 'reference' / 'batches' / 'b-001-2.tsv').write_text('%s\tpage\t1\n' % SRC1, encoding='utf-8')
            self.assertEqual(cq.analyze(w, p)['structure'], [])

    def test_batch_sources_gives_the_set_and_the_problem(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            self.assertEqual(cq.batch_sources(w, p), ({SRC1, SRC2}, None))
            other = p.with_name('Fact list — batch 002.md')
            self.assertEqual(cq.batch_sources(w, other)[0], None)
            self.assertIn('not found', cq.batch_sources(w, other)[1])
            self.assertEqual(cq.batch_sources(w, p.with_name('plain.md')), (None, None))


class ShapeAndRemovalTests(unittest.TestCase):
    def test_a_list_missing_a_required_heading_or_keeping_working_notes_is_reported(self):
        text = build()
        s = cq.Settings()
        self.assertIn('missing heading: ## Coverage', cq.structure_problems(text.replace('## Coverage', '## Cov'), s))
        self.assertIn('working notes left in the list', cq.structure_problems(text + '\n## Notes by source\n', s)[-1])

    def test_removal_takes_the_lines_out_lists_them_with_the_reason_and_decrements_both_sources_of_a_row(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [ROW_SWAPPED, ROW_OK], coverage=[(SRC1, 3), (SRC2, 3)]))
            bad = cq.check_list(w, p)
            removed = cq.remove_lines(p, [b['line'] for b in bad], 'quote not found in its source', cq.Settings.load(w))
            text = p.read_text(encoding='utf-8')
            self.assertEqual(len(removed), 1)
            self.assertNotIn(ROW_SWAPPED, text)
            self.assertIn(ROW_OK, text)
            self.assertIn('| %s | 2 |' % SRC1, text)
            self.assertIn('| %s | 2 |' % SRC2, text)
            rf = p.with_name('Removed — batch 001.md')
            self.assertEqual(cq.removed_file(p), rf)
            self.assertIn('quote not found in its source', rf.read_text(encoding='utf-8'))
            self.assertEqual(cq.check_list(w, p), [])

    def test_removing_the_last_discrepancy_row_leaves_none_found_not_an_empty_table(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [ROW_SWAPPED], coverage=[(SRC1, 2), (SRC2, 2)]))
            cq.remove_lines(p, [b['line'] for b in cq.check_list(w, p)], 'r', cq.Settings.load(w))
            text = p.read_text(encoding='utf-8')
            self.assertIn('None found.', text)
            self.assertNotIn('| Fact | Side A', text)
            self.assertEqual(cq.analyze(w, p)['structure'], [])

    def test_a_count_that_reaches_zero_says_no_usable_facts(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(FACT1,), coverage=[(SRC1, 1), (SRC2, 0)]))
            cq.remove_lines(p, [p.read_text(encoding='utf-8').splitlines().index(FACT1) + 1], 'r', cq.Settings.load(w))
            cov = [l for l in p.read_text(encoding='utf-8').splitlines() if l.startswith('| ' + SRC1)][0]
            self.assertIn('no usable facts', cov)

    def test_a_reason_mapping_gives_each_line_its_own_reason(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            n1 = p.read_text(encoding='utf-8').splitlines().index(FACT1) + 1
            cq.remove_lines(p, [n1], {n1: 'because one'}, cq.Settings.load(w))
            self.assertIn('because one', p.with_name('Removed — batch 001.md').read_text(encoding='utf-8'))

    def test_a_second_removal_appends_to_the_removed_file_and_never_overwrites_it(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            s = cq.Settings.load(w)
            lines = p.read_text(encoding='utf-8').splitlines()
            cq.remove_lines(p, [lines.index(FACT1) + 1], 'first', s)
            lines = p.read_text(encoding='utf-8').splitlines()
            cq.remove_lines(p, [lines.index(FACT2) + 1], 'second', s)
            text = p.with_name('Removed — batch 001.md').read_text(encoding='utf-8')
            self.assertIn('first', text)
            self.assertIn('second', text)

    def test_fix_coverage_sets_the_counts_to_the_derived_ones_and_lists_each_correction(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 4), (SRC2, 1)]))
            fixed = cq.fix_coverage(p, cq.Settings.load(w))
            self.assertEqual(fixed, [(SRC1, 4, 1)])
            self.assertEqual(cq.analyze(w, p)['structure'], [])
            self.assertIn('Coverage count corrected', p.with_name('Removed — batch 001.md').read_text(encoding='utf-8'))

    def test_tidy_file_turns_an_empty_discrepancy_table_into_none_found(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD))
            self.assertTrue(cq.tidy_file(p))
            self.assertFalse(cq.tidy_file(p))
            self.assertIn('None found.', p.read_text(encoding='utf-8'))

    def test_the_command_line_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            self.assertEqual(run(w, p)[0], 0)
        with tempfile.TemporaryDirectory() as d:
            fact = '- 「No such quote」 — x — y (source: %s)' % SRC1
            w, p = write_world(d, build(facts=(FACT1, fact, FACT2), coverage=[(SRC1, 2), (SRC2, 1)]))
            self.assertEqual(run(w, p)[0], 1)
            self.assertEqual(run(w, p, '--remove')[0], 0)
            self.assertEqual(run(w, p)[0], 0)
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 5), (SRC2, 1)]))
            code, out = run(w, p)
            self.assertEqual(code, 3)
            self.assertIn('STRUCTURE', out)

    def test_the_lines_option_removes_the_named_lines(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            n1 = p.read_text(encoding='utf-8').splitlines().index(FACT1) + 1
            code, out = run(w, p, '--remove', '--lines', str(n1), '--reason', 'readback failed')
            self.assertEqual(code, 0)
            self.assertIn('removed:', out)
            self.assertNotIn(FACT1, p.read_text(encoding='utf-8'))

    def test_the_fix_coverage_option_prints_each_correction(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 4), (SRC2, 1)]))
            code, out = run(w, p, '--fix-coverage')
            self.assertEqual(code, 0)
            self.assertIn('corrected: %s 4 -> 1' % SRC1, out)

    def test_row_level_structure_failures_are_removed_only_with_the_row_flag(self):
        row = '| Result | I will win the race! | %s | 「Nobody beats Bo, ever.」 | %s |' % (SRC1, SRC2)
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(disc=DISC_HEAD + [row], coverage=[(SRC1, 2), (SRC2, 2)]))
            self.assertEqual(run(w, p, '--remove')[0], 3)
            self.assertIn(row, p.read_text(encoding='utf-8'))
            self.assertEqual(run(w, p, '--remove', '--remove-row-failures')[0], 0)
            self.assertNotIn(row, p.read_text(encoding='utf-8'))
            self.assertEqual(cq.analyze(w, p)['structure'], [])


class FixWaveQuoteTests(unittest.TestCase):
    """Review findings of the plugin build: input checks, write order, path containment, suffix boundary, unreadable sources."""

    def test_lines_outside_one_to_the_line_count_stop_before_any_write(self):
        for bad in ('0', '-1', '9999'):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as d:
                w, p = write_world(d, build())
                before = p.read_text(encoding='utf-8')
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    code, out = run(w, p, '--remove', '--lines', bad)
                self.assertEqual(code, 2)
                self.assertIn(bad, err.getvalue())
                self.assertEqual(p.read_text(encoding='utf-8'), before)
                self.assertFalse(cq.removed_file(p).exists())

    def test_a_failed_removed_file_append_leaves_the_list_whole(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            before = p.read_text(encoding='utf-8')
            cq.removed_file(p).mkdir()          # the Removed file cannot be opened for appending
            n1 = before.splitlines().index(FACT1) + 1
            with self.assertRaises(OSError):
                cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
            self.assertEqual(p.read_text(encoding='utf-8'), before)

    def test_a_cited_path_that_leaves_the_reference_folder_is_unreadable(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            (Path(w) / 'secret.txt').write_text('h\nAnn\tI will win the race!\n', encoding='utf-8')
            s = cq.Settings(**SETTINGS)
            self.assertIsNone(cq.source_lines(w, 'raw/../../secret.txt', {}, s))
            self.assertIsNotNone(cq.source_lines(w, 'raw/alpha/../alpha/log/1.txt', {}, s))   # inside reference/ stays readable

    def test_a_citation_ends_at_the_suffix_only_where_the_file_name_ends(self):
        s = cq.Settings(source_suffix='.txt')
        self.assertEqual(cq.cited_sources('raw/a.txt.bak raw/b.txtx raw/c.txt; raw/d.txt) raw/e.txt', s),
                         ['raw/c.txt', 'raw/d.txt', 'raw/e.txt'])

    def test_only_the_end_of_text_whitespace_or_a_closer_ends_a_citation_at_the_suffix(self):
        s = cq.Settings(source_suffix='.txt')
        for tail in ('+backup', '=old', '#fragment', '.bak', 'x', '/more', '~'):
            with self.subTest(tail=tail):
                self.assertEqual(cq.cited_sources('raw/a.txt' + tail, s), [])
        for closer in ('', ' x', '\n', ';', '|', ')', ',', ']', '」', '、', '。'):
            with self.subTest(closer=closer):
                self.assertEqual(cq.cited_sources('raw/a.txt' + closer, s), ['raw/a.txt'])

    def removal_case(self, d, old_record):
        """A world whose list holds FACT1, the line number of FACT1, the list text, and the Removed file path (written when old_record is bytes)."""
        w, p = write_world(d, build())
        before = p.read_bytes()
        rf = cq.removed_file(p)
        if old_record is not None:
            rf.write_bytes(old_record)
        n1 = before.decode('utf-8').splitlines().index(FACT1) + 1
        return w, p, rf, n1, before

    def leftovers(self, p):
        return [x.name for x in p.parent.iterdir() if x.name.endswith('.tmp')]

    def test_a_failure_while_writing_the_temporary_file_changes_neither_file(self):
        from unittest import mock
        real = Path.write_bytes

        def failing(self, *a, **k):
            if self.name.endswith('.tmp'):
                raise OSError('disk full')
            return real(self, *a, **k)
        for old in (None, b'old record\n'):
            with self.subTest(old=old), tempfile.TemporaryDirectory() as d:
                w, p, rf, n1, before = self.removal_case(d, old)
                with mock.patch.object(Path, 'write_bytes', failing), self.assertRaises(OSError):
                    cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
                self.assertEqual(p.read_bytes(), before)
                self.assertEqual(rf.read_bytes() if rf.exists() else None, old)
                self.assertEqual(self.leftovers(p), [])

    def test_a_failed_append_leaves_the_list_whole_and_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as d:
            w, p, rf, n1, before = self.removal_case(d, None)
            rf.mkdir()          # the Removed file cannot be opened for appending
            with self.assertRaises(OSError):
                cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
            self.assertEqual(p.read_bytes(), before)
            self.assertEqual(self.leftovers(p), [])

    def test_a_failed_replace_takes_this_runs_entries_back_out_of_the_removed_file(self):
        from unittest import mock
        for old in (None, b'old record\n'):
            with self.subTest(old=old), tempfile.TemporaryDirectory() as d:
                w, p, rf, n1, before = self.removal_case(d, old)
                with mock.patch.object(cq.os, 'replace', side_effect=OSError('locked')), self.assertRaises(OSError):
                    cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
                self.assertEqual(p.read_bytes(), before)
                self.assertEqual(rf.read_bytes() if rf.exists() else None, old)
                self.assertEqual(self.leftovers(p), [])

    def test_a_failed_replace_keeps_the_removed_file_when_another_writer_added_to_it(self):
        from unittest import mock
        for old in (None, b'old record\n'):
            with self.subTest(old=old), tempfile.TemporaryDirectory() as d:
                w, p, rf, n1, before = self.removal_case(d, old)

                def other_writer_then_fail(*a, **k):
                    with open(rf, 'ab') as f:
                        f.write(b'- other entry\n')
                    raise OSError('locked')
                err = io.StringIO()
                with mock.patch.object(cq.os, 'replace', side_effect=other_writer_then_fail), \
                        contextlib.redirect_stderr(err), self.assertRaises(OSError):
                    cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
                text = rf.read_bytes().decode('utf-8')
                self.assertIn('- other entry', text)
                self.assertIn('removed (r): ' + FACT1, text)
                self.assertIn('still in the list', err.getvalue())
                self.assertEqual(p.read_bytes(), before)
                self.assertEqual(self.leftovers(p), [])

    def test_a_successful_removal_leaves_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as d:
            w, p, rf, n1, before = self.removal_case(d, None)
            cq.remove_lines(p, [n1], 'r', cq.Settings.load(w))
            self.assertNotIn(FACT1, p.read_text(encoding='utf-8'))
            self.assertEqual(self.leftovers(p), [])

    def test_a_source_that_cannot_be_read_is_unreadable_not_a_crash(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            ref = Path(w) / 'reference' / 'raw'
            (ref / 'dir.txt').mkdir()
            (ref / 'bad.txt').write_bytes(bytes([0xff, 0xfe, 0x80, 0xc3, 0x28]))
            s = cq.Settings(**SETTINGS)
            self.assertIsNone(cq.source_lines(w, 'raw/dir.txt', {}, s))
            self.assertIsNone(cq.source_lines(w, 'raw/bad.txt', {}, s))

    def test_a_world_file_or_catalogue_entry_must_carry_every_key(self):
        for key, entry in (('world_files', {'name': 'x'}), ('world_files', {'name': 'x', 'sections': [], 'topics': []}),
                           ('world_catalogues', {'section': 'S'})):
            with self.subTest(key=key, entry=entry), self.assertRaises(cq.SettingsError) as c:
                cq.Settings(**{key: [entry]})
            self.assertIn(key, str(c.exception))
        cq.Settings(world_catalogues=[{'section': 'S', 'field_prefix': None}])       # null is a value


class SettingsTests(unittest.TestCase):
    def test_a_world_with_no_settings_file_gets_every_default(self):
        with tempfile.TemporaryDirectory() as d:
            s = cq.Settings.load(d)
            self.assertEqual(s.as_dict(), cq.Settings().as_dict())
            self.assertEqual((s.source_prefix, s.source_suffix, s.source_header_lines, s.source_text_after_tab, s.batch_files),
                             ('raw/', '', 0, False, None))
            self.assertEqual((s.rules_module, s.size_limit, s.character_topics, s.story_topic, s.world_topics), (None,) * 5)
            self.assertEqual(s.world_sections, ['Facts', 'Connections', 'Contradictions', 'Provenance'])
            self.assertEqual((s.world_catalogues, s.world_files, s.renderings, s.characters, s.ruling_file, s.standing_rulings),
                             ([], None, None, None, None, {}))
            self.assertEqual(s.provenance_labels, ['Extraction file', 'Batches', 'Facts', 'Sheet size'])

    def test_defaults_are_not_shared_between_instances(self):
        a, b = cq.Settings(), cq.Settings()
        a.world_sections.append('x')
        self.assertNotIn('x', b.world_sections)

    def test_every_key_of_both_tools_is_accepted_with_a_value_of_its_type(self):
        data = {
            'source_prefix': 'src/', 'rules_module': 'tools/rules.py', 'source_suffix': '.log', 'source_header_lines': 2,
            'source_text_after_tab': True, 'batch_files': {'list_name': r'b(\d+)', 'path': 'x/{batch}.tsv'},
            'size_limit': 1000, 'character_topics': ['A', 'B'], 'story_topic': 'Plot', 'world_topics': ['W'],
            'world_sections': ['Facts'], 'world_catalogues': [{'section': 'Places', 'field_prefix': 'place.'}, {'section': 'Rest', 'field_prefix': None}],
            'world_files': [{'name': 'world 1.md', 'sections': ['Facts'], 'topics': ['W'], 'description': 'first'}],
            'provenance_labels': ['Extraction file'],
            'renderings': {'generic_phrases': ['a thing'], 'name_field_pattern': r'^name\.', 'foreign_name_field_pattern': None},
            'characters': ['Ann'], 'ruling_file': 'rulings.md', 'standing_rulings': {'3': 'Words of the ruling.'}}
        s = cq.Settings(**data)
        for k, v in data.items():
            self.assertEqual(getattr(s, k), v, k)

    def test_a_key_the_tools_do_not_know_is_a_settings_error_naming_it(self):
        with self.assertRaises(cq.SettingsError) as c:
            cq.Settings(source_prefx='raw/')
        self.assertIn('source_prefx', str(c.exception))

    def test_a_value_of_the_wrong_type_is_a_settings_error_naming_the_key(self):
        wrong = {'source_prefix': 3, 'source_suffix': None, 'source_header_lines': -1, 'source_text_after_tab': 'yes',
                 'batch_files': {'list_name': 'x(', 'path': 'p'},
                 'size_limit': 'big', 'character_topics': 'A', 'world_sections': [1], 'world_catalogues': {'section': 'x'},
                 'world_files': [{'sections': []}], 'renderings': {'generic_phrases': 'a'}, 'characters': [1],
                 'standing_rulings': {'three': 'x'}, 'rules_module': 4}
        for k, v in wrong.items():
            with self.subTest(key=k), self.assertRaises(cq.SettingsError) as c:
                cq.Settings(**{k: v})
            self.assertIn(k, str(c.exception))
        with self.assertRaises(cq.SettingsError):
            cq.Settings(source_header_lines=True)    # a truth value is not a number

    def test_batch_files_pattern_must_have_exactly_one_group(self):
        with self.assertRaises(cq.SettingsError) as c:
            cq.Settings(batch_files={'list_name': r'b\d+', 'path': 'p'})
        self.assertIn('batch_files', str(c.exception))

    def test_an_unreadable_settings_file_is_a_settings_error(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'reference').mkdir()
            (Path(d) / 'reference' / 'source-checks.json').write_text('{not json', encoding='utf-8')
            with self.assertRaises(cq.SettingsError):
                cq.Settings.load(d)
            (Path(d) / 'reference' / 'source-checks.json').write_text('[1]', encoding='utf-8')
            with self.assertRaises(cq.SettingsError):
                cq.Settings.load(d)
            with self.assertRaises(cq.SettingsError):
                cq.Settings.load(d, path=Path(d) / 'missing.json')

    def test_a_settings_file_with_a_byte_order_mark_is_read(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 's.json'
            f.write_bytes(b'\xef\xbb\xbf' + json.dumps({'source_header_lines': 3}).encode('utf-8'))
            self.assertEqual(cq.Settings.load(d, path=f).source_header_lines, 3)

    def test_the_settings_option_names_a_file_and_wins_over_the_world_file(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as e:
            w, p = write_world(d, build())
            other = Path(e) / 'other.json'
            other.write_text(json.dumps({'source_header_lines': 0, 'source_text_after_tab': True}), encoding='utf-8')
            # without a header line, the first source line (the URL) is text; the facts still match, the batch file is not read
            r = cq.analyze(w, p, cq.Settings.load(w, path=other))
            self.assertEqual(r['unmatched'], [])
            self.assertEqual(r['structure'], [])

    def test_a_source_prefix_and_suffix_decide_what_is_a_cited_source(self):
        s = cq.Settings(source_prefix='src/', source_suffix='.log')
        self.assertEqual(cq.cited_sources('see src/a/b.log; src/c.log) and raw/x.txt and src/d.txt', s), ['src/a/b.log', 'src/c.log'])
        any_end = cq.Settings()
        self.assertEqual(cq.cited_sources('raw/x.txt raw/y.html', any_end), ['raw/x.txt', 'raw/y.html'])

    def test_header_lines_and_text_after_tab_decide_what_a_source_line_is(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(), settings=None)
            cache = {}
            plain = cq.source_lines(w, SRC1, cache, cq.Settings())
            self.assertEqual(plain[0], cq.norm('https://example.invalid/1'))
            self.assertEqual(plain[1], cq.norm('Ann\tI will win  the race!'))
            shaped = cq.source_lines(w, SRC1, {}, cq.Settings(**SETTINGS))
            self.assertEqual(shaped, [cq.norm(r[1]) for r in ROWS1])
            self.assertIsNone(cq.source_lines(w, 'raw/none.txt', {}, cq.Settings()))

    def test_text_after_tab_stops_a_quote_from_running_across_the_speaker_and_the_text(self):
        fact = '- 「AnnI will win the race!」 — x — y (source: %s)' % SRC1
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(fact,), coverage=[(SRC1, 1), (SRC2, 0)]))
            self.assertEqual(len(cq.check_list(w, p)), 1)
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(facts=(fact,), coverage=[(SRC1, 1), (SRC2, 0)]), settings={})
            self.assertEqual(cq.check_list(w, p), [])

    def test_with_no_batch_files_setting_the_coverage_table_is_checked_against_the_rows_only(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build(coverage=[(SRC1, 1)]), settings={'source_header_lines': 1, 'source_text_after_tab': True})
            self.assertEqual(cq.analyze(w, p)['structure'], [])
            self.assertEqual(cq.batch_sources(w, p), (None, None))

    def test_the_settings_option_of_the_command_line_and_the_two_error_paths(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = write_world(d, build())
            self.assertEqual(run(w, p, '--settings', str(w / 'reference' / 'source-checks.json'))[0], 0)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(run(w, p, '--settings', str(w / 'nothing.json'))[0], 2)
            self.assertIn('settings file not found', err.getvalue())
            (w / 'reference' / 'source-checks.json').write_text(json.dumps({'nonsense_key': 1}), encoding='utf-8')
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(run(w, p)[0], 2)
            self.assertIn('nonsense_key', err.getvalue())


class BareWorldCommandTests(unittest.TestCase):
    """The command run on an invented world with no settings file and no script of the world's own."""

    def command(self, w, p):
        env = dict(os.environ, PYTHONUTF8='1')
        return subprocess.run([sys.executable, '-X', 'utf8', str(SCRIPT), str(p), '--world-root', str(w)],
                              capture_output=True, text=True, encoding='utf-8', env=env, cwd=str(w))

    def bare_world(self, d, list_text):
        w = Path(d)
        (w / 'reference' / 'raw').mkdir(parents=True)
        (w / 'reference' / 'raw' / 'note.txt').write_text('The gate opens at dawn.\nThe bell rings twice.\n', encoding='utf-8')
        p = w / 'reference' / 'Fact list — one.md'
        p.write_text(list_text, encoding='utf-8')
        return w, p

    def list_with(self, quote):
        return ('## Characters\n\n- 「%s」 — gatekeeper — note (source: raw/note.txt)\n\n'
                '## Connections\n\n| Kind | From | To | Fact | Source |\n|---|---|---|---|---|\n\n'
                '## Within-batch discrepancies\n\nNone found.\n\n'
                '## Coverage\n\n| Source | Facts recorded |\n|---|---|\n| raw/note.txt | 1 |\n') % quote

    def test_a_correct_list_exits_0_and_a_wrong_quote_exits_1(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = self.bare_world(d, self.list_with('The gate opens at dawn.'))
            self.assertFalse((w / 'reference' / 'source-checks.json').exists())
            r = self.command(w, p)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, 'unmatched lines: 0'), r.stderr)
        with tempfile.TemporaryDirectory() as d:
            w, p = self.bare_world(d, self.list_with('The gate opens at noon.'))
            r = self.command(w, p)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn('Fact list — one.md:', r.stdout)
            self.assertIn('unmatched lines: 1', r.stdout)

    def test_a_list_not_in_the_required_shape_exits_3_and_a_bad_settings_file_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            w, p = self.bare_world(d, '## Characters\n')
            self.assertEqual(self.command(w, p).returncode, 3)
            (w / 'reference' / 'source-checks.json').write_text('{"bogus": 1}', encoding='utf-8')
            r = self.command(w, p)
            self.assertEqual(r.returncode, 2)
            self.assertIn('bogus', r.stderr)


if __name__ == '__main__':
    unittest.main()
