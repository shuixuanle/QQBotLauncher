# -*- coding: utf-8 -*-
"""静态检查：窗格按钮的作用范围必须与标题一致（只作用于当前程序）。

真机事故（危险）：
    `PaneWidget._emit_action()` 里写的是

        for key in self.keys():
            self.programAction.emit(key, action)

    于是窗格标题写着「Ollama 服务（副程序）」，点它的「停止」却把**整个实例下的
    所有程序**一起停掉（用户实测："这一栏的按钮会导致整个 bot 实例下的所有程序
    共同启动停止"）。

    正确语义：标题显示哪个程序，按钮就只作用在哪个程序上（`self.current_key()`）。
    要操作全部，用窗格空白处右键菜单（那里明确写着"（全部程序）"）或顶部「xx 全部」。

用法：
    python tools\\check_pane_scope.py
"""

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
BOT_TAB = ROOT / "app" / "ui" / "bot_tab.py"

failures = []


def combined_ui_source() -> str:
    """bot_tab.py + pane_widget.py 的源码拼接（拆分自 2026-10-23）。

    窗格相关的类在 pane_widget.py，BotTab 在 bot_tab.py —— 检查器里的断言大多
    只判断"某段代码在不在"，所以两段拼起来看最省事，也不用逐条改路径。
    """
    parts = []
    for name in ("bot_tab.py", "pane_widget.py"):
        path = ROOT / "app" / "ui" / name
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def check(label: str, cond: bool, detail: str = "") -> None:
    print(("  [OK]   " if cond else "  [FAIL] ") + label + (("  " + detail) if detail else ""))
    if not cond:
        failures.append(label)

# 控制台兜底：中文 Windows 的控制台默认是 cp936，编码不了 ▸ / ⇄ / ✓ 这类符号，
# 直接 print 会抛 UnicodeEncodeError，把检查器自己弄崩（真机踩过：run_all_checks
# 里两个检查器就是这么红的）。这里统一退化成 ?，绝不因为"输出"而中断检查。
try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


