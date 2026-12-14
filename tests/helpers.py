"""Общие пути и утилиты тестов."""
import datetime as dt
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOOD = ROOT / "examples" / "good"
BAD = ROOT / "examples" / "bad"
TODAY = dt.date(2026, 12, 14)
FAKE_KEY = "sk-test-NOT-A-REAL-KEY-000000000000"


def copy_example(src, mtime):
    """Копия примера во временную папку с заданной датой изменения файлов (для детерминированной P19)."""
    tmp = Path(tempfile.mkdtemp(prefix="nirkit-test-"))
    dst = tmp / src.name
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("deck_*", "review"))
    ts = dt.datetime.combine(mtime, dt.time(12, 0)).timestamp()
    for p in dst.rglob("*"):
        os.utime(p, (ts, ts))
    return dst
