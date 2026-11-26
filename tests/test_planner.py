"""补修规划：互斥、先修时序、同期冲突、保班测试。"""
import tempfile
import unittest
from pathlib import Path

from transfer.case import CaseService
from transfer.planner import CREDIT, SECTION, sections_conflict, term_index
from tests.helpers import build_workspace


class SectionRuleTests(unittest.TestCase):
    def test_term_ordering(self):
        self.assertLess(term_index("2026秋"), term_index("2027春"))
        self.assertGreater(term_index("2027春"), term_index("2026秋"))

    def test_same_slot_overlapping_weeks_conflicts(self):
        s10 = {"id": "S10", "course": "B10", "term": "2026秋",
               "weeks": [10, 13], "slot": "周二第3节"}
        s11 = {"id": "S11", "course": "B11", "term": "2026秋",
               "weeks": [10, 13], "slot": "周二第3节"}
        s12 = {"id": "S12", "course": "B12", "term": "2026秋",
               "weeks": [14, 18], "slot": "周四第6节"}
        self.assertTrue(sections_conflict(s10, s11))
        self.assertFalse(sections_conflict(s10, s12))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = build_workspace(Path(self._tmp.name))
        self.service = CaseService(self.ws)

    def tearDown(self):
        self._tmp.cleanup()

    def test_x1_current_plan_feasible_and_preserved(self):
        current, feasible = self.service.plans("X1")
        self.assertTrue(current.feasible)
        # 现状：B10 抵扣、B11 在 S11、B12 预选 S12
        self.assertEqual(current.options["B10"].mode, CREDIT)
        self.assertEqual(current.options["B11"].section, "S11")
        self.assertEqual(current.options["B12"].section, "S12")
        preserving = [p for p in feasible if p.preserves_enrollment]
        self.assertTrue(preserving)

    def test_no_plan_double_credits_exclusive_courses_with_one_project(self):
        _, feasible = self.service.plans("X1")
        for plan in feasible:
            credits = {c: o for c, o in plan.options.items() if o.mode == CREDIT}
            if "B10" in credits and "B11" in credits:
                self.assertNotEqual(
                    set(credits["B10"].projects),
                    set(credits["B11"].projects))

    def test_b12_requires_b10_b11_before_opening(self):
        _, feasible = self.service.plans("X1")
        self.assertTrue(feasible)
        for plan in feasible:
            b12 = plan.options["B12"]
            if b12.section == "S12":
                # S12 在第14周；先修必须在其之前完成或已抵扣
                for prereq in ("B10", "B11"):
                    opt = plan.options[prereq]
                    self.assertTrue(
                        opt.mode == CREDIT or opt.section in ("S10", "S11", "S14"))

    def test_conflicting_sections_never_together(self):
        _, feasible = self.service.plans("X2")
        for plan in feasible:
            sections = [o.section for o in plan.options.values()
                        if o.mode == SECTION]
            self.assertFalse({"S10", "S11"}.issubset(set(sections)))
            self.assertFalse({"S14", "S12"}.issubset(set(sections)))


if __name__ == "__main__":
    unittest.main()