def main() -> int:
    src = combined_ui_source()
    tree = ast.parse(src)
    cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PaneWidget"),
        None,
    )
    check("找到 PaneWidget", cls is not None)
    methods = {c.name: c for c in cls.body if isinstance(c, ast.FunctionDef)} if cls else {}

    print("\n[1] 窗格按钮只作用于当前程序")
    emit = methods.get("_emit_action")
    check("存在 _emit_action", emit is not None)
    emit_src = ast.get_source_segment(src, emit) or "" if emit else ""
    check("  用 current_key()（当前显示的那个程序）", "current_key()" in emit_src)
    # 必须用 AST 判断：文档串里就写着"原来写的是 for key in self.keys()"，
    # 纯字符串匹配会把注释当成代码（检查器第一版就误报了）。
    iterated_self_keys = False
    if emit is not None:
        for node in ast.walk(emit):
            if not isinstance(node, (ast.For, ast.AsyncFor)):
                continue
            target = ast.unparse(node.iter)
            if "keys()" in target:
                iterated_self_keys = True
    check("  没有遍历整个窗格（for ... in self.keys()）", not iterated_self_keys,
          "出现了 for key in self.keys() 就又变成「启停全部」了")
    check("  发出请求时只用单个 key", emit_src.count("programAction.emit") == 1)
    if emit is not None:
        loops = [n for n in ast.walk(emit) if isinstance(n, (ast.For, ast.While))]
        check("  函数里没有任何循环（单程序操作不该循环）", not loops,
              "发现 {} 个循环".format(len(loops)))

    print("\n[2] 三个按钮都走 _emit_action（不会各自另写一套）")
    for name in ("start_button", "stop_button", "restart_button"):
        hits = [
            line.strip() for line in src.splitlines()
            if name in line and "_emit_action" in line
        ]
        check("  {} 接的是 _emit_action".format(name), bool(hits), hits[0] if hits else "")

    print("\n[3] 「全部程序」的入口要对得上（作用范围写在文案里）")
    # 注意：show_context_menu / 控制条在 **BotTab** 上，不在 PaneWidget 上
    tab_cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "BotTab"), None
    )
    tab_methods = (
        {c.name: c for c in tab_cls.body if isinstance(c, ast.FunctionDef)}
        if tab_cls is not None else {}
    )
    menu = tab_methods.get("show_context_menu")
    check("存在 show_context_menu", menu is not None)
    menu_src = ast.get_source_segment(src, menu) or "" if menu else ""
    check("  无 key 时作用于全部程序（all_keys）", "all_keys()" in menu_src)
    check("  菜单项带作用范围后缀（scope_name / 全部程序）",
          "scope_name" in menu_src and "全部程序" in menu_src)

    bar = tab_methods.get("_build_control_bar")
    bar_src = ast.get_source_segment(src, bar) or "" if bar else ""
    for text in ("启动全部", "停止全部", "重启全部"):
        check("  控制条上有「{}」".format(text), text in bar_src)

    print("\n[4] tooltip 说清作用范围（避免误以为操作全部）")
    for keyword in ("当前显示", "要启停全部程序"):
        check("  tooltip 含「{}」".format(keyword), keyword in src)

    print("\n[9] 布局模板名以实际布局树为准（真机 2026-10-23）")
    #  真机现象："【只看主程序】和【单窗格+全部标签】看起来一样"，而且布局菜单里
    #  勾选的项与实际窗格对不上 —— 因为 layout_kind() 原来优先返回"记住的模板名"，
    #  布局树一旦被别的路径换掉，记住的名字就过期了 ✗
    check("  layout_kind() 先按树推断（layout_kind_of）",
          "inferred = layout_model.layout_kind_of(self._tree)" in src)
    check("  推断不出来才退回记住的模板名",
          "return self._layout_kind or inferred" in src)
    try:
        import sys as _sys
        _sys.path.insert(0, str(ROOT))
        from app import layout as _L
        ids = ["p1", "p2", "p3"]
        pairs = []
        for kind in (_L.KIND_SINGLE, _L.KIND_TABS, _L.KIND_V, _L.KIND_H,
                     _L.KIND_H_LEFT_V, _L.KIND_H_RIGHT_V):
            tree = _L.build_tree(kind, ids, "p1")
            pairs.append((kind, _L.layout_kind_of(tree)))
        check("  六个模板都能按形状唯一推断回来",
              all(k == v for k, v in pairs), str(pairs))
        single = _L.build_tree(_L.KIND_SINGLE, ids, "p1").panes()
        tabs = _L.build_tree(_L.KIND_TABS, ids, "p1").panes()
        check("  「单窗格」只有 1 个程序、「单窗格+全部标签」有 3 个",
              len(single) == 1 and len(single[0].programs) == 1
              and len(tabs) == 1 and len(tabs[0].programs) == 3)
    except Exception as exc:      # noqa: BLE001
        check("  布局模板自检能跑起来", False, "{}: {}".format(type(exc).__name__, exc))

    print("\n[10] 「单窗格」绑定左栏高亮那个程序（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    check("  set_layout 支持指定 program_id",
          "def set_layout(self, kind: str, notify: bool = True," in _tab
          and "program_id: str = \"\"" in _tab)
    check("  布局菜单把「左栏高亮的程序」传下去",
          "_single_layout_program(bot_id)" in _menu
          and "_nav_selected_program_key()" in _menu)
    #  F2（2026-12-05）：重建也以"当前焦点程序"为准，不再固定主程序 ✗
    #  2026-12-05（诊断脚本第二轮证实）：界面和树不一致 —— `_rebuild_panes` 会
    #  **自己再算一遍树** ✗ → 必须直接用 `_apply_tree` 传进来的那棵 ✅
    check("  _rebuild_panes 直接用传入的树（不再二次计算）",
          "def _rebuild_panes(self, tree: Optional[PaneNode] = None)" in _tab
          and "self._rebuild_panes(tree)" in _tab)
    #  2026-12-05（诊断脚本证实）：kind 与当前相同也不能直接 return ✗ ——
    #  否则"点副程序后当前程序永远上不去"✅ 必须用新 anchor 重排 ✅
    _menu2 = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    check("  kind 相同也按新 anchor 重排（不再直接 return）",
          "tab.set_layout(kind, notify=False, program_id=program_id)" in _menu2
          and "if current != layout_model.KIND_SINGLE:" not in _menu2)
    #  2026-12-05：显式传入的 program_id 必须**优先**（大坑：之前被忽略 ✗ →
    #  标签页标题/上下分屏的首格都不是你点的那个程序 ✅）
    #  2026-12-05：换模板时必须清掉旧比例（否则旧尺寸套到新树上 → "间隔像写死的" ✗）
    check("  换模板时清掉旧比例（改用均分）",
          "self._pane_sizes = {}" in _tab)
    check("  显式 program_id 优先（不再被忽略）",
          "if program_id and program_id in program_ids:" in _tab
          and 'chosen = program_id' in _tab)
    check("  重建时以当前焦点程序为 anchor（不固定主程序）",
          'anchor = self._program_of_key(self._focused_key) or self._primary_program_id()' in _tab)
    _layout = (ROOT / "app" / "layout.py").read_text(encoding="utf-8")
    check("  建树后把 anchor 设为它所在窗格的当前标签",
          "def _focus_anchor_pane(" in _layout
          and "pane.current = anchor_id" in _layout)

    print("\n[11] 布局入口：还原到顶部控制条，功能按「左栏高亮的程序」（真机 2026-10-23 最终）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    check("  窗格标题栏不再挂「布局」（多窗格时多余）",
          "self.pane_layout_button = None" in _pw)
    check("  顶部控制条有「布局」按钮（还原）",
          'self.layout_button = QPushButton("布局", bar)' in _tab)
    check("  「单窗格」跟随左栏高亮的程序（功能按程序）",
          "_nav_selected_program_key()" in _menu
          and "def _single_layout_program(" in _menu)
    #  5.5（2026-10-23）：原来那套 _pane_modes / paneModeRequested 已删除
    #  （用户同意），布局统一由"按程序"的 QSettings 表达 ✅
    check("  旧的 _pane_modes / paneModeRequested 已清除",
          "_pane_modes" not in _tab and "_pane_modes" not in _pw
          and "paneModeRequested" not in _tab)

    print("\n[12] 5.5 S2：布局按程序存/还原 + 旧数据迁移")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    _layout = (ROOT / "app" / "layout.py").read_text(encoding="utf-8")
    check("  QSettings 键名有程序级一族",
          "def settings_program_layout_key(" in _layout
          and "def settings_program_tree_key(" in _layout
          and "def settings_program_sizes_key(" in _layout)
    check("  保存写到「当前焦点程序」名下",
          "program_id = self._program_id_of_focus(target)" in _menu
          and "settings_program_layout_key(bot_id, program_id)" in _menu)
    check("  还原按「上次焦点那个程序」套用",
          "settings_program_layout_key(bot_id, program_id), \"\")" in _menu
          and "tab.set_layout(kind, notify=False" in _menu)
    check("  旧数据会迁移到每个程序",
          "def _migrate_layout_to_programs(" in _menu
          and "layout_model.legacy_layout_keys(bot_id)" in _menu)

    print("\n[13] 5.5 S5：切焦点即按该程序的布局重排（R2）")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    _mw = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    check("  有 _apply_program_layout（按程序的布局套用）",
          "def _apply_program_layout(" in _menu)
    check("  防重入（切焦点 → 重排 → 保存 不会成环）",
          "_applying_program_layout" in _menu)
    check("  焦点变化时调用它",
          "self._apply_program_layout(bot_id, key)" in _mw)
    check("  套用时 notify=False（不触发保存/焦点回调）",
          "tab.set_layout(kind, notify=False, program_id=program_id)" in _menu)

    print("\n[14] 单窗格下左栏能切到树外的程序（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    _focus = _tab[_tab.find("    def focus_program("):]
    _focus = _focus[:_focus.find("\n    def ", 10)] if "\n    def " in _focus[10:] else _focus
    check("  focus_program 在程序不在树里时会用单窗格换进去",
          "self.layout_kind() == layout_model.KIND_SINGLE" in _focus
          and "program_id=program_id" in _focus)
    check("  换进去之后仍然设置焦点（焦点标记与状态跟着走）",
          "self._set_focus(key, notify=True)" in _focus)

    print("\n[15] 重建窗格时不许冒出幽灵窗口（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    check("  脱离父窗口前先 hide（否则 setParent(None) 会变成独立窗口）",
          "old_host.hide()" in _tab
          and _tab.index("old_host.hide()") < _tab.index("old_host.setParent(None)"))

    print("\n[16] 单窗格已下线：菜单/顺序表里都不许再出现（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    _layout = (ROOT / "app" / "layout.py").read_text(encoding="utf-8")
    _order = _tab[_tab.find("LAYOUT_MENU_ORDER"):]
    _order = _order[:_order.find(")") + 1]
    check("  LAYOUT_MENU_ORDER 里没有 KIND_SINGLE",
          "KIND_SINGLE" not in _order)
    _kinds = (_ROOT_MENU := (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8"))
    _kinds = _kinds[_kinds.find("def _layout_kinds"):]
    _kinds = _kinds[:_kinds.find("]") + 1]
    check("  _layout_kinds() 里也没有 KIND_SINGLE（左栏子菜单用它）",
          "KIND_SINGLE" not in _kinds)
    check("  标签表里也没有单窗格",
          "KIND_SINGLE:" not in _layout.split("LAYOUT_KIND_LABELS")[1].split("}")[0])
    check("  读到旧值 single 会归一到 tabs",
          "def normalize_kind(" in _layout
          and "return KIND_TABS if text == KIND_SINGLE else text" in _layout)

    print("\n[17] 进度条：单独的 \\r 覆盖当前行（真机 2026-10-23：tts 进度条显示不全）")
    _pw_py = (ROOT / "app" / "ui" / "program_widget.py").read_text(encoding="utf-8")
    check("  归一化不再把单独的 \\r 当换行",
          'text.replace("\\r\\n", "\\n")' in _pw_py
          and '.replace("\\r", "\\n")' not in _pw_py)
    check("  append_log 按 \\r 分段并覆盖最后一行",
          "_overwrite_last_line" in _pw_py
          and 'content.split("\\r")' in _pw_py)

    print("\n[18] 日志字号可调（真机 2026-10-23：自定义日志文本大小）")
    _pw_py = (ROOT / "app" / "ui" / "program_widget.py").read_text(encoding="utf-8")
    check("  ProgramWidget 有 set_log_font_size / log_font_size",
          "def set_log_font_size(" in _pw_py and "def log_font_size(" in _pw_py)
    check("  字号有上下限（8~24）",
          "LOG_FONT_MIN = 8" in _pw_py and "LOG_FONT_MAX = 24" in _pw_py)
    check("  记进 QSettings（log/font_size）",
          'LOG_FONT_SETTINGS_KEY = "log/font_size"' in _pw_py)
    check("  Ctrl +/-/0 快捷键",
          "QShortcut" in _pw_py and "Ctrl++" in _pw_py and "Ctrl+0" in _pw_py)

    print("\n[19] 单程序/多程序实例的日志区几何一致（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    check("  根节点统一套进单孩子 QSplitter",
          "if not isinstance(widget, QSplitter):" in _tab
          and "wrapper.setHandleWidth(0)" in _tab)

    print("\n[20] 单程序窗格底部补标签栏等高占位（真机 2026-10-23）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    check("  有 _tab_bar_height()（按 QTabBar 量高度）",
          "def _tab_bar_height(" in _pw and "QTabBar" in _pw)
    #  2026-12-05：那个"标签栏等高占位"已删除 —— QTabBar.sizeHint() 含样式内边距
    #  （实测 40~70px ✗ → 上下分屏时中间空一条 ✅）
    check("  单程序窗格不再留标签栏占位（日志区填满）",
          "paneTabSpacer" not in _pw)

    print("\n[21] 切实例不闪（真机 2026-10-23）")
    _tab = (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    check("  重建期间先关重绘、建完再开",
          "self.setUpdatesEnabled(False)" in _tab
          and "self.setUpdatesEnabled(True)" in _tab)
    check("  后台窗口不触发按程序重排",
          "if not tab.isVisible():" in _menu)

    print("\n[22] 日志区右键菜单 + 进度条 ANSI 清行（真机 2026-12-05）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    _prog = (ROOT / "app" / "ui" / "program_widget.py").read_text(encoding="utf-8")
    check("  日志区右键菜单里有字号三项",
          "日志字号：{} pt" in _pw
          and "加大（Ctrl +）" in _pw
          and "重置为默认字号" in _pw)
    check("  右键菜单还能复制/清空日志",
          "复制全部日志" in _pw and "清空该程序日志" in _pw)
    #  真机 2026-12-05：右键点在日志文本区内部时，弹的是 QPlainTextEdit 自带的
    #  Copy/Select All 菜单 ✗ —— 必须把编辑器自己的右键也接管掉 ✅
    check("  编辑器内部的右键也被接管（否则弹出默认菜单）",
          "self.editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)" in _pw
          and "def _on_editor_context_menu(" in _pw)
    check("  ANSI 清行/回列序列按覆盖当前行处理",
          "_ANSI_LINE_RESET" in _prog
          and "def _ansi_line_reset_to_cr(" in _prog
          and "_ansi_line_reset_to_cr(content)" in _prog)
    check("  颜色序列不受影响（只动光标控制那几个）",
          '"\\x1b[31m"' not in _prog and '"\\x1b[2K"' in _prog)

    print("\n[23] 5.5 最后一块：切走时把排版存回该程序（真机 2026-12-05）")
    _menu = (ROOT / "app" / "ui" / "layout_menu.py").read_text(encoding="utf-8")
    check("  有 _remember_tree_for（切走时按程序存整棵树）",
          "def _remember_tree_for(" in _menu
          and "settings_program_tree_key(bot_id, program_id)" in _menu)
    check("  切焦点时先存回上一个程序",
          "_last_focus_program" in _menu
          and "self._remember_tree_for(bot_id, previous, tab)" in _menu)
    #  ⚠️ 2026-12-05 回归：一度"有树就按树恢复" ✗ → 过期树把布局合并成 1 个窗格。
    #  现在树只在 kind == custom 时使用；断言按这个写 ✅
    check("  套用期间不写 kind/tree（防互相覆盖）",
          "write_kind = not self._applying_program_layout" in _menu)
    check("  旧的 _single_anchor 分支已删除",
          "_single_anchor" not in (ROOT / "app" / "ui" / "bot_tab.py").read_text(encoding="utf-8"))
    check("  树只在 kind == custom 时使用（过期树不能盖过模板）",
          "if kind == layout_model.KIND_CUSTOM:" in _menu
          and "tab.apply_layout_tree(tree, notify=False," in _menu)

    print("\n[24] 窗格收集顺序 = 真实视觉顺序（真机 2026-12-05）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    _start = _pw.find("def collect_pane_widgets(")
    _func = _pw[_start:_pw.find("\ndef ", _start + 10)] if _start >= 0 else ""
    check("  按 splitter 子项索引遍历",
          "for index in range(host.count()):" in _func)

    #  只看**代码行**：文档字符串里会提到 findChildren（说明为什么不用它）✗
    _code_lines, _in_doc = [], False
    for _line in _func.splitlines():
        _stripped = _line.strip()
        if _stripped.count('"""') == 1:
            _in_doc = not _in_doc
            continue
        if _in_doc or _stripped.startswith("#"):
            continue
        _code_lines.append(_stripped)
    check("  代码里不再用 findChildren（Qt 不保证顺序）",
          not any("findChildren(" in line for line in _code_lines))

    print("\n[25] 右键不跳转 / 展示模式不污染正常偏好（真机 2026-12-05）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    check("  PaneWidget.mousePressEvent 只在左键时发 activated",
          "if event.button() == Qt.MouseButton.LeftButton:" in _pw
          and "self.activated.emit(self.current_key())" in _pw)
    #  真机 2026-12-05：漏了 eventFilter（右键点日志编辑器也会跳转 ✗）
    _start = _pw.find("def eventFilter(")
    _filter = _pw[_start:_pw.find("\n    def ", _start + 10)] if _start >= 0 else ""
    check("  eventFilter 也只在左键时发 activated（右键点日志区不跳转）",
          "Qt.MouseButton.LeftButton" in _filter
          and "self.activated.emit(self.current_key())" in _filter)
    _mw = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    _prog = (ROOT / "app" / "ui" / "program_widget.py").read_text(encoding="utf-8")
    check("  QSettings 支持 profile 后缀（settings_app_name）",
          "def settings_app_name() -> str:" in _mw
          and "QQBOT_SETTINGS_PROFILE" in _mw)
    check("  日志字号偏好也跟随 profile",
          "QQBOT_SETTINGS_PROFILE" in _prog)
    _main = (ROOT / "main.py").read_text(encoding="utf-8")
    check("  main.py 有 --demo（独立命名空间）",
          "QQBOT_SETTINGS_PROFILE" in _main and '"--demo"' in _main)

    print("\n结果：", "全部通过" if not failures else "失败项 = {}".format(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
