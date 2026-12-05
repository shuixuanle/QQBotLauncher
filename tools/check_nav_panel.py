# -*- coding: utf-8 -*-
"""静态检查：左侧列表的宽度与"长名字不许被裁"（真机 2026-10-05）。

真机现象
--------
> "左侧栏无法调整宽度，然后出现显示错误" —— 截图里左栏被拖窄之后，列表条目**横向滚动了**，
> 每行只剩尾巴（"……序 · 未运行"），底部三个按钮也被切掉一截。

两个原因，各配一条断言：
  1. 左栏的树没关横向滚动条 → 条目超过宽度就横向滚，看着像"显示错误"；
  2. 底部按钮并排 + "关闭窗口"四个字，把左栏的**最小宽度**撑到 230px 左右 →
     左栏拖不窄，被切时按钮也跟着缺一截。

用法：
    python tools\\check_nav_panel.py
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOW = ROOT / "app" / "ui" / "main_window.py"

failures = []


def combined_nav_source() -> str:
    """main_window.py + nav_panel.py + nav_support.py 的源码拼接（2026-10-23 拆分后）。

    导航方法搬到了 nav_panel.py、公用件搬到了 nav_support.py —— 本检查器的断言
    大多是"某段代码在不在"（字符串包含 / 简单切片），拼接后照旧成立。
    """
    parts = []
    for name in ("main_window.py", "nav_panel.py", "nav_support.py"):
        path = ROOT / "app" / "ui" / name
        if path.exists():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def check(label: str, cond: bool, detail: str = "") -> None:
    print(("  [OK]   " if cond else "  [FAIL] ") + label + (("  " + detail) if detail else ""))
    if not cond:
        failures.append(label)


# 控制台兜底：中文 Windows 的控制台默认是 cp936，编码不了 ▸ / ⇄ / ✓ 这类符号，
# 直接 print 会抛 UnicodeEncodeError。这里统一退化成 ?。
try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


def main() -> int:
    print("[0] 文件")
    check("app/ui/main_window.py 存在", WINDOW.exists())
    if not WINDOW.exists():
        print("\n结果：失败项 = {}".format(failures))
        return 1
    src = combined_nav_source()

    print("\n[1] 左栏树：长名字要省略，不许横向滚动")
    check("关掉了横向滚动条（ScrollBarAlwaysOff）",
          "setHorizontalScrollBarPolicy(" in src
          and "ScrollBarAlwaysOff" in src)
    check("超长名字用右侧省略号", "setTextElideMode(Qt.TextElideMode.ElideRight)" in src)
    check("树是单列（没有多余的列把宽度撑开）", "setColumnCount(1)" in src)

    print("\n[2] 底部按钮：标签要短，且允许被压窄（否则左栏拖不窄）")
    check("关闭按钮标签 <= 3 个字（完整含义在 tooltip 里）",
          'self.nav_close_button = QPushButton("关闭"' in src)
    check("三个按钮都设了最小宽度 0", "button.setMinimumWidth(0)" in src
          and "for button in (self.nav_open_button, self.nav_stop_button, "
              "self.nav_close_button):" in src)
    check("三个按钮都有 tooltip 说明", src.count("self.nav_open_button.setToolTip(") == 1
          and src.count("self.nav_stop_button.setToolTip(") == 1
          and src.count("self.nav_close_button.setToolTip(") == 1)

    print("\n[3] 面板本身：不许把最大宽度写死（写死就真的拖不动了）")
    panel_part = src[src.find("def _build_nav("):src.find("def _build_placeholder_page(")]
    check("navPanel 没有 setMaximumWidth", "setMaximumWidth" not in panel_part)
    #  真机 2026-10-06：左栏的最小宽度改成"至少放得下顶部那两个按钮"
    #  （按按钮实际宽度算，和 MIN_NAV_WIDTH 取较大者）
    check("navPanel 的最小宽度按顶部按钮算（至少放得下两个按钮）",
          "self._nav_min_width()" in src and "navButtonsWidth" in src)
    check("最小宽度仍是 MIN_NAV_WIDTH 与按钮需求取较大者",
          "need = max(need, int(panel.property" in src
          and "MIN_NAV_WIDTH" in src)
    check("分隔条不是 0 宽（0 宽拖不到）",
          "setHandleWidth(5)" in src or "setHandleWidth(4)" in src
          or "setHandleWidth(6)" in src)
    check("不允许把左栏拖成 0（childrenCollapsible False）",
          "setChildrenCollapsible(False)" in src)

    print("\n[4] 宽度出问题时的出口：视图 → 左栏宽度：恢复默认")
    check("有 action_reset_nav_width", "action_reset_nav_width" in src)
    check("挂进了视图菜单", "self.view_menu.addAction(self.action_reset_nav_width)" in src)
    check("有 reset_nav_width() 实现", "def reset_nav_width(" in src)
    handler = src[src.find("def reset_nav_width("):]
    handler = handler[:handler.find("\n    def ", 1)]
    check("恢复的是 DEFAULT_NAV_WIDTH",
          "setSizes([DEFAULT_NAV_WIDTH" in handler)
    check("顺带写回设置（下次启动也是这个宽度）",
          "SETTINGS_NAV_SPLIT" in handler)

    print("\n[5] 记录里的宽度会被夹在 [MIN, MAX] 之间")
    saved_fn = src[src.find("def _saved_nav_width("):]
    saved_fn = saved_fn[:saved_fn.find("\n    def ", 1)]
    check("小于 MIN 的按 MIN 处理", "MIN_NAV_WIDTH" in saved_fn)
    check("大于 MAX 的按 MAX 处理", "MAX_NAV_WIDTH" in saved_fn)
    #  2026-10-23：导航常量搬到了 app/ui/nav_support.py（拆分第 4a 步）
    _nav_support = ROOT / "app" / "ui" / "nav_support.py"
    _nav_text = _nav_support.read_text(encoding="utf-8") if _nav_support.exists() else ""
    check("MIN < MAX（上下限没写反）",
          ("MIN_NAV_WIDTH = 180" in _nav_text and "MAX_NAV_WIDTH = 640" in _nav_text)
          or ("MIN_NAV_WIDTH = 180" in src and "MAX_NAV_WIDTH = 640" in src))

    print("\n[6] 窗口尺寸：拖小窗口不许裁内容（真机 2026-10-06）")
    check("  主窗口有 resizeEvent（把最小宽度对齐到内容需要）",
          "def resizeEvent(self, event)" in src and "_window_min_width" in src)
    check("  最小宽度取 max(下限, 内容需要)",
          "max(MIN_WINDOW_WIDTH, self.minimumSizeHint().width())" in src)
    check("  左栏按钮的最小宽度把布局边距也算进去了",
          "margins.left() + margins.right()" in src)

    print("\n[7] 窗口最小宽度：启动时就定好（真机 2026-10-23 整窗右移）")
    check("  有 _apply_window_min_width()（幂等、只在变化时设置）",
          "def _apply_window_min_width(" in src
          and "_window_min_width" in src)
    check("  showEvent 里延迟调用（窗口摆位阶段就定下来，用户拖动时不再变）",
          "QTimer.singleShot(0, self._apply_window_min_width)" in src)
    check("  resizeEvent 仍然会重算（内容变了也能跟上）",
          "self._apply_window_min_width()" in src)

    print("\n[8] 各程序平级：左栏不再用 ★ 标 primary（真机 2026-12-05 选 A）")
    _nav = (ROOT / "app" / "ui" / "nav_panel.py").read_text(encoding="utf-8")
    check("  左栏文字里不再画 ★",
          'marker = "★ ' not in _nav)
    check("  左栏顺序 = 配置顺序（不再把 primary 提前）",
          "return list(status.program_names.keys())" in _nav)
    check("  tooltip 不再分「主程序/副程序」等级",
          "与同实例的其它程序同级" in _nav)
    #  真机 2026-12-05：sort_programs 会把用户排好的顺序排回去 ✗ → 必须是空操作；
    #  左栏"上移/下移"选中的是程序行时要移动**程序**（不是 bot）✅
    _cfg = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    check("  sort_programs 不再按 role 重排（保留用户顺序）",
          "def sort_programs(self) -> None:" in _cfg
          and "self.programs.sort(key=lambda item: 0 if item.role == ROLE_PRIMARY else 1)" not in _cfg)
    #  2026-12-05：各程序平级 —— 用户可见的地方不许再出现 ★ / 「（主程序）」后缀
    _panes = (ROOT / "app" / "ui" / "pane_widget.py").read_text(encoding="utf-8")
    check("  窗格标题不再带角色后缀",
          'return "{}（{}）".format(program.name or program_id, role_display(program.role))' not in _panes)
    check("  窗格标签不再带 ★",
          '"★ {}".format(name)' not in _panes)
    _dlg = (ROOT / "app" / "ui" / "edit_bot_dialog.py").read_text(encoding="utf-8")
    check("  程序列表不再拼「（主程序）」",
          'return "{}（{}）".format(name, role_display(self.current_role()))' not in _dlg)
    check("  程序行可以上移/下移（move_program）",
          "def move_program(self, program_id: str, offset: int) -> bool:" in _cfg
          and "self.move_program(bot_id, program_key, offset)" in _nav)

    print("\n结果：", "全部通过" if not failures else "失败项 = {}".format(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
