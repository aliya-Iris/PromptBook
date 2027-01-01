"""测试用临时目录。"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

SCRATCH_ROOT = Path(__file__).resolve().parent / "_scratch"


def make_scratch_dir() -> Path:
    """使用普通目录承接测试数据，避免系统临时目录的权限干扰。"""
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    path = SCRATCH_ROOT / uuid.uuid4().hex[:12]
    path.mkdir()
    return path


def remove_scratch_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
