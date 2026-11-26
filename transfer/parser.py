"""评语与教案段落的文义解析。

解析结果是结构化条目（Claim），每条回答五个业务维度：
- actor：执行主体（self 学生本人 / other 他人 / group 小组 / unknown 存疑）
- level：独立层次（solo / assisted / participated / group）
- skill：产出对象（lexicon.SKILLS 的标签）
- condition：是否含测量条件类信息
- polarity：正面成立还是被否定/缺失
“只观摩、协助过”的内容解析为 participated 且不计入学生独立成果。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any

from . import lexicon
from .lexicon import (
    ALIAS_PATTERNS, ALIAS_STOPWORDS, ASSIST_CUES, CLAUSE_SPLIT,
    GUIDED_CUES, LEVEL_ASSISTED, LEVEL_GROUP, LEVEL_PARTICIPATED,
    LEVEL_SOLO, NAME_FOLLOW, NAME_HEAD_ACTION, OBSERVE_CUES,
    OTHER_ACTOR_PATTERNS, OTHER_PREDICATE, SELF_CUES,
    compile_skill_patterns, is_amendment, is_negated, is_supplement,
)

_SKILL_REGEX = compile_skill_patterns()
_OTHER_REGEX = [re.compile(p) for p in OTHER_ACTOR_PATTERNS]
_CONDITION_TAGS = {"CONDITION"}


@dataclass
class Claim:
    """一条可被课程能力要求引用的结构化条目。"""
    skill: str
    actor: str                       # self / other / group / unknown
    level: str                       # solo / assisted / participated / group
    polarity: str                    # positive / negative
    has_condition: bool
    clause: str
    dispute: bool = False            # 文义不足，需教师按原文确认
    dispute_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedComment:
    work_id: str
    student: str
    course: str
    course_year: int
    project: str
    at: str
    text: str
    claims: list[Claim] = field(default_factory=list)
    amendment: bool = False
    supplement: bool = False
    amends_work_id: str | None = None   # “补正 w3”指向的旧记录
    aliases: list[str] = field(default_factory=list)

    def solo_claims(self) -> list[Claim]:
        """学生本人独立成立的条目（排除观摩、协助、集体与否定项）。"""
        return [
            c for c in self.claims
            if c.actor == "self" and c.level == LEVEL_SOLO
            and c.polarity == "positive"
        ]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["claims"] = [c.to_dict() for c in self.claims]
        return data


@dataclass
class OutcomeItem:
    """教案段落改写后的最小能力要求。"""
    course: str
    year: int
    skill: str
    requires_condition: bool
    text: str
    dispute: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_aliases(comments: list[str]) -> list[str]:
    """从该生全部评语中提取称谓（小钟、钟译、谭良等），按频次排序。

    - “小X”形式直接采信；
    - 二字片段必须在所在小句内后接本人线索/动作词，或位于小句开头且
      后接动作，以排除“三处”“临摹”这类普通词，并避免跨小句误匹配。
    """
    counts: dict[str, int] = {}
    for text in comments:
        for clause in CLAUSE_SPLIT.split(text):
            clause = clause.strip()
            for index, pattern in enumerate(ALIAS_PATTERNS):
                for match in pattern.finditer(clause):
                    name = match.group(0)
                    if name in ALIAS_STOPWORDS:
                        continue
                    if index > 0:
                        tail = clause[match.end():]
                        head_ok = match.start() == 0 and bool(
                            NAME_HEAD_ACTION.search(clause))
                        if not (NAME_FOLLOW.search(tail) or head_ok):
                            continue
                    counts[name] = counts.get(name, 0) + 1
    return sorted(counts, key=lambda name: (-counts[name], name))


def _split_clauses(text: str) -> list[str]:
    return [part.strip() for part in CLAUSE_SPLIT.split(text) if part.strip()]


def _match_skills(clause: str) -> list[str]:
    tags: list[str] = []
    for tag, pattern in _SKILL_REGEX:
        if pattern.search(clause) and tag not in tags:
            tags.append(tag)
    return tags


def _judge_actor(clause: str, aliases: list[str]) -> tuple[str, str, bool, str | None]:
    """返回 (actor, level, dispute, reason)。"""
    negated = is_negated(clause)
    # 集体产出
    if any(word in clause for word in ("小组提交", "组员整理", "小组")):
        return "group", LEVEL_GROUP, False, None
    # “复量者为组员”：他人是动作的实际执行者，学生未独立完成
    if OTHER_PREDICATE.search(clause):
        return "other", LEVEL_PARTICIPATED, False, None
    # 明确他人主语
    other_hit = any(p.search(clause) for p in _OTHER_REGEX)
    self_named = any(name in clause for name in aliases)
    self_cued = any(cue in clause for cue in SELF_CUES)
    # 协助/讨论类小句即使出现“组员”等词，主语仍是参与讨论的学生本人
    if any(cue in clause for cue in ASSIST_CUES):
        return "self", LEVEL_PARTICIPATED, False, None
    if other_hit and not self_named and not self_cued:
        # “观察同组成员解释了误差”仍是观摩
        if any(cue in clause for cue in OBSERVE_CUES):
            return "self", LEVEL_PARTICIPATED, False, None
        return "other", LEVEL_PARTICIPATED, False, None
    # 学生独立线索
    if self_cued or self_named:
        if any(cue in clause for cue in GUIDED_CUES):
            return "self", LEVEL_ASSISTED, False, None
        return "self", LEVEL_SOLO, False, None
    # 只有观摩/协助线索
    if any(cue in clause for cue in OBSERVE_CUES):
        return "self", LEVEL_PARTICIPATED, False, None
    if any(cue in clause for cue in ASSIST_CUES):
        return "self", LEVEL_PARTICIPATED, False, None
    if any(cue in clause for cue in GUIDED_CUES):
        return "self", LEVEL_ASSISTED, False, None
    # 无明确主语：存疑交教师按原文确认
    return "unknown", LEVEL_PARTICIPATED, True, "小句缺少明确执行主体"


def parse_comment(record: dict[str, Any], aliases: list[str]) -> ParsedComment:
    """解析一条 work 记录。"""
    text = record["comment"]
    parsed = ParsedComment(
        work_id=record["id"], student=record["student"], course=record["course"],
        course_year=record["course_year"], project=record["project"],
        at=record["at"], text=text, aliases=aliases,
        amendment=is_amendment(text), supplement=is_supplement(text),
    )
    amend_match = re.search(r"补正\s*([A-Za-z0-9]+)", text)
    if amend_match:
        parsed.amends_work_id = amend_match.group(1)
    for clause in _split_clauses(text):
        tags = _match_skills(clause)
        if not tags:
            continue
        actor, level, dispute, reason = _judge_actor(clause, aliases)
        polarity = "negative" if is_negated(clause) else "positive"
        for tag in tags:
            parsed.claims.append(Claim(
                skill=tag, actor=actor, level=level, polarity=polarity,
                has_condition=tag in _CONDITION_TAGS or ("条件" in clause),
                clause=clause, dispute=dispute, dispute_reason=reason,
            ))
    return parsed


def parse_work_rows(rows: list[dict[str, Any]]) -> dict[str, ParsedComment]:
    """按学生归集称谓后解析全部 work 记录，键为 work 记录 id。"""
    by_student: dict[str, list[str]] = {}
    for row in rows:
        by_student.setdefault(row["student"], []).append(row["comment"])
    alias_map = {student: extract_aliases(texts) for student, texts in by_student.items()}
    return {
        row["id"]: parse_comment(row, alias_map.get(row["student"], []))
        for row in rows
    }


def parse_outcomes(course_row: dict[str, Any]) -> list[OutcomeItem]:
    """把课程教案 outcomes 改写为最小能力要求条目。

    同一技能标签在课程层面只保留一条要求；只要任一原句提到测量条件，
    该技能要求就带 requires_condition（如 B11 的复测必须同时记录条件）。
    """
    merged: dict[tuple[str, bool], OutcomeItem] = {}
    for clause in _split_clauses(course_row["outcomes"]):
        tags = _match_skills(clause)
        if not tags:
            continue
        requires_condition = "条件" in clause
        for tag in tags:
            key = (tag, requires_condition)
            if key in merged:
                continue
            merged[key] = OutcomeItem(
                course=course_row["id"], year=course_row["year"], skill=tag,
                requires_condition=requires_condition, text=clause,
            )
    # 同技能若出现“带条件/不带条件”两条，合并为带条件的一条
    by_skill: dict[str, OutcomeItem] = {}
    for item in merged.values():
        existing = by_skill.get(item.skill)
        if existing is None or item.requires_condition:
            by_skill[item.skill] = item
    return list(by_skill.values())
