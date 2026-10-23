# -*- coding: utf-8 -*-
"""工具栏：顶部那一行按钮 + 两个下拉菜单（从 main_window.py 拆出，2026-10-23）。

这里是 MainWindow 的一部分方法（**mixin**），行为与拆分前完全一致：
    _build_toolbar / _build_bot_bar   建工具栏（当前 Bot ▾ / 打开全部窗口 / 新建 / 编辑 …）
    build_current_bot_menu            「当前 Bot ▾」：对当前 Bot / 当前程序的启动·停止·重启
    build_start_selection_menu        「启动全部 ▾」：树形勾选菜单（挑这次要启动哪些程序）
"""

from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu, QPushButton, QToolBar, QWidget

from app.process_manager import build_manager_key
from app.ui.bot_tab import BotTab

class ToolbarMixin:
    """主窗口的工具栏半边（由 MainWindow 继承）。"""

    def _build_toolbar(self) -> None:
        """顶部工具栏：**只保留一行**，全部命令都在这里（真机确认的布局）。

        演进过程（每一步都是真机反馈驱动的）：
          1. 原来只有一条主工具栏，挂满 11 个动作；
          2. 折叠左栏后按钮全没了 → 加了一条 Bot 工具条；
          3. 两条各挂一份「新建/编辑/启动/停止/重启/查看/配置」→ 用户反馈"有重复"；
          4. 按职责切开（主工具栏=全局，Bot 工具条=机器人/窗口）→ 用户确认
             "如果觉得主工具栏那 2 个按钮也可以并进 Bot 工具条（只留一行）" → **可以**。

        于是现在只有一条工具条，顺序按"用得多 → 全局"排：

            「当前 Bot ▾」（下拉：对当前 Bot / 对当前程序 各三个操作）
            ▏打开全部窗口 · 查看已有 bot…（=按需挑一个打开）
            ▏新建 Bot · 编辑当前 Bot · 打开配置文件
            ▏「启动全部 ▾」· 停止全部

        保留 ``self.toolbar`` 指向同一条，避免外部引用失效。
        """
        self._build_bot_bar()
        self.toolbar = self.bot_bar

    def _build_bot_bar(self) -> None:
        """顶部工具条（唯一一条）：机器人/窗口操作 + 全局动作。

        为什么需要（真机需求）："在左侧栏关闭时，把打开全部窗口和自定义打开的窗口等
        简略地放在图片那一栏" —— 左栏一折叠，那些按钮就没了，用户只能靠快捷键或菜单。
        这里复用**同一批 QAction**（QAction 可以被多处引用，不会出现两份状态，
        菜单/快捷键/禁用态自动同步），顺序按"用得多 → 全局"排：
            启动 / 停止 / 重启 ▏打开全部窗口 / 查看已有 bot…（=自定义打开）
            ▏新建 / 编辑 / 打开配置文件 ▏「启动全部 ▾」/ 停止全部

        它**始终可见**（见 ``_update_bot_tab_bar_visible``）；浏览器式窗口标签栏
        按"是否有窗口可切"显示。
        """
        bar = QToolBar("Bot 工具条", self)
        bar.setObjectName("botBar")
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        # 分组按"用得多 → 用得少"排：
        #   ① 常用操作：启动 / 停止 / 重启当前 Bot
        #   ② 窗口：打开全部窗口 · 查看已有 bot…（=按需挑一个打开）
        #   ③ 管理：新建 · 编辑当前 Bot · 打开配置文件
        # 「当前 Bot ▾」：把 启动/停止/重启当前 Bot 三个按钮合并成一个下拉，
        # 菜单里还有"对当前程序"的三个操作（见 build_current_bot_menu）
        self.current_bot_button = QPushButton("当前 Bot  ▾", bar)
        self.current_bot_button.setToolTip(
            "对当前 Bot / 当前程序：启动 · 停止 · 重启（快捷键 F5 / Shift+F5 / Ctrl+R）")
        self.current_bot_button.clicked.connect(self._on_current_bot_button)
        #  真机要求（2026-10-06）："给当前 bot 左边隔开一点" ——
        #  左边留白，别贴着窗口边（右边也留一点，见下面的 gap）。
        gap_before = QWidget(bar)
        gap_before.setFixedWidth(10)
        bar.addWidget(gap_before)
        bar.addWidget(self.current_bot_button)
        #  真机要求（2026-10-06）："给当前 bot 这边隔开一点" ——
        #  「当前 Bot ▾」是"对当前实例操作"的入口，和后面的窗口/管理两组之间留点
        #  气口（纯间隔控件，不占逻辑），免得按钮和分隔线糊在一起。
        gap = QWidget(bar)
        gap.setFixedWidth(10)
        bar.addWidget(gap)
        bar.addSeparator()
        gap_after = QWidget(bar)
        gap_after.setFixedWidth(6)
        bar.addWidget(gap_after)
        bar.addAction(self.action_open_all_windows)
        bar.addAction(self.action_bot_list)
        bar.addSeparator()
        bar.addAction(self.action_new_bot)
        bar.addAction(self.action_edit_bot)
        bar.addAction(self.action_open_config)
        bar.addSeparator()
        # 全局动作放最后（用得最少，且影响面最大）
        # 「启动全部」+ 紧跟一个独立的小箭头按钮。
        # 两个都用**普通 QPushButton**（跟窗格标题栏上的「布局 ▾」同一套做法）：
        # QToolButton 只要带菜单，Qt 就会自己在按钮里画一个 menu-indicator（小箭头），
        # 关掉它又得写样式表；普通按钮根本不会画 —— 真机反馈了三次"多余的勾/箭头"，
        # 这里从根上避免。穿透问题也不再有副作用：菜单关掉那一下最多把菜单再打开。
        self.start_all_button = QPushButton("启动全部", bar)
        self.start_all_button.setToolTip("一键启动所有启用的机器人")
        self.start_all_button.clicked.connect(self.action_start_all.trigger)
        bar.addWidget(self.start_all_button)

        self.start_pick_button = QPushButton("▾", bar)
        self.start_pick_button.setFixedWidth(28)
        self.start_pick_button.setToolTip("勾选这次要启动哪些程序（只启动勾上的）")
        self.start_pick_button.clicked.connect(self._on_start_pick_button)
        bar.addWidget(self.start_pick_button)
        bar.addAction(self.action_stop_all)
        # 始终可用：它就是"那一排操作按钮"，折叠左栏后更离不开它
        bar.setVisible(True)
        self.addToolBar(bar)
        self.bot_bar = bar

    def build_current_bot_menu(self) -> QMenu:
        """「当前 Bot ▾」菜单：对当前机器人 / 对当前程序 的两组操作。

        真机需求（2026-10-05）：把顶部那三个按钮（启动/停止/重启当前 Bot）**合并成一个下拉**，
        下拉里既有"对当前 Bot 实例"的三个操作，也有"对当前程序"的三个操作。
        所以菜单每次展开时重建（标题要显示当前机器人名与当前程序名，能不能点也要现算）。

        复用已有的 QAction（`action_start_bot` 等）：快捷键、机器人菜单里的入口
        都还指着它们，行为只有一份。
        """
        menu = QMenu(self)
        tab = self.current_tab()
        bot = self.config.get_bot(tab.bot_id) if tab is not None else None

        head = QAction("对当前 Bot：{}".format(bot.name if bot is not None else "（没有打开的窗口）"),
                       menu)
        head.setEnabled(False)
        menu.addAction(head)
        for action in (self.action_start_bot, self.action_stop_bot, self.action_restart_bot):
            action.setEnabled(bot is not None)
            menu.addAction(action)

        menu.addSeparator()
        key = tab.focused_program() if tab is not None else ""
        program = None
        if key and bot is not None:
            for item in getattr(bot, "programs", []):
                if build_manager_key(bot.id, item.id) == key:
                    program = item
                    break
        sub_head = QAction("对当前程序：{}".format(
            program.name if program is not None else
            ("（这个机器人只有一个程序时不显示窗格名）" if bot is not None else "（没有打开的窗口）")),
            menu)
        sub_head.setEnabled(False)
        menu.addAction(sub_head)
        for label, name in (("启动", "start"), ("停止", "stop"), ("重启", "restart")):
            item = QAction(label, menu)
            item.setEnabled(bool(key))
            item.triggered.connect(
                lambda _checked=False, k=key, a=name: self._on_tab_program_action(k, a))
            menu.addAction(item)
        return menu

    def _on_current_bot_button(self) -> None:
        """顶部「当前 Bot ▾」：弹出上面那份菜单。"""
        button = getattr(self, "current_bot_button", None)
        if button is None:
            return
        self.build_current_bot_menu().exec(
            button.mapToGlobal(button.rect().bottomLeft()))

    def build_start_selection_menu(self) -> "StartSelectionMenu":
        """「启动全部 ▾」的树形勾选菜单（见 app/ui/start_menu.py）。"""
        from app.ui.start_menu import StartSelectionMenu

        bots = list(getattr(self.config, "bots", []) or [])
        menu = StartSelectionMenu(bots, current_bot_id=self._current_bot_id() or "", parent=self)
        # 选完复用 _on_tab_start_requested：启动路径只有一条，别写第二份
        menu.startRequested.connect(self._on_tab_start_requested)
        return menu

    def _on_start_pick_button(self) -> None:
        """「启动全部」右边的 ▾：弹出勾选菜单（每次现建，默认勾选跟着当前机器人走）。

        和窗格标题栏的「布局 ▾」一样手动 exec —— 不用 QToolButton.setMenu()，
        因为那样 Qt 会自己在按钮里画一个小箭头（真机反馈过三次"多余的勾"）。
        """
        button = getattr(self, "start_pick_button", None)
        if button is None:
            return
        try:
            menu = self.build_start_selection_menu()
        except (RuntimeError, AttributeError, TypeError) as exc:
            self.statusBar().showMessage("启动选择菜单打不开：{}".format(exc), 8000)
            return
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _on_start_menu_requested(self, bot_id: str = "", global_pos=None) -> None:
        """弹出「启动全部 ▾」的勾选菜单（默认只勾当前机器人）。"""
        bots = list(getattr(self.config, "bots", []) or [])
        if not bots:
            self.statusBar().showMessage("还没有配置任何机器人。", 6000)
            return
        menu = self.build_start_selection_menu()
        if global_pos is None:
            button = getattr(self, "start_all_button", None)
            global_pos = (button.mapToGlobal(button.rect().bottomLeft())
                          if button is not None else None)
        if global_pos is None:
            return
        menu.exec(global_pos)
