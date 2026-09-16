from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import Database
from notifications import decide_reminder


class FilterManagerDomainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp.name)
        self.db = Database(
            tmp_path / "filter_manager.db",
            PROJECT_ROOT / "data" / "seed_history.json",
        )
        self.db.initialize()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_seed_contains_19_historical_records(self) -> None:
        rows = self.db.history_rows()
        self.assertEqual(len(rows), 19)
        self.assertEqual(rows[0]["replaced_on"], date(2026, 8, 30))

    def test_dashboard_state_on_2026_08_30(self) -> None:
        states = {state.code: state for state in self.db.dashboard_states(date(2026, 8, 30))}

        self.assertEqual(states["F1"].next_due_on, date(2026, 11, 28))
        self.assertEqual(states["F1"].days_remaining, 90)
        self.assertEqual(states["F1"].status, "normal")

        self.assertEqual(states["F2"].next_due_on, date(2027, 2, 26))
        self.assertEqual(states["F2"].days_remaining, 180)
        self.assertEqual(states["F2"].status, "normal")

        self.assertEqual(states["F3"].next_due_on, date(2026, 2, 28))
        self.assertEqual(states["F3"].days_remaining, -183)
        self.assertEqual(states["F3"].status, "overdue")

    def test_latest_f1_cycle_difference_is_11_days(self) -> None:
        f1_latest = next(
            row
            for row in self.db.history_rows()
            if row["code"] == "F1" and row["replaced_on"] == date(2026, 8, 30)
        )
        self.assertEqual(f1_latest["actual_days"], 101)
        self.assertEqual(f1_latest["cycle_diff"], 11)
        self.assertEqual(f1_latest["recommendation_diff"], 11)

    def test_overdue_reminder_is_generated(self) -> None:
        f3 = next(
            state for state in self.db.dashboard_states(date(2026, 8, 30)) if state.code == "F3"
        )
        decision = decide_reminder(f3)
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertTrue(decision.kind.startswith("overdue-week-"))
        self.assertIn("183 天", decision.body)

    def test_new_replacement_recalculates_next_due_date(self) -> None:
        f3 = self.db.get_filter_by_code("F3")
        assert f3 is not None
        self.db.add_replacement(
            filter_id=int(f3["id"]),
            replaced_on=date(2026, 8, 30),
            recommended_on=date(2026, 2, 28),
            notes="測試更換",
        )
        states = {state.code: state for state in self.db.dashboard_states(date(2026, 8, 30))}
        self.assertEqual(states["F3"].next_due_on, date(2027, 8, 30))
        self.assertEqual(states["F3"].days_remaining, 365)
        self.assertEqual(states["F3"].status, "normal")


if __name__ == "__main__":
    unittest.main()
