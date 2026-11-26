"""技能级等效判定、跨课拼合与互斥隔离测试。"""
import unittest

from transfer.case import CaseService
from tests.helpers import build_workspace
import tempfile
from pathlib import Path


class EquivalenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = build_workspace(Path(self._tmp.name))
        self.service = CaseService(self.ws)

    def tearDown(self):
        self._tmp.cleanup()

    def test_x1_b10_credited_from_different_course_materials(self):
        # 同名图形表达 2024 口径只观察临摹；B10 依据来自 A02 的 w2，而非课名
        equivalences, _ = self.service.evaluate("X1")
        b10 = equivalences["B10"]
        self.assertEqual(b10.verdict, "eligible")
        self.assertEqual(b10.projects_used, ["P2"])
        self.assertEqual(
            sorted({w for item in b10.items for w in item.evidence_work_ids}),
            ["w2"])

    def test_x1_b11_partial_after_correction(self):
        # w6 补正后复测撤回；w7 无测量条件，B11 只能 partial
        equivalences, _ = self.service.evaluate("X1")
        b11 = equivalences["B11"]
        self.assertEqual(b11.verdict, "partial")
        measure = next(i for i in b11.items if i.skill == "MEASURE")
        self.assertEqual(measure.status, "missing")
        self.assertTrue(any("未记录测量条件" in r for r in measure.reasons))

    def test_same_project_cannot_cover_two_exclusive_courses(self):
        # 强制把 P2 同时用于 B10、B11：互斥规则下 B11 不能拿 P2 证据
        result = self.service.evaluate_with_exclusive(
            "X1", {"B10": "P2", "B11": "P2"})
        b11 = result["B11"]
        self.assertNotEqual(b11.verdict, "eligible")
        self.assertIn("P2", b11.blocked_projects)
        # B10 自身使用 P2 不受影响
        self.assertEqual(result["B10"].verdict, "eligible")

    def test_x2_b10_partial_discussion_not_independent(self):
        # 口头讨论比例只算参与，不能满足 B10 的口头解释要求
        equivalences, _ = self.service.evaluate("X2")
        b10 = equivalences["B10"]
        self.assertEqual(b10.verdict, "partial")
        explain = next(i for i in b10.items if i.skill == "EXPLAIN_LINE")
        self.assertEqual(explain.status, "missing")

    def test_x2_b11_none_when_only_observation(self):
        equivalences, _ = self.service.evaluate("X2")
        self.assertEqual(equivalences["B11"].verdict, "none")


if __name__ == "__main__":
    unittest.main()
