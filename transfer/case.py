"""学生转轨个案的编排服务。

把 store/parser/evidence/equivalence/planner/decisions 串成可直接给
命令行与另一所学校查阅使用的高层接口，所有计算基于当前资料快照，
标准资料只读、工具自管文件只追加。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import evidence as evidence_mod
from .equivalence import (CourseEquivalence, evaluate_course, raw_eligibility)
from .parser import ParsedComment, parse_outcomes, parse_work_rows
from .planner import Planner, Plan, CREDIT
from .store import Workspace, append_record


class CaseService:
    def __init__(self, workspace: Workspace):
        self.ws = workspace

    # ---- 基础视图 ----
    def target_courses(self, school: str, year: int, track: str) -> list[dict[str, Any]]:
        return [
            row for row in self.ws.courses()
            if row["school"] == school and row["year"] == year and row["track"] == track
        ]

    def source_courses(self, student: str) -> list[dict[str, Any]]:
        years = {(row["course"], row["course_year"])
                 for row in self.ws.work() if row["student"] == student}
        out = []
        for course_id, year in sorted(years):
            try:
                out.append(self.ws.course_identity(course_id, year))
            except ValueError:
                continue
        return out

    def _threads(self) -> dict[str, dict[str, evidence_mod.EvidenceThread]]:
        rows = self.ws.work()
        parsed = parse_work_rows(rows)
        threads = evidence_mod.build_threads(parsed, rows)
        evidence_mod.apply_reviews(threads, self.ws.reviews())
        return threads

    def parsed_work(self, student: str) -> list[ParsedComment]:
        rows = [row for row in self.ws.work() if row["student"] == student]
        parsed = parse_work_rows(rows)
        return [parsed[row["id"]] for row in sorted(rows, key=lambda r: r["at"])]

    # ---- 等效判定 ----
    def evaluate(self, student: str,
                 target_school: str = "塘川",
                 target_year: int = 2025,
                 target_track: str = "职教"
                 ) -> tuple[dict[str, CourseEquivalence], list[dict[str, Any]]]:
        """返回 (课程等效结论, 重报线索)。互斥占用在规划器中按方案施加。"""
        threads = self._threads().get(student, {})
        results: dict[str, CourseEquivalence] = {}
        for course in self.target_courses(target_school, target_year, target_track):
            outcomes = parse_outcomes(course)
            results[course["id"]] = raw_eligibility(
                student, course, outcomes, threads)
        reused = [row for row in evidence_mod.reused_reports(self._threads())
                  if row["student"] == student]
        return results, reused

    def evaluate_with_exclusive(self, student: str,
                                credit_choices: dict[str, str]
                                ) -> dict[str, CourseEquivalence]:
        """按给定“课程→计分项目”的抵扣选择，施加互斥隔离后重新判定。

        一门课只被其互斥课程占用的项目隔离；本课自身占用的项目正常采信。
        """
        threads = self._threads().get(student, {})
        pathway_rows = self.ws.pathways()
        results: dict[str, CourseEquivalence] = {}
        occupied: dict[str, str] = {}  # 计分项目 -> 已合法占用它的课程
        # 按 pathways 行顺序确定抵扣优先级：先处理的课合法占用项目，
        # 后处理的互斥课若想用同一项目，该项目在其判定中隔离为候选
        for pathway in pathway_rows:
            course_id = pathway["course"]
            course_row = next(
                row for row in self.target_courses("塘川", 2025, "职教")
                if row["id"] == course_id)
            outcomes = parse_outcomes(course_row)
            own_project = credit_choices.get(course_id)
            blocked_for_course = {
                project for project, owner in occupied.items()
                if owner in set(pathway["exclusive"])
            }
            results[course_id] = evaluate_course(
                student, course_row, outcomes, threads, blocked_for_course)
            if own_project and own_project not in blocked_for_course:
                occupied.setdefault(own_project, course_id)
        return results

    # ---- 补修规划 ----
    def plans(self, student: str) -> tuple[Plan, list[Plan]]:
        equivalences, _ = self.evaluate(student)
        project_map = self._threads().get(student, {})
        planner = Planner(self.ws.pathways(), self.ws.sections(),
                          equivalences, project_map)
        current = planner.current_plan(student, self.ws.exchanges())
        feasible = [plan for plan in planner.enumerate_plans(student)
                    if plan.feasible]
        planner.mark_preservation(feasible, current)
        return current, feasible

    # ---- 争议配对 ----
    def dispute_queue(self, student: str) -> list[dict[str, Any]]:
        equivalences, _ = self.evaluate(student)
        queue: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for eq in equivalences.values():
            for pair in eq.disputed_pairs:
                key = (pair["work_id"], pair["skill"])
                if key in seen:
                    continue
                seen.add(key)
                queue.append(pair)
        return queue

    def add_review(self, student: str, work_id: str, skill: str,
                   decision: str, teacher: str, note: str,
                   target_course: str, at: str | None = None) -> dict[str, Any]:
        from .decisions import now_stamp
        if decision not in (evidence_mod.REVIEW_RECOGNIZE, evidence_mod.REVIEW_DENY):
            raise ValueError("decision 只能是 recognize 或 deny")
        # 校验引用的 work 记录与争议配对真实存在，防止确认张冠李戴
        work_rows = [row for row in self.ws.work()
                     if row["id"] == work_id and row["student"] == student]
        if not work_rows:
            raise ValueError(f"找不到学生 {student} 的 work 记录 {work_id}")
        queue = {(p["work_id"], p["skill"]) for p in self.dispute_queue(student)}
        if (work_id, skill) not in queue:
            raise ValueError(f"争议队列中没有 {work_id}/{skill}，不能录入确认")
        existing = self.ws.reviews()
        number = len(existing) + 1
        review_id = f"RV{number:03d}"
        record = {
            "review_id": review_id, "student": student,
            "target_course": target_course, "work_id": work_id, "skill": skill,
            "decision": decision, "note": note, "teacher": teacher,
            "at": at or now_stamp(),
        }
        self.ws.append_review(record)
        return record

    # ---- 教务补交评语 ----
    def add_work(self, student: str, course: str, course_year: int,
                 project: str, author: str, comment: str,
                 at: str | None = None) -> dict[str, Any]:
        from .decisions import now_stamp
        existing_ids = {row["id"] for row in self.ws.work()}
        number = len(existing_ids) + 1
        work_id = f"w{number}"
        while work_id in existing_ids:
            number += 1
            work_id = f"w{number}"
        record = {
            "id": work_id, "student": student, "course": course,
            "course_year": course_year, "project": project, "author": author,
            "at": (at or now_stamp())[:10], "comment": comment,
        }
        append_record(self.ws.data_dir, "work", record)
        return record

    # ---- 另一所学校查阅：回单 + 旁注合并视图 ----
    def student_transcript(self, student: str) -> dict[str, Any]:
        receipts = [row for row in self.ws.exchanges()
                    if row["student"] == student]
        decisions = {row["receipt"]: row for row in self.ws.decisions()
                     if row["student"] == student}
        equivalences, reused = self.evaluate(student)
        return {
            "student": student,
            "receipts": [
                {
                    **row,
                    "decision": decisions.get(row["receipt"]),
                }
                for row in receipts
            ],
            "current_equivalence": {
                course: eq.to_dict() for course, eq in equivalences.items()
            },
            "reused_project_reports": reused,
            "outstanding_skills": self._outstanding(equivalences),
        }

    def _outstanding(self, equivalences: dict[str, CourseEquivalence]
                     ) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for course, eq in equivalences.items():
            gaps = [item.skill for item in eq.items if item.status != "met"]
            if gaps:
                out[course] = gaps
        return out
