# -*- coding: utf-8 -*-
"""窗口状态的读写（从 main_window.py 拆出来的第 5 步，2026-10-23）。

这里是 MainWindow 的一部分方法（**mixin**），行为与拆分前完全一致：
    _restore_settings                 还原窗口几何 / 窗口状态 / 外观模式
    _restore_open_tabs                还原上次打开的机器人窗口与当前窗口
    _save_settings                    退出时保存以上全部（含每个 bot 的布局与比例）
    _restore_bot_tab_bar_preference   底部标签栏是否"手动显示"

⚠️ 只负责**读写**，界面怎么用这些值由 main_window / nav_panel / layout_menu 决定。
"""

from PyQt6.QtCore import QSettings

from app.ui import theme as theme_tokens
from app.ui.nav_support import MIN_NAV_WIDTH, settings_bool
from app.ui.settings_keys import (
    SETTINGS_BOT_TAB_BAR,
    SETTINGS_CURRENT_BOT,
    SETTINGS_CURRENT_TAB,
    SETTINGS_GEOMETRY,
    SETTINGS_NAV_COLLAPSED,
    SETTINGS_NAV_SPLIT,
    SETTINGS_OPEN_BOTS,
    SETTINGS_LOG_LINES,
    SETTINGS_START_INTERVAL,
    SETTINGS_STOP_TIMEOUT,
    SETTINGS_WINDOW_STATE,
)


class SettingsIOMixin:
    """主窗口的"记住上次状态"半边（由 MainWindow 继承）。"""

    def _restore_bot_tab_bar_preference(self) -> None:
        """按注册表还原"标签栏是否手动显示"（默认关闭，靠左栏折叠自动出现）。"""
        try:
            forced = settings_bool(
                self._settings.value(SETTINGS_BOT_TAB_BAR, False), False
            )
        except (TypeError, ValueError):
            forced = False
        self._bot_tab_bar_forced = forced
        action = getattr(self, "action_toggle_bot_tab_bar", None)
        if action is not None:
            action.blockSignals(True)
            action.setChecked(forced)
            action.blockSignals(False)

    def _restore_settings(self) -> None:
        geometry = self._settings.value(SETTINGS_GEOMETRY)
        if geometry is not None:
            try:
                self.restoreGeometry(geometry)
            except (TypeError, ValueError):
                pass
        state = self._settings.value(SETTINGS_WINDOW_STATE)
        if state is not None:
            try:
                self.restoreState(state)
            except (TypeError, ValueError):
                pass

    def _restore_open_tabs(self) -> None:
        """恢复上次打开的窗口（不自动启动程序）。

        优先使用上次的"当前机器人 id"，缺失时兼容旧版本保存的 Tab 序号。
        """
        raw = self._settings.value(SETTINGS_OPEN_BOTS, [])
        if isinstance(raw, str):
            bot_ids = [item for item in raw.split(",") if item]
        elif isinstance(raw, (list, tuple)):
            bot_ids = [str(item) for item in raw]
        else:
            bot_ids = []

        opened = 0
        for bot_id in bot_ids:
            if self.config.get_bot(bot_id) is None:
                continue
            if self.open_bot_tab(bot_id, focus=False) is not None:
                opened += 1

        # 决定当前显示哪个窗口
        current = str(self._settings.value(SETTINGS_CURRENT_BOT, "") or "")
        if current not in self._tabs:
            legacy_index = int(self._settings.value(SETTINGS_CURRENT_TAB, 0) or 0)
            restored = list(self._tabs.keys())
            if 0 <= legacy_index < len(restored):
                current = restored[legacy_index]
            elif restored:
                current = restored[0]
            else:
                current = ""

        if current in self._tabs:
            self.stack.setCurrentWidget(self._tabs[current])
        self._update_placeholder_visible()
        self._refresh_nav()
        # R1-1：恢复完窗口后，把橙色落到当前机器人正在看的程序行
        # （上一行 _refresh_nav 会重建整棵树，所以这里必须放在它之后）
        if current in self._tabs:
            self._select_nav_for_bot(current)
        self._refresh_view_bot_actions()
        self._maybe_show_first_run_hint()

        if opened:
            self.statusBar().showMessage(
                "已恢复 {} 个机器人窗口（未自动启动程序）。".format(opened), 6000
            )
        self.refresh_status()

    def _save_settings(self) -> None:
        for bot_id in list(self._tabs.keys()):
            self._save_split_state(bot_id)
        # 同步写入新的布局偏好键（模板 / 比例 / 焦点）
        for bot_id, tab in list(self._tabs.items()):
            try:
                self._save_pane_layout(bot_id, tab)
            except (RuntimeError, AttributeError):
                continue
        current = self._current_bot_id() or ""
        self._settings.setValue(SETTINGS_GEOMETRY, self.saveGeometry())
        self._settings.setValue(SETTINGS_WINDOW_STATE, self.saveState())
        self._settings.setValue(SETTINGS_CURRENT_BOT, current)
        self._settings.setValue(SETTINGS_CURRENT_TAB, int(self.stack.currentIndex()))
        self._settings.setValue(SETTINGS_OPEN_BOTS, list(self._tabs.keys()))
        # N5：只在"左栏可见"时记宽度。折叠状态下 sizes() 是 [0, W]，
        # 存进去会让下次启动的左栏变成一条缝（就是"左侧栏没恢复"的元凶）。
        if not self._nav_collapsed and self.central_splitter is not None:
            try:
                sizes = list(self.central_splitter.sizes())
                if sizes and sizes[0] >= MIN_NAV_WIDTH:
                    self._settings.setValue(SETTINGS_NAV_SPLIT, sizes)
            except (RuntimeError, TypeError):
                pass
        self._settings.setValue(SETTINGS_NAV_COLLAPSED, bool(self._nav_collapsed))
        self._save_nav_expanded()
        self._settings.setValue(SETTINGS_START_INTERVAL, float(self.start_interval))
        self._settings.setValue(SETTINGS_STOP_TIMEOUT, float(self.stop_timeout))
        self._settings.setValue(SETTINGS_LOG_LINES, int(self.log_max_lines))
        self._settings.sync()
