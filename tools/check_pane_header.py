# -*- coding: utf-8 -*-
"""静态检查：日志视图的头部行与窗格标题栏**不能重复显示同一程序的名字与状态**。

真机反馈（附截图，框住两行）："图片中框住的这两栏功能上是有重复的，建议合并"

合并后的约定：
  · ProgramWidget 只有**一行头部**（标题 + 状态 + 按钮组 + 行数），不再是"标题行 + 工具栏行"两行；
  · 嵌在窗格里时（show_toolbar=False）：标题与状态**隐藏**（窗格标题栏负责显示），
    行数标签被窗格标题栏 `take_count_label()` **接管**；
  · 于是屏幕上只剩一行：窗格标题栏（程序名 + 状态 + PID + 行数 + 启停/清空按钮）。

用法：
    python tools\\check_pane_header.py
"""

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
WIDGET = ROOT / "app" / "ui" / "program_widget.py"
TAB = ROOT / "app" / "ui" / "bot_tab.py"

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


def method_src(src_text, tree, cls_name, method):
    cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None
    )
    if cls is None:
        return ""
    fn = next(
        (c for c in cls.body if isinstance(c, ast.FunctionDef) and c.name == method), None
    )
    return ast.get_source_segment(src_text, fn) or "" if fn else ""

# 控制台兜底：中文 Windows 的控制台默认是 cp936，编码不了 ▸ / ⇄ / ✓ 这类符号，
# 直接 print 会抛 UnicodeEncodeError，把检查器自己弄崩（真机踩过：run_all_checks
# 里两个检查器就是这么红的）。这里统一退化成 ?，绝不因为"输出"而中断检查。
try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


