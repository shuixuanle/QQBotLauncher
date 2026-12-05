# -*- coding: utf-8 -*-
"""版本号（唯一来源在仓库根的 `VERSION` 文件）。

为什么单独一个模块：
  · 窗口标题、exe 文件属性、CHANGELOG、打包脚本都要用同一个版本号，
    散在各处迟早对不上 ✗；
  · 运行时**不读文件**（exe 打包后 `VERSION` 不在解包目录里，读文件会失败 ✗），
    所以这里写死一份，由 `tools\\check_repo_layout.py` 断言它和 `VERSION` 一致 ✅；
  · 打包时 `tools\\build_exe.py` 会从 `VERSION` 生成 `build/version_info.txt`，
    写进 exe 的「文件属性 → 详细信息」✅。

改版本号的步骤（三处一起改，检查器会盯着）：
  1. `VERSION` 一行改成新版本（例如 `1.0.2`）；
  2. 本文件的 `__version__` 改成一样的；
  3. 跑 `python tools\\build_exe.py`（会自动重新生成 version_info.txt 并打两个 exe）。
"""

from __future__ import annotations

#: 与仓库根 `VERSION` 文件保持一致（check_repo_layout 会断言）
__version__ = "1.0.2"

#: 展示用：窗口标题里写成 `QQBot启动管理器 v1.0.1`
VERSION_PREFIX = "v"


def version_text() -> str:
    """带 v 前缀的版本号，用于窗口标题 / 关于框。"""
    return "{}{}".format(VERSION_PREFIX, __version__)


def version_tuple() -> tuple:
    """`(1, 0, 1, 0)` 形式，给 exe 的文件属性用（第四位固定 0）。"""
    parts = []
    for chunk in __version__.split(".")[:3]:
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts) + (0,)


def code_timestamp() -> str:
    """程序目录下 .py 的**最新修改时间**（用来确认"当前跑的是哪份代码"）。

    真机 2026-12-05：改完代码重启后仍像旧行为 ✗ —— 因为管理器**本体**没退出，
    Python 进程里还是旧模块 ✅。有了这个时间戳，打开「帮助 → 关于」一眼就能看出
    加载的是不是最新的 ✅
    """
    import datetime
    import sys
    from pathlib import Path as _Path

    try:
        root = _Path(__file__).resolve().parent
        newest = max(
            (item.stat().st_mtime for item in root.rglob("*.py")
             if "__pycache__" not in item.parts),
            default=0.0,
        )
        if not newest:
            return "未知"
        stamp = datetime.datetime.fromtimestamp(newest)
        return stamp.strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError):
        return "未知"
