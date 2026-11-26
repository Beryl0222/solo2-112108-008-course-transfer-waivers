"""测试包：隔离模式（python3 -I）下把工作区根目录加入模块搜索路径。"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
