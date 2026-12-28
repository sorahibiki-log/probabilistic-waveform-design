"""Unit tests for Personal-G2 owner feedback persistence and weight aggregation."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vecname.feedback import append_feedback, load_owner_weights


class TestFeedback(unittest.TestCase):
    def test_append_and_aggregate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "fb.jsonl"
            append_feedback(fp, "S01", "かわいい", "朝の柔らかな斜光", "amplified", "自然だった")
            append_feedback(fp, "S02", "かわいい", "朝の柔らかな斜光", "neutral")
            append_feedback(fp, "S01", "かっこいい", "派手なパーティーハット", "attenuated", "浮いた")

            all_w = load_owner_weights(fp)
            self.assertAlmostEqual(all_w["朝の柔らかな斜光"], 0.5, places=4)
            self.assertAlmostEqual(all_w["派手なパーティーハット"], -1.0, places=4)

            cute_w = load_owner_weights(fp, target_emotion="かわいい")
            self.assertIn("朝の柔らかな斜光", cute_w)
            self.assertNotIn("派手なパーティーハット", cute_w)


if __name__ == "__main__":
    unittest.main()
