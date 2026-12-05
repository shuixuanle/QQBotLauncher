# -*- coding: utf-8 -*-
"""左侧竖栏导航（从 main_window.py 拆出来的第 4b 步，2026-10-23）。

这里是 MainWindow 的一部分方法（**mixin**），行为与拆分前完全一致：
    · 建树 / 刷新 / 还原选中（_build_nav / _refresh_nav / _restore_nav_selection）
    · 条目文字、状态点、图钉、tooltip
    · 单击 / 双击 / 右键菜单 / 底部三个按钮（打开·停止·关闭窗口）
    · 折叠展开、宽度记忆与恢复、最小宽度（至少放得下顶部两个按钮）
    · 刷新节流（_schedule_nav_refresh / _flush_nav_refresh）

公用件在 app/ui/nav_support.py（宽度常量、角色、状态格式化、BotStatus 等）。
"""

import os
from pathlib import Path
from typing import Dict, List, Optional

from PyQt6.QtCore import QItemSelectionModel, Qt, QTimer
from PyQt6.QtGui import QAction, QBrush, QColor, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import layout as layout_model
from app.config import PROJECT_ROOT, ROLE_PRIMARY, Bot
from app.ui import theme as theme_tokens
from app.ui.nav_support import (
    BOT_STATUS_COLORS,
    BOT_STATUS_DOTS,
    BOT_STATUS_TEXTS,
    DEFAULT_NAV_WIDTH,
    MAX_NAV_WIDTH,
    MIN_NAV_WIDTH,
    NAV_FOCUS_MARK,
    NAV_OPEN_MARK,
    ROLE_NAV_BOT_ID,
    ROLE_NAV_FOCUSED,
    ROLE_NAV_OPENED,
    ROLE_NAV_PROGRAM_KEY,
    BotStatus,
    bot_status_color,
    bot_status_dot,
    format_bot_status,
    format_program_status_color,
    format_program_status_line,
    nav_bot_prefix,
    nav_program_prefix,
    settings_bool,
)
from app.ui.settings_keys import (
    SETTINGS_NAV_COLLAPSED,
    SETTINGS_NAV_EXPANDED,
    SETTINGS_NAV_SPLIT,
)


