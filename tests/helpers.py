"""测试辅助：在临时目录复制标准资料，保证原始 data/ 不被写测试污染。"""
from __future__ import annotations

import shutil
from pathlib import Path

from transfer.store import Workspace

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


def build_workspace(tmp_path: Path) -> Workspace:
    data_dir = tmp_path / "data"
    shutil.copytree(DATA_DIR, data_dir)
    work_dir = tmp_path / "transfer_work"
    return Workspace(data_dir, work_dir)
