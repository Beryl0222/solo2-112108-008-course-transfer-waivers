"""转轨申请处理命令行。

示例：
  python3 -m transfer.cli parse X1 --data data
  python3 -m transfer.cli equivalence X1 --data data
  python3 -m transfer.cli disputes X1 --data data
  python3 -m transfer.cli plans X1 --data data
  python3 -m transfer.cli accept X1 --plan 0 --data data --work data/transfer_work
  python3 -m transfer.cli reevaluate X1 --before snap_before.json --data data
  python3 -m transfer.cli transcript X1 --data data
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .case import CaseService
from .decisions import DecisionService
from .planner import CREDIT, SECTION
from .store import Workspace


def _print(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _ws(args) -> Workspace:
    return Workspace(args.data, args.work)


def cmd_parse(args) -> None:
    service = CaseService(_ws(args))
    _print([item.to_dict() for item in service.parsed_work(args.student)])


def cmd_rewrite(args) -> None:
    from .parser import parse_outcomes
    ws = _ws(args)
    rows = [row for row in ws.courses()
            if (not args.school or row["school"] == args.school)
            and (not args.track or row["track"] == args.track)]
    _print([
        {"course": row["id"], "school": row["school"], "year": row["year"],
         "track": row["track"], "title": row["title"],
         "outcome_items": [item.to_dict() for item in parse_outcomes(row)]}
        for row in rows
    ])


def cmd_equivalence(args) -> None:
    service = CaseService(_ws(args))
    equivalences, reused = service.evaluate(args.student)
    _print({
        "equivalences": {k: v.to_dict() for k, v in equivalences.items()},
        "reused_project_reports": reused,
    })


def cmd_disputes(args) -> None:
    service = CaseService(_ws(args))
    _print(service.dispute_queue(args.student))


def cmd_review(args) -> None:
    service = CaseService(_ws(args))
    record = service.add_review(
        args.student, args.work_id, args.skill, args.decision,
        args.teacher, args.note, args.target_course, args.at)
    _print(record)


def cmd_add_work(args) -> None:
    service = CaseService(_ws(args))
    record = service.add_work(
        args.student, args.course, args.course_year, args.project,
        args.author, args.comment, args.at)
    _print(record)


def cmd_plans(args) -> None:
    service = CaseService(_ws(args))
    current, feasible = service.plans(args.student)
    payload = {
        "current": current.to_dict(),
        "feasible_plans": [plan.to_dict() for plan in feasible],
    }
    _print(payload)


def cmd_accept(args) -> None:
    ws = _ws(args)
    service = CaseService(ws)
    current, feasible = service.plans(args.student)
    if args.plan >= len(feasible):
        raise SystemExit(f"没有第 {args.plan} 个可行方案（共 {len(feasible)} 个）")
    plan = feasible[args.plan]
    equivalences, _ = service.evaluate(args.student)
    project_map = service._threads().get(args.student, {})
    written = DecisionService(ws).accept_plan(
        args.student, args.academic_year, plan, equivalences,
        project_map, args.at)
    _print({"accepted": plan.to_dict(), "receipts": written})


def cmd_snapshot(args) -> None:
    service = CaseService(_ws(args))
    equivalences, _ = service.evaluate(args.student)
    Path(args.out).write_text(
        json.dumps({k: v.to_dict() for k, v in equivalences.items()},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    _print({"saved": args.out})


def cmd_reevaluate(args) -> None:
    ws = _ws(args)
    service = CaseService(ws)
    before_raw = json.loads(Path(args.before).read_text(encoding="utf-8"))
    from .equivalence import CourseEquivalence, ItemMatch
    before = {
        course: CourseEquivalence(
            student=args.student, course=course,
            academic_year=body["academic_year"], verdict=body["verdict"],
            items=[ItemMatch(**item) for item in body["items"]],
            projects_used=body["projects_used"],
            blocked_projects=body["blocked_projects"],
            disputed_pairs=body.get("disputed_pairs", []),
        )
        for course, body in before_raw.items()
    }
    after, _ = service.evaluate(args.student)
    current, feasible = service.plans(args.student)
    report = DecisionService(ws).reevaluate(
        args.student, args.academic_year, before, after, current,
        feasible, args.at)
    _print(report)


def cmd_transcript(args) -> None:
    service = CaseService(_ws(args))
    _print(service.student_transcript(args.student))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="转轨学习成果文义核定工具")
    parser.add_argument("--data", default="data", help="标准资料目录")
    parser.add_argument("--work", default=None, help="工具自管工作目录")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("parse", help="解析学生全部评语")
    p.add_argument("student")
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("rewrite", help="教案段落改写为能力条目")
    p.add_argument("--school")
    p.add_argument("--track")
    p.set_defaults(func=cmd_rewrite)

    p = sub.add_parser("equivalence", help="技能级等效判定与重报识别")
    p.add_argument("student")
    p.set_defaults(func=cmd_equivalence)

    p = sub.add_parser("disputes", help="列出待教师确认的争议配对")
    p.add_argument("student")
    p.set_defaults(func=cmd_disputes)

    p = sub.add_parser("review", help="录入教师按原文的争议确认")
    p.add_argument("student")
    p.add_argument("--target-course", required=True)
    p.add_argument("--work-id", required=True)
    p.add_argument("--skill", required=True)
    p.add_argument("--decision", choices=["recognize", "deny"], required=True)
    p.add_argument("--teacher", required=True)
    p.add_argument("--note", default="")
    p.add_argument("--at")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("add-work", help="教务补交一条教师签字评语")
    p.add_argument("student")
    p.add_argument("--course", required=True)
    p.add_argument("--course-year", type=int, required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--author", required=True)
    p.add_argument("--comment", required=True)
    p.add_argument("--at")
    p.set_defaults(func=cmd_add_work)

    p = sub.add_parser("plans", help="枚举约束下仍可行的补修方案")
    p.add_argument("student")
    p.set_defaults(func=cmd_plans)

    p = sub.add_parser("accept", help="接受一个可行方案并追加回单")
    p.add_argument("student")
    p.add_argument("--plan", type=int, default=0)
    p.add_argument("--academic-year", type=int, default=2025)
    p.add_argument("--at")
    p.set_defaults(func=cmd_accept)

    p = sub.add_parser("snapshot", help="保存当前等效结论快照（复评前用）")
    p.add_argument("student")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("reevaluate", help="补交评语后复评并分析旧方案影响")
    p.add_argument("student")
    p.add_argument("--before", required=True)
    p.add_argument("--academic-year", type=int, default=2025)
    p.add_argument("--at")
    p.set_defaults(func=cmd_reevaluate)

    p = sub.add_parser("transcript", help="另一所学校查阅的合并视图")
    p.add_argument("student")
    p.set_defaults(func=cmd_transcript)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, KeyError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