def main() -> int:
    src = WIDGET.read_text(encoding="utf-8")
    tree = ast.parse(src)
    build = method_src(src, tree, "ProgramWidget", "_build_ui")

    print("[1] ProgramWidget 只有一行头部")
    check("  _build_ui 里创建了 self.header", "self.header" in build)
    check("  标题 / 状态 / 行数都在同一行（header_row）",
          all(k in build for k in ("header_row.addWidget(self.title_label)",
                                   "header_row.addWidget(self.status_label)",
                                   "header_row.addWidget(self.count_label)")))
    check("  按钮组也在同一行", "header_row.addWidget(self.toolbar)" in build)
    # 不应再出现"把标题放进 layout、再把工具栏放进 layout"的两行结构
    check("  没有把 toolbar 直接加到 layout（那是旧的第二行）",
          "layout.addWidget(self.toolbar)" not in build)
    check("  也没有把标题行加到 layout", "layout.addLayout(header)" not in build)

    print("\n[2] 嵌在窗格时不重复显示名字/状态")
    check("  标题随 show_toolbar 隐藏",
          "self.title_label.setVisible(bool(show_toolbar))" in build)
    check("  状态随 show_toolbar 隐藏",
          "self.status_label.setVisible(bool(show_toolbar))" in build)
    check("  行数标签**始终保留**（窗格需要它）",
          "self.count_label.setVisible(False)" not in build)
    check("  有 take_count_label 供窗格接管", "def take_count_label" in src)
    check("  有 _sync_header_visible（空行时整行收起）",
          "def _sync_header_visible" in src)
    check("  接管后重算了头部可见性",
          "_sync_header_visible()" in method_src(src, tree, "ProgramWidget",
                                                 "take_count_label"))

    tab_src = combined_ui_source()
    tab_tree = ast.parse(tab_src)
    print("\n[3] 窗格标题栏接管行数标签")
    bar = method_src(tab_src, tab_tree, "PaneWidget", "_build_title_bar")
    check("  标题栏里有 count_label 占位", "self.count_label = QLabel" in bar)
    check("  占位被放进布局", "row.addWidget(self.count_label)" in bar)
    check("  记住了标题栏布局", "_title_bar_layout" in bar)
    adopt = method_src(tab_src, tab_tree, "PaneWidget", "_adopt_count_label")
    check("  存在 _adopt_count_label", bool(adopt))
    check("  创建视图时调用它",
          "_adopt_count_label(view)" in method_src(tab_src, tab_tree, "PaneWidget",
                                                    "_create_view"))
    check("  用 take_count_label() 拿到标签", "take_count_label()" in adopt)
    check("  插到占位原来位置并摘掉占位",
          "layout.indexOf(self.count_label)" in adopt
          and "layout.removeWidget(self.count_label)" in adopt)

    print("\n[4] 长标签不许顶住最小宽度（真机 2026-10-05）")
    #  现象："左栏最大宽度被限制得太窄"，而且**只在名字很长的测试实例打开时**出现。
    #  原因不是左栏 —— 是右侧的两个标题行（机器人名 / 程序名都很长）把右侧的
    #  minimumSizeHint 撑大了，主分隔条于是没法把更多宽度给左栏。
    #  QLabel 默认拿"文字宽度"当最小宽度，所以这些标签必须设成 Ignored。
    tab_src = combined_ui_source()
    widget_src = (ROOT / "app" / "ui" / "program_widget.py").read_text(encoding="utf-8")
    check("  机器人名手动省略（文字短了就不再抢宽度）",
          "_apply_control_elide" in tab_src
          and "elidedText(full, Qt.TextElideMode.ElideRight" in tab_src)
    check("  名字变化时会重算（BotTab 有 resizeEvent 钩子）",
          "def resizeEvent(self, event)" in tab_src)
    check("  窗格标题行的标签也设成了 Ignored",
          "for _label in (self.title_label, self.status_label, self.count_label):"
          in widget_src)
    check("  两处都顺手把最小宽度清零",
          tab_src.count("label.setMinimumWidth(0)") >= 1
          and widget_src.count("_label.setMinimumWidth(0)") >= 1)

    print("\n[5] 标题栏：文字必须看得见（真机反馈：操作左边没有文字）")
    if "def _build_title_bar(" in tab_src:
        _start = tab_src.index("def _build_title_bar(")
        _end = tab_src.index("\n    def ", _start + 10)
        title_bar = tab_src[_start:_end]
    else:
        title_bar = ""
    check("  标题带 stretch=1（剩余空间归标题）",
          "row.addWidget(self.title_label, 1)" in title_bar)
    check("  标题栏里没有 addStretch 抢空间（会把 Ignored 的标题挤成 0 宽）",
          "row.addStretch(1)" not in title_bar)
    check("  标题是 Ignored（不按文字宽度抢空间，避免左右分屏互顶）",
          "self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored" in title_bar)
    check("  状态/PID/行数没被设成 Ignored（否则会看不见）",
          "self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored" not in title_bar)
    check("  缩略模式：窄的时候四个按钮合并成一个下拉（操作按钮）",
          "self.actions_button" in title_bar
          and "_update_compact_mode" in tab_src
          and "_compact_threshold" in tab_src)
    check("  操作按钮不自己写箭头字符（用框架自带的 menu-indicator）",
          'QPushButton("操作", bar)' in title_bar
          and "actions_button.setText" not in title_bar)
    check("  窗格最小宽度把 PID 也算进去了（… + 运行中 + PID + 操作）",
          "self.pid_label.sizeHint().width()" in tab_src
          and "MIN_PANE_WIDTH = 190" in tab_src)
    #  真机要求（2026-10-05）：标题先省略成 "前半…"，只有到"只剩 3 个汉字 + …"
    #  时才收起四个按钮（按钮优先级更高）。所以：
    check("  标题会手动省略（QLabel 自己不会）",
          "elidedText(full, Qt.TextElideMode.ElideRight" in tab_src
          and "self._full_title = title" in tab_src)
    check("  缩略阈值按 3 个汉字加省略号算出（不是写死像素）",
          "TITLE_MIN_CHARS = 3" in tab_src and "def _compact_threshold(" in tab_src
          and "COMPACT_WIDTH" not in tab_src)

    check("  窗格有最小宽度（至少放得下 省略号 + 状态 + 操作按钮）",
          "MIN_PANE_WIDTH" in tab_src and "MAX_PANE_MIN_WIDTH" in tab_src
          and "def _apply_min_width(" in tab_src)
    check("  最小宽度只在数值变化时设置（避免重排循环）",
          "_min_width_applied" in tab_src)
    check("  最小宽度封了顶（多窗格并排时不超过屏幕）",
          "MAX_PANE_MIN_WIDTH = 240" in tab_src)

    print("\n[6] 机器人控制条：文字不许被 addStretch 挤没（真机 2026-10-06）")
    _tab_start = tab_src.index("def _build_control_bar(")
    _tab_end = tab_src.index("\n    def ", _tab_start + 10)
    control_bar = tab_src[_tab_start:_tab_end]
    #  真机 2026-10-06："改变宽度时……我希望都是吸住左侧" —— 多余空间丢到最右边，
    #  名字/按钮/说明/状态紧挨着靠左排。
    check("  整排靠左：stretch 放在最后",
          "row.addStretch(1)" in control_bar
          and control_bar.index("row.addWidget(self.status_label)")
          < control_bar.index("row.addStretch(1)"))
    check("  名字不再用 stretch 吃掉剩余空间",
          "row.addWidget(title, 1)" not in control_bar)
    #  真机要求（2026-10-06）："这一栏至少保证完全显示" + "最小宽度是动态的"
    #  —— 算法在 _apply_control_min_width() 里（按当前的按钮/说明/状态文字重算）
    check("  控制条算了最小宽度（完整放下按钮 + 布局说明 + 状态）",
          "def _apply_control_min_width(" in tab_src
          and "bar.setMinimumWidth(needed)" in tab_src)
    check("  最小宽度只在变化时设置（避免重排循环）",
          "_control_min_width" in tab_src
          and "needed != getattr(self, \"_control_min_width\", -1)" in tab_src)
    check("  最小宽度只防极端值（封顶 2400，不能让窗口缩到裁内容）",
          ", 2400)" in tab_src)
    check("  最小宽度是动态的（说明文字变了会重算）",
          "self._apply_control_min_width()" in tab_src
          and "layout_label.setText(" in tab_src)
    check("  名字至少留 9 个字符 + 省略号的宽度",
          'horizontalAdvance("123456789")' in tab_src
          and 'horizontalAdvance("…")' in tab_src)

    check("  最小宽度不被小上限截断（否则窗口缩小就裁右边）",
          "bar.setMinimumWidth(needed)" in tab_src
          and ", 900)" not in tab_src)

    check("  布局说明也会按空间省略（宁可少显示，也不被窗口裁掉）",
          "_layout_full_text" in tab_src
          and "shown_layout = metrics.elidedText(" in tab_src)

    check("  窗格分隔条够细（<=4px，别抢日志区宽度）但还抓得住（>=3px）",
          "setHandleWidth(3)" in tab_src or "setHandleWidth(4)" in tab_src)

    print("\n[8] 标题省略的时机（真机 2026-10-23：刚启动省略过头，调整窗口后恢复）")
    _pw = (ROOT / "app" / "ui" / "pane_widget.py")
    _pw_text = _pw.read_text(encoding="utf-8") if _pw.exists() else ""
    check("  布局未完成（宽度 < 24）时先显示完整标题",
          "if width < 24:" in _pw_text)
    check("  refresh_title 里用 singleShot(0) 补算一次",
          "QTimer.singleShot(0, self._apply_title_elide)" in _pw_text)

    print("\n结果：", "全部通过" if not failures else "失败项 = {}".format(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
