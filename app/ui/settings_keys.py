# -*- coding: utf-8 -*-
"""QSettings 的键名（从 main_window.py 抽出来的，2026-10-23）。

集中放一处，让 `main_window.py` 与 `layout_menu.py` 等拆分模块都能 import，
又不会互相 import 成环。键名的取值与含义见各常量注释。
"""


SETTINGS_GEOMETRY = "window/geometry"
SETTINGS_WINDOW_STATE = "window/state"
#: 旧键：QTabWidget 时代的"当前 Tab 序号"（仅用于兼容迁移）
SETTINGS_CURRENT_TAB = "window/current_tab"
#: 当前选中的机器人 id（Phase C 起用）
SETTINGS_CURRENT_BOT = "window/current_bot"
#: 左侧导航栏展开的机器人 id 列表
SETTINGS_NAV_EXPANDED = "nav/expanded"
#: 左侧导航栏与实例区的宽度比例
SETTINGS_NAV_SPLIT = "nav/split"
#: 导航栏是否折叠
SETTINGS_NAV_COLLAPSED = "nav/collapsed"
#: 实例区顶部浏览器式标签栏：用户是否手动勾选显示（左栏折叠时无论如何都显示）
SETTINGS_BOT_TAB_BAR = "nav/bot_tab_bar"
SETTINGS_OPEN_BOTS = "open/bots"
SETTINGS_SPLIT_PREFIX = "split/"
SETTINGS_START_INTERVAL = "start/interval"
SETTINGS_STOP_TIMEOUT = "process/stop_timeout"
SETTINGS_LOG_LINES = "log/max_lines"
#: 关闭管理器时是否**强制**停止所有程序（跳过确认、不等优雅退出）
SETTINGS_FORCE_STOP_ON_CLOSE = "process/force_stop_on_close"
