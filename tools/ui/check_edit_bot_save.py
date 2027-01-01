# -*- coding: utf-8 -*-
"""静态检查发现不了保存时才读取的未初始化属性，直接跑对话框自检。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.ui.edit_bot_dialog import _selftest


if __name__ == "__main__":
    raise SystemExit(_selftest())
