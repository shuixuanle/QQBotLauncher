# -*- coding: utf-8 -*-
"""分屏布局菜单与布局状态（从 main_window.py 拆出来的第 2 块，2026-10-23）。

这里是 MainWindow 的一部分方法（**mixin**），保持行为不变：只把"布局菜单怎么建、
布局怎么套用、比例怎么记"这类逻辑从主窗口文件里挪出来，单个文件不至于过大。

包含：
    · 布局模板列表 / 当前窗口对应的 BotTab / 布局操作的目标机器人
    · 「视图 → 分屏布局」子菜单的构建（含勾选态与"目标：X"提示）
    · 套用模板（单个 / 全部）、恢复默认、重排后刷新
    · 每个 bot 的布局偏好（kind / 自定义树）与窗格比例的读写（QSettings）
"""

from typing import Dict, List, Optional

from PyQt6.QtGui import QAction

from app import layout as layout_model
from app.ui.bot_tab import BotTab
from app.ui.settings_keys import SETTINGS_SPLIT_PREFIX


class LayoutMenuMixin:
    """主窗口的"布局"半边（由 MainWindow 继承，方法体与拆分前完全一致）。"""

    def _layout_kinds(self) -> List[str]:
        """可选的布局模板（顺序即菜单顺序）。"""
        return [
            layout_model.KIND_V,
            layout_model.KIND_H,
            layout_model.KIND_H_LEFT_V,
            layout_model.KIND_H_RIGHT_V,
            layout_model.KIND_TABS,
            #  KIND_SINGLE（单窗格）已下线（真机 2026-10-23），这里不能再列 ✗
        ]

    def _current_layout_tab(self) -> Optional[BotTab]:
        """当前窗口对应的 BotTab（没有打开窗口时返回 None）。"""
        return self.current_tab()

    def _layout_target_bot_id(self) -> str:
        """布局操作的目标机器人：优先当前窗口，其次左栏选中项。"""
        return self._current_bot_id() or self._nav_selected_bot_id() or ""

    def _rebuild_layout_menu(self) -> None:
        """重建「视图 → 分屏布局」子菜单（aboutToShow 的槽）。

        每次展开菜单都会跑，里面要问当前窗口的布局 —— 窗口可能正好在重建
        （控件已 deleteLater）。异常不许冒出去：PyQt6 对槽里的未捕获异常会
        直接终止进程。所以整段包在 _rebuild_layout_menu_impl() 里兜底。
        """
        try:
            self._rebuild_layout_menu_impl()
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return

    def _rebuild_layout_menu_impl(self) -> None:
        """真正干活的版本（只由上面的槽调用）。"""
        menu = getattr(self, "layout_menu", None)
        if menu is None:
            return
        menu.clear()

        bot_id = self._layout_target_bot_id()
        bot = self.config.get_bot(bot_id) if bot_id else None
        tab = self.tab_for(bot_id) if bot_id else None
        current = tab.layout_kind() if tab is not None else ""

        header = QAction(
            "目标：{}".format(bot.name if bot is not None else "（未选中机器人）"), menu
        )
        header.setEnabled(False)
        menu.addAction(header)
        if bot is not None:
            status = self.bot_status_of(bot.id)
            info = QAction(
                "{} 个程序　{}".format(status.total, "窗口已打开" if status.opened else "窗口未打开"),
                menu,
            )
            info.setEnabled(False)
            menu.addAction(info)
        menu.addSeparator()

        for kind in self._layout_kinds():
            action = QAction(layout_model.LAYOUT_KIND_LABELS.get(kind, kind), menu)
            action.setCheckable(True)
            action.setChecked(bool(current) and kind == current)
            action.setEnabled(bool(bot_id))
            action.triggered.connect(lambda _checked=False, k=kind: self.apply_layout(k))
            menu.addAction(action)

        menu.addSeparator()
        custom = QAction("自定义（拖出来的布局）", menu)
        custom.setEnabled(False)
        custom.setCheckable(True)
        custom.setChecked(current == layout_model.KIND_CUSTOM)
        menu.addAction(custom)

        reset = QAction("恢复默认布局", menu)
        reset.setEnabled(bool(bot_id))
        reset.triggered.connect(self.reset_layout)
        menu.addAction(reset)

        #  日志字号（真机 2026-10-23："在布局那边搞个日志字号设置"）
        menu.addSeparator()
        current_size = 10
        if tab is not None:
            try:
                current_size = int(tab.log_font_size())
            except (RuntimeError, AttributeError):
                current_size = 10
        font_header = QAction("日志字号：{} pt".format(current_size), menu)
        font_header.setEnabled(False)
        menu.addAction(font_header)
        for label, delta in (("  加大（Ctrl +）", 1), ("  减小（Ctrl -）", -1)):
            action = QAction(label, menu)
            action.setEnabled(bool(bot_id))
            action.triggered.connect(
                lambda _checked=False, d=delta: self._change_log_font(d))
            menu.addAction(action)
        font_reset = QAction("  重置为默认（12 pt 以下也能看清）", menu)
        font_reset.setEnabled(bool(bot_id))
        font_reset.triggered.connect(self._reset_log_font)
        menu.addAction(font_reset)

        menu.addSeparator()
        apply_all = QAction("应用到全部机器人", menu)
        apply_all.setEnabled(bool(self.config.bots))
        apply_all.setToolTip("把当前模板应用到配置里的每个机器人（并记住，下次打开窗口即生效）")
        apply_all.triggered.connect(lambda: self.apply_layout_to_all(current or layout_model.KIND_V))
        menu.addAction(apply_all)

        if tab is not None:
            describe = QAction("当前：{}".format(tab.layout_description()), menu)
            describe.setEnabled(False)
            menu.addAction(describe)

    def apply_layout(self, kind: str) -> bool:
        """切换当前机器人的分屏布局（窗口已打开时立即生效并记住）。"""
        bot_id = self._layout_target_bot_id()
        if not bot_id:
            self.statusBar().showMessage("请先打开或选中一个机器人。", 4000)
            return False
        tab = self.tab_for(bot_id)
        if tab is not None:
            ok = tab.set_layout(kind, notify=True,
                                program_id=self._single_layout_program(bot_id))
            if ok:
                self._after_layout_changed(bot_id, kind)
            return ok
        # 窗口没打开：先记进 QSettings，下次打开该窗口时按此布局渲染
        self._remember_layout_kind(bot_id, kind)
        bot = self.config.get_bot(bot_id)
        self.statusBar().showMessage(
            "「{}」的布局已记录为：{}（打开窗口后生效）".format(
                bot.name if bot is not None else bot_id,
                layout_model.LAYOUT_KIND_LABELS.get(kind, kind),
            ),
            6000,
        )
        return True

    def reset_layout(self) -> bool:
        """恢复当前机器人的默认布局。"""
        bot_id = self._layout_target_bot_id()
        if not bot_id:
            return False
        tab = self.tab_for(bot_id)
        if tab is None:
            self._forget_layout(bot_id)
            self.statusBar().showMessage("已恢复默认布局（窗口未打开，下次打开生效）。", 5000)
            return True
        ok = tab.reset_layout()
        if ok:
            self._after_layout_changed(bot_id, tab.layout_kind())
        return ok

    def apply_layout_to_all(self, kind: str) -> int:
        """把一个布局模板应用到所有机器人（已打开的立即生效，未打开的记进设置）。"""
        count = 0
        for bot in self.config.bots:
            tab = self.tab_for(bot.id)
            if tab is not None:
                if tab.set_layout(kind, notify=True):
                    self._after_layout_changed(bot.id, kind)
                    count += 1
            else:
                self._remember_layout_kind(bot.id, kind)
                count += 1
        self.statusBar().showMessage(
            "已把布局「{}」应用到 {} 个机器人。".format(
                layout_model.LAYOUT_KIND_LABELS.get(kind, kind), count
            ),
            6000,
        )
        return count

    def _after_layout_changed(self, bot_id: str, kind: str) -> None:
        """布局切换后：记录模板名 + 刷新菜单/提示。"""
        if kind and kind != layout_model.KIND_CUSTOM:
            #  5.5：记在**当前焦点程序**名下
            self._remember_layout_kind(bot_id, kind,
                                       self._program_id_of_focus(self.tab_for(bot_id)))
        else:
            self._remember_layout_tree(bot_id, self.tab_for(bot_id))
        self._rebuild_layout_menu()
        self._schedule_nav_refresh(bot_id)

    #: 防重入：切焦点 → 重排 → layoutChanged → 保存 … 不能再触发一次切焦点
    _applying_program_layout = False
    #: 每个 bot 上一次的焦点程序 id（切走时把当前排版存回它名下 —— 5.5 最后一块）
    _last_focus_program: Dict[str, str] = {}

    def _change_log_font(self, delta: int) -> None:
        """布局菜单里的「日志字号 ±」：套到当前机器人的所有日志视图。"""
        bot_id = self._layout_target_bot_id()
        tab = self.tab_for(bot_id) if bot_id else None
        if tab is None:
            return
        try:
            size = int(tab.log_font_size()) + int(delta)
            size = tab.set_log_font_size(size)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        self.statusBar().showMessage("日志字号：{} pt".format(size), 3000)
        self._rebuild_layout_menu()

    def _reset_log_font(self) -> None:
        """布局菜单里的「重置为默认字号」。"""
        bot_id = self._layout_target_bot_id()
        tab = self.tab_for(bot_id) if bot_id else None
        if tab is None:
            return
        try:
            size = tab.set_log_font_size(10)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        self.statusBar().showMessage("日志字号已重置为 {} pt".format(size), 3000)
        self._rebuild_layout_menu()

    def _remember_tree_for(self, bot_id: str, program_id: str, tab) -> None:
        """把 tab 当前的布局树存到指定程序名下（切走时调用）。

        存的是**整棵树**（不只 kind）：这样"在 A 下拖过分隔条 / 换过模板"的排版，
        切到 B 再切回 A 时能原样回来 ✅
        """
        if not bot_id or not program_id or tab is None:
            return
        try:
            tree_json = layout_model.tree_to_json(tab.layout_tree())
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return
        if not tree_json:
            return
        try:
            self._settings.setValue(
                layout_model.settings_program_tree_key(bot_id, program_id), tree_json)
            self._settings.setValue(
                layout_model.settings_program_layout_key(bot_id, program_id),
                layout_model.layout_kind_of(tab.layout_tree()))
            self._settings.sync()
        except (TypeError, ValueError):
            return

    def _apply_program_layout(self, bot_id: str, program_key: str) -> bool:
        """5.5（R2）：把某个程序的布局偏好套到界面上。

        真机 2026-10-23 选择的效果："切到哪个程序，右侧就换成它的排版"。
        规则：
          · 该程序没存过 kind → 什么都不做（沿用当前排版，避免无谓重排）；
          · 和当前布局一样 → 也不做（避免抖动）；
          · 不一样 → 套用（notify=False，防止触发保存/焦点回调形成循环）。
        """
        if self._applying_program_layout or not bot_id or not program_key:
            return False
        tab = self.tab_for(bot_id)
        if tab is None:
            return False
        #  只有"正显示着的"那个实例才需要按程序重排；后台窗口重排只会白闪一下 ✗
        try:
            if not tab.isVisible():
                return False
        except (RuntimeError, AttributeError):
            pass
        try:
            program_id = tab._key_to_program.get(program_key, "")
        except (RuntimeError, AttributeError):
            program_id = ""
        if not program_id:
            return False
        kind = ""
        try:
            kind = layout_model.normalize_kind(str(self._settings.value(
                layout_model.settings_program_layout_key(bot_id, program_id),
                "") or "").strip())
        except (TypeError, ValueError):
            return False
        if not kind:
            #  ④ 真机 2026-12-05：目标程序**没存过**偏好时，原来直接返回 ✗ →
            #  界面就停在"别的程序那套排版"（看起来"以最上面的程序为主" ✗）。
            #  按确认的模型：到它这儿就把它抬到首位 ✅ → 用当前模板 + 新 anchor 重排 ✅
            try:
                current_kind = tab.layout_kind()
            except (RuntimeError, AttributeError):
                current_kind = ""
            if not current_kind or current_kind == layout_model.KIND_CUSTOM:
                return False
            self._applying_program_layout = True
            try:
                tab.set_layout(current_kind, notify=False, program_id=program_id)
                return True
            except (RuntimeError, AttributeError, TypeError, ValueError):
                return False
            finally:
                self._applying_program_layout = False
        try:
            current = tab.layout_kind()
        except (RuntimeError, AttributeError):
            current = ""
        if kind == current:
            #  ⚠️ 真机 2026-12-05（诊断脚本 [3] 证实）：这里原来直接 return ✗
            #  → 模板一样时**连 anchor 都不换** ✗ → 点副程序后"当前程序"永远上不去 ✅
            #  按确认的模型（到谁那儿谁抬到首位 ✅），模板相同也要按**新 anchor** 重排 ✅
            #  （F3 的写入保护保证：这次重排不会把 kind/tree 写脏 ✅）
            self._applying_program_layout = True
            try:
                tab.set_layout(kind, notify=False, program_id=program_id)
                return True
            except (RuntimeError, AttributeError, TypeError, ValueError):
                return False
            finally:
                self._applying_program_layout = False
        #  5.5 最后一块：切走之前，把**当前这套排版**存回上一个焦点程序名下 ✅
        #  否则"在 A 下改成左右分屏、切到 B、再切回 A"时 A 的排版会丢 ✗
        previous = self._last_focus_program.get(bot_id, "")
        if previous and previous != program_id:
            self._remember_tree_for(bot_id, previous, tab)
        self._last_focus_program[bot_id] = program_id

        self._applying_program_layout = True
        try:
            #  ⚠️ 真机 2026-12-05 回归：这里一度改成"只要有 tree 就按树恢复" ✗，
            #  结果**旧版本遗留的过期树**（「单窗格」时代存的）盖过了模板 ——
            #  点副程序时整块被合并成 1 个窗格、只显示主程序 ✅
            #  所以树只在 kind == custom 时才用（custom 的树才代表用户当前的自定义排版 ✅）
            if kind == layout_model.KIND_CUSTOM:
                tree = layout_model.tree_from_json(self._settings.value(
                    layout_model.settings_program_tree_key(bot_id, program_id), ""))
                if tree is not None:
                    tab.apply_layout_tree(tree, notify=False,
                                          anchor_program=program_id)
                    return True
                return False
            tab.set_layout(kind, notify=False, program_id=program_id)
            return True
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return False
        finally:
            self._applying_program_layout = False

    def _single_layout_program(self, bot_id: str) -> str:
        """「只看该程序」要看哪個程序：优先**左栏高亮**的那一个，否则返回空。

        真机 2026-10-23："只看该程序就是只看左侧高光对应的程序" —— 之前这里
        退回了"窗格焦点"（通常就是主程序），所以用户看到永远只有主程序 ✗。
        """
        key = ""
        try:
            key = self._nav_selected_program_key() or ""
        except (RuntimeError, AttributeError):
            key = ""
        if not key:
            return ""
        tab = self.tab_for(bot_id)
        if tab is None:
            return ""
        try:
            program_id = tab._key_to_program.get(key, "")
        except (RuntimeError, AttributeError):
            return ""
        return program_id if program_id else ""

    def _remember_layout_kind(self, bot_id: str, kind: str,
                              program_id: str = "") -> None:
        """把布局模板名写进 QSettings。

        5.5（R2）：布局按**程序**存 —— 传了 program_id 就写 pane/<bot>/<prog>/kind；
        没传则退回旧的 bot 级键（迁移/兼容用）。
        """
        if not bot_id:
            return
        try:
            if program_id:
                self._settings.setValue(
                    layout_model.settings_program_layout_key(bot_id, program_id),
                    str(kind))
                if kind != layout_model.KIND_CUSTOM:
                    self._settings.remove(
                        layout_model.settings_program_tree_key(bot_id, program_id))
            else:
                self._settings.setValue(layout_model.settings_layout_key(bot_id), str(kind))
                if kind != layout_model.KIND_CUSTOM:
                    self._settings.remove(layout_model.settings_tree_key(bot_id))
            self._settings.sync()
        except (TypeError, ValueError):
            pass

    def _remember_layout_tree(self, bot_id: str, tab: Optional[BotTab]) -> None:
        """把自定义布局树写进 QSettings。"""
        if not bot_id or tab is None:
            return
        try:
            self._settings.setValue(
                layout_model.settings_layout_key(bot_id), layout_model.KIND_CUSTOM
            )
            self._settings.setValue(
                layout_model.settings_tree_key(bot_id),
                layout_model.tree_to_json(tab.layout_tree()),
            )
            self._settings.sync()
        except (TypeError, ValueError):
            pass

    def _forget_layout(self, bot_id: str) -> None:
        """清掉某个机器人的布局偏好（恢复默认 / 删除机器人时用）。"""
        if not bot_id:
            return
        try:
            for prefix in layout_model.SETTINGS_PANE_PREFIXES:
                if prefix == layout_model.SETTINGS_PANE_SIZES:
                    # 尺寸键带子路径，需要按前缀清理
                    for key in list(self._settings.allKeys()):
                        if key.startswith(prefix + bot_id):
                            self._settings.remove(key)
                    continue
                self._settings.remove(prefix + bot_id)
            self._settings.sync()
        except (TypeError, ValueError):
            pass

    def _restore_pane_layout(self, bot_id: str, tab: BotTab) -> bool:
        """打开窗口时套用布局偏好 —— **按"上次焦点那个程序"的偏好**（5.5 R2）。

        顺序：
          1. 先做旧数据迁移（bot 级 → 每个程序各一份，只做一次）；
          2. 读 layout_focus/<bot> 得到上次焦点程序；没有就用主程序；
          3. 按该程序的 kind / tree 套用，再恢复它的比例。
        """
        restored = False
        if tab is None:
            return False
        self._migrate_layout_to_programs(bot_id, tab)

        #  上次焦点那个程序
        program_id = ""
        try:
            focus_key = str(self._settings.value(
                layout_model.settings_focus_key(bot_id), "") or "").strip()
            program_id = tab._key_to_program.get(focus_key, "") if focus_key else ""
        except (RuntimeError, AttributeError, TypeError):
            program_id = ""
        if not program_id:
            try:
                program_id = tab._primary_program_id() or ""
            except (RuntimeError, AttributeError):
                program_id = ""

        kind = ""
        try:
            kind = layout_model.normalize_kind(str(self._settings.value(
                layout_model.settings_program_layout_key(bot_id, program_id), "") or "").strip())
        except (TypeError, ValueError):
            kind = ""

        try:
            if kind == layout_model.KIND_CUSTOM:
                tree = layout_model.tree_from_json(self._settings.value(
                    layout_model.settings_program_tree_key(bot_id, program_id), ""))
                if tree is not None:
                    restored = tab.apply_layout_tree(tree, notify=False)
            elif kind:
                restored = tab.set_layout(kind, notify=False,
                                          program_id=program_id)
            #  比例：这个程序那一份（键形如 pane/<bot>/<prog>/sizes/<path>）
            prefix = layout_model.settings_program_sizes_key(bot_id, program_id)
            sizes = {}
            for key in self._settings.allKeys():
                if not str(key).startswith(prefix):
                    continue
                path = str(key)[len(prefix):].lstrip("/")
                value = self._settings.value(key, None)
                if path and isinstance(value, (list, tuple)) and value:
                    sizes[path] = [int(v) for v in value]
            if sizes:
                tab.set_pane_sizes(sizes)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            pass
        return restored

    def _program_id_of_focus(self, tab: Optional[BotTab]) -> str:
        """当前焦点程序对应的 program id（拿不到返回空串）。"""
        if tab is None:
            return ""
        try:
            key = tab.focused_program()
            return tab._key_to_program.get(key, "") if key else ""
        except (RuntimeError, AttributeError):
            return ""

    def _program_ids_of(self, tab: Optional[BotTab]) -> List[str]:
        """这个 tab 里配置顺序的程序 id（迁移时逐个写入）。"""
        if tab is None:
            return []
        try:
            return [program.id for program in tab._programs_in_order()]
        except (RuntimeError, AttributeError):
            return []

    def _migrate_layout_to_programs(self, bot_id: str, tab: Optional[BotTab]) -> bool:
        """旧数据（bot 级）→ 每个程序各复制一份。返回是否做过迁移。

        真机 2026-10-23（方案 5.5 S2）：布局从"一个 bot 一棵树"改成"每个程序一套"，
        老用户之前存的 kind/tree/sizes 归 bot，不迁移就会丢偏好 ✅。
        """
        if not bot_id or tab is None:
            return False
        legacy = layout_model.legacy_layout_keys(bot_id)
        kind = str(self._settings.value(legacy[0], "") or "").strip()
        tree_json = self._settings.value(legacy[1], "")
        sizes = self._settings.value(legacy[2], None)
        if not kind and not tree_json and not sizes:
            return False
        program_ids = self._program_ids_of(tab)
        if not program_ids:
            return False
        for program_id in program_ids:
            try:
                if kind:
                    self._settings.setValue(
                        layout_model.settings_program_layout_key(bot_id, program_id), kind)
                if tree_json:
                    self._settings.setValue(
                        layout_model.settings_program_tree_key(bot_id, program_id), tree_json)
                if isinstance(sizes, dict) and sizes:
                    for path, value in sizes.items():
                        self._settings.setValue(
                            layout_model.settings_program_sizes_key(
                                bot_id, program_id, path), value)
            except (TypeError, ValueError):
                continue
        try:
            #  迁移完就删掉旧键 —— 否则每次打开窗口都会再迁移一次，
            #  日志区每次都冒出一行"[布局] 已迁移…"（真机 2026-10-23 反馈 ✗）
            for key in legacy:
                self._settings.remove(key)
            self._settings.sync()
        except (TypeError, ValueError):
            pass
        #  只写进日志一次，而且尽量短
        tab.append_all("[布局] 旧布局偏好已迁移到 {} 个程序\n".format(len(program_ids)))
        return True

    def _save_pane_layout(self, bot_id: str, tab: Optional[BotTab] = None) -> None:
        """把当前布局写进 QSettings —— **写到当前焦点程序名下**（5.5 R2）。

        每程序的键：pane/<bot>/<program>/kind | tree | sizes
        「上次看的是谁」仍按 bot 存（layout_focus/<bot>），用来在打开窗口时决定
        先按哪个程序的布局渲染。
        """
        target = tab if tab is not None else self.tab_for(bot_id)
        if target is None or not bot_id:
            return
        program_id = self._program_id_of_focus(target)
        if not program_id:
            return
        kind = target.layout_kind()
        #  F3（真机 2026-12-05）：正在**套用某个程序的布局**时，禁止把"当前这套排版"
        #  写进 kind/tree —— 否则重建触发的 layoutChanged 会把 A 的排版写到当前焦点
        #  （常常是主程序）名下 ✗ → "各程序配置互相覆盖" ✅
        #  比例（sizes）仍然照写：它只影响当前程序自己的窗格 ✅
        write_kind = not self._applying_program_layout
        try:
            if not write_kind:
                pass
            elif kind == layout_model.KIND_CUSTOM:
                self._settings.setValue(
                    layout_model.settings_program_tree_key(bot_id, program_id),
                    layout_model.tree_to_json(target.layout_tree()))
                self._settings.setValue(
                    layout_model.settings_program_layout_key(bot_id, program_id),
                    layout_model.KIND_CUSTOM)
            else:
                self._settings.setValue(
                    layout_model.settings_program_layout_key(bot_id, program_id), kind)
                self._settings.remove(
                    layout_model.settings_program_tree_key(bot_id, program_id))
            sizes = target.pane_sizes()
            if sizes:
                for path, value in sizes.items():
                    self._settings.setValue(
                        layout_model.settings_program_sizes_key(bot_id, program_id, path),
                        value)
            focused = target.focused_program()
            if focused:
                self._settings.setValue(layout_model.settings_focus_key(bot_id), focused)
            self._settings.sync()
        except (TypeError, ValueError):
            pass

    def _on_pane_layout_requested(self, kind: str) -> None:
        """窗格标题栏「布局」发来的请求：模板名 → apply_layout；"__reset__" → reset_layout。

        真机 2026-10-23：布局入口从顶部搬进了窗格标题栏，所以这里要有人接住它 ✗
        （第一版只把信号转发到 BotTab，主窗口没接 → 点了没反应）。
        """
        try:
            if kind == "__reset__":
                self.reset_layout()
            elif kind:
                self.apply_layout(kind)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            return

    def _on_tab_layout_changed(self, bot_id: str, _kind: str) -> None:
        """BotTab 报告布局或比例变化：立刻持久化。"""
        self._save_pane_layout(bot_id)
        self._rebuild_layout_menu()

    def _apply_layout_for_bot(self, bot_id: str, kind: str) -> bool:
        """对指定机器人套用布局模板（左栏右键菜单用）。"""
        if not bot_id:
            return False
        tab = self.tab_for(bot_id)
        if tab is not None:
            ok = tab.set_layout(kind, notify=True)
            if ok:
                self._after_layout_changed(bot_id, kind)
            return ok
        self._remember_layout_kind(bot_id, kind)
        bot = self.config.get_bot(bot_id)
        self.statusBar().showMessage(
            "「{}」的布局已记录：{}（打开窗口后生效）".format(
                bot.name if bot is not None else bot_id,
                layout_model.LAYOUT_KIND_LABELS.get(kind, kind),
            ),
            5000,
        )
        return True

    def _reset_layout_for_bot(self, bot_id: str) -> bool:
        """对指定机器人恢复默认布局（左栏右键菜单用）。"""
        if not bot_id:
            return False
        tab = self.tab_for(bot_id)
        if tab is None:
            self._forget_layout(bot_id)
            return True
        ok = tab.reset_layout()
        if ok:
            self._forget_layout(bot_id)
            self._save_pane_layout(bot_id, tab)
            self._rebuild_layout_menu()
        return ok

    def _save_split_state(self, bot_id: str) -> None:
        tab = self._tabs.get(bot_id)
        if tab is None:
            return
        sizes = tab.split_sizes()
        if sizes:
            self._settings.setValue(SETTINGS_SPLIT_PREFIX + bot_id, sizes)

    def _apply_layout_from_dialog(self, dialog: "EditBotDialog") -> bool:
        """把编辑对话框里选的「布局模板」立即套到已打开的窗口上（N4）。

        布局写在 QSettings（`pane/layout/<bot_id>`），与「视图 → 分屏布局」
        菜单共用一份记忆；这里只做**实时生效**：窗口已打开就直接换布局，
        没打开则什么都不用做（下次打开时自然按新模板构建）。

        返回是否真的套用了（用于状态栏提示与自检）。
        """
        try:
            if not dialog.layout_template_applied():
                return False
            bot_id = dialog.bot_id()
            kind = dialog.selected_layout_kind()
        except (AttributeError, TypeError):
            return False
        if not bot_id:
            return False

        # 写记忆（空串 = 回到「自动」，交给 _forget_layout 清理）
        if kind:
            self._remember_layout_kind(bot_id, kind)
        else:
            self._forget_layout(bot_id)

        tab = self._tabs.get(bot_id)
        if tab is None:
            self._rebuild_layout_menu()
            return False
        try:
            if kind:
                changed = tab.set_layout(kind, notify=False)
            else:
                changed = tab.reset_layout()
        except (AttributeError, TypeError, RuntimeError):
            changed = False
        self._rebuild_layout_menu()
        self._schedule_nav_refresh(bot_id)
        return bool(changed)
