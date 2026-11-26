"""证据线索归并与补正链。

业务规则（资料说明 work 集合）：
- project 相同即同一计分作品；同一作品在两个学期/两门课重报只算一份证据，
  不能在两个方向各计一次。
- “补正 w3”类评语是对旧记录的更正：被更正的技能条目标记为撤回并保留，
  新条目沿同一证据链生效，原始评语不删除、不覆盖。
- “补交另一张练习页”是另一份独立计分作品，另立证据线索。
教师按原文作出的争议确认（reviews）在本层应用到对应条目。
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .parser import Claim, ParsedComment

REVIEW_RECOGNIZE = "recognize"   # 教师确认该技能由学生独立达成
REVIEW_DENY = "deny"             # 教师按原文否认


@dataclass
class EffectiveClaim:
    """补正链与教师确认生效后的证据条目；撤回项保留以备审计。"""
    skill: str
    actor: str
    level: str
    polarity: str
    has_condition: bool
    source_work_id: str
    clause: str
    dispute: bool = False
    dispute_reason: str | None = None
    retracted: bool = False
    retracted_by: str | None = None
    reviewed: bool = False

    def is_solo(self) -> bool:
        return (
            not self.retracted and not self.dispute
            and self.actor == "self" and self.level == "solo"
            and self.polarity == "positive"
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceThread:
    """同一计分项目（project）的一条证据线索。"""
    student: str
    project: str
    work_ids: list[str] = field(default_factory=list)
    course_uses: list[str] = field(default_factory=list)  # 课程口径@年度，重报时多于一个
    claims: list[EffectiveClaim] = field(default_factory=list)
    reused: bool = False

    def solo_skills(self) -> dict[str, EffectiveClaim]:
        out: dict[str, EffectiveClaim] = {}
        for claim in self.claims:
            if claim.is_solo() and claim.skill not in out:
                out[claim.skill] = claim
        return out

    def disputed_claims(self) -> list[EffectiveClaim]:
        return [c for c in self.claims if c.dispute and not c.retracted]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["claims"] = [c.to_dict() for c in self.claims]
        return data


def _to_effective(claim: Claim, work_id: str) -> EffectiveClaim:
    return EffectiveClaim(
        skill=claim.skill, actor=claim.actor, level=claim.level,
        polarity=claim.polarity, has_condition=claim.has_condition,
        source_work_id=work_id, clause=claim.clause,
        dispute=claim.dispute, dispute_reason=claim.dispute_reason,
    )


def apply_reviews(threads: dict[str, dict[str, EvidenceThread]],
                  reviews: list[dict[str, Any]]) -> None:
    """把教师按原文的确认应用到对应 work+skill 条目。"""
    index: dict[tuple[str, str], dict[str, Any]] = {
        (row["work_id"], row["skill"]): row for row in reviews
    }
    for project_map in threads.values():
        for thread in project_map.values():
            for claim in thread.claims:
                review = index.get((claim.source_work_id, claim.skill))
                if review is None or claim.retracted:
                    continue
                claim.reviewed = True
                claim.dispute = False
                claim.dispute_reason = None
                if review["decision"] == REVIEW_RECOGNIZE:
                    claim.actor = "self"
                    claim.level = "solo"
                    claim.polarity = "positive"
                    # 教师按原文确认即代表该条件/动作真实发生，条件类要求成立
                    if claim.skill == "CONDITION" or "条件" in claim.clause:
                        claim.has_condition = True
                else:
                    claim.polarity = "negative"
            # 教师确认了同项目的条件记录后，动作条目的“记录测量条件”要求成立，
            # 与补正链中按项目归并条件的规则保持一致
            condition_confirmed = any(
                c.skill == "CONDITION" and c.reviewed and c.is_solo()
                and index.get((c.source_work_id, "CONDITION"), {}).get("decision")
                == REVIEW_RECOGNIZE
                for c in thread.claims
            )
            if condition_confirmed:
                for claim in thread.claims:
                    if claim.is_solo() and claim.skill in ("MEASURE", "ERROR_EXPLAIN"):
                        claim.has_condition = True


def build_threads(parsed: dict[str, ParsedComment],
                  rows: list[dict[str, Any]]) -> dict[str, dict[str, EvidenceThread]]:
    """按学生、计分项目归并证据，并应用补正链。"""
    ordered = sorted(rows, key=lambda row: row["at"])
    threads: dict[str, dict[str, EvidenceThread]] = {}
    id_to_thread: dict[str, EvidenceThread] = {}

    for row in ordered:
        student = row["student"]
        project_map = threads.setdefault(student, {})
        thread = project_map.get(row["project"])
        if thread is None:
            thread = EvidenceThread(student=student, project=row["project"])
            project_map[row["project"]] = thread
        thread.work_ids.append(row["id"])
        use = f"{row['course']}@{row['course_year']}"
        if use not in thread.course_uses:
            thread.course_uses.append(use)
        thread.reused = len(thread.work_ids) > 1
        id_to_thread[row["id"]] = thread

    # 先放入全部有效条目，再按时间顺序应用补正
    for row in ordered:
        parsed_comment = parsed[row["id"]]
        thread = id_to_thread[row["id"]]
        for claim in parsed_comment.claims:
            thread.claims.append(_to_effective(claim, row["id"]))

    for row in ordered:
        parsed_comment = parsed[row["id"]]
        if not parsed_comment.amendment:
            continue
        target_id = parsed_comment.amends_work_id
        # 未点名的补正：默认更正同项目内此前所有记录
        targets = [target_id] if target_id else [
            wid for wid in id_to_thread if wid != row["id"]
            and id_to_thread[wid] is id_to_thread[row["id"]]
        ]
        new_skills = {c.skill for c in parsed_comment.claims}
        for old_id in targets:
            old_thread = id_to_thread.get(old_id)
            if old_thread is None or old_thread is not id_to_thread[row["id"]]:
                continue
            for claim in old_thread.claims:
                if claim.source_work_id == old_id and claim.skill in new_skills \
                        and not claim.retracted:
                    claim.retracted = True
                    claim.retracted_by = row["id"]

    # 同一计分项目内，条件记录（CONDITION）为动作证据提供测量条件：
    # 学生独立写的条件可证明同项目复测/误差说明的“记录条件”要求，
    # 但不改变动作条目本身的执行主体。
    for project_map in threads.values():
        for thread in project_map.values():
            condition_sources = {
                c.source_work_id for c in thread.claims
                if c.skill == "CONDITION" and c.is_solo()
            }
            if not condition_sources:
                continue
            for claim in thread.claims:
                if claim.is_solo() and claim.skill in ("MEASURE", "ERROR_EXPLAIN"):
                    claim.has_condition = True
    return threads


def reused_reports(threads: dict[str, dict[str, EvidenceThread]]) -> list[dict[str, Any]]:
    """列出同一计分作品被多次上报（跨课/跨学期重报）的线索。"""
    out = []
    for student, project_map in threads.items():
        for thread in project_map.values():
            if thread.reused:
                out.append({
                    "student": student, "project": thread.project,
                    "work_ids": list(thread.work_ids),
                    "course_uses": list(thread.course_uses),
                })
    return out
