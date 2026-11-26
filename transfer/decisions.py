"""方案接受、回单写回与复评影响分析。

关键纪律：
- 回单只追加，不覆盖、不改写成绩；旧回单与其依据完整保留。
- 新证据使等效结论变化时，受影响的旧 credit 回单以一张 attest=revoked
  的新回单注销，并在决定旁注中记录 supersedes 与影响说明。
- 已选/预选班段是否受冲击单独判定，不得通过重复算同一作业让新课显示完成。
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any

from .equivalence import CourseEquivalence
from .planner import Plan, CREDIT, SECTION
from .store import Workspace

_TZ = timezone(timedelta(hours=8))


def now_stamp() -> str:
    return datetime.now(_TZ).replace(microsecond=0).isoformat()


class DecisionService:
    def __init__(self, workspace: Workspace):
        self.ws = workspace

    # ---- 决定旁注 ----
    def _record_decision(self, receipt: str, student: str, course: str,
                         academic_year: int, attest: str, basis: dict[str, Any],
                         supersedes: list[str], impact: list[str],
                         plan_snapshot: dict[str, Any] | None,
                         created_at: str) -> None:
        decision_id = f"D-{receipt}"
        self.ws.append_decision({
            "decision_id": decision_id, "receipt": receipt, "student": student,
            "course": course, "academic_year": academic_year, "attest": attest,
            "basis": basis, "supersedes": supersedes, "impact": impact,
            "plan_snapshot": plan_snapshot, "created_at": created_at,
        })

    def _next_receipt(self, prefix: str) -> str:
        existing = self.ws.exchanges()
        numeric = [
            int(row["receipt"][1:]) for row in existing
            if row["receipt"].startswith(prefix)
            and row["receipt"][1:].isdigit()
        ]
        return f"{prefix}{max(numeric, default=0) + 1:03d}"

    # ---- 接受合法方案 ----
    def accept_plan(self, student: str, academic_year: int, plan: Plan,
                    equivalences: dict[str, CourseEquivalence],
                    project_map: dict[str, Any] | None = None,
                    created_at: str | None = None) -> list[dict[str, Any]]:
        if not plan.feasible:
            raise ValueError("方案存在未解除的约束冲突，不能接受")
        project_map = project_map or {}
        stamp = created_at or now_stamp()
        written: list[dict[str, Any]] = []
        for course, option in plan.options.items():
            if option.mode == CREDIT:
                eq = equivalences[course]
                # 只引用方案选定计分项目内的证据，杜绝把别的作业算进本抵扣
                allowed_works = {
                    wid for project in option.projects
                    for thread in [project_map.get(project)] if thread
                    for wid in thread.work_ids
                }
                record_ids = sorted({
                    wid for item in eq.items
                    for wid in item.evidence_work_ids
                    if not allowed_works or wid in allowed_works
                })
                basis = {"verdict": eq.verdict,
                         "projects_used": list(option.projects),
                         "items": [item.to_dict() for item in eq.items]}
                section = None
            else:
                record_ids = []
                basis = {"mode": SECTION, "section": option.section}
                section = option.section
            receipt = self._next_receipt("R")
            row = {
                "receipt": receipt, "student": student, "course": course,
                "academic_year": academic_year, "record_ids": record_ids,
                "attest": option.mode if option.mode == CREDIT else "enrolled",
                "section": section, "at": stamp,
            }
            self.ws.append_exchange(row)
            self._record_decision(receipt, student, course, academic_year,
                                  row["attest"], basis, [], [],
                                  plan.to_dict(), stamp)
            written.append(row)
        return written

    # ---- 复评影响分析 ----
    def reevaluate(self, student: str, academic_year: int,
                   before: dict[str, CourseEquivalence],
                   after: dict[str, CourseEquivalence],
                   current_plan: Plan,
                   feasible_plans: list[Plan],
                   created_at: str | None = None) -> dict[str, Any]:
        stamp = created_at or now_stamp()
        impacted: list[dict[str, Any]] = []
        still_good: list[dict[str, Any]] = []
        new_gaps: list[dict[str, Any]] = []

        for course, after_eq in after.items():
            before_eq = before.get(course)
            before_verdict = before_eq.verdict if before_eq else "none"
            entry = {"course": course, "before": before_verdict,
                     "after": after_eq.verdict}
            if before_verdict == "eligible" and after_eq.verdict != "eligible":
                entry["missing"] = [
                    item.to_dict() for item in after_eq.items
                    if item.status != "met"
                ]
                impacted.append(entry)
            elif after_eq.verdict == "eligible" and before_verdict != "eligible":
                entry["newly_available"] = True
                new_gaps.append(entry)
            else:
                still_good.append(entry)

        # 受影响的旧 credit 回单：追加 revoked，不删不改原回单
        revoked_receipts: list[str] = []
        credit_by_course = {
            row["course"]: row for row in self.ws.exchanges()
            if row["student"] == student and row["attest"] == CREDIT
        }
        for entry in impacted:
            old = credit_by_course.get(entry["course"])
            if old is None:
                continue
            receipt = self._next_receipt("R")
            row = {
                "receipt": receipt, "student": student,
                "course": entry["course"], "academic_year": academic_year,
                "record_ids": [], "attest": "revoked", "section": None,
                "at": stamp,
            }
            self.ws.append_exchange(row)
            self._record_decision(
                receipt, student, entry["course"], academic_year, "revoked",
                {"before": entry["before"], "after": entry["after"],
                 "missing": entry["missing"]},
                [old["receipt"]],
                [f"原回单 {old['receipt']} 的抵扣依据不再成立，原决定保留备查"],
                None, stamp,
            )
            revoked_receipts.append(receipt)

        # 对已选/预选班段的冲击
        enrollment_impact = self._enrollment_impact(student, current_plan,
                                                     feasible_plans)
        # 仍可继续选的后续课
        continuable = self._continuable(current_plan, feasible_plans)
        return {
            "student": student, "at": stamp,
            "impacted_credits": impacted,
            "unchanged_credits": still_good,
            "newly_available": new_gaps,
            "revoked_receipts": revoked_receipts,
            "enrollment_impact": enrollment_impact,
            "continuable_sections": continuable,
        }

    def _enrollment_impact(self, student: str, current: Plan,
                           feasible_plans: list[Plan]) -> list[dict[str, Any]]:
        out = []
        current_sections = {
            course: opt.section for course, opt in current.options.items()
            if opt.mode == SECTION and opt.section
        }
        for course, section in current_sections.items():
            kept = any(
                plan.feasible and plan.options.get(course) is not None
                and plan.options[course].mode == SECTION
                and plan.options[course].section == section
                for plan in feasible_plans
            )
            out.append({
                "course": course, "section": section,
                "enrolled_state": "kept" if kept else "at_risk",
                "note": "仍有可行方案保留该班段" if kept
                        else "现有可行方案均无法保留该班段，需改选",
            })
        return out

    def _continuable(self, current: Plan,
                     feasible_plans: list[Plan]) -> list[dict[str, Any]]:
        if not feasible_plans:
            return []
        best = feasible_plans[0]
        out = []
        for course, option in best.options.items():
            if option.mode == SECTION:
                out.append({"course": course, "section": option.section,
                            "preserves_current": current.options.get(course) is not None
                            and current.options[course].section == option.section})
        return out
