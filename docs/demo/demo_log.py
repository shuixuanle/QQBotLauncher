# -*- coding: utf-8 -*-
"""展示模式的"假机器人"：只打印日志，不连 QQ、不建数据库。

用法（由 docs/demo/bots_config.demo.json 调用）：
    python docs/demo/demo_log.py chat       # 彩色聊天日志
    python docs/demo/demo_log.py progress   # 进度条（\\r 原地刷新）
    python docs/demo/demo_log.py mixed      # 彩色 + 进度条 + 警告/错误

写它只为一件事：截 README 的界面图时，**日志区有内容可看** ✅
（真实 bot 的日志会带个人路径 / QQ 号 ✗，不适合放公共截图 ✅）
"""

import sys
import time

RESET = "\x1b[0m"
BOLD = "\x1b[1m"


def line(text: str, color: int = 0) -> str:
    return "{}\x1b[{}m{}{}".format(BOLD, color, text, RESET) if color else text


def run_chat() -> None:
    """模拟一段带颜色的聊天转述日志。"""
    rows = [
        (32, "[INFO]  bot.adapter       | 已连接 OneBot v11（ws://127.0.0.1:8888）"),
        (36, "[INFO]  bot.plugin        | 插件已加载：group_manager v1.0.0"),
        (36, "[INFO]  bot.plugin        | 插件已加载：poke_reaction v1.0.0"),
        (32, "[INFO]  bot.cmd           | 收到指令 !bp player"),
        (33, "[WARN]  bot.http          | osu! API 限速，等待 1.2s 后重试"),
        (32, "[INFO]  bot.render        | 正在绘制 BP 图（1920x540）"),
        (32, "[INFO]  bot.cmd           | 回复已发送（群 123456789）"),
        (31, "[ERROR] bot.http          | 单次查询失败：HTTP 502（已自动重试）"),
        (32, "[INFO]  bot.cmd           | 回复已发送（群 123456789）"),
        (36, "[INFO]  bot.scheduler     | 今日 0 点数据快照完成"),
    ]
    for color, text in rows:
        print(line(text, color), flush=True)
        time.sleep(0.6)
    while True:
        print(line("[INFO]  bot.heartbeat     | 在线中…", 36), flush=True)
        time.sleep(2.0)


def run_progress() -> None:
    """模拟进度条：用 \\r 原地刷新（展示"不刷屏"的效果 ✅）。"""
    total = 40
    for step in range(total + 1):
        done = int(30 * step / total)
        bar = "#" * done + "-" * (30 - done)
        print("\r[INFO]  bot.model | 训练进度 [{}] {:3d}%".format(bar, step * 100 // total),
              end="", flush=True)
        time.sleep(0.15)
    print()
    print(line("[INFO]  bot.model | 训练完成 ✅", 32), flush=True)
    while True:
        print(line("[INFO]  bot.model | 等待下一次任务…", 36), flush=True)
        time.sleep(3.0)


def run_mixed() -> None:
    """彩色日志 + 进度条 + 警告（一张图里能同时看到几种颜色 ✅）。"""
    print(line("[INFO]  bot.start     | 演示实例启动", 32), flush=True)
    for index in range(1, 13):
        print(line("[INFO]  bot.task      | 处理第 {} / 12 项".format(index), 36), flush=True)
        time.sleep(0.4)
        if index == 5:
            print(line("[WARN]  bot.task      | 这一项耗时偏长（1.8s）", 33), flush=True)
        if index == 9:
            print(line("[ERROR] bot.task      | 第 9 项失败，已跳过", 31), flush=True)
    while True:
        print(line("[INFO]  bot.heartbeat  | 演示中（彩色 / 进度条 / 字号都可以试）", 32),
              flush=True)
        time.sleep(2.5)


MODES = {"chat": run_chat, "progress": run_progress, "mixed": run_mixed}


def main() -> int:
    mode = (sys.argv[1] if len(sys.argv) > 1 else "mixed").strip().lower()
    runner = MODES.get(mode)
    if runner is None:
        print("未知模式：{}（可选 {}）".format(mode, ", ".join(MODES)))
        return 2
    try:
        runner()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