class NavPanelMixin:
    """主窗口的左侧导航半边（由 MainWindow 继承）。"""

    def _build_nav(self) -> QWidget:
        """左侧竖栏：按钮行 + 机器人/程序两级树 + 底部按钮 + 提示。"""
        panel = QWidget(self.central_splitter)
        panel.setObjectName("navPanel")
        #  先用常量兜底；真正的下限在 _nav_min_width()（按顶部两个按钮算），
        #  由 _restore_nav_state() 应用（真机 2026-10-06：按钮不能左右被遮）
        panel.setMinimumWidth(MIN_NAV_WIDTH)
        panel.setStyleSheet(self._nav_style_sheet())
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # ---- 顶部按钮行（与简图一致）----
        top_row = QHBoxLayout()
        top_row.setSpacing(4)
        self.nav_list_button = QPushButton("查看已有 bot", panel)
        self.nav_list_button.setToolTip("打开「查看已有 bot」对话框（Ctrl+B），管理全部机器人")
        self.nav_list_button.clicked.connect(self.open_bot_list_dialog)

        self.nav_new_button = QPushButton("编辑或新建 bot", panel)
        self.nav_new_button.setToolTip("新建机器人；选中某个机器人时可直接编辑它")
        self.nav_new_button.clicked.connect(self._on_nav_new_or_edit)

        top_row.addWidget(self.nav_list_button)
        top_row.addWidget(self.nav_new_button)
        layout.addLayout(top_row)
        #  真机要求（2026-10-06）："左侧栏的两个按钮至少能完全显示" ——
        #  按两个按钮的**实际需要宽度**算出左栏的最小宽度（按钮并排 + 间距 + 边距），
        #  和 MIN_NAV_WIDTH 取较大者交给面板：分隔条再也压不到"按钮被裁"的程度，
        #  窗口不够宽时会被自动撑到这个下限（高度不变）。
        try:
            #  真机 2026-10-06："【编辑和新建 bot】左右两边都有一点被遮住了" ——
            #  之前只算了按钮本身的宽度，漏掉了**布局边距**与按钮内边距，
            #  所以左右各少一点点。这里把面板边距、行间距、按钮自身的内边距
            #  全都算进去，再留 24px 余量。
            margins = layout.contentsMargins()
            buttons_need = (self.nav_list_button.sizeHint().width()
                            + self.nav_new_button.sizeHint().width()
                            + top_row.spacing()
                            + margins.left() + margins.right()
                            + 24)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            buttons_need = 0
        panel.setProperty("navButtonsWidth", int(buttons_need))

        # ---- 机器人 / 程序两级树 ----
        self.nav_tree = QTreeWidget(panel)
        self.nav_tree.setObjectName("navTree")
        self.nav_tree.setHeaderHidden(True)
        self.nav_tree.setColumnCount(1)
        self.nav_tree.setIndentation(14)
        self.nav_tree.setRootIsDecorated(True)
        self.nav_tree.setUniformRowHeights(True)
        self.nav_tree.setAnimated(False)
        self.nav_tree.setExpandsOnDoubleClick(False)
        self.nav_tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        #  真机事故（2026-10-05）：左栏被拖窄之后，列表里带长名字的条目**横向滚动**了，
        #  看上去只剩每行的尾巴（"……序 · 未运行"），底部按钮也被切。这里关掉横向滚动，
        #  超长名字改用右侧省略号显示 —— 条目永远从左边开始，看得懂。
        self.nav_tree.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.nav_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nav_tree.customContextMenuRequested.connect(self._on_nav_context_menu)
        self.nav_tree.itemSelectionChanged.connect(self._on_nav_selection_changed)
        # 步骤 3：左键单击任意条目即打开对应窗口（Ctrl/Shift 单击只选中不打开）
        self.nav_tree.currentItemChanged.connect(self._on_nav_current_changed)
        self.nav_tree.itemDoubleClicked.connect(self._on_nav_double_clicked)
        self.nav_tree.itemExpanded.connect(lambda _item: self._save_nav_expanded())
        self.nav_tree.itemCollapsed.connect(lambda _item: self._save_nav_expanded())
        layout.addWidget(self.nav_tree, 1)

        # ---- 底部按钮行（作用于选中项）----
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(4)
        self.nav_open_button = QPushButton("打开", panel)
        self.nav_open_button.setToolTip("打开选中机器人的窗口")
        self.nav_open_button.clicked.connect(lambda: self._nav_action("open"))

        self.nav_stop_button = QPushButton("停止", panel)
        self.nav_stop_button.setToolTip("停止选中机器人正在运行的程序")
        self.nav_stop_button.clicked.connect(lambda: self._nav_action("stop"))

        #  标签只用两个字：三个按钮并排时，"关闭窗口"四个字会把左栏的**最小宽度**
        #  撑到 230px 左右 —— 于是左栏拖不窄，被切的时候按钮也跟着缺一截
        #  （真机 2026-10-05："左侧栏无法调整宽度，然后出现显示错误"）。完整含义放提示里。
        self.nav_close_button = QPushButton("关闭", panel)
        self.nav_close_button.setToolTip("关闭选中机器人的窗口（程序继续在后台运行）")
        self.nav_close_button.clicked.connect(lambda: self._nav_action("close_window"))

        bottom_row.addWidget(self.nav_open_button)
        bottom_row.addWidget(self.nav_stop_button)
        bottom_row.addWidget(self.nav_close_button)
        # 允许被压窄：不给按钮设最小宽度，QHBoxLayout 才不会把面板顶住
        for button in (self.nav_open_button, self.nav_stop_button, self.nav_close_button):
            button.setMinimumWidth(0)
        layout.addLayout(bottom_row)

        # ---- 提示行 ----
        self.nav_hint_label = QLabel("单击机器人打开窗口", panel)
        self.nav_hint_label.setStyleSheet(theme_tokens.dialog_hint_qss(panel))
        self.nav_hint_label.setWordWrap(True)
        layout.addWidget(self.nav_hint_label)
        return panel

    def _refresh_nav(self) -> None:
        """按配置重建左侧列表：每个机器人一个节点，下面挂程序状态。

        修 1：重建会 ``tree.clear()`` 掉所有行，因此**先记下当前高亮的是哪一行**，
        重建完立刻恢复（程序行优先，其次机器人行）。否则任何一次全量重建
        （例如状态去抖触发的刷新）都会把用户刚点出来的高亮抹掉 ——
        这正是"单击程序行后高亮又跳回去/消失"的根因。
        """
        tree = getattr(self, "nav_tree", None)
        if tree is None:
            return

        # 重建前：记下当前高亮行与应有的高亮行
        previous_program = self._nav_active_program_key or self._nav_selected_program_key()
        previous_bot = (
            self._nav_active_bot_id or self._nav_selected_bot_id() or self._current_bot_id()
        )
        self._nav_rebuild_count += 1
        self._nav_debug_log(
            "refresh_nav 开始：上次高亮 program={!r} bot={!r}".format(
                previous_program, previous_bot
            )
        )

        self._nav_guard = True
        try:
            tree.blockSignals(True)
            expanded = set(self._nav_expanded_state())
            tree.clear()
            self._nav_items = {}

            focused_key = self._nav_focus_marker_key()
            opened_ids = set(self._tabs.keys())

            for status in self.bot_status_list():
                opened = status.bot_id in opened_ids
                bot_item = QTreeWidgetItem(tree)
                bot_item.setData(0, ROLE_NAV_BOT_ID, status.bot_id)
                bot_item.setData(0, ROLE_NAV_PROGRAM_KEY, "")
                bot_item.setData(0, ROLE_NAV_FOCUSED, False)
                bot_item.setData(0, ROLE_NAV_OPENED, opened)
                bot_item.setText(0, self._nav_bot_text(status))
                bot_item.setToolTip(0, self._nav_bot_tooltip(status))
                font = QFont(tree.font())
                font.setBold(True)
                bot_item.setFont(0, font)
                color = bot_status_color(status)
                if color:
                    bot_item.setForeground(0, QBrush(QColor(color)))
                self._nav_items[status.bot_id] = bot_item

                for key in self._nav_program_keys(status):
                    child = QTreeWidgetItem(bot_item)
                    is_focused = bool(focused_key) and key == focused_key
                    child.setData(0, ROLE_NAV_BOT_ID, status.bot_id)
                    child.setData(0, ROLE_NAV_PROGRAM_KEY, key)
                    child.setData(0, ROLE_NAV_FOCUSED, is_focused)
                    child.setData(0, ROLE_NAV_OPENED, opened)
                    child.setText(0, self._nav_program_text(status, key))
                    child.setToolTip(0, self._nav_program_tooltip(status, key))
                    self._apply_nav_item_roles(child, status, key, is_focused, opened)

                # 默认：窗口已打开的展开；否则沿用上次状态
                item_expanded = status.bot_id in expanded or status.opened
                bot_item.setExpanded(item_expanded)
                if not item_expanded:
                    bot_item.setChildIndicatorPolicy(
                        QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
                    )

            # 修 1：恢复高亮行（这才是"重建后选中项应当是什么"的唯一判据）
            self._restore_nav_selection(previous_bot, previous_program)
        finally:
            tree.blockSignals(False)
            self._nav_guard = False

        if not self._nav_selected_program_key() and not self._nav_selected_bot_id():
            self._nav_rebuild_miss_count += 1
            # 出错时强制记一次日志（不依赖 --nav-debug），便于事后排查
            previous_force = getattr(self, "_nav_debug_force", False)
            self._nav_debug_force = True
            try:
                self._nav_debug_log(
                    "refresh_nav 结束：重建后没有任何选中项"
                    "（rebuild #{}, 目标 bot={!r} program={!r}）".format(
                        self._nav_rebuild_count, previous_bot, previous_program
                    )
                )
            finally:
                self._nav_debug_force = previous_force
        else:
            self._nav_debug_log(
                "refresh_nav 结束：program={!r} bot={!r}".format(
                    self._nav_selected_program_key(), self._nav_selected_bot_id()
                )
            )

        self._update_nav_buttons()
        self._update_nav_hint()

    def _restore_nav_selection(self, bot_id: str, program_key: str) -> bool:
        """把高亮恢复到指定行：程序行优先，其次机器人行（修 1）。

        必须在 ``tree.blockSignals(True)`` 期间调用，避免恢复动作又触发一遍
        打开窗口的逻辑。
        """
        self._nav_active_program_key = ""
        self._nav_active_bot_id = ""
        if not bot_id:
            # 没有目标机器人：至少把"当前窗口"的那一行选出来
            current = self._current_bot_id()
            if current and current in self._nav_items:
                return self._restore_nav_selection(current, "")
            return False

        item = self._nav_items.get(bot_id)
        if item is None:
            return False

        target = None
        if program_key:
            target = self._nav_child_item(item, program_key)
            if target is None and program_key != self._current_focused_key():
                # 记的是旧窗口的程序：换成这个机器人当前的焦点程序行
                target = self._nav_child_item(item, self._nav_program_for_bot(bot_id))
        if target is None:
            # 退一步：至少落到主程序行（第一个程序行），保证"重建 != 丢失高亮"
            keys = [
                str(item.child(index).data(0, ROLE_NAV_PROGRAM_KEY) or "")
                for index in range(item.childCount())
            ]
            keys = [key for key in keys if key]
            if keys:
                target = self._nav_child_item(item, keys[0])

        tree = getattr(self, "nav_tree", None)
        try:
            item.setExpanded(True)
            if target is not None:
                target.setSelected(True)
                if tree is not None:
                    tree.setCurrentItem(
                        target, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect
                    )
                self._nav_active_program_key = str(
                    target.data(0, ROLE_NAV_PROGRAM_KEY) or ""
                )
                self._nav_active_bot_id = bot_id
                return True
            item.setSelected(True)
            if tree is not None:
                tree.setCurrentItem(
                    item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect
                )
            self._nav_active_bot_id = bot_id
            return False
        except (RuntimeError, AttributeError):
            return False

    def _nav_program_keys(self, status: BotStatus) -> List[str]:
        """左侧程序节点顺序 = **用户排的顺序**（配置顺序，可上移/下移）。

        A（真机 2026-12-05）：同一实例内各程序等级一致 ✅ —— 不再把 primary 提到最前 ✗，
        也不再用 ★ 标它 ✅
        """
        return list(status.program_names.keys())

    def _nav_bot_text(self, status: BotStatus) -> str:
        """机器人节点文字，例如 "▌ ● ATRI ［2/3］"（▌ 表示窗口已打开）。"""
        dot = bot_status_dot(status)
        name = status.name or status.bot_id
        opened = self._tabs.get(status.bot_id) is not None
        prefix = nav_bot_prefix(opened)
        if not status.total:
            return "{}{} {} ［无程序］".format(prefix, dot, name)
        return "{}{} {} ［{}］".format(prefix, dot, name, status.counter_text)

    def _nav_program_text(
        self, status: BotStatus, key: str, focused: Optional[bool] = None
    ) -> str:
        """程序节点文字，例如 "▸ ATRI 主程序 · 运行中"（▸ 表示当前正在显示的程序）。

        focused 为 None 时按"全局唯一 ▸"规则现算（整个左栏只会有一行带 ▸）。
        """
        name = status.program_names.get(key, key)
        state = status.program_states.get(key, "")
        state_text = BOT_STATUS_TEXTS.get(state, "未运行")
        if focused is None:
            focused = bool(self._nav_focus_marker_key()) and key == self._nav_focus_marker_key()
        return "{}{} · {}".format(nav_program_prefix(focused), name, state_text)

    def _nav_program_tooltip(self, status: BotStatus, key: str) -> str:
        """程序条目提示：状态 + 角色 + 哪个窗口正在看它。"""
        program = self._programs_of_bot(status.bot_id).get(key)
        lines = [
            format_program_status_line(status, key),
            #  A：不再用"主程序/副程序"区分等级 ✅；primary 只表示"打开窗口时先看它" ✅
            ("打开窗口时默认先显示这个" if status.roles.get(key) == ROLE_PRIMARY
             else "与同实例的其它程序同级"),
        ]
        if program is not None and program.command.strip():
            lines.append("命令：{}".format(program.command.strip()))
        marker = self._nav_focus_marker_key()
        if marker and key == marker:
            lines.append("← 当前正在显示这个程序")
        lines.append("单击＝切到它　右键＝更多操作")
        return "\n".join(lines)

    def _apply_nav_item_roles(
        self,
        item: QTreeWidgetItem,
        status: BotStatus,
        key: str,
        focused: bool,
        opened: bool,
    ) -> None:
        """把一个程序条目的三态视觉刷上去（前缀 / 字重 / 状态色）。"""
        item.setText(0, self._nav_program_text(status, key, focused=focused))
        item.setData(0, ROLE_NAV_FOCUSED, bool(focused))
        item.setData(0, ROLE_NAV_OPENED, bool(opened))
        tree = getattr(self, "nav_tree", None)
        base_font = QFont(tree.font()) if tree is not None else QFont(item.font(0))
        base_font.setBold(bool(focused))
        item.setFont(0, base_font)
        item.setForeground(
            0, QBrush(QColor(format_program_status_color(status, key)))
        )

    def _nav_focus_marker_key(self) -> str:
        """应当带 ▸ 标记的程序 key（全局唯一）。"""
        tab = self.current_tab()
        if tab is not None:
            try:
                shown = tab.focused_program()
            except (RuntimeError, AttributeError):
                shown = ""
            if shown and tab.log_view(shown) is not None:
                return shown
        # 没有打开窗口（或窗口还没定焦点）：跟当前高亮行走
        return self._nav_selected_program_key()

    def _nav_focus_marker_bot_id(self, program_key: str) -> str:
        """▸ 所在程序行属于哪个机器人（找不到返回空串）。"""
        if not program_key:
            return ""
        for bot_id, item in getattr(self, "_nav_items", {}).items():
            if self._nav_child_item(item, program_key) is not None:
                return bot_id
        return ""

    def _apply_nav_focus_marker(self, notify: bool = True) -> bool:
        """按"全局唯一"规则刷新 ▸ 标记，返回是否有变化。

        - 有打开窗口时：标记 = 当前窗口正在显示的程序
        - 没有窗口时：标记 = 当前高亮行（Y：标记跟着高亮）
        - 先把所有机器人、所有程序行的标记清掉，只留命中的那一行
        """
        marker = self._nav_focus_marker_key()
        changed = False
        tree = getattr(self, "nav_tree", None)
        try:
            if tree is not None:
                tree.blockSignals(True)
            for bot_id, item in list(getattr(self, "_nav_items", {}).items()):
                status = self.bot_status_of(bot_id)
                if status is None:
                    continue
                opened = bot_id in self._tabs
                for index in range(item.childCount()):
                    child = item.child(index)
                    key = str(child.data(0, ROLE_NAV_PROGRAM_KEY) or "")
                    if not key:
                        continue
                    focused = bool(marker) and key == marker
                    if bool(child.data(0, ROLE_NAV_FOCUSED)) == focused:
                        continue
                    self._apply_nav_item_roles(child, status, key, focused, opened)
                    changed = True
        except (RuntimeError, AttributeError):
            return False
        finally:
            if tree is not None:
                try:
                    tree.blockSignals(False)
                except RuntimeError:
                    pass
        if changed:
            self._nav_debug_log("focus 标记 -> {!r}".format(marker))
            if notify:
                self._update_nav_hint()
        return changed

    def _mark_nav_focus(
        self, bot_id: str = "", program_key: str = "", notify: bool = True
    ) -> bool:
        """刷新 ▸ 标记（保留旧签名：bot_id 只用于日志，标记本身是全局唯一的）。"""
        if bot_id:
            self._nav_debug_log(
                "mark_nav_focus(bot={!r}, program={!r})".format(bot_id, program_key)
            )
        return self._apply_nav_focus_marker(notify=notify)

    def _nav_bot_tooltip(self, status: BotStatus) -> str:
        """机器人节点提示（含每个程序的状态）。"""
        lines = [format_bot_status(status, with_opened=True), ""]
        for key in self._nav_program_keys(status):
            lines.append("  {}".format(format_program_status_line(status, key)))
        lines.append("")
        lines.append("单击＝打开/切到这个机器人　右键＝更多操作")
        return "\n".join(lines)

    def set_nav_debug(self, enabled: bool) -> None:
        """打开/关闭导航时序诊断日志。"""
        self._nav_debug = bool(enabled)
        if self._nav_debug:
            self._nav_debug_log("=== 导航诊断开始 ===")

    def _nav_debug_log(self, message: str) -> None:
        """记录一条导航时序日志。

        默认只在出错（重建后没有选中项）时写，避免日常运行产生噪音；
        用 ``--nav-debug`` 可以打开完整时序，用于排查"高亮被抹掉"这类竞态。
        """
        if not (self._nav_debug or getattr(self, "_nav_debug_force", False)):
            return
        try:
            from datetime import datetime

            line = "{}  {}".format(
                datetime.now().strftime("%H:%M:%S.%f")[:-3], message
            )
        except (ImportError, ValueError):
            line = str(message)
        self._nav_debug_lines.append(line)
        if len(self._nav_debug_lines) > 400:
            del self._nav_debug_lines[:200]
        try:
            log_path = Path(PROJECT_ROOT) / "nav_debug.log"
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except (OSError, TypeError):
            pass

    def nav_debug_dump(self) -> str:
        """返回已记录的导航时序日志（自检用）。"""
        return "\n".join(self._nav_debug_lines)

    def nav_diagnostics(self) -> Dict[str, int]:
        """导航健壮性计数（自检用）：全量重建次数、重建后丢选中项的次数。"""
        return {
            "rebuild_count": int(getattr(self, "_nav_rebuild_count", 0)),
            "rebuild_miss_count": int(getattr(self, "_nav_rebuild_miss_count", 0)),
        }

    def _nav_expanded_state(self) -> List[str]:
        """上次记录为展开的机器人 id 列表。"""
        raw = self._settings.value(SETTINGS_NAV_EXPANDED, [])
        if isinstance(raw, str):
            return [item for item in raw.split(",") if item]
        if isinstance(raw, (list, tuple)):
            return [str(item) for item in raw]
        return []

    def _save_nav_expanded(self) -> None:
        """记录展开状态。"""
        if self._nav_guard:
            return
        try:
            expanded = [
                bot_id for bot_id, item in self._nav_items.items() if item.isExpanded()
            ]
        except RuntimeError:
            return
        self._settings.setValue(SETTINGS_NAV_EXPANDED, expanded)

    def _nav_item_bot_id(self, item: Optional[QTreeWidgetItem]) -> str:
        if item is None:
            return ""
        return str(item.data(0, ROLE_NAV_BOT_ID) or "")

    def _nav_item_program_key(self, item: Optional[QTreeWidgetItem]) -> str:
        if item is None:
            return ""
        return str(item.data(0, ROLE_NAV_PROGRAM_KEY) or "")

    def _nav_selected_bot_id(self) -> str:
        """当前选中的机器人 id（程序节点会归到它所属的机器人）。"""
        tree = getattr(self, "nav_tree", None)
        if tree is None:
            return ""
        items = tree.selectedItems()
        if not items:
            return ""
        return self._nav_item_bot_id(items[0])

    def _nav_selected_program_key(self) -> str:
        """当前选中的程序 key（选中的是机器人行时返回空串）。"""
        tree = getattr(self, "nav_tree", None)
        if tree is None:
            return ""
        items = tree.selectedItems()
        if not items:
            return ""
        return self._nav_item_program_key(items[0])

    def _on_nav_selection_changed(self) -> None:
        """选中项变化：只更新底部按钮与提示（打开动作由 _on_nav_current_changed 负责）。"""
        if self._nav_guard:
            return
        self._update_nav_buttons()
        self._update_nav_hint()

    def _nav_modifier_held(self) -> bool:
        """是否按住了 Ctrl/Shift（按住时单击只选中、不打开窗口）。"""
        try:
            modifiers = QApplication.keyboardModifiers()
        except (AttributeError, RuntimeError):
            return False
        return bool(
            modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        )

    def _on_nav_current_changed(
        self, current: Optional[QTreeWidgetItem], _previous: Optional[QTreeWidgetItem] = None
    ) -> None:
        """左键单击左侧条目：打开对应窗口并把焦点落到对应程序。

        - 程序条目（如"Ollama 服务"）-> 打开窗口并聚焦该程序的窗格/标签
        - 机器人条目（如"ATRI ［0/3］"）-> 打开窗口并聚焦主程序窗格
        - 按住 Ctrl/Shift -> 只选中，不打开窗口（方便浏览列表）

        **必须延后到鼠标事件处理完成之后再落位**（2026-10 真机 bug）：
        `currentItemChanged` 是在鼠标事件处理**中途**发出的，我们在那一刻调用
        `setSelected()` / `setCurrentItem()` 设好的高亮，会被 Qt 在事件收尾时
        按"被点的那一行"重新覆盖 —— 真机表现就是"点机器人行后高亮仍停在机器人行"，
        而 currentItem 已经是程序行（内部状态对、画面不对）。
        用 `QTimer.singleShot(0, ...)` 把动作排到事件处理之后即可。
        （这也解释了为什么双击与直接调用函数都正常：它们不在鼠标事件中途。）
        """
        if self._nav_guard or current is None:
            return
        self._update_nav_buttons()
        self._update_nav_hint()
        if self._nav_modifier_held():
            self.statusBar().showMessage(
                "已选中（按住 Ctrl/Shift 单击只选中，不打开窗口）", 2500
            )
            return

        # 记下这次要打开的条目：延后执行时若用户又点了别的行，就放弃这次
        target_bot = self._nav_item_bot_id(current)
        target_program = self._nav_item_program_key(current)

        def _deferred() -> None:
            # 期间又发生了一次点击/或列表被重建 -> 交给那次处理
            if self._nav_guard:
                return
            tree = getattr(self, "nav_tree", None)
            if tree is not None:
                node = tree.currentItem()
                if node is not None:
                    now_bot = self._nav_item_bot_id(node)
                    now_program = self._nav_item_program_key(node)
                    if (now_bot, now_program) != (target_bot, target_program):
                        return
            self.open_nav_item(current)

        QTimer.singleShot(0, _deferred)

    def open_nav_item(self, item: Optional[QTreeWidgetItem], scroll: bool = True) -> bool:
        """打开左栏条目对应的窗口（程序条目聚焦该程序，机器人条目聚焦主程序）。

        R1-1：两种情况下橙色高亮都会落到"当前正在看的程序行"（机器人条目＝主程序行）。
        """
        bot_id = self._nav_item_bot_id(item)
        if not bot_id:
            return False
        program_key = self._nav_item_program_key(item)
        if program_key:
            return self.show_program(program_key, scroll=scroll)
        tab = self.show_bot_view(bot_id, focus=True, focus_first=True)
        return tab is not None

    def _on_nav_double_clicked(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        """双击 = **只展开/折叠该节点**，不再打开窗口（2026-10 定稿）。

        背景：早期版本是"双击打开窗口"，后来单击也接上了打开逻辑，于是双击变成
        "打开两次"的冗余行为（幂等所以无害，但看起来像 bug）。现在职责单一：

          · 单击条目      -> 打开窗口 + 聚焦对应程序 + 高亮落位（`_on_nav_current_changed`）
          · 双击条目      -> 展开 / 折叠该机器人节点（只有机器人行有子项）
          · Ctrl/Shift+单击 -> 只选中，不打开

        注意 `setExpandsOnDoubleClick(False)` 已经关掉了 Qt 的默认双击展开，
        所以这里显式切换，行为完全由我们控制。
        """
        if self._nav_guard or item is None:
            return
        if item.childCount() <= 0:
            # 程序行没有子项：双击不做事（避免"双击程序行把窗口关掉"这类误操作）
            return
        item.setExpanded(not item.isExpanded())

    def _nav_action(self, action: str) -> None:
        """左侧底部按钮：作用于选中的机器人（没选中则提示）。"""
        bot_id = self._nav_selected_bot_id() or self._current_bot_id()
        if not bot_id:
            self.statusBar().showMessage("请先在左侧列表里选中一个机器人。", 4000)
            return
        if action == "open":
            # R1-1：左栏底部「打开」也把高亮落到主程序行
            self.show_bot_view(bot_id, focus=True, focus_first=True)
        elif action == "stop":
            self.stop_bot(bot_id)
        elif action == "close_window":
            self.close_bot_window(bot_id, confirm=False)
        elif action == "restart":
            self.restart_bot(bot_id)
        elif action == "start":
            self.start_bot(bot_id)
        self._update_nav_buttons()

    def _on_nav_new_or_edit(self) -> None:
        """「编辑或新建 bot」：选中了某个机器人就编辑它，否则新建。"""
        bot_id = self._nav_selected_bot_id()
        if bot_id and self.config.get_bot(bot_id) is not None:
            self.edit_bot(bot_id)
        else:
            self.new_bot()

    def _update_nav_buttons(self) -> None:
        """按选中项启用/禁用左侧底部按钮。"""
        if getattr(self, "nav_open_button", None) is None:
            return
        bot_id = self._nav_selected_bot_id() or self._current_bot_id()
        has_bot = bool(bot_id) and self.config.get_bot(bot_id) is not None
        opened = bool(bot_id) and bot_id in self._tabs
        running = self._nav_selected_running(bot_id)
        self.nav_open_button.setEnabled(has_bot and not opened)
        self.nav_stop_button.setEnabled(running > 0)
        self.nav_close_button.setEnabled(opened)

    def _nav_selected_running(self, bot_id: str) -> int:
        """选中机器人当前运行中的程序数。"""
        if not bot_id:
            return 0
        status = self.bot_status_of(bot_id)
        return status.running if status is not None else 0

    def _update_nav_hint(self) -> None:
        """左栏底部提示：选中机器人的状态 + 三态符号说明（R1-2）。"""
        if getattr(self, "nav_hint_label", None) is None:
            return
        legend = "{}＝正在看　{}＝窗口已打开".format(NAV_FOCUS_MARK, NAV_OPEN_MARK)
        bot_id = self._nav_selected_bot_id()
        status = self.bot_status_of(bot_id) if bot_id else None
        if status is None:
            self.nav_hint_label.setText(
                "共 {} 个机器人；单击即打开窗口　|　{}".format(
                    len(self.config.bots), legend
                )
            )
            self.nav_hint_label.setToolTip(
                "单击机器人＝打开窗口并把焦点放到主程序\n"
                "单击程序＝切到该程序的日志窗格\n"
                "Ctrl/Shift+单击＝只选中不打开\n"
                "{}＝当前正在看的程序　{}＝该机器人窗口已打开".format(
                    NAV_FOCUS_MARK, NAV_OPEN_MARK
                )
            )
            return
        self.nav_hint_label.setText(
            "{}　|　{}　|　{}".format(
                format_bot_status(status, with_opened=False),
                "窗口已打开" if status.opened else "单击可打开窗口",
                legend,
            )
        )
        self.nav_hint_label.setToolTip(self._nav_bot_tooltip(status))

    def _saved_nav_width(self, fallback: int = DEFAULT_NAV_WIDTH) -> int:
        """上次记忆的左栏宽度（已按 MIN/MAX 夹住；不可用时用 fallback）。

        N5：``nav/split`` 里存的可能是"折叠中的 [0, 宽度]"，直接把 0 拿来用会让
        左栏下次启动后"看起来还在、其实只有一条缝"——所以这里做夹取。
        """
        try:
            saved = self._settings.value(SETTINGS_NAV_SPLIT, None)
            if saved:
                width = int(list(saved)[0])
                if width >= MIN_NAV_WIDTH:
                    return min(max(width, MIN_NAV_WIDTH), MAX_NAV_WIDTH)
        except (TypeError, ValueError, IndexError):
            pass
        return max(MIN_NAV_WIDTH, min(int(fallback), MAX_NAV_WIDTH))

    def _restore_nav_state(self, visible: Optional[bool] = None) -> bool:
        """按 QSettings 还原左栏的"折叠 / 展开 + 宽度"（N5）。

        规则：
          · **默认展开**（没有记录时展开，宽度用默认值）；
          · 上次是折叠的就还原成折叠，并把动作文案同步好；
          · 展开时按记忆宽度恢复，且宽度一定落在 [MIN_NAV_WIDTH, MAX_NAV_WIDTH]。

        本方法是**幂等**的，而且会被延迟调用若干次（见 `_schedule_nav_restore`）：
        构造期间还有 `_restore_settings()`（还原窗口几何）、`show()`、
        `_restore_open_tabs()` 等步骤会重新布局，任何"只在构造时设一次"的可见性
        都可能被后续布局覆盖 —— 真机上出现过"注册表写着展开、启动却折叠"就是这个原因。
        """
        if visible is None:
            try:
                # 注意：注册表里存的是 'true'/'false' 字符串，必须用 settings_bool
                # 解析（bool('false') 是 True —— 这正是"展开记录失效"的根因）。
                visible = not settings_bool(
                    self._settings.value(SETTINGS_NAV_COLLAPSED, False), False
                )
            except (TypeError, ValueError):
                visible = True
        visible = bool(visible)

        panel = getattr(self, "nav_panel", None)
        splitter = getattr(self, "central_splitter", None)
        self._nav_collapsed = not visible

        if panel is not None:
            try:
                if visible:
                    # 展开前先恢复最小宽度，否则 setVisible(True) 时会被压成 0 宽
                    panel.setMinimumWidth(self._nav_min_width())
                panel.setVisible(visible)
            except RuntimeError:
                pass

        if splitter is not None:
            try:
                if visible:
                    width = self._saved_nav_width()
                    total = max(width + 200, splitter.width() or (width + 800))
                    splitter.setSizes([width, max(200, total - width)])
                else:
                    splitter.setSizes(
                        [0, max(200, splitter.width() or 900)]
                    )
            except (RuntimeError, TypeError, ValueError):
                pass

        action = getattr(self, "action_toggle_nav", None)
        if action is not None:
            try:
                action.setText(
                    "展开左侧列表" if self._nav_collapsed else "折叠左侧列表"
                )
            except RuntimeError:
                pass
        # 折叠状态已应用 —— 标签栏要等这一刻之后再决定显示（避免启动时闪一下）
        self._nav_state_applied = True
        self._update_bot_tab_bar_visible()
        return visible

    def _schedule_nav_restore(self) -> None:
        """在窗口显示前/后各复算几次左栏状态（N5）。

        构造期设一次是不够的：`_restore_settings()` 还原窗口几何、`show()` 触发布局、
        `_restore_open_tabs()` 又会改中央区域 —— 任何一步都可能把"展开"覆盖掉。
        这里用几次单次定时器把状态**复算到稳定**，代价极小且幂等。
        """
        self._restore_bot_tab_bar_preference()
        for delay in (0, 50, 250):
            try:
                QTimer.singleShot(delay, self._reapply_nav_state)
            except (AttributeError, TypeError, RuntimeError):
                continue

    def _reapply_nav_state(self) -> None:
        """按注册表重新套一次左栏状态（供延迟复算调用，幂等）。"""
        try:
            self._restore_nav_state()
        except (RuntimeError, AttributeError, TypeError, ValueError):
            pass

    def reset_nav_width(self) -> None:
        """把左栏宽度恢复成默认值（视图菜单里的出口，防止记录里的宽度不可用）。"""
        splitter = getattr(self, "central_splitter", None)
        if splitter is None:
            return
        total = max(DEFAULT_NAV_WIDTH + 200, splitter.width() or (DEFAULT_NAV_WIDTH + 800))
        splitter.setSizes([DEFAULT_NAV_WIDTH, total - DEFAULT_NAV_WIDTH])
        try:
            self._settings.setValue(SETTINGS_NAV_SPLIT, [DEFAULT_NAV_WIDTH, total - DEFAULT_NAV_WIDTH])
        except (TypeError, ValueError):
            pass
        # 顺手把折叠状态也掰回"展开"，否则点了没反应会让人以为坏了
        if getattr(self, "_nav_collapsed", False):
            self.toggle_nav(True)
        self.statusBar().showMessage("左栏宽度已恢复为 {} 像素。".format(DEFAULT_NAV_WIDTH), 5000)

    def _nav_min_width(self) -> int:
        """左栏的最小宽度：至少放得下顶部那两个按钮（真机 2026-10-06 要求）。

        两个按钮（"查看已有 bot" / "编辑或新建 bot"）并排，比 MIN_NAV_WIDTH 宽 ——
        所以取两者较大者，分隔条再也不能把按钮裁掉。
        """
        panel = getattr(self, "nav_panel", None)
        need = MIN_NAV_WIDTH
        if panel is not None:
            try:
                need = max(need, int(panel.property("navButtonsWidth") or 0))
            except (RuntimeError, TypeError, ValueError):
                need = MIN_NAV_WIDTH
        return need

    def toggle_nav(self, visible: Optional[bool] = None) -> bool:
        """折叠 / 展开左侧导航栏，返回折叠后的可见状态。

        - 折叠前会把当前宽度记进 nav/split，展开时按记忆宽度恢复
        - 动作文案随状态在「折叠左侧列表 / 展开左侧列表」之间切换
        """
        panel = getattr(self, "nav_panel", None)
        if panel is None:
            return True
        if visible is None:
            visible = self._nav_collapsed
        visible = bool(visible)
        was_visible = not self._nav_collapsed

        if visible:
            width = DEFAULT_NAV_WIDTH
            saved = self._settings.value(SETTINGS_NAV_SPLIT)
            if saved:
                try:
                    width = max(MIN_NAV_WIDTH, int(list(saved)[0]))
                except (TypeError, ValueError, IndexError):
                    width = DEFAULT_NAV_WIDTH
            total = max(width + 200, self.central_splitter.width() or (width + 800))
            self.central_splitter.setSizes([width, total - width])
        else:
            # 先记住折叠前的宽度，否则再次展开会没有参考值
            if was_visible and self.central_splitter.width() > 0:
                sizes = self.central_splitter.sizes()
                if sizes and sizes[0] >= MIN_NAV_WIDTH:
                    self._settings.setValue(SETTINGS_NAV_SPLIT, list(sizes))
            self.central_splitter.setSizes([0, max(200, self.central_splitter.width() or 900)])

        self._nav_collapsed = not visible
        self._settings.setValue(SETTINGS_NAV_COLLAPSED, self._nav_collapsed)
        panel.setVisible(visible)
        # 折叠 → 标签栏出现；展开 → 按"是否手动勾选"决定是否保留
        self._nav_state_applied = True
        self._update_bot_tab_bar_visible()
        if visible:
            # 展开时确保最小宽度已恢复，否则可能被压成 0 宽
            panel.setMinimumWidth(self._nav_min_width())
        if getattr(self, "action_toggle_nav", None) is not None:
            self.action_toggle_nav.setText(
                "展开左侧列表" if self._nav_collapsed else "折叠左侧列表"
            )
        # 折叠后给一句可发现的提示（否则"左栏消失"看着像 bug）
        try:
            if self._nav_collapsed:
                self.statusBar().showMessage(
                    "左侧列表已折叠（Ctrl+L 或「视图 → 展开左侧列表」可恢复）", 6000
                )
            else:
                self.statusBar().showMessage("左侧列表已展开。", 4000)
        except (AttributeError, RuntimeError):
            pass
        return visible

    def _on_toggle_nav_action(self) -> None:
        visible = self.toggle_nav()
        self.statusBar().showMessage(
            "已{}左侧列表".format("展开" if visible else "折叠（Ctrl+L 可恢复）"), 3000
        )

    def _nav_style_sheet(self) -> str:
        """左侧竖栏样式：跟随当前主题自动切换浅色 / 深色。

        R2 起样式表由 app.ui.theme 统一生成（调色板取色 + 深色兜底），
        这样"热切换主题"只要重刷一次就够，不用担心这里漏了某个控件。
        """
        return theme_tokens.nav_tree_qss(self)

    def _on_nav_context_menu(self, pos) -> None:
        tree = getattr(self, "nav_tree", None)
        if tree is None:
            return
        item = tree.itemAt(pos)
        if item is not None:
            tree.setCurrentItem(item)
            item.setSelected(True)
        bot_id = self._nav_item_bot_id(item) or self._nav_selected_bot_id()
        program_key = self._nav_item_program_key(item)
        bot = self.config.get_bot(bot_id) if bot_id else None

        menu = QMenu(self)
        header = QAction(
            "机器人：{}".format(bot.name if bot is not None else "（未选中）"), menu
        )
        header.setEnabled(False)
        menu.addAction(header)
        menu.addSeparator()

        for text, action, enabled in (
            ("打开窗口", "open", bool(bot_id)),
            ("启动", "start", bool(bot_id)),
            ("停止", "stop", bool(bot_id)),
            ("重启", "restart", bool(bot_id)),
            ("编辑配置…", "edit", bool(bot_id)),
            ("打开工作目录…", "open_dir", self._nav_has_directory(bot)),
            ("关闭窗口（不停程序）", "close_window", bool(bot_id) and bot_id in self._tabs),
            ("删除…", "remove", bool(bot_id)),
            ("上移", "up", bool(bot_id)),
            ("下移", "down", bool(bot_id)),
        ):
            entry = QAction(text, menu)
            entry.setEnabled(enabled)
            entry.triggered.connect(
                lambda _checked=False, a=action, b=bot_id, k=program_key: self._nav_run(a, b, k)
            )
            menu.addAction(entry)

        menu.addSeparator()

        # 步骤 4：左栏右键里的布局入口（与「视图 → 分屏布局」等价）
        layout_menu = menu.addMenu("分屏布局")
        tab = self.tab_for(bot_id) if bot_id else None
        current_kind = tab.layout_kind() if tab is not None else ""
        for kind in self._layout_kinds():
            item = QAction(layout_model.LAYOUT_KIND_LABELS.get(kind, kind), layout_menu)
            item.setCheckable(True)
            item.setChecked(bool(current_kind) and kind == current_kind)
            item.setEnabled(bool(bot_id))
            item.triggered.connect(
                lambda _checked=False, k=kind, b=bot_id: self._apply_layout_for_bot(b, k)
            )
            layout_menu.addAction(item)
        layout_menu.addSeparator()
        #  日志字号（真机 2026-10-23：左栏这边也要能调）
        layout_menu.addSeparator()
        _size = 10
        if tab is not None:
            try:
                _size = int(tab.log_font_size())
            except (RuntimeError, AttributeError):
                _size = 10
        _font_header = QAction("日志字号：{} pt".format(_size), layout_menu)
        _font_header.setEnabled(False)
        layout_menu.addAction(_font_header)
        for _label, _delta in (("  加大", 1), ("  减小", -1)):
            _item = QAction(_label, layout_menu)
            _item.setEnabled(bool(bot_id))
            _item.triggered.connect(
                lambda _checked=False, d=_delta, b=bot_id: self._change_log_font_for(b, d)
            )
            layout_menu.addAction(_item)

        reset_item = QAction("恢复默认布局", layout_menu)
        reset_item.setEnabled(bool(bot_id))
        reset_item.triggered.connect(
            lambda _checked=False, b=bot_id: self._reset_layout_for_bot(b)
        )
        layout_menu.addAction(reset_item)
        if current_kind == layout_model.KIND_CUSTOM:
            custom_item = QAction("当前：自定义布局", layout_menu)
            custom_item.setEnabled(False)
            layout_menu.addAction(custom_item)

        menu.addSeparator()
        copy_item = QAction("复制该程序日志", menu)
        copy_item.setEnabled(bool(bot_id) and bool(program_key))
        copy_item.triggered.connect(lambda: self._nav_copy_program_log(bot_id, program_key))
        menu.addAction(copy_item)

        list_item = QAction("查看已有 bot…", menu)
        list_item.triggered.connect(self.open_bot_list_dialog)
        menu.addAction(list_item)

        refresh_item = QAction("刷新列表", menu)
        refresh_item.triggered.connect(self._refresh_nav)
        menu.addAction(refresh_item)

        menu.exec(tree.viewport().mapToGlobal(pos))

    def _nav_has_directory(self, bot: Optional[Bot]) -> bool:
        if bot is None:
            return False
        for program in bot.programs:
            if os.path.isdir(program.working_dir(self.config.base_dir)):
                return True
        return False

    def _nav_run(self, action: str, bot_id: str, program_key: str = "") -> None:
        """执行左侧右键菜单里的动作。"""
        if not bot_id:
            self.statusBar().showMessage("请先选中一个机器人。", 4000)
            return
        bot = self.config.get_bot(bot_id)
        if action == "open":
            if program_key:
                self.show_program(program_key, scroll=False)
            else:
                # R1-1：右键「打开窗口」也落到主程序行
                self.show_bot_view(bot_id, focus=True, focus_first=True)
        elif action == "start":
            self.start_bot(bot_id)
        elif action == "stop":
            self.stop_bot(bot_id)
        elif action == "restart":
            self.restart_bot(bot_id)
        elif action == "edit":
            self.edit_bot(bot_id)
        elif action == "close_window":
            self.close_bot_window(bot_id, confirm=False)
        elif action == "remove":
            self.remove_bot(bot_id, ask=True)
        elif action in ("up", "down"):
            #  ② 真机 2026-12-05：原来无论选中的是程序还是 bot，都只移动 **bot** ✗
            #  → "bot 实例下的各程序无法调整位置" ✅
            #  现在：选中程序行 → 移动程序 ✅；选中 bot 行 → 移动 bot ✅
            offset = -1 if action == "up" else 1
            if program_key:
                self.move_program(bot_id, program_key, offset)
            elif action == "up":
                self.move_bot_up(bot_id)
            else:
                self.move_bot_down(bot_id)
        elif action == "open_dir" and bot is not None:
            for program in bot.programs:
                path = program.working_dir(self.config.base_dir)
                if os.path.isdir(path):
                    self.open_directory(path)
                    break
        self._refresh_nav()
        self._update_nav_buttons()

    def _nav_copy_program_log(self, bot_id: str, program_key: str) -> None:
        """把某个程序的日志复制到剪贴板。"""
        if not bot_id:
            return
        tab = self._tabs.get(bot_id)
        if tab is None:
            self.statusBar().showMessage("该机器人窗口还没打开，先单击左侧条目打开窗口。", 4000)
            return
        view = tab.log_view(program_key)
        if view is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(view.text())
            self.statusBar().showMessage("已复制该程序日志到剪贴板。", 3000)

    def _nav_program_for_bot(self, bot_id: str) -> str:
        """该机器人"当前正在看的程序"的 manager key（用于把左栏高亮落到程序行）。

        取值顺序（R1-1，每一步都是**确定性**的，不依赖窗口是否已创建）：
          1. 窗口里真正聚焦的程序（窗口已打开时最准确）
          2. **配置里的主程序**（没有 primary 时取第一个）—— 关键兜底：
             窗口没打开、或 BotTab 还没定焦点时，以前会返回空串，
             于是高亮退回机器人行，而窗口其实显示着主程序 → 高亮与 ▸ 不一致
             （真机症状："点击 ATRI[0/3] 时高亮依旧在 ATRI 上"）
          3. 按状态里的程序顺序取第一个
          都没有则返回空串（此时高亮只能落在机器人行）
        """
        if not bot_id:
            return ""
        tab = self._tabs.get(bot_id)
        if tab is not None:
            focused = tab.focused_program()
            if focused and tab.log_view(focused) is not None:
                return focused
        primary_key = self._primary_key_for_bot(bot_id)
        if primary_key:
            return primary_key
        status = self.bot_status_of(bot_id)
        if status is None:
            return ""
        keys = self._nav_program_keys(status)
        return keys[0] if keys else ""

    def _select_nav_bot(self, bot_id: str, program_key: str = "") -> bool:
        """把左侧列表的高亮切到指定机器人，或它的某个程序行。

        传了 program_key 且能找到该程序条目时，橙色落在**程序行**上（R1-1：
        "点机器人就跳到主程序"的观感）；找不到则退回落在这个机器人行上。
        返回是否成功定位到程序行。

        修 1：这里同时把"当前高亮行"记进 ``_nav_active_program_key`` /
        ``_nav_active_bot_id``，供 ``_refresh_nav()`` 重建后恢复（重建不再抹掉高亮）。
        """
        item = getattr(self, "_nav_items", {}).get(bot_id)
        tree = getattr(self, "nav_tree", None)
        if item is None or tree is None:
            self._nav_debug_log(
                "select_nav_bot({!r}, {!r}) 失败：条目或树不存在".format(bot_id, program_key)
            )
            return False
        target = self._nav_child_item(item, program_key) if program_key else None
        on_program = target is not None
        if target is None:
            target = item
        try:
            tree.blockSignals(True)
            item.setExpanded(True)
            target.setSelected(True)
            tree.setCurrentItem(target, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        except (RuntimeError, AttributeError):
            return False
        finally:
            tree.blockSignals(False)
        if on_program:
            self._nav_active_program_key = str(
                target.data(0, ROLE_NAV_PROGRAM_KEY) or ""
            )
            self._nav_active_bot_id = bot_id
        else:
            self._nav_active_program_key = ""
            self._nav_active_bot_id = bot_id
        self._nav_debug_log(
            "select_nav_bot({!r}, {!r}) -> {}".format(
                bot_id, program_key, "程序行" if on_program else "机器人行"
            )
        )
        # 确认 2（Y）：▸ 标记永远跟着高亮走，所以每次改高亮都重算一次标记
        if self.current_tab() is None:
            self._apply_nav_focus_marker(notify=False)
        self._update_nav_buttons()
        self._update_nav_hint()
        return on_program

    def _select_nav_for_bot(self, bot_id: str) -> bool:
        """把左栏高亮落到"该机器人当前正在看的程序行"（R1-1 的统一入口）。"""
        return self._select_nav_bot(bot_id, program_key=self._nav_program_for_bot(bot_id))

    def _nav_child_item(
        self, bot_item: QTreeWidgetItem, program_key: str
    ) -> Optional[QTreeWidgetItem]:
        """在机器人节点下找某个程序条目（找不到返回 None）。"""
        if not program_key:
            return None
        for index in range(bot_item.childCount()):
            child = bot_item.child(index)
            if str(child.data(0, ROLE_NAV_PROGRAM_KEY) or "") == program_key:
                return child
        return None

    def _schedule_nav_refresh(self, bot_id: str = "") -> None:
        """把密集的状态变化合并成一次导航栏刷新（局部更新优先）。"""
        if getattr(self, "nav_tree", None) is None:
            return
        if bot_id:
            self._nav_dirty_bots.add(bot_id)
        else:
            self._nav_dirty_all = True
            self._nav_dirty_bots.clear()
        if getattr(self, "_nav_refresh_timer", None) is None:
            self._nav_refresh_timer = QTimer(self)
            self._nav_refresh_timer.setSingleShot(True)
            self._nav_refresh_timer.setInterval(250)
            self._nav_refresh_timer.timeout.connect(self._flush_nav_refresh)
        self._nav_refresh_timer.start()

    def _flush_nav_refresh(self) -> None:
        """定时器到点：把累积的脏项刷新掉。

        修 1（关键）：**先复位脏标记再动手刷新**。
        原实现在 ``_nav_dirty_all`` 为真时直接 ``_refresh_nav(); return``，
        既没把 ``_nav_dirty_all`` 清掉、也没清 ``_nav_dirty_bots`` ——
        于是一旦出现过一次"无 bot_id 的刷新请求"，此后每次定时器到点都会再做
        一次**整树重建**，用户刚点出来的高亮就被反复抹掉
        （真机表现：单击程序行后高亮又消失/跳回）。
        """
        dirty_all = bool(self._nav_dirty_all)
        dirty_bots = set(self._nav_dirty_bots)
        # 复位：本次的刷新请求已经"消费"掉了
        self._nav_dirty_all = False
        self._nav_dirty_bots.clear()

        self._nav_debug_log(
            "flush：dirty_all={} dirty_bots={}".format(dirty_all, sorted(dirty_bots))
        )
        if dirty_all:
            self._refresh_nav()
            return

        missing = False
        for bot_id in dirty_bots:
            item = getattr(self, "_nav_items", {}).get(bot_id)
            if item is None:
                missing = True
                continue
            self._update_nav_item(bot_id)
        # 配置变了（有机器人不在列表里）时补一次全量刷新
        if missing:
            self._refresh_nav()

    def _update_nav_item(self, bot_id: str) -> None:
        """只更新某一个机器人的左侧条目（文字 / 颜色 / 提示 / 子节点状态）。"""
        item = self._nav_items.get(bot_id)
        if item is None:
            self._refresh_nav()
            return
        status = self.bot_status_of(bot_id)
        if status is None:
            self._refresh_nav()
            return

        # 子节点数量与配置不一致（增删程序）：属于结构性变化，交给全量刷新
        if item.childCount() != len(status.program_names):
            self._refresh_nav()
            return

        tree = getattr(self, "nav_tree", None)
        try:
            if tree is not None:
                tree.blockSignals(True)
            # 机器人行：文字（含 ▌ 前缀）+ 提示 + 状态色
            item.setText(0, self._nav_bot_text(status))
            item.setToolTip(0, self._nav_bot_tooltip(status))
            item.setData(0, ROLE_NAV_OPENED, status.bot_id in self._tabs)
            color = bot_status_color(status)
            if color:
                item.setForeground(0, QBrush(QColor(color)))

            focused_key = self._nav_focus_marker_key()
            opened = status.bot_id in self._tabs
            keys = self._nav_program_keys(status)
            for index in range(item.childCount()):
                child = item.child(index)
                key = keys[index] if index < len(keys) else ""
                if not key:
                    continue
                child.setData(0, ROLE_NAV_PROGRAM_KEY, key)
                child.setToolTip(0, self._nav_program_tooltip(status, key))
                self._apply_nav_item_roles(
                    child, status, key,
                    bool(focused_key) and key == focused_key, opened,
                )
        except (RuntimeError, AttributeError):
            if tree is not None:
                try:
                    tree.blockSignals(False)
                except RuntimeError:
                    pass
            return
        if tree is not None:
            tree.blockSignals(False)
        self._update_nav_hint()

    def _change_log_font_for(self, bot_id: str, delta: int) -> None:
        """左栏右键 → 分屏布局 → 日志字号加大/减小。"""
        tab = self.tab_for(bot_id) if bot_id else None
        if tab is None:
            return
        try:
            size = tab.set_log_font_size(int(tab.log_font_size()) + int(delta))
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        self.statusBar().showMessage("日志字号：{} pt".format(size), 3000)
