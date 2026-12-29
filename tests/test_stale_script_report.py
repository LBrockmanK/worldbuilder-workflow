"""Seam: the packaging gate after the world file changed. A passing script report belongs to the bytes it read: a later
change that fails a check must stop the gate, and a change every check accepts gets a report of its own. A stand-in
that returns the newest report whenever one exists must fail the first case."""
import json, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import fixture
from fixture import SEGMENTS, clean_world_json

import audit_world

CONFIG = {"segments": SEGMENTS}


def at(second):
    return datetime(2026, 10, 21, 12, 0, second, tzinfo=timezone.utc)


def as_bytes(world):
    return json.dumps(world, indent=1).encode("utf-8")


class StaleScriptReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name) / "g"
        self.game.mkdir()
        self.passing = audit_world.require_script_audit(self.game, as_bytes(clean_world_json()), CONFIG, now=at(1))
        self.passing_bytes = self.passing.read_bytes()

    def check_a_failing_change_stops_the_gate(self):
        world = clean_world_json()
        del world["characters"][0]["color"]
        with self.assertRaises(SystemExit) as cm:
            audit_world.require_script_audit(self.game, as_bytes(world), CONFIG, now=at(2))
        self.assertIn("the script audit failed", str(cm.exception))
        self.assertEqual(self.passing.read_bytes(), self.passing_bytes)

    def test_a_failing_change_stops_the_gate_and_keeps_the_earlier_report(self):
        self.check_a_failing_change_stops_the_gate()

    def test_an_accepted_change_gets_a_new_report_with_the_new_digest(self):
        world = clean_world_json()
        world["eventCalendarSummary"] = "A market opens on day four."
        data = as_bytes(world)
        report = audit_world.require_script_audit(self.game, data, CONFIG, now=at(2))
        self.assertNotEqual(report, self.passing)
        self.assertEqual(report.read_text(encoding="utf-8").splitlines()[0],
                         "world-file-sha256: " + audit_world.sha256(data))
        self.assertEqual(self.passing.read_bytes(), self.passing_bytes)

    def test_a_gate_that_reuses_any_report_fails_the_check(self):
        def reuses_any(game_dir, world_bytes, config, **kw):
            return sorted((game_dir / "audit").glob("*-script.txt"))[-1]

        with mock.patch.object(audit_world, "require_script_audit", reuses_any):
            with self.assertRaises(AssertionError):
                self.check_a_failing_change_stops_the_gate()


if __name__ == "__main__":
    unittest.main()
