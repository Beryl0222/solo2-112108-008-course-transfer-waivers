"""决定只追加、复评撤销与跨校查阅测试。"""
import json
import tempfile
import unittest
from pathlib import Path

from transfer.case import CaseService
from transfer.decisions import DecisionService
from transfer.store import append_record, read_collection
from tests.helpers import build_workspace


def _remove_works(data_dir: Path, work_ids: set[str]) -> None:
    path = data_dir / "work.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    kept = [row for row in rows if row["id"] not in work_ids]
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in kept) + "\n",
        encoding="utf-8")


class AppendOnlyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = build_workspace(Path(self._tmp.name))
        self.service = CaseService(self.ws)

    def tearDown(self):
        self._tmp.cleanup()

    def test_accept_appends_receipts_without_touching_existing(self):
        before = len(self.ws.exchanges())
        _, feasible = self.service.plans("X1")
        equivalences, _ = self.service.evaluate("X1")
        project_map = self.service._threads()["X1"]
        DecisionService(self.ws).accept_plan(
            "X1", 2025, feasible[0], equivalences, project_map,
            created_at="2026-11-26T12:00:00+08:00")
        after = self.ws.exchanges()
        self.assertGreater(len(after), before)
        # 原始回单 R011-R014 原样保留
        receipts = {row["receipt"] for row in after}
        for old in ("R011", "R012", "R013", "R014"):
            self.assertIn(old, receipts)
        # 重复回单号被拒绝
        with self.assertRaises(ValueError):
            self.ws.append_exchange(after[0])

    def test_credit_receipt_only_cites_selected_project_works(self):
        _, feasible = self.service.plans("X1")
        plan = next(p for p in feasible
                    if p.options["B10"].mode == "credit")
        equivalences, _ = self.service.evaluate("X1")
        project_map = self.service._threads()["X1"]
        written = DecisionService(self.ws).accept_plan(
            "X1", 2025, plan, equivalences, project_map,
            created_at="2026-11-26T12:00:00+08:00")
        b10 = next(row for row in written if row["course"] == "B10")
        self.assertEqual(b10["attest"], "credit")
        # 只能引用 P2 内的证据，不能混入 P5 的 w7
        self.assertEqual(b10["record_ids"], ["w2"])
        self.assertNotIn("w7", b10["record_ids"])


class ReevaluationTests(unittest.TestCase):
    def test_correction_revokes_credit_but_keeps_original_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = build_workspace(Path(tmp))
            service = CaseService(ws)
            # 构造补正前资料：去掉 w6/w7，此时 w3 支撑 B11 抵扣
            _remove_works(ws.data_dir, {"w6", "w7"})
            before_eq, _ = service.evaluate("X1")
            self.assertEqual(before_eq["B11"].verdict, "eligible")
            snapshot = {c: e.to_dict() for c, e in before_eq.items()}
            _, feasible = service.plans("X1")
            # 选 B11 抵扣的方案
            plan = next(p for p in feasible
                        if p.options["B11"].mode == "credit")
            project_map = service._threads()["X1"]
            DecisionService(ws).accept_plan(
                "X1", 2025, plan, before_eq, project_map,
                created_at="2026-11-20T10:00:00+08:00")
            credit_receipt = next(
                row for row in ws.exchanges()
                if row["student"] == "X1" and row["course"] == "B11"
                and row["attest"] == "credit")

            # 教师补交补正与新练习页
            service.add_work("X1", "A03", 2025, "P2", "教师朱",
                             "补正 w3，复量者为组员，独立写条件的才是钟译。",
                             at="2026-11-25")
            service.add_work("X1", "A03", 2025, "P5", "教师朱",
                             "补交另一张练习页，学生自己复量三处并解释了视差。",
                             at="2026-11-26")
            after_eq, _ = service.evaluate("X1")
            self.assertEqual(after_eq["B11"].verdict, "partial")

            current, feasible_after = service.plans("X1")
            from transfer.equivalence import CourseEquivalence, ItemMatch
            before_obj = {
                course: CourseEquivalence(
                    student="X1", course=course,
                    academic_year=body["academic_year"], verdict=body["verdict"],
                    items=[ItemMatch(**item) for item in body["items"]],
                    projects_used=body["projects_used"],
                    blocked_projects=body["blocked_projects"],
                    disputed_pairs=body.get("disputed_pairs", []))
                for course, body in snapshot.items()
            }
            report = DecisionService(ws).reevaluate(
                "X1", 2025, before_obj, after_eq, current, feasible_after,
                created_at="2026-11-26T15:00:00+08:00")

            impacted = [e["course"] for e in report["impacted_credits"]]
            self.assertIn("B11", impacted)
            self.assertNotIn("B10", impacted)
            # 原 credit 回单保留，新增 revoked 回单并建立 supersedes
            receipts = ws.exchanges()
            self.assertIn(credit_receipt["receipt"],
                          {row["receipt"] for row in receipts})
            revoked = [row for row in receipts if row["attest"] == "revoked"]
            self.assertEqual(len(revoked), 1)
            decisions = {d["receipt"]: d for d in ws.decisions()}
            self.assertEqual(decisions[revoked[0]["receipt"]]["supersedes"],
                             [credit_receipt["receipt"]])
            # 已选班段的影响被说明
            impact_notes = {e["course"]: e["enrolled_state"]
                            for e in report["enrollment_impact"]}
            self.assertIn("B12", impact_notes)

    def test_transcript_combines_receipts_basis_and_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = build_workspace(Path(tmp))
            service = CaseService(ws)
            transcript = service.student_transcript("X1")
            receipts = {row["receipt"] for row in transcript["receipts"]}
            self.assertEqual(receipts, {"R011", "R012", "R013"})
            self.assertIn("B11", transcript["outstanding_skills"])
            projects = {r["project"] for r in transcript["reused_project_reports"]}
            self.assertIn("P2", projects)


if __name__ == "__main__":
    unittest.main()
