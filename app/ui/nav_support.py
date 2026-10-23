# -*- coding: utf-8 -*-
"""左侧导航栏的公用件：宽度常量、QTreeWidget 的角色、状态点与格式化函数。

从 main_window.py 抽出来的（2026-10-23 拆分第 4a 步），目的有两个：
  1. 下一步把导航方法搬进 nav_panel.py 时，两边都能 import 这些名字，不成环；
  2. main_window.py 少 170 来行"与界面流程无关"的样板。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PyQt6.QtCore import Qt

from app.config import ROLE_PRIMARY
from app.process_manager import ProcessManager
from app.ui import theme as theme_tokens


DEFAULT_NAV_WIDTH = 280

MIN_NAV_WIDTH = 180

MAX_NAV_WIDTH = 640

def settings_bool(value: object, default: bool = False) -> bool:
    """把 QSettings 读出来的值安全地转成 bool。

    为什么需要它（真机踩过的坑）：
    Windows 注册表把 QSettings 写入的布尔存成 ``REG_SZ``，读回来是**字符串**
    ``'true'`` / ``'false'``；而 ``bool('false') is True``（非空字符串恒为真）。
    直接用 ``bool(...)`` 判断会导致"注册表明明写着 false，程序却当成 true"。
    """
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on", "y", "t"):
        return True
    if text in ("false", "0", "no", "off", "n", "f", ""):
        return False
    return bool(default)

ROLE_NAV_BOT_ID = Qt.ItemDataRole.UserRole

ROLE_NAV_PROGRAM_KEY = Qt.ItemDataRole.UserRole + 1

ROLE_NAV_FOCUSED = Qt.ItemDataRole.UserRole + 2

ROLE_NAV_OPENED = Qt.ItemDataRole.UserRole + 3

NAV_FOCUS_MARK = "▸"
NAV_OPEN_MARK = "▌"

def nav_bot_prefix(opened: bool) -> str:
    """机器人行的前缀：窗口已打开显示 ▌，否则留等宽空白。"""
    return "{}{}".format(NAV_OPEN_MARK if opened else " ", NAV_PREFIX_GAP)

def nav_program_prefix(focused: bool) -> str:
    """程序行的前缀：当前正在看的程序显示 ▸，否则留等宽空白。"""
    return "{}{}".format(NAV_FOCUS_MARK if focused else " ", NAV_PREFIX_GAP)

@dataclass
class BotStatus:
    """一个机器人某一时刻的状态快照（纯数据，随时重新计算）。"""

    #: 机器人 id
    bot_id: str = ""
    #: 机器人名称
    name: str = ""
    #: 机器人是否启用
    enabled: bool = True
    #: 该 bot 配置里的程序总数
    total: int = 0
    #: 其中启用（enabled=True）的程序数
    enabled_total: int = 0
    #: 正在运行的程序数
    running: int = 0
    #: 处于启动中的程序数
    starting: int = 0
    #: 处于停止中的程序数
    stopping: int = 0
    #: 处于失败状态的程序数
    failed: int = 0
    #: 右侧是否已经打开该 bot 的窗口
    opened: bool = False
    #: 程序角色映射：manager key -> "primary" / "secondary"
    roles: Dict[str, str] = field(default_factory=dict)
    #: 程序名映射：manager key -> 程序名
    program_names: Dict[str, str] = field(default_factory=dict)
    #: 每个程序的原始状态：manager key -> STATE_*
    program_states: Dict[str, str] = field(default_factory=dict)

    # ---- 派生信息 ----

    @property
    def status(self) -> str:
        """归类后的状态。

        优先级（先命中先返回）：
            禁用 -> 停止中 -> 启动中 -> 异常 -> 全部运行 -> 部分运行 -> 未运行

        「停止中 / 启动中」优先于运行数，因为过渡状态下用户更关心"正在变化"；
        若有程序异常但仍在过渡，异常数量会在文案里单独列出，信息不丢。
        """
        if not self.enabled:
            return BotStatusFlags.DISABLED
        if self.stopping:
            return BotStatusFlags.STOPPING
        if self.starting:
            return BotStatusFlags.STARTING
        if self.failed:
            return BotStatusFlags.FAILED
        if self.running and self.enabled_total and self.running >= self.enabled_total:
            return BotStatusFlags.RUNNING
        if self.running:
            return BotStatusFlags.PARTIAL
        return BotStatusFlags.STOPPED

    @property
    def any_running(self) -> bool:
        """是否有任意程序在运行（含运行中 / 启动中 / 停止中）。"""
        return bool(self.running or self.starting or self.stopping)

    @property
    def all_running(self) -> bool:
        """所有"启用的程序"是否都在运行。"""
        return bool(self.enabled_total) and self.running >= self.enabled_total

    @property
    def counter_text(self) -> str:
        """计数文字，例如 "2/3"。"""
        if not self.total:
            return "无程序"
        return "{}/{}".format(self.running, self.total)

    @property
    def short_text(self) -> str:
        """一句话摘要（不含颜色），界面各处统一用这个。"""
        return format_bot_status(self)

    def clone(self) -> "BotStatus":
        """浅拷贝（映射字段做一份浅副本），避免调用方改到快照内部。"""
        return BotStatus(
            bot_id=self.bot_id,
            name=self.name,
            enabled=self.enabled,
            total=self.total,
            enabled_total=self.enabled_total,
            running=self.running,
            starting=self.starting,
            stopping=self.stopping,
            failed=self.failed,
            opened=self.opened,
            roles=dict(self.roles),
            program_names=dict(self.program_names),
            program_states=dict(self.program_states),
        )

def bot_status_color(status: BotStatus) -> str:
    """状态颜色（十六进制字符串）或 ""（表示无法着色）。"""
    color = BOT_STATUS_COLORS.get(status.status, "")
    if not status.enabled:
        return BOT_STATUS_COLORS[BotStatusFlags.DISABLED]
    return color

def bot_status_dot(status: BotStatus) -> str:
    """状态圆点符号。"""
    return BOT_STATUS_DOTS.get(status.status, "○")

def format_bot_status(status: BotStatus, with_opened: bool = True) -> str:
    """拼出一行状态摘要，例如 "部分运行 2/3  1 个异常 窗口已关闭"。

    侧栏、对话框、Tab 标题、状态栏共用这一份文案，改这里即可全局生效。
    """
    parts: List[str] = []
    if status.total == 0:
        parts.append("无程序")
    else:
        parts.append("{text} {running}/{total}".format(
            text=bot_status_text(status), running=status.running, total=status.total
        ))
    if status.failed:
        parts.append("{} 个异常".format(status.failed))
    if not status.enabled:
        parts.append("已禁用")
    if with_opened:
        parts.append("窗口已打开" if status.opened else "窗口已关闭")
    return "  ".join(parts)

def format_program_status_line(status: BotStatus, program_key: str) -> str:
    """左侧导航里单个程序节点的一行摘要，例如 "主程序 · 运行中"。

    仅使用 BotStatus 快照，不访问管理器，便于 Phase B/C 复用。
    """
    name = status.program_names.get(program_key, program_key)
    state = status.program_states.get(program_key, ProcessManager.STATE_STOPPED)
    state_text = BOT_STATUS_TEXTS.get(state, BOT_STATUS_TEXTS[BotStatusFlags.STOPPED])
    return "{} · {}".format(name, state_text)

def format_program_status_color(status: BotStatus, program_key: str) -> str:
    """单个程序节点的颜色。"""
    state = status.program_states.get(program_key, ProcessManager.STATE_STOPPED)
    return BOT_STATUS_COLORS.get(state, theme_tokens.COLOR_IDLE)

NAV_PREFIX_GAP = " "

class BotStatusFlags:
    """状态取值（与 ProcessManager.STATE_* 保持一致，另加 disabled 与 partial）。"""

    DISABLED = "disabled"
    STOPPED = ProcessManager.STATE_STOPPED
    STARTING = ProcessManager.STATE_STARTING
    RUNNING = ProcessManager.STATE_RUNNING
    STOPPING = ProcessManager.STATE_STOPPING
    FAILED = ProcessManager.STATE_FAILED
    #: 一部分程序在跑，一部分没跑
    PARTIAL = "partial"
    #: ProcessManager 里表达"未运行"的两种写法，统一归到 STOPPED
    STOPPED_ALIASES = (ProcessManager.STATE_IDLE, ProcessManager.STATE_STOPPED)

BOT_STATUS_TEXTS: Dict[str, str] = {
    BotStatusFlags.DISABLED: "已禁用",
    ProcessManager.STATE_IDLE: "未运行",
    BotStatusFlags.STOPPED: "未运行",
    BotStatusFlags.STARTING: "启动中…",
    BotStatusFlags.STOPPING: "停止中…",
    BotStatusFlags.RUNNING: "运行中",
    BotStatusFlags.PARTIAL: "部分运行",
    BotStatusFlags.FAILED: "异常",
}

BOT_STATUS_COLORS: Dict[str, str] = theme_tokens.status_colors()

BOT_STATUS_DOTS: Dict[str, str] = {
    BotStatusFlags.DISABLED: "○",
    ProcessManager.STATE_IDLE: "○",
    BotStatusFlags.STOPPED: "○",
    BotStatusFlags.STARTING: "◐",
    BotStatusFlags.STOPPING: "◐",
    BotStatusFlags.RUNNING: "●",
    BotStatusFlags.PARTIAL: "◐",
    BotStatusFlags.FAILED: "!",
}

def bot_status_text(status: BotStatus) -> str:
    """状态文字，例如 "部分运行" / "运行中"。"""
    return BOT_STATUS_TEXTS.get(status.status, status.status)
