# -*- coding: utf-8 -*-
"""清理"展示模式"在**正常偏好**里留下的残留（一次性维护工具）。

背景（真机 2026-12-05）：`--demo` 是后来才补的 ✗ —— 在那之前跑展示模式时，
假 bot 的键被写进了**正常**的 QSettings 命名空间 ✗：
    config/path          → docs\\demo\\bots_config.demo.json   （最要命：下次启动直接开演示配置 ✗）
    open/bots            → demo_bot_1 / demo_bot_2              （下次启动尝试打开假 bot ✗）
    nav/expanded         → demo_bot_1 / demo_bot_2
    pane/<demo_bot>/...  → 演示 bot 的布局/比例
    layout_focus/<demo_bot>

现在 `--demo` 会把偏好写进独立的 `QQBot启动管理器「demo」` ✅，
所以只要把上面这些残留**删一次**就好 ✅（你的 bots_config.json / 配色 / 布局都不动 ✅）

用法：
    py -3.14 tools\\maintenance\\clean_demo_settings.py           # 只报告
    py -3.14 tools\\maintenance\\clean_demo_settings.py --apply   # 真的删
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QSettings  # noqa: E402

#  组织名 / 应用名与界面共用一份（theme.py 里 ✅）
from app.ui import theme as theme_tokens  # noqa: E402

ORG_NAME = theme_tokens.ORG_NAME
APP_NAME = theme_tokens.APP_NAME

#: 演示模式用的 bot id 前缀
DEMO_PREFIX = "demo_bot_"
#: 演示配置的相对路径片段
DEMO_CONFIG_HINT = "bots_config.demo.json"


def is_demo(value) -> bool:
    """值里是否含 demo 字样（list / str 都支持 ✅）。"""
    if isinstance(value, (list, tuple)):
        return any(DEMO_PREFIX in str(item) or DEMO_CONFIG_HINT in str(item) for item in value)
    return DEMO_PREFIX in str(value) or DEMO_CONFIG_HINT in str(value)


def main() -> int:
    apply_changes = "--apply" in sys.argv
    settings = QSettings(ORG_NAME, APP_NAME)

    print("配置文件：", settings.fileName())
    print("（展示模式的独立偏好是 '{}'，本工具**不动**它 ✅）".format(APP_NAME + "「demo」"))
    print()

    changed = 0
    #  1) 一条条整键删的
    for key in ("config/path", "open/bots", "nav/expanded"):
        value = settings.value(key, None)
        if value is None or not is_demo(value):
            continue
        print("  [删除] {:<14} = {}".format(key, value))
        if apply_changes:
            settings.remove(key)
        changed += 1

    #  2) 前缀删的（pane/<bot>…、layout_focus/…）
    for key in list(settings.allKeys()):
        text = str(key)
        if not (text.startswith("pane/" + DEMO_PREFIX)
                or text.startswith("layout_focus/" + DEMO_PREFIX)
                or text.startswith("layout/" + DEMO_PREFIX)):
            continue
        print("  [删除] {}".format(text))
        if apply_changes:
            settings.remove(text)
        changed += 1

    #  3) 连**空分组**一起清（QSettings 删值不会删分组 ✗ → 注册表里留一堆空键 ✅）
    for key in list(settings.allKeys()):
        text = str(key)
        if text.startswith("pane/" + DEMO_PREFIX):
            group = text.split("/", 2)[:2]      # pane/<demo_bot_1>
            group_key = "/".join(group)
            if apply_changes:
                settings.remove(group_key)      # 删整组 ✅（含可能残留的子键 ✅）
            print("  [删组] {}".format(group_key))
            changed += 1
            break

    if apply_changes:
        settings.sync()

    print()
    if not changed:
        print("✅ 没有发现展示模式残留（不用清理）")
    elif apply_changes:
        print("✅ 已清理 {} 项（你的 bots_config.json / 配色 / 布局都没动 ✅）".format(changed))
    else:
        print("发现 {} 项残留 —— 加 --apply 才会真的删 ✅".format(changed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
