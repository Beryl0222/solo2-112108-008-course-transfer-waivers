"""课程等效判定。

判定不按课程名称，而按实际教学年度与目标方向的教案能力项逐条比对：
- 课程身份由 学校+年度+编号 确定，同名课不同年度口径不同。
- 不同课的材料可分别证明同一门新课的不同能力项（跨课拼合）。
- 同一计分项目（project）的重报材料只算一份证据；若该项目已被互斥课程
  占用，则在本课只能作为“隔离候选”，不能直接采信。
- 文义存疑条目生成争议配对，交教师按原文确认，本模块不替教师下结论。
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .evidence import EvidenceThread
from .parser import OutcomeItem

COURSE_ELIGIBLE = "eligible"        # 全部能力项有独立证据
COURSE_PARTIAL = "partial"          # 部分能力项达成
COURSE_NONE = "none"                # 无有效能力项

ITEM_MET = "met"
ITEM_MISSING = "missing"
ITEM_DISPUTED = "disputed"


@dataclass
class ItemMatch:
    skill: str
    requires_condition: bool
    status: str
    evidence_work_ids: list[str] = field(default_factory=list)
    candidate_work_ids: list[str] = field(default_factory=list)  # 同项目隔离候选
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CourseEquivalence:
    student: str
    course: str
    academic_year: int
    verdict: str
    items: list[ItemMatch]
    projects_used: list[str]
    blocked_projects: list[str]      # 因互斥占用而隔离的项目
    disputed_pairs: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["items"] = [item.to_dict() for item in self.items]
        return data


def _condition_ok(item: OutcomeItem, claim) -> bool:
    """带测量条件的能力项，必须由同一证据条目自身携带条件信息；

    不接受用另一条 CONDITION 技能证据跨技能顶替，也不接受只记录了条件
    却没有对应动作的组合。
    """
    if not item.requires_condition:
        return True
    return bool(claim.has_condition)


def evaluate_course(
    student: str,
    target_course: dict[str, Any],
    outcomes: list[OutcomeItem],
    project_map: dict[str, EvidenceThread],
    occupied_projects: set[str] | None = None,
) -> CourseEquivalence:
    """对一门目标课程做技能级等效判定。

    occupied_projects：已被互斥抵扣课程占用的计分项目；其中证据只能列为候选。
    """
    occupied = occupied_projects or set()
    items: list[ItemMatch] = []
    projects_used: list[str] = []
    blocked: list[str] = []
    disputed: list[dict[str, Any]] = []

    for outcome in outcomes:
        match = ItemMatch(
            skill=outcome.skill, requires_condition=outcome.requires_condition,
            status=ITEM_MISSING,
        )
        for project, thread in project_map.items():
            solo = thread.solo_skills()
            if outcome.skill not in solo:
                continue
            claim = solo[outcome.skill]
            if not _condition_ok(outcome, claim):
                match.reasons.append(
                    f"{claim.source_work_id} 有{outcome.skill}动作但未记录测量条件")
                continue
            work_id = claim.source_work_id
            if project in occupied:
                match.candidate_work_ids.append(work_id)
                if project not in blocked:
                    blocked.append(project)
                match.reasons.append(
                    f"{work_id} 出自同项目 {project}，互斥抵扣规则下隔离为候选")
                continue
            match.evidence_work_ids.append(work_id)
            if project not in projects_used:
                projects_used.append(project)

        # 文义存疑条目进争议队列，不直接算达成；无论能力项是否已有证据，
        # 同一线索上的存疑条目都要交教师按原文确认
        for project, thread in project_map.items():
            for claim in thread.disputed_claims():
                disputed.append({
                    "student": student, "target_course": target_course["id"],
                    "work_id": claim.source_work_id, "skill": claim.skill,
                    "clause": claim.clause, "reason": claim.dispute_reason,
                })

        if match.evidence_work_ids:
            match.status = ITEM_MET
        elif match.candidate_work_ids or any(
                pair["skill"] == outcome.skill for pair in disputed):
            match.status = ITEM_DISPUTED
        items.append(match)

    if all(item.status == ITEM_MET for item in items):
        verdict = COURSE_ELIGIBLE
    elif any(item.status == ITEM_MET for item in items):
        verdict = COURSE_PARTIAL
    else:
        verdict = COURSE_NONE

    return CourseEquivalence(
        student=student, course=target_course["id"],
        academic_year=target_course["year"], verdict=verdict, items=items,
        projects_used=projects_used, blocked_projects=blocked,
        disputed_pairs=disputed,
    )


def raw_eligibility(
    student: str,
    target_course: dict[str, Any],
    outcomes: list[OutcomeItem],
    project_map: dict[str, EvidenceThread],
) -> CourseEquivalence:
    """不施加互斥占用的原始等效判定（用于先看“能认什么”）。"""
    return evaluate_course(student, target_course, outcomes, project_map, set())
