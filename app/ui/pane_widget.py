# -*- coding: utf-8 -*-
"""窗格（一个日志格子）：标题栏 + 状态 + 操作按钮 + 日志视图。

从 bot_tab.py 拆出来的（2026-10-23，为了缩小单文件体积）。这里只有"窗格自己"
的逻辑：
    PaneWidget      一个窗格（1 个程序独占，或 N 个程序用底部标签）
    PaneHandle      窗格句柄（路径 + 控件，供布局保存/聚焦使用）
    BotLogView      日志视图（ProgramWidget 的子类，带"清空"等窗格级动作）
    收集函数        从界面里找出所有 PaneWidget / splitter 方向

BotTab（布局树、控制条、状态刷新）仍在 bot_tab.py，它 import 本模块。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QCursor, QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
)

# 允许 "python app/ui/bot_tab.py" 直接运行自检
if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app import layout as layout_model
from app.layout import LAYOUT_KIND_LABELS  # noqa: E402
from app.config import (  # noqa: E402
    ROLE_PRIMARY,
    ROLE_SECONDARY,
    Bot,
    BotConfig,
    Program,
    new_id,
    role_display,
)
from app.layout import PaneNode  # noqa: E402
from app.process_manager import (  # noqa: E402
    DEFAULT_STOP_TIMEOUT_MS,
    ProcessManager,
    build_manager_key,
)
from app.ui.program_widget import ProgramWidget, muted_text_color  # noqa: E402
from app.ui import theme as theme_tokens  # noqa: E402

# ---------------------------------------------------------------------------
# 常量（窗格自己的：最小宽度、状态颜色/文案）
# ---------------------------------------------------------------------------

#: 默认分割比例（主程序 : 其余）
DEFAULT_SPLIT_RATIO = (65, 35)

#: 分隔条拖动结束后多久算"停下来了"（毫秒）
SPLIT_SETTLE_MS = 300
#: 窗格最小宽度：至少要放得下省略号 + 状态 + 「操作 ▾」（真机 2026-10-05 要求：
#: "日志区域窗口最小宽度建议至少保留文字部分的…加上右侧"）。
MIN_PANE_WIDTH = 190
#: 封顶：左右分屏三个窗格并排时，也不该比屏幕还宽
MAX_PANE_MIN_WIDTH = 240

#: 状态文字与颜色（颜色统一取自 app.ui.theme 的状态色表，R2）
STATE_COLORS = theme_tokens.status_colors()

STATE_TEXTS = {
    ProcessManager.STATE_IDLE: "未启动",
    ProcessManager.STATE_STARTING: "启动中…",
    ProcessManager.STATE_RUNNING: "运行中",
    ProcessManager.STATE_STOPPING: "停止中…",
    ProcessManager.STATE_STOPPED: "已停止",
    ProcessManager.STATE_FAILED: "异常",
}

def collect_pane_widgets(host: Optional[QWidget]) -> List["PaneWidget"]:
    """递归收集容器里的所有 PaneWidget（按**真实界面顺序**）。

    ⚠️ 真机 2026-12-05：原来用 `findChildren(...)` 收集 ✗ —— Qt 文档明确写
    "顺序不保证" ✅，于是诊断脚本里"控件顺序反了"的结论可能是**假象** ✗。
    现在按 splitter 子项索引 / 布局子项顺序遍历 ✅ = 眼睛看到的顺序 ✅
    """
    if host is None:
        return []
    if isinstance(host, PaneWidget):
        return [host]

    result: List["PaneWidget"] = []
    if isinstance(host, QSplitter):
        for index in range(host.count()):
            child = host.widget(index)
            if child is not None:
                result.extend(collect_pane_widgets(child))
        return result

    layout = host.layout()
    if layout is not None:
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is not None:
                result.extend(collect_pane_widgets(widget))
        if result:
            return result

    for child in host.children():
        if isinstance(child, (PaneWidget, QSplitter)):
            result.extend(collect_pane_widgets(child))
    return result

def collect_splitter_orientations(host: Optional[QWidget]) -> List[str]:
    """按层级读出所有 splitter 的方向（"h" / "v"），供自检与调试使用。"""
    names: List[str] = []

    def walk(widget: QWidget) -> None:
        for splitter in widget.findChildren(
            QSplitter, options=Qt.FindChildOption.FindDirectChildrenOnly
        ):
            names.append(
                "h" if splitter.orientation() == Qt.Orientation.Horizontal else "v"
            )
            walk(splitter)

    if isinstance(host, QSplitter):
        names.append("h" if host.orientation() == Qt.Orientation.Horizontal else "v")
    if host is not None:
        walk(host)
    return names


class BotLogView(ProgramWidget):
    """ProgramWidget 的薄封装：把右键菜单请求转交给所属的 BotTab。"""

    contextMenuRequested = pyqtSignal(str)

    def __init__(
        self,
        program_key: str,
        program_name: str,
        role_text: str = "",
        working_dir: str = "",
        parent: Optional[QWidget] = None,
        max_lines: int = 5000,
        show_toolbar: bool = True,
    ) -> None:
        super().__init__(
            program_name=program_name,
            role_text=role_text,
            working_dir=working_dir,
            parent=parent,
            max_lines=max_lines,
            show_toolbar=show_toolbar,
        )
        self.program_key = program_key
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        #  真机 2026-12-05：右键点在**日志文本区内部**时，弹出来的是 QPlainTextEdit
        #  **自带的默认菜单**（Copy / Select All）✗ —— 它把事件吃掉了，我们自己的菜单
        #  根本没机会出现 ✅。所以编辑器本身也改成自定义菜单，统一走 _on_context_menu。
        try:
            self.editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.editor.customContextMenuRequested.connect(self._on_editor_context_menu)
        except (RuntimeError, AttributeError):
            pass

    def _on_editor_context_menu(self, _pos) -> None:
        """编辑器内部的右键：等价于在日志区右键（坐标用鼠标当前位置）。"""
        self.contextMenuRequested.emit(self.program_key)

    def _on_context_menu(self, pos) -> None:
        #  延迟 import：BotTab 在 bot_tab.py 里，而 bot_tab 反过来 import 本模块，
        #  顶层互相 import 会成环 —— 这里用到时才取一次（2026-10-23 拆分时改）。
        from app.ui.bot_tab import BotTab

        global_pos = self.mapToGlobal(pos)
        self.contextMenuRequested.emit(self.program_key)
        # 由 BotTab 负责弹出菜单（保持动作定义集中在一处）
        parent = self.parent()
        while parent is not None and not isinstance(parent, BotTab):
            parent = parent.parent()
        if isinstance(parent, BotTab):
            parent.show_context_menu(global_pos, key=self.program_key)


def _note_slot_error(where: str, exc: BaseException) -> None:
    """槽里出错时留一行提示（不弹窗、不打断）。

    为什么要有它：拖动分隔条这类高频槽必须兜底（异常冒出去 = PyQt6 终止进程），
    但"悄悄吞掉"会让真因永远查不到。所以退化处理的同时往 stderr 写一行 ——
    用 `python main.py --console` 或管理器自带的控制台就能看到。
    """
    try:
        sys.stderr.write("[界面] {} 出错（已忽略，界面继续）：{}: {}\n".format(
            where, type(exc).__name__, exc))
        sys.stderr.flush()
    except (AttributeError, ValueError, OSError):
        pass


class PaneWidget(QWidget):
    """一个窗格。

    - 单个程序：直接放一个 BotLogView
    - 多个程序：QTabWidget（标签在底部）承载多个 BotLogView，标签文字只显示程序名
    - 标题栏显示"当前程序名（角色）  状态  PID"，右侧是 启动/停止/重启/清空日志
    """

    #: 请求对某个程序执行动作：(manager key, action)
    programAction = pyqtSignal(str, str)
    #: 用户点击窗格（日志区/空白处）：参数为当前 manager key
    activated = pyqtSignal(str)
    #: 请求打开某个目录（转发）
    openDirectoryRequested = pyqtSignal(str)

    #: 窗格级布局请求：(kind) —— 与顶部那一栏的"布局"同一套模板；"__reset__" = 恢复默认
    paneLayoutRequested = pyqtSignal(str)

    #: 窗格级显示模式请求：(program_key, mode)，mode = "single" / "tabs"
    #:   真机 2026-10-23："布局放在窗格标题栏那一块，与程序名绑定，各程序独立"

    def __init__(
        self,
        node: PaneNode,
        bot_id: str,
        programs: Dict[str, Program],
        program_keys: Dict[str, str],
        working_dirs: Dict[str, str],
        parent: Optional[QWidget] = None,
        max_lines: int = 5000,
    ) -> None:
        super().__init__(parent)

        self.node: PaneNode = node
        self.path: str = ""
        self.focused: bool = False
        self._bot_id: str = str(bot_id or "")
        self._max_lines: int = max(50, int(max_lines))
        self._programs: Dict[str, Program] = programs
        self._program_keys: Dict[str, str] = program_keys
        self._working_dirs: Dict[str, str] = working_dirs
        self._views: Dict[str, BotLogView] = {}
        self._tabs: Optional[QTabWidget] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        outer.addWidget(self._build_title_bar())

        if len(node.programs) > 1:
            self._build_tabs(outer)
        else:
            program_id = node.current or (node.programs[0] if node.programs else "")
            if program_id:
                view = self._create_view(program_id, self)
                #  真机 2026-12-05："上下分屏时中间空太多" ✗ —— 元凶就是之前这条
                #  "标签栏等高占位"（`QTabBar.sizeHint()` 会把样式内边距算进去 ✗，
                #  实测能到 40~70px ✗，在窗格底部留出一条空白 ✅）。
                #  那个占位当初只为"单程序实例与多程序实例高度一致" ✗，
                #  需求已经变了（各程序平级 ✅）→ 直接去掉，让日志区填满窗格 ✅
                outer.addWidget(view, 1)

        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._apply_pane_style()
        self.refresh_title()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    def _build_title_bar(self) -> QWidget:
        """标题栏：程序名（角色）+ 状态 + PID，右侧四个小按钮。"""
        bar = QWidget(self)
        bar.setObjectName("paneTitleBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(6)
        # 记住布局：_adopt_count_label 要把日志视图的"行数"标签插进来
        self._title_bar_layout = row

        self.title_label = QLabel("（空窗格）", bar)
        self.title_label.setObjectName("paneTitle")
        font = QFont(bar.font())
        font.setBold(True)
        self.title_label.setFont(font)

        self.status_label = QLabel("", bar)
        self.status_label.setObjectName("paneStatus")

        self.pid_label = QLabel("", bar)
        self.pid_label.setObjectName("panePid")

        # 行数标签：由当前显示的程序窗格"搬"进来（见 _adopt_count_label），
        # 这样窗格标题栏就是**唯一**的一行（真机反馈过"两栏功能重复"）。
        self.count_label = QLabel("", bar)
        self.count_label.setObjectName("paneCount")
        self.count_label.setToolTip("当前日志行数")

        self.start_button = QPushButton("启动", bar)
        self.start_button.setToolTip(
            "只启动本窗格**当前显示**的这个程序\n"
            "（要启停全部程序：用窗格空白处右键菜单，或顶部「启动全部」）"
        )
        self.start_button.clicked.connect(lambda: self._emit_action("start"))

        self.stop_button = QPushButton("停止", bar)
        self.stop_button.setToolTip(
            "只停止本窗格**当前显示**的这个程序（含进程树）\n"
            "（要启停全部程序：用窗格空白处右键菜单，或顶部「停止全部」）"
        )
        self.stop_button.clicked.connect(lambda: self._emit_action("stop"))

        self.restart_button = QPushButton("重启", bar)
        self.restart_button.setToolTip(
            "只重启本窗格**当前显示**的这个程序\n"
            "（要启停全部程序：用窗格空白处右键菜单，或顶部「重启全部」）"
        )
        self.restart_button.clicked.connect(lambda: self._emit_action("restart"))

        self.clear_button = QPushButton("清空日志", bar)
        self.clear_button.setToolTip("清空该窗格里的日志显示")
        self.clear_button.clicked.connect(self.clear_log)

        #  真机 2026-10-23（最终）：多个程序并排时，每个窗格都挂一个「布局」
        #  是多余的 ✗ —— 入口已还原到顶部控制条，这里不再放按钮。
        self.pane_layout_button = None
        self.pane_layout_menu = None

        # ---- 缩略模式（真机 2026-10-05 用户设计）----
        # 现象：左右分屏时，**两个**窗格的标题行都要"显示全"，于是和左侧栏抢宽度：
        # 主分隔条给不了左栏 → 布局互相顶 → Qt 在重排里递归 → 硬崩（没有 traceback）。
        # 上下分屏/单个窗格时标题行有整窗宽度可用，所以不崩。
        #
        # 规则（用户要求）：
        #   · 宽度够 → 四个按钮照旧；
        #   · 宽度不够 → 文字优先，四个按钮**合并成一个「操作 ▾」下拉**；
        #   · 一个字都放不下时，标题自己省略成 "前半…"，鼠标移上去用 tooltip 看全。
        # 关键：只在**跨过阈值的那一次**改可见性（状态没变就返回），否则
        # "改可见性 → 触发重排 → 又改可见性"会变成新的死循环。
        #  真机 2026-10-06：不要自己写 "▼"（用户那边打不出这个字符，而且看着突兀）
        #  —— 按钮挂了菜单之后，**框架自己会画下拉箭头**，这里只写"操作"两个字。
        self.actions_button = QPushButton("操作", bar)
        self.actions_button.setToolTip(
            "本窗格当前程序的：启动 · 停止 · 重启 · 清空日志")
        self._actions_menu = QMenu(self.actions_button)
        for text, tip, key in (
            ("启动", "只启动本窗格当前显示的这个程序", "start"),
            ("停止", "只停止本窗格当前显示的这个程序", "stop"),
            ("重启", "只重启本窗格当前显示的这个程序", "restart"),
        ):
            action = QAction(text, self._actions_menu)
            action.setToolTip(tip)
            action.triggered.connect(
                lambda _checked=False, k=key: self._emit_action(k))
            self._actions_menu.addAction(action)
        clear_action = QAction("清空日志", self._actions_menu)
        clear_action.triggered.connect(self.clear_log)
        self._actions_menu.addAction(clear_action)
        self.actions_button.setMenu(self._actions_menu)
        self.actions_button.setMaximumHeight(22)
        self.actions_button.setVisible(False)      # 默认宽度够，先不显示

        row.addWidget(self.title_label, 1)     # 1 = 标题吃掉剩余空间（见下面的说明）
        row.addWidget(self.status_label)
        row.addWidget(self.pid_label)
        row.addWidget(self.count_label)
        #  ⚠️ 这里**不能**再 addStretch(1)：上一步给标题设了 Ignored 尺寸策略
        #  （不按文字宽度索要空间，避免左右分屏抢宽度），而 Ignored 的控件在
        #  布局里"给多少用多少" —— 如果此时还有个 stretch 抢剩余空间，标题就会
        #  被分到 **0 宽**，整行文字全空（真机 2026-10-05 截图："操作左边没有文字"）。
        #  现在把 stretch 去掉、让标题自己带 stretch=1，剩余空间就归标题。
        for button in (self.start_button, self.stop_button, self.restart_button,
                       self.clear_button):
            button.setMaximumHeight(22)
            # 允许被压窄：按钮不许把窗格的最小宽度顶起来（那是"抢宽度"的根源）
            button.setMinimumWidth(0)
            row.addWidget(button)
        row.addWidget(self.actions_button)
        # 标题：宽度随布局、放不下就裁掉（鼠标移上去有完整 tooltip）
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                       QSizePolicy.Policy.Preferred)
        # 状态 / PID / 行数：都很短（"已停止"、"PID 35888"、"46 行"），
        # 用默认策略即可 —— 它们的索要空间很小，不会造成抢宽度，但必须看得见。
        for label in (self.status_label, self.pid_label, self.count_label):
            label.setMinimumWidth(0)
        self._compact = False
        self._min_width_applied = -1
        self._apply_min_width()          # 至少能显示 "…" + 状态 + 「操作 ▾」
        return bar

    def _emit_pane_layout(self, kind: str) -> None:
        """窗格标题栏的「布局 ▾」：把模板名发出去（由 BotTab 转给主窗口执行）。"""
        if kind:
            self.paneLayoutRequested.emit(kind)

    #: 缩略模式阈值（"标题只能显示 3 个汉字 + 一个省略号"时的窗格宽度）。
    #: 真机要求（2026-10-05）：**四个操作按钮的优先级更高** —— 先压标题，
    #: 直到标题只剩 3 个汉字 + "…"，这时才把四个按钮合并成一个「操作 ▾」。
    #: 所以阈值不是写死的像素，而是按当前字体/按钮实际宽度**算**出来的。
    TITLE_MIN_CHARS = 3

    def _compact_threshold(self) -> int:
        """算出"标题只剩 3 个汉字 + …"时窗格的总宽度（超过它就该缩略了）。"""
        try:
            metrics = self.title_label.fontMetrics()
            one_char = metrics.horizontalAdvance("汉") or 12
            title_min = one_char * self.TITLE_MIN_CHARS + metrics.horizontalAdvance("…")
            fixed = 0
            for label in (self.status_label, self.pid_label, self.count_label):
                fixed += max(0, label.sizeHint().width()) + 8
            for button in (self.start_button, self.stop_button, self.restart_button,
                           self.clear_button):
                fixed += max(0, button.sizeHint().width()) + 8
            return int(fixed + title_min + 24)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return 430

    def _apply_min_width(self) -> None:
        """给窗格一个最小宽度：至少能显示 "…" + 状态 + 「操作 ▾」（用户要求）。

        真机要求（2026-10-05）：
        > "日志区域窗口最小宽度建议至少保留文字部分的…加上右侧，
        >   即左侧文字部分至少显示…"

        做法：按当前字体/控件实际宽度算出"刚好放得下 …+状态+操作▾"的宽度，
        用 setMinimumWidth 交给 Qt —— 分隔条再也压不到它以下，窗口不够宽时
        Qt 会自动把窗口撑到这个下限（高度不动）。
        ⚠️ 只在数值**变化**时设置，避免"设最小宽度 → 触发重排 → 又设"的循环；
        并且封顶（3 个窗格并排时也不至于比屏幕还宽）。
        """
        label = getattr(self, "status_label", None)
        button = getattr(self, "actions_button", None)
        if label is None or button is None:
            return
        try:
            metrics = self.title_label.fontMetrics()
            dots = metrics.horizontalAdvance("…") + 8          # 标题至少留下 "…"
            #  真机 2026-10-06：最小宽度要能同时放下
            #  "…" + 状态（运行中）+ PID 数字 + 「操作」按钮（自带下拉箭头）
            pid = max(0, self.pid_label.sizeHint().width())
            fixed = (dots
                     + max(0, label.sizeHint().width())
                     + pid
                     + max(0, button.sizeHint().width())
                     + 36)                                     # 间距与边距
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        fixed = int(min(max(fixed, MIN_PANE_WIDTH), MAX_PANE_MIN_WIDTH))
        if fixed != getattr(self, "_min_width_applied", -1):
            self._min_width_applied = fixed
            self.setMinimumWidth(fixed)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        """窗格大小变化：先更新标题省略，再按宽度切换缩略模式。"""
        super().resizeEvent(event)
        try:
            self._apply_title_elide()
            self._update_compact_mode(event.size().width())
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return

    def _apply_title_elide(self) -> None:
        """标题放不下时显示成 "前半…"（QLabel 自己不会省略，得手动算）。

        鼠标移上去的 tooltip 里始终是**完整**标题（见 refresh_title），
        满足"移到缩略文本上能看到完整内容"。

        ⚠️ 真机 2026-10-23："刚启动时程序名会出现意外省略，调整窗口大小后恢复" ——
        启动瞬间布局还没算完，`label.width()` 极小（甚至只有几十像素），
        用这个宽度去省略就会省过头 ✗。所以：
          · 宽度小到不合理（< 24px）时**先不省略**，等布局稳定再算；
          · refresh_title 里再用 QTimer.singleShot(0, ...) 补算一次
            （那时布局已经完成 ✅）。
        """
        label = getattr(self, "title_label", None)
        full = getattr(self, "_full_title", "")
        if label is None or not full:
            return
        width = label.width()
        if width < 24:
            # 布局还没完成：此刻的宽度不可信，宁可先显示完整标题
            if label.text() != full:
                label.setText(full)
            return
        try:
            metrics = label.fontMetrics()
            shown = metrics.elidedText(full, Qt.TextElideMode.ElideRight,
                                       max(16, width - 2))
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        if shown != label.text():
            label.setText(shown)

    def _update_compact_mode(self, width: int) -> None:
        """宽度不够就收起四个按钮、只留「操作 ▾」（状态没变就直接返回）。"""
        if not hasattr(self, "actions_button"):
            return
        if width <= 0:
            return
        threshold = self._compact_threshold()
        if not self._compact and width < threshold:
            self._compact = True
        elif self._compact and width > threshold + 40:      # 滞回，避免边界抖动
            self._compact = False
        else:
            return                                    # 状态没变：什么都不做（防止循环）
        for button in (self.start_button, self.stop_button, self.restart_button,
                       self.clear_button):
            button.setVisible(not self._compact)
        self.actions_button.setVisible(self._compact)
        # 按钮显隐会改变标题可用宽度，立刻重算一次省略与最小宽度
        self._apply_title_elide()
        self._apply_min_width()

    def _tab_bar_height(self) -> int:
        """底部标签栏的高度（给单程序窗格的占位块用，保证两边日志框一样大）。

        真机 2026-10-23：单程序实例与多程序实例的日志区差 ~25px，就是标签栏占的。
        这里用 QTabBar 的 sizeHint 量出来，主题/字体变了也能跟着变 ✅
        """
        try:
            from PyQt6.QtWidgets import QTabBar
            bar = QTabBar(self)
            bar.setDocumentMode(True)
            height = bar.sizeHint().height()
            bar.deleteLater()
            return max(20, int(height))
        except (RuntimeError, ImportError, AttributeError):
            return 26

    def _build_tabs(self, outer: QVBoxLayout) -> None:
        """多程序：底部标签页承载各自的日志视图。"""
        tabs = QTabWidget(self)
        tabs.setObjectName("paneTabs")
        tabs.setTabPosition(QTabWidget.TabPosition.South)
        tabs.setDocumentMode(True)
        tabs.setMovable(False)
        tabs.setUsesScrollButtons(True)
        for program_id in self.node.programs:
            view = self._create_view(program_id, tabs)
            tabs.addTab(view, self._short_label(program_id))
        tabs.currentChanged.connect(lambda _index: self._on_tab_changed())
        self._tabs = tabs
        outer.addWidget(tabs, 1)

        index = self._index_of(self.node.current or self.node.programs[0])
        if index >= 0:
            tabs.blockSignals(True)
            tabs.setCurrentIndex(index)
            tabs.blockSignals(False)

    def _create_view(self, program_id: str, parent: QWidget) -> BotLogView:
        """为一个程序建立日志视图。"""
        program = self._programs.get(self._key_of(program_id))
        key = self._key_of(program_id)
        view = BotLogView(
            program_key=key,
            program_name=program.name if program is not None else program_id,
            #  不传角色：标题里不再出现「（主程序）」✗（2026-12-05 各程序平级）
            role_text="",
            working_dir=self._working_dirs.get(program_id, ""),
            parent=parent,
            max_lines=self._max_lines,
            show_toolbar=False,
        )
        view.contextMenuRequested.connect(self._on_view_context_menu)
        view.openDirectoryRequested.connect(self.openDirectoryRequested.emit)
        # 把程序窗格的"行数"标签并进本窗格标题栏（唯一一行）
        self._adopt_count_label(view)
        # 点击日志区 = 把焦点切到本窗格
        view.editor.installEventFilter(self)
        self._views[key] = view
        return view

    def _adopt_count_label(self, view) -> None:
        """把某个日志视图的"行数"标签搬进本窗格标题栏。

        真机反馈："图片中框住的这两栏功能上是有重复的，建议合并" ——
        窗格标题栏已有 程序名/状态/PID/启停按钮，只缺行数；而日志视图自己也有一行
        （程序名 + 状态 + 行数）。合并方式：

          · 日志视图的那一行在窗格里只剩"行数"（程序名/状态已隐藏，见 ProgramWidget）；
          · 行数标签**搬进窗格标题栏**，于是屏幕上只剩一行。

        标签对象仍归日志视图所有（``view.count_label`` 照旧可用、照旧被
        ``_update_count_label()`` 更新），只是换了父控件。
        """
        try:
            label = view.take_count_label()
        except (AttributeError, RuntimeError):
            label = None
        if label is None:
            return
        layout = getattr(self, "_title_bar_layout", None)
        if layout is not None:
            # 插到占位标签原来的位置，再把占位标签摘掉（避免布局里留个空项）
            index = layout.indexOf(self.count_label)
            if index >= 0:
                layout.insertWidget(index, label)
                layout.removeWidget(self.count_label)
                self.count_label.setParent(None)
        self.count_label = label
        label.show()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt 命名)
        """点击日志编辑器时把焦点切到本窗格 —— **仅左键** ✅

        真机 2026-12-05：这里原来对**任何按键**都发 activated ✗ ——
        右键点日志区也会先"跳转"✗ → 触发按程序重排 ✗ → 视图重建 ✗ →
        右键菜单落空 ✗（所以"单次右键失效、点两下却可以" ✅）
        """
        try:
            if event.type() == QEvent.Type.MouseButtonPress:
                getter = getattr(event, "button", None)
                pressed = getter() if callable(getter) else None
                if pressed == Qt.MouseButton.LeftButton:
                    self.activated.emit(self.current_key())
        except (AttributeError, RuntimeError):
            return False
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        """点击窗格空白处也算聚焦 —— **仅左键** ✅

        真机 2026-12-05：右键也会发 activated ✗ →
          ① 右键非当前窗格会"跳转"到它 ✗
          ② 跳转会触发按程序重排 → 重建视图 → 冒出来的右键菜单落在已销毁的控件上 ✗
             （所以"分屏时右键唤不出菜单" ✅）
        改成只在左键时发 ✅
        """
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.current_key())
        super().mousePressEvent(event)

    # ------------------------------------------------------------------
    # 基本信息
    # ------------------------------------------------------------------

    def keys(self) -> List[str]:
        """本窗格内所有程序的 manager key（按标签顺序）。"""
        return [self._key_of(program_id) for program_id in self.node.programs]

    def program_ids(self) -> List[str]:
        """本窗格内所有程序的 id。"""
        return list(self.node.programs)

    def has_tabs(self) -> bool:
        """是否是多程序子标签窗格。"""
        return self._tabs is not None and self._tabs.count() > 1

    def view(self, key: str) -> Optional[BotLogView]:
        """按 key 取本窗格内的日志视图。"""
        return self._views.get(key)

    def views(self) -> List[BotLogView]:
        """本窗格内所有日志视图。"""
        return list(self._views.values())

    def contains(self, key: str) -> bool:
        """本窗格是否包含该 manager key。"""
        return key in self._views

    def current_program_id(self) -> str:
        """当前显示的程序 id（多标签时取当前标签）。"""
        if self._tabs is not None:
            index = self._tabs.currentIndex()
            if 0 <= index < len(self.node.programs):
                return self.node.programs[index]
        return self.node.current or (self.node.programs[0] if self.node.programs else "")

    def current_key(self) -> str:
        """当前显示程序的 manager key。"""
        return self._key_of(self.current_program_id())

    def title_for(self, program_id: str) -> str:
        """标题文字：**只放程序名**（空窗格给个占位）。

        真机 2026-12-05：去掉「（主程序）/（副程序）」后缀 ✗ —— 同一实例内各程序
        等级一致 ✅，标题里再标角色只会误导 ✅
        """
        program = self._programs.get(self._key_of(program_id)) if program_id else None
        if program is None:
            return "（空窗格）"
        return program.name or program_id

    def _short_label(self, program_id: str) -> str:
        """标签页文字（只放程序名，避免标签过长）。

        真机 2026-12-05：去掉「★ 」前缀 ✗ —— 各程序平级，不再标 primary ✅
        """
        program = self._programs.get(self._key_of(program_id))
        return program.name if program is not None else program_id

    def _is_primary(self, program_id: str) -> bool:
        """保留这个方法：现在只表示"打开窗口时默认先显示谁" ✅"""
        program = self._programs.get(self._key_of(program_id))
        return bool(program is not None and program.role == ROLE_PRIMARY)

    def _key_of(self, program_id: str) -> str:
        """程序 id -> manager key（优先查映射，找不到时按约定拼一个）。"""
        key = self._program_keys.get(program_id)
        if key:
            return key
        return build_manager_key(self._bot_id, program_id)

    def _index_of(self, program_id: str) -> int:
        try:
            return self.node.programs.index(program_id)
        except ValueError:
            return -1

    # ------------------------------------------------------------------
    # 交互
    # ------------------------------------------------------------------

    def _emit_action(self, action: str) -> None:
        """把**当前显示的那个程序**的 启动/停止/重启 请求交给主窗口。

        真机事故（很危险）：这里原来写的是 ``for key in self.keys()`` ——
        把窗格内**所有**程序都启停了一遍。于是：

            窗格标题写着「Ollama 服务（副程序）」，点它的「停止」
            → 整个 ATRI 实例下的所有程序一起被停掉

        用户实测反馈就是这个现象。窗格的按钮语义必须与标题一致：
        标题显示哪个程序，按钮就只作用在哪个程序上（"启动该窗格里的程序"这个
        tooltip 指的是"窗格里正在看的那个程序"）。

        多程序窗格要操作全部时，用窗格标题栏右键菜单里的「启动/停止/重启 全部」
        （见 ``_on_pane_context_menu``），那是显式的整体操作。
        """
        key = self.current_key()
        if not key:
            return
        self.programAction.emit(key, action)

    def _on_tab_changed(self) -> None:
        """标签切换：同步 node.current、刷新标题、上报焦点。"""
        program_id = self.current_program_id()
        if program_id:
            self.node.current = program_id
        self.refresh_title()
        self.activated.emit(self.current_key())

    def _on_view_context_menu(self, key: str) -> None:
        """日志区右键：复制 / 清空 / 日志字号。

        真机 2026-12-05：字号之前只有 Ctrl +/-/0 与「布局」菜单两处入口，
        鼠标用户找不到 ✗ —— 这里补一个贴着日志区的右键菜单 ✅。
        """
        view = self._views.get(key) if key else None
        if view is None:
            view = self._views.get(self.current_key(), None)
        menu = QMenu(self)
        try:
            copy_action = QAction("复制全部日志", menu)
            copy_action.triggered.connect(
                lambda: QApplication.clipboard().setText(
                    (view.editor.toPlainText() if view is not None
                     and hasattr(view, "editor") else ""))
            )
            copy_action.setEnabled(view is not None)
            menu.addAction(copy_action)
            clear_action = QAction("清空该程序日志", menu)
            clear_action.triggered.connect(
                (lambda: view.clear_log()) if view is not None else (lambda: None))
            clear_action.setEnabled(view is not None)
            menu.addAction(clear_action)

            menu.addSeparator()
            size = 10
            if view is not None:
                try:
                    size = int(view.log_font_size())
                except (RuntimeError, AttributeError, TypeError, ValueError):
                    size = 10
            header = QAction("日志字号：{} pt".format(size), menu)
            header.setEnabled(False)
            menu.addAction(header)
            for label, delta in (("加大（Ctrl +）", 1), ("减小（Ctrl -）", -1)):
                action = QAction(label, menu)
                action.setEnabled(view is not None)
                if view is not None:
                    action.triggered.connect(
                        lambda _checked=False, d=delta, v=view: v.set_log_font_size(
                            int(v.log_font_size()) + d))
                menu.addAction(action)
            reset = QAction("重置为默认字号", menu)
            reset.setEnabled(view is not None)
            if view is not None:
                reset.triggered.connect(lambda: view.set_log_font_size(10))
            menu.addAction(reset)
            menu.exec(QCursor.pos())
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        finally:
            menu.deleteLater()

    def select_program(self, program_id: str) -> bool:
        """切到指定程序的标签（用于左栏单击跳转）。"""
        index = self._index_of(program_id)
        if index < 0:
            return False
        if self._tabs is not None:
            self._tabs.blockSignals(True)
            self._tabs.setCurrentIndex(index)
            self._tabs.blockSignals(False)
        self.node.current = program_id
        self.refresh_title()
        return True

    # ------------------------------------------------------------------
    # 状态与主题
    # ------------------------------------------------------------------

    def refresh_title(self, states: Optional[Dict[str, str]] = None) -> None:
        """刷新标题、状态文字与 PID（states 为 key -> 状态，另含 key#pid）。"""
        program_id = self.current_program_id()
        title = self.title_for(program_id)
        # 完整标题留着：窄的时候显示省略版（"前半…"），鼠标移上去看完整 tooltip
        self._full_title = title
        self._apply_title_elide()
        #  启动/重建时布局还没完成（label.width() 不可信），下一个事件循环再算一次 ——
        #  真机 2026-10-23："刚启动时程序名会出现意外省略，调整窗口大小后恢复"。
        QTimer.singleShot(0, self._apply_title_elide)
        tooltip = [title]
        if len(self.node.programs) > 1:
            tooltip.append("本窗格含 {} 个程序，用底部标签切换".format(len(self.node.programs)))
        self.title_label.setToolTip("\n".join(tooltip))

        state_map = states or {}
        key = self.current_key()
        state = state_map.get(key, ProcessManager.STATE_STOPPED)
        color = STATE_COLORS.get(state, theme_tokens.COLOR_IDLE)
        text = STATE_TEXTS.get(state, state)
        self.status_label.setText("● {}".format(text))
        self.status_label.setStyleSheet("color: {};".format(color))

        pid = state_map.get("{}#pid".format(key), "")
        self.pid_label.setText("PID {}".format(pid) if pid else "")
        self.pid_label.setStyleSheet("color: {};".format(muted_text_color(self)))

        # 多程序时顺带刷新标签文字（状态点只在标题栏显示，标签保持干净）
        if self._tabs is not None:
            for index, item in enumerate(self.node.programs):
                text_item = self._short_label(item)
                if self._tabs.tabText(index) != text_item:
                    self._tabs.setTabText(index, text_item)

    def set_status_text(self, text: str, color: str = "") -> None:
        """直接设置状态文字（供 BotTab 汇总用）。"""
        self.status_label.setText("● {}".format(text) if text else "")
        if color:
            self.status_label.setStyleSheet("color: {};".format(color))

    def clear_log(self) -> None:
        """清空本窗格内所有日志视图。"""
        for view in self._views.values():
            view.clear_log()

    def append_log(self, key: str, text: object) -> bool:
        """把日志写进对应视图；不属于本窗格时返回 False。"""
        view = self._views.get(key)
        if view is None:
            return False
        view.append_log(text)
        return True

    def apply_theme(self) -> None:
        """主题变化：刷新本窗格内所有日志视图与焦点边框。"""
        for view in self._views.values():
            try:
                view.apply_theme()
            except (RuntimeError, AttributeError):
                continue
        self.set_focused(self.focused)

    def set_focused(self, focused: bool) -> None:
        """设置焦点高亮（QSS 依据 focused 动态属性着色）。"""
        self.focused = bool(focused)
        self.setProperty("focused", self.focused)
        self._apply_pane_style()
        try:
            self.update()
        except RuntimeError:
            pass

    def _apply_pane_style(self) -> None:
        """套用窗格样式（标题栏底色 / 分隔线 / 焦点边框，颜色来自 app.ui.theme）。"""
        try:
            self.setStyleSheet(theme_tokens.pane_qss(self))
        except (RuntimeError, AttributeError):
            pass


@dataclass
class PaneHandle:
    """一个窗格的公开信息。"""

    path: str = ""
    programs: List[str] = field(default_factory=list)
    keys: List[str] = field(default_factory=list)
    current: str = ""
    widget: Optional[PaneWidget] = None

    @property
    def program_count(self) -> int:
        return len(self.programs)

    @property
    def has_tabs(self) -> bool:
        return self.program_count > 1
