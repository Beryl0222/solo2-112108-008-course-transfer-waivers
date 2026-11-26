"""命令行端到端测试：从解析、规划、接受到复评、查阅的完整链路。"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from transfer.cli import main
from tests.helpers import build_workspace


class CliFlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = build_workspace(Path(self._tmp.name))
        self.data = str(self.ws.data_dir)
        self.work = str(self.ws.work_dir)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, *argv: str):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--data", self.data, "--work", self.work, *argv])
        self.assertEqual(code, 0, buffer.getvalue())
        return json.loads(buffer.getvalue())

    def test_equivalence_plans_accept_transcript_chain(self):
        eq = self._run("equivalence", "X1")
        self.assertEqual(eq["equivalences"]["B10"]["verdict"], "eligible")
        self.assertTrue(eq["reused_project_reports"])

        plans = self._run("plans", "X1")
        self.assertTrue(plans["current"]["feasible"])
        self.assertTrue(plans["feasible_plans"])

        accepted = self._run("accept", "X1", "--plan", "0",
                             "--at", "2026-11-26T12:00:00+08:00")
        new_receipts = {r["receipt"] for r in accepted["receipts"]}
        self.assertTrue(new_receipts)

        transcript = self._run("transcript", "X1")
        receipt_ids = {r["receipt"] for r in transcript["receipts"]}
        self.assertTrue(new_receipts.issubset(receipt_ids))
        # 旁注随回单一并可被另一校查阅
        for receipt in accepted["receipts"]:
            row = next(r for r in transcript["receipts"]
                       if r["receipt"] == receipt["receipt"])
            self.assertIsNotNone(row["decision"])

    def test_add_work_then_reevaluation_revokes_credit(self):
        # 先去掉 w6/w7 构造补正前状态
        work_path = self.ws.data_dir / "work.jsonl"
        rows = [json.loads(line) for line in
                work_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        work_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows
                      if r["id"] not in {"w6", "w7"}) + "\n",
            encoding="utf-8")

        before_path = str(Path(self._tmp.name) / "before.json")
        self._run("snapshot", "X1", "--out", before_path)
        plans = self._run("plans", "X1")
        b11_credit_index = next(
            i for i, p in enumerate(plans["feasible_plans"])
            if p["options"]["B11"]["mode"] == "credit")
        self._run("accept", "X1", "--plan", str(b11_credit_index),
                  "--at", "2026-11-20T10:00:00+08:00")

        self._run("add-work", "X1", "--course", "A03", "--course-year", "2025",
                  "--project", "P2", "--author", "教师朱",
                  "--comment", "补正 w3，复量者为组员，独立写条件的才是钟译。",
                  "--at", "2026-11-25")
        self._run("add-work", "X1", "--course", "A03", "--course-year", "2025",
                  "--project", "P5", "--author", "教师朱",
                  "--comment", "补交另一张练习页，学生自己复量三处并解释了视差。",
                  "--at", "2026-11-26")
        report = self._run("reevaluate", "X1", "--before", before_path,
                           "--at", "2026-11-26T15:00:00+08:00")
        impacted = [e["course"] for e in report["impacted_credits"]]
        self.assertIn("B11", impacted)
        self.assertTrue(report["revoked_receipts"])
        # 原回单仍在，撤销是新增回单
        receipts = self.ws.exchanges()
        self.assertIn("revoked", {r["attest"] for r in receipts})
        credit_rows = [r for r in receipts if r["attest"] == "credit"
                       and r["course"] == "B11"]
        self.assertTrue(credit_rows)

    def test_invalid_review_reference_rejected(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main([
                "--data", self.data, "--work", self.work,
                "review", "X1", "--target-course", "B11",
                "--work-id", "w999", "--skill", "MEASURE",
                "--decision", "recognize", "--teacher", "教师朱",
            ])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
