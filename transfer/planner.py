"""补修路径枚举与约束校验。

约束来自 pathways 与 sections：
- exclusive 互斥：两门互斥必修不能用同一个计分项目同时抵扣。
- requires 先修：先修课完成（含有效抵扣）后才能在开班周前满足前置。
- 同期冲突：同 term、周次重叠、slot 相同的班段不能同时选。
- 已选/预选回单（enrolled/pre-enrolled）作为现状方案先校验，再枚举替代方案；
  替代方案优先保留已选班段。
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field, asdict
from typing import Any

from .equivalence import CourseEquivalence

CREDIT = "credit"
SECTION = "section"


def term_index(term: str) -> tuple[int, int]:
    """“2026秋”“2027春”转可比较序号；秋季在前、春季在后。"""
    year = int(term[:4])
    season = 0 if term.endswith("秋") else 1
    return (year * 2 + season,)


def sections_conflict(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["term"] != b["term"] or a["slot"] != b["slot"]:
        return False
    overlap = max(a["weeks"][0], b["weeks"][0]) <= min(a["weeks"][-1], b["weeks"][-1])
    return overlap


@dataclass
class CourseOption:
    course: str
    mode: str                          # credit / section
    projects: list[str] = field(default_factory=list)
    section: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Plan:
    student: str
    options: dict[str, CourseOption]
    feasible: bool
    violations: list[str] = field(default_factory=list)
    preserves_enrollment: bool = False
    finish_key: tuple[int, int] = (0, 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "student": self.student,
            "options": {k: v.to_dict() for k, v in self.options.items()},
            "feasible": self.feasible,
            "violations": list(self.violations),
            "preserves_enrollment": self.preserves_enrollment,
            "finish": list(self.finish_key),
        }


class Planner:
    def __init__(self, pathways: list[dict[str, Any]],
                 sections: list[dict[str, Any]],
                 equivalences: dict[str, CourseEquivalence],
                 project_map: dict[str, Any] | None = None):
        self.pathways = {row["course"]: row for row in pathways}
        self.sections = sections
        self.equivalences = equivalences
        self.courses = list(self.pathways)
        # 学生证据线索：project -> EvidenceThread，用于回查证据所属计分项目
        self._project_map = project_map or {}

    # ---- 单条约束 ----
    def _exclusive_violations(self, options: dict[str, CourseOption]) -> list[str]:
        violations = []
        for course, row in self.pathways.items():
            opt = options.get(course)
            if opt is None or opt.mode != CREDIT:
                continue
            for other in row["exclusive"]:
                other_opt = options.get(other)
                if other_opt is None or other_opt.mode != CREDIT:
                    continue
                shared = set(opt.projects) & set(other_opt.projects)
                if shared:
                    violations.append(
                        f"{course} 与 {other} 互斥，却共用计分项目 {sorted(shared)}")
        return violations

    def _section_conflicts(self, options: dict[str, CourseOption]) -> list[str]:
        chosen = [self._section_by_id(opt.section)
                  for opt in options.values() if opt.mode == SECTION]
        chosen = [row for row in chosen if row is not None]
        violations = []
        for a, b in itertools.combinations(chosen, 2):
            if sections_conflict(a, b):
                violations.append(f"班段 {a['id']} 与 {b['id']} 同期同节次且周次重叠")
        return violations

    def _prereq_violations(self, options: dict[str, CourseOption]) -> list[str]:
        violations = []
        for course, row in self.pathways.items():
            opt = options.get(course)
            if opt is None:
                continue
            for prereq in row["requires"]:
                pre_opt = options.get(prereq)
                if pre_opt is None:
                    violations.append(f"{course} 缺少先修 {prereq} 的安排")
                    continue
                if pre_opt.mode == CREDIT:
                    continue  # 有效抵扣在任何开班周前都视为已满足
                pre_section = self._section_by_id(pre_opt.section)
                if opt.mode == CREDIT:
                    continue
                cur_section = self._section_by_id(opt.section)
                if pre_section is None or cur_section is None:
                    continue
                pre_done = (term_index(pre_section["term"]), pre_section["weeks"][-1])
                cur_open = (term_index(cur_section["term"]), cur_section["weeks"][0])
                if not pre_done < cur_open:
                    violations.append(
                        f"{cur_section['id']} 开班前先修 {prereq}（{pre_section['id']}）尚未完成")
        return violations

    def _section_by_id(self, section_id: str | None) -> dict[str, Any] | None:
        if section_id is None:
            return None
        return next((row for row in self.sections if row["id"] == section_id), None)

    # ---- 方案枚举 ----
    def _project_choices_for(self, eq: CourseEquivalence) -> list[list[str]]:
        """枚举可满足全部能力项的单项目组合（一个计分项目可含多条证据）。"""
        item_projects: list[set[str]] = []
        for item in eq.items:
            if item.status != "met":
                return []
            projects = {
                thread_project
                for thread_project, thread in self._project_map.items()
                if any(wid in thread.work_ids for wid in item.evidence_work_ids)
            }
            if not projects:
                return []
            item_projects.append(projects)
        # 取能覆盖全部能力项的最小项目集合（优先单项目）
        all_projects = set().union(*item_projects) if item_projects else set()
        combos: list[list[str]] = []
        for size in range(1, len(all_projects) + 1):
            for combo in itertools.combinations(sorted(all_projects), size):
                chosen = set(combo)
                if all(chosen & projects for projects in item_projects):
                    combos.append(sorted(chosen))
            if combos:
                break
        return combos

    def _choices_for(self, course: str) -> list[CourseOption]:
        """一门课的可选走法：每个可行项目组合一个 credit 走法，加各班段走法。"""
        choices: list[CourseOption] = []
        eq = self.equivalences.get(course)
        if eq is not None and eq.verdict == "eligible":
            for projects in self._project_choices_for(eq):
                choices.append(CourseOption(course, CREDIT, projects=projects))
        for section in self.sections:
            if section["course"] == course:
                choices.append(CourseOption(course, SECTION, section=section["id"]))
        return choices

    def enumerate_plans(self, student: str) -> list[Plan]:
        per_course = {course: self._choices_for(course) for course in self.courses}
        if any(not choices for choices in per_course.values()):
            return []
        plans: list[Plan] = []
        for combo in itertools.product(*(per_course[c] for c in self.courses)):
            options = {opt.course: opt for opt in combo}
            violations = (self._exclusive_violations(options)
                          + self._section_conflicts(options)
                          + self._prereq_violations(options))
            finish_terms = [term_index(s["term"]) + (s["weeks"][-1],)
                            for opt in options.values() if opt.mode == SECTION
                            for s in [self._section_by_id(opt.section)] if s]
            finish_key = max(finish_terms, default=(0, 0))[:2]
            plans.append(Plan(
                student=student, options=options, feasible=not violations,
                violations=violations, finish_key=finish_key,
            ))
        return self._rank(plans)

    def current_plan(self, student: str,
                     exchange_rows: list[dict[str, Any]]) -> Plan:
        """按既有回单重建现状方案（含已选/预选班段与已确认抵扣）。

        只包含回单里实际存在的安排；回单未覆盖的课程不补默认班段，
        以免把尚未决定的选择误报成现状冲突。
        """
        options: dict[str, CourseOption] = {}
        for row in exchange_rows:
            if row["student"] != student:
                continue
            if row["attest"] == CREDIT:
                eq = self.equivalences.get(row["course"])
                projects = eq.projects_used if eq else []
                options[row["course"]] = CourseOption(
                    row["course"], CREDIT, projects=list(projects))
            elif row["attest"] in ("enrolled", "pre-enrolled") and row["section"]:
                options[row["course"]] = CourseOption(
                    row["course"], SECTION, section=row["section"])
        violations = (self._exclusive_violations(options)
                      + self._section_conflicts(options)
                      + self._prereq_violations(options))
        return Plan(student=student, options=options,
                    feasible=not violations, violations=violations,
                    preserves_enrollment=True)

    def _rank(self, plans: list[Plan]) -> list[Plan]:
        def key(plan: Plan):
            credits = sum(1 for opt in plan.options.values() if opt.mode == CREDIT)
            sections = sum(1 for opt in plan.options.values() if opt.mode == SECTION)
            return (
                0 if plan.feasible else 1,
                -credits,
                plan.finish_key,
                sections,
            )
        return sorted(plans, key=key)

    def mark_preservation(self, plans: list[Plan],
                          current: Plan) -> list[Plan]:
        current_sections = {
            course: opt.section for course, opt in current.options.items()
            if opt.mode == SECTION and opt.section
        }
        for plan in plans:
            plan.preserves_enrollment = all(
                plan.options.get(course) is not None
                and plan.options[course].mode == SECTION
                and plan.options[course].section == section
                for course, section in current_sections.items()
            )
        return plans
