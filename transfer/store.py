"""资料加载与工具自管文件的读写。

五套标准资料（courses/work/pathways/sections/exchanges）按资料说明的
UTF-8 JSONL 与 index.json 字段清单加载，本模块对其只读。
工具运行产生的审查单与决定旁注放在独立工作目录，绝不改写原始资料；
exchange 回单也只追加新行，历史回单保留。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

COLLECTIONS = ("courses", "work", "pathways", "sections", "exchanges")
# 标准回单允许的确认状态词汇（attest 字段值域）
ATTEST_STATES = (
    "pending",          # 待教师按原文确认
    "credit",           # 确认抵扣，取得该课学分
    "rejected",         # 证据不足，不予认定
    "enrolled",         # 已选入实际班段
    "pre-enrolled",     # 预选班段（前置达成后才生效）
    "revoked",          # 旧决定被新证据撤销，原回单保留
)


class DataError(ValueError):
    """资料字段或引用不符合交换说明。"""


def load_manifest(data_dir: str | Path) -> dict[str, list[str]]:
    path = Path(data_dir) / "index.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise DataError("index.json 必须是字段清单对象")
    return manifest


def read_collection(data_dir: str | Path, name: str) -> list[dict[str, Any]]:
    """按资料索引读取一份 JSONL，逐行核对字段名与顺序无关的字段集合。"""
    if name not in COLLECTIONS:
        raise DataError(f"未知资料集合：{name}")
    root = Path(data_dir)
    manifest = load_manifest(root)
    if name not in manifest:
        raise DataError(f"资料索引缺少集合：{name}")
    fields = set(manifest[name])
    path = root / f"{name}.jsonl"
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise DataError(f"{name} 第 {line_number} 行不是有效的 JSON") from error
            if not isinstance(record, dict) or set(record.keys()) != fields:
                raise DataError(f"{name} 第 {line_number} 行字段与资料索引不符")
            rows.append(record)
    return rows


def append_record(data_dir: str | Path, name: str, record: dict[str, Any]) -> None:
    """向标准 JSONL 追加一行并复核字段；用于教务补交评语、写回新回单。"""
    if name not in COLLECTIONS:
        raise DataError(f"未知资料集合：{name}")
    root = Path(data_dir)
    fields = set(load_manifest(root)[name])
    if set(record.keys()) != fields:
        raise DataError(f"追加到 {name} 的记录字段与资料索引不符")
    with (root / f"{name}.jsonl").open("a", encoding="utf-8") as target:
        target.write(json.dumps(record, ensure_ascii=False) + "\n")


class Workspace:
    """同时封装标准资料目录与工具自管工作目录。

    工作目录保存：
    - reviews.jsonl：教师按原文确认的争议配对
    - decisions.jsonl：决定旁注（依据、被替代关系、影响说明）
    两者均为只追加 JSONL，独立于五套标准资料。
    """

    REVIEW_FIELDS = (
        "review_id", "student", "target_course", "work_id", "skill",
        "decision", "note", "teacher", "at",
    )
    DECISION_FIELDS = (
        "decision_id", "receipt", "student", "course", "academic_year",
        "attest", "basis", "supersedes", "impact", "plan_snapshot",
        "created_at",
    )

    def __init__(self, data_dir: str | Path, work_dir: str | Path | None = None):
        self.data_dir = Path(data_dir)
        self.work_dir = Path(work_dir) if work_dir else self.data_dir / "transfer_work"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._reviews_path = self.work_dir / "reviews.jsonl"
        self._decisions_path = self.work_dir / "decisions.jsonl"

    # ---- 标准资料（只读视图） ----
    def courses(self) -> list[dict[str, Any]]:
        return read_collection(self.data_dir, "courses")

    def work(self) -> list[dict[str, Any]]:
        return read_collection(self.data_dir, "work")

    def pathways(self) -> list[dict[str, Any]]:
        return read_collection(self.data_dir, "pathways")

    def sections(self) -> list[dict[str, Any]]:
        return read_collection(self.data_dir, "sections")

    def exchanges(self) -> list[dict[str, Any]]:
        return read_collection(self.data_dir, "exchanges")

    def course_identity(self, course_id: str, year: int) -> dict[str, Any]:
        """课程身份由学校、年度、编号共同确定，同名不同年度是不同口径。"""
        for row in self.courses():
            if row["id"] == course_id and row["year"] == year:
                return row
        raise DataError(f"找不到课程口径：{course_id}@{year}")

    # ---- 工具自管文件（只追加） ----
    def _read_jsonl(self, path: Path, fields: Iterable[str]) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        allowed = set(fields)
        rows = []
        with path.open(encoding="utf-8") as source:
            for line_number, line in enumerate(source, 1):
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                if set(record.keys()) != allowed:
                    raise DataError(f"{path.name} 第 {line_number} 行字段不符")
                rows.append(record)
        return rows

    def reviews(self) -> list[dict[str, Any]]:
        return self._read_jsonl(self._reviews_path, self.REVIEW_FIELDS)

    def decisions(self) -> list[dict[str, Any]]:
        return self._read_jsonl(self._decisions_path, self.DECISION_FIELDS)

    def append_review(self, record: dict[str, Any]) -> None:
        if set(record.keys()) != set(self.REVIEW_FIELDS):
            raise DataError("审查单字段不符")
        with self._reviews_path.open("a", encoding="utf-8") as target:
            target.write(json.dumps(record, ensure_ascii=False) + "\n")

    def append_decision(self, record: dict[str, Any]) -> None:
        if set(record.keys()) != set(self.DECISION_FIELDS):
            raise DataError("决定旁注字段不符")
        with self._decisions_path.open("a", encoding="utf-8") as target:
            target.write(json.dumps(record, ensure_ascii=False) + "\n")

    # ---- 回单写回（追加，绝不覆盖） ----
    def append_exchange(self, record: dict[str, Any]) -> None:
        if record.get("attest") not in ATTEST_STATES:
            raise DataError(f"未知 attest 状态：{record.get('attest')}")
        existing = {row["receipt"] for row in self.exchanges()}
        if record["receipt"] in existing:
            raise DataError(f"回单标识已存在：{record['receipt']}")
        append_record(self.data_dir, "exchanges", record)
