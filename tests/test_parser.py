"""评语文义解析的单元测试：执行主体、独立程度、条件、修正语。"""
import unittest

from transfer.parser import extract_aliases, parse_comment, parse_outcomes, parse_work_rows
from transfer.store import read_collection
from tests.helpers import build_workspace, DATA_DIR


class AliasTests(unittest.TestCase):
    def test_extracts_person_names_not_verb_phrases(self):
        comments = [
            "钟译独立出图并讲解了长边比例。",
            "小钟据图临摹。",
            "记录复测条件，复量了三处。",
        ]
        aliases = extract_aliases(comments)
        self.assertIn("钟译", aliases)
        self.assertIn("小钟", aliases)
        for noise in ("记录", "复量", "独立", "复测", "临摹"):
            self.assertNotIn(noise, aliases)


class CommentParseTests(unittest.TestCase):
    def setUp(self):
        self.rows = read_collection(DATA_DIR, "work")
        self.parsed = parse_work_rows(self.rows)

    def test_guided_copying_is_not_independent_drawing(self):
        # w1：老师画好比例后临摹，制图只能算 assisted，不构成独立制图
        claims = self.parsed["w1"].claims
        drawing = [c for c in claims if c.skill == "SCALE_DRAWING"]
        self.assertTrue(drawing)
        self.assertTrue(all(c.level != "solo" for c in drawing))

    def test_group_work_attributed_to_group_not_student(self):
        # w2：误差页由组员整理
        group = [c for c in self.parsed["w2"].claims if c.actor == "group"]
        self.assertTrue(group)
        self.assertTrue(all(c.skill == "GROUP_BOOK" for c in group))

    def test_amendment_retraction_marks_actor_change(self):
        # w6 补正 w3：复量者实际是组员
        measure = [c for c in self.parsed["w6"].claims if c.skill == "MEASURE"]
        self.assertEqual(len(measure), 1)
        self.assertEqual(measure[0].actor, "other")
        self.assertTrue(self.parsed["w6"].amendment)
        self.assertEqual(self.parsed["w6"].amends_work_id, "w3")

    def test_supplement_is_separate_project(self):
        self.assertTrue(self.parsed["w7"].supplement)
        solo = {(c.skill) for c in self.parsed["w7"].solo_claims()}
        self.assertEqual(solo, {"MEASURE", "ERROR_EXPLAIN"})
        # 补交练习页没有测量条件
        self.assertFalse(any(c.has_condition for c in self.parsed["w7"].claims))

    def test_observation_is_participation_only(self):
        # w5：观察同组成员解释误差，只算参与
        explained = [c for c in self.parsed["w5"].claims
                     if c.skill == "ERROR_EXPLAIN"]
        self.assertTrue(explained)
        self.assertTrue(all(c.level == "participated" for c in explained))

    def test_negation_marks_missing_condition(self):
        measure = [c for c in self.parsed["w5"].claims if c.skill == "MEASURE"]
        self.assertTrue(any(c.polarity == "negative" for c in measure))

    def test_clause_without_actor_becomes_dispute(self):
        record = {
            "id": "wX", "student": "X9", "course": "A03", "course_year": 2025,
            "project": "P9", "author": "教师", "at": "2026-11-26",
            "comment": "复测了三个位置，解释了误差原因并记录复测条件。",
        }
        parsed = parse_comment(record, [])
        self.assertTrue(parsed.claims)
        self.assertTrue(all(c.dispute for c in parsed.claims))


class OutcomeRewriteTests(unittest.TestCase):
    def test_outcomes_split_into_dedup_skill_items(self):
        course = {
            "id": "B11", "school": "塘川", "year": 2025, "track": "职教",
            "title": "测量和误差", "credits": 2,
            "outcomes": "单人复测三个位置，解释误差原因并记录复测条件。",
        }
        items = parse_outcomes(course)
        skills = {item.skill for item in items}
        self.assertEqual(skills, {"MEASURE", "ERROR_EXPLAIN", "CONDITION"})
        # 复测要求带条件
        measure = next(item for item in items if item.skill == "MEASURE")
        self.assertTrue(measure.requires_condition)
        # 同一技能不重复出现
        self.assertEqual(len(items), len(skills))

    def test_same_title_different_year_kept_distinct(self):
        rows = read_collection(DATA_DIR, "courses")
        a01_years = sorted(r["year"] for r in rows
                           if r["id"] == "A01" and r["title"] == "图形表达")
        self.assertEqual(a01_years, [2024, 2025])
        items_2024 = parse_outcomes(next(r for r in rows
                                         if r["id"] == "A01" and r["year"] == 2024))
        items_2025 = parse_outcomes(next(r for r in rows
                                         if r["id"] == "A01" and r["year"] == 2025))
        # 2024 口径只有观察/构图，2025 口径才含独立制图
        self.assertNotIn("SCALE_DRAWING", {i.skill for i in items_2024})
        self.assertIn("SCALE_DRAWING", {i.skill for i in items_2025})


if __name__ == "__main__":
    unittest.main()
