"""证据线索、补正链、同项目重报与教师确认测试。"""
import tempfile
import unittest
from pathlib import Path

from transfer.evidence import (
    apply_reviews, build_threads, reused_reports, REVIEW_RECOGNIZE,
)
from transfer.parser import parse_work_rows
from transfer.store import append_record, read_collection
from tests.helpers import DATA_DIR, build_workspace


class ThreadTests(unittest.TestCase):
    def setUp(self):
        self.rows = read_collection(DATA_DIR, "work")
        self.threads = build_threads(parse_work_rows(self.rows), self.rows)

    def test_same_project_merged_into_one_thread(self):
        x1 = self.threads["X1"]
        self.assertIn("P2", x1)
        self.assertEqual(set(x1["P2"].work_ids), {"w2", "w3", "w6"})
        self.assertTrue(x1["P2"].reused)

    def test_reused_report_lists_cross_course_use(self):
        reused = [r for r in reused_reports(self.threads) if r["student"] == "X1"]
        self.assertEqual(len(reused), 1)
        self.assertEqual(reused[0]["project"], "P2")
        self.assertEqual(set(reused[0]["course_uses"]),
                         {"A02@2025", "A03@2025"})

    def test_amendment_retracts_old_measure_but_keeps_condition(self):
        p2 = self.threads["X1"]["P2"]
        measure = [c for c in p2.claims if c.skill == "MEASURE"]
        # w3 的复测被 w6 撤回；w6 自身说复量者是组员，不是学生独立成果
        w3_measure = [c for c in measure if c.source_work_id == "w3"]
        self.assertTrue(all(c.retracted and c.retracted_by == "w6"
                            for c in w3_measure))
        solo = p2.solo_skills()
        self.assertNotIn("MEASURE", solo)
        # 条件写作仍然成立
        self.assertIn("CONDITION", solo)

    def test_supplement_project_is_independent_thread(self):
        x1 = self.threads["X1"]
        self.assertIn("P5", x1)
        self.assertEqual(x1["P5"].work_ids, ["w7"])
        self.assertFalse(x1["P5"].reused)

    def test_condition_record_feeds_action_claim_in_same_project(self):
        # 同项目独立写的条件，让动作证据满足“记录测量条件”
        p2 = self.threads["X1"]["P2"]
        error = [c for c in p2.claims
                 if c.skill == "ERROR_EXPLAIN" and c.source_work_id == "w3"]
        self.assertTrue(error and all(c.has_condition for c in error))


class ReviewTests(unittest.TestCase):
    def test_recognized_dispute_becomes_solo_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = build_workspace(Path(tmp))
            append_record(ws.data_dir, "work", {
                "id": "w100", "student": "X9", "course": "A03",
                "course_year": 2025, "project": "P9", "author": "教师甄",
                "at": "2026-11-26",
                "comment": "复测了三个位置，解释了误差原因并记录复测条件。",
            })
            rows = read_collection(ws.data_dir, "work")
            threads = build_threads(parse_work_rows(rows), rows)
            before = threads["X9"]["P9"]
            self.assertTrue(before.disputed_claims())
            reviews = [
                {"review_id": f"RV{i}", "student": "X9",
                 "target_course": "B11", "work_id": "w100", "skill": skill,
                 "decision": REVIEW_RECOGNIZE, "note": "原件签字",
                 "teacher": "教师甄", "at": "2026-11-26T16:00:00+08:00"}
                for i, skill in enumerate(
                    ("MEASURE", "ERROR_EXPLAIN", "CONDITION"), start=1)
            ]
            apply_reviews(threads, reviews)
            after = threads["X9"]["P9"]
            self.assertEqual([], after.disputed_claims())
            solo = after.solo_skills()
            self.assertEqual(set(solo),
                             {"MEASURE", "ERROR_EXPLAIN", "CONDITION"})
            self.assertTrue(solo["MEASURE"].has_condition)


if __name__ == "__main__":
    unittest.main()
