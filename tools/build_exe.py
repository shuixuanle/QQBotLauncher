# -*- coding: utf-8 -*-
"""一键打包：用 PyInstaller 生成两个"双击即用"的 exe。

产出（都在 dist\\ 下）：
    QQBot启动管理器.exe             普通模式（不提权，需要提权的程序会弹 UAC）
    QQBot启动管理器（管理员）.exe   管理员模式（内嵌 requireAdministrator 清单，
                                    双击弹一次 UAC，之后提权程序不再弹）

另外自动产出（发布用 ✅）：
    QQBotLauncher-v<版本>.exe        普通模式的**英文名副本**（GitHub 附件只能用 ASCII ✗）
    QQBotLauncher-admin-v<版本>.exe  管理员模式的英文名副本
    SHA256SUMS.txt                   上面两个副本的哈希（发布页一并上传）

版本号来源：仓库根的 `VERSION` 文件（一行 `1.0.1`）；打包时自动生成
`build\\version_info.txt`，写进 exe 的「文件属性 → 详细信息」✅

为什么要打包（相对于 .bat / .vbs 启动脚本）：
    · 不再依赖"哪个 Python 装没装 PyQt6"（解释器与依赖都打进 exe）
    · 没有控制台窗口，也没有 .vbs/.bat 的脚本执行确认框
    · 可以直接建快捷方式、放进 shell:startup 开机自启

用法：
    python tools\\build_exe.py              # 前置检查 + 打包 + 生成发布副本/哈希
    python tools\\build_exe.py --check      # 只做前置检查
    python tools\\build_exe.py --clean-dist # 打包前先清空 dist\\（清掉旧版本的副本）
    python tools\\build_exe.py --one        # 只打包普通模式
    python tools\\build_exe.py --admin      # 只打包管理员模式
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:      # 让 `import app.version` 在 tools\ 下也能工作
    sys.path.insert(0, str(ROOT))
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"

SPEC_NORMAL = BUILD_DIR / "QQBotLauncher.spec"
SPEC_ADMIN = BUILD_DIR / "QQBotLauncherAdmin.spec"
MANIFEST_ADMIN = BUILD_DIR / "admin.manifest"

VERSION_FILE = ROOT / "VERSION"
VERSION_INFO = BUILD_DIR / "version_info.txt"

#: 打出来的两个 exe 的原始文件名（中文 ✗ 不能当附件 ✗）
EXE_NORMAL_NAME = "QQBot启动管理器.exe"
EXE_ADMIN_NAME = "QQBot启动管理器（管理员）.exe"

failures = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(("  [OK]   " if cond else "  [FAIL] ") + label + (("  " + detail) if detail else ""))
    if not cond:
        failures.append(label)


def info(label: str, value) -> None:
    print("  {:<28} {}".format(label, value))


def candidate_pythons() -> list:
    """这台机器上可能装了 PyQt6 + PyInstaller 的解释器（按"最可能"排序）。

    真机 2026-12-05：PATH 上的 `python` 是 Inkscape 自带的（没有 PyQt6 ✗），
    用户先后试了 python / py -3.13 都失败 —— 而真正能打包的是 3.14 那个 ✓。
    所以这里照启动脚本的顺序找一遍，直接告诉他用哪个 ✅
    """
    folders = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        base = Path(local) / "Programs" / "Python"
        try:
            if base.is_dir():
                folders.extend(sorted(base.glob("Python3*"), reverse=True))
        except OSError:
            pass                    # 沙箱/权限不足时跳过（提示是尽力而为 ✅）
    try:
        folders.extend(sorted(Path("C:\\").glob("Python3*"), reverse=True))
    except OSError:
        pass
    # PATH 上的 python.exe（排在最后：多半是别的软件自带的）
    try:
        where = shutil.which("python")
    except (OSError, ValueError):
        where = None
    if where:
        folders.append(Path(where).parent)

    found, seen = [], set()
    for folder in folders:
        exe = Path(folder) / "python.exe"
        key = str(exe).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if not exe.exists():
                continue
        except OSError:
            continue
        found.append(exe)
    return found


def can_build_with(exe: Path) -> bool:
    """这个解释器是否同时有 PyQt6 与 PyInstaller（用它跑一句 python -c 判断）。"""
    try:
        proc = subprocess.run(
            [str(exe), "-c", "import PyQt6, PyInstaller"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def suggest_builder() -> None:
    """当前解释器不能打包时，直接指出这台机器上该用哪个 ✅"""
    print("\n  正在找这台机器上能打包的解释器（需要有 PyQt6 + PyInstaller）…")
    for exe in candidate_pythons():
        if Path(exe) == Path(sys.executable):
            continue
        if can_build_with(exe):
            print("  >>> 用它跑（复制下面这一整行）：")
            print('      "{}" tools\\build_exe.py'.format(exe))
            return
    print("  没找到现成的：请给**同一个**解释器装齐依赖 ✅")
    print("      <那个 python.exe> -m pip install PyQt6 pyinstaller")


def read_version() -> str:
    """从仓库根 `VERSION` 读版本号（读不到/格式不对返回空串）。"""
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", text)
    return text if match else ""


def version_numbers(version: str) -> tuple:
    """`1.0.1` → `(1, 0, 1, 0)`（exe 文件属性要求的四段式）。"""
    parts = []
    for chunk in (version or "0.0.0").split(".")[:3]:
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts) + (0,)


def version_info_source(version: str) -> str:
    """生成 `build/version_info.txt` 的内容（PyInstaller 的 version_file 格式）。"""
    v4 = version_numbers(version)
    return """# -*- coding: utf-8 -*-
# 由 tools\\build_exe.py 从 VERSION 自动生成 —— **不要手改**（改 VERSION 再跑一次即可）
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v4},
    prodvers={v4},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080404b0', [
        StringStruct('CompanyName', 'QQBotLauncher'),
        StringStruct('FileDescription', 'QQBot启动管理器'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'QQBotLauncher'),
        StringStruct('OriginalFilename', 'QQBotLauncher.exe'),
        StringStruct('ProductName', 'QQBot启动管理器'),
        StringStruct('ProductVersion', '{version}'),
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
""".format(v4=v4, version=version)


def write_version_info(version: str) -> Path:
    """把版本信息文件写到 build/version_info.txt（两个 spec 都会引用它）。"""
    VERSION_INFO.write_text(version_info_source(version), encoding="utf-8")
    return VERSION_INFO


def clean_dist(dry_run: bool = False) -> int:
    """清空 dist\\（`--clean-dist` 用）。

    为什么要它：发布副本是"英文名 + 版本号"✅，上一版的
    `QQBotLauncher-v1.0.1.exe` / `-admin` 会一直留在 dist\\ 里 ✗ ——
    容易传错版本，也不方便一眼看出"这次产出了什么" ✅
    """
    if not DIST_DIR.exists():
        print("  dist\\ 不存在，无需清理")
        return 0
    removed = 0
    total = 0
    for item in sorted(DIST_DIR.iterdir()):
        if dry_run:
            print("  （演练）会删除：{}".format(item.name))
            continue
        try:
            if item.is_dir():
                shutil.rmtree(str(item))
            else:
                item.unlink()
            removed += 1
        except OSError as exc:
            print("  ✗ 删不掉 {}：{}".format(item.name, exc))
            continue
        total += 1
    if not dry_run:
        print("  已清空 dist\\（删除 {} 项）".format(total))
    return removed


def sha256_of(path: Path) -> str:
    """文件 SHA256（分块读，避免把 40MB 的 exe 一次性塞进内存）。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_artifacts(version: str) -> list:
    """把 dist 里的中文名 exe 复制成**英文名 + 版本号**，并生成 SHA256SUMS.txt。

    为什么必须英文名：GitHub 的上传接口会把中文文件名剥掉，只剩 ASCII，
    于是两个附件会变成同名 ✗（真机 2026-10-06 踩过）。发布时用这两个副本 ✅
    """
    if not version:
        print("  跳过发布副本：读不到 VERSION")
        return []
    pairs = [
        (EXE_NORMAL_NAME, "QQBotLauncher-v{}.exe".format(version)),
        (EXE_ADMIN_NAME, "QQBotLauncher-admin-v{}.exe".format(version)),
    ]
    made = []
    for source_name, target_name in pairs:
        source = DIST_DIR / source_name
        if not source.exists():
            print("  跳过（还没打出来）：{}".format(source_name))
            continue
        target = DIST_DIR / target_name
        shutil.copy2(str(source), str(target))
        made.append(target)
        info("  " + target_name, "{:.1f} MB".format(target.stat().st_size / (1024 * 1024)))

    if not made:
        return []

    lines = ["{}  {}".format(sha256_of(path), path.name) for path in made]
    sums = DIST_DIR / "SHA256SUMS.txt"
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("  SHA256：")
    for line in lines:
        print("    " + line)
    print("  已写出 {}".format(sums))
    return made + [sums]


def spec_code(text: str) -> str:
    """只保留 spec 里**真正的代码行**（去掉注释与文档字符串）。

    为什么需要：隐私检查是"看 spec 里有没有提到某个文件名"，而注释/文档字符串里
    恰恰会**说明**"不要把 xxx 打进去" —— 不去掉的话，解释文字反而会被当成违规
    （真机 2026-10-06 第一次跑就误报了 3 条）。
    """
    out, in_doc = [], False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.count('"""') == 1:
            in_doc = not in_doc
            continue
        if in_doc or stripped.startswith("#"):
            continue
        out.append(line)
    return "\n".join(out)


def preflight() -> None:
    print("[1] 构建环境")
    info("Python", "{} ({})".format(sys.version.split()[0], sys.executable))
    info("项目目录", ROOT)

    check("main.py 存在", (ROOT / "main.py").exists())

    try:
        import PyQt6  # noqa: F401

        pyqt_ok = True
        pyqt_version = getattr(
            __import__("PyQt6.QtCore", fromlist=["QT_VERSION_STR"]), "QT_VERSION_STR", "?"
        )
    except ImportError as exc:
        pyqt_ok = False
        pyqt_version = str(exc)
    check("当前解释器有 PyQt6（打包需要）", pyqt_ok, pyqt_version)

    try:
        import PyInstaller

        pyi_ok = True
        pyi_version = PyInstaller.__version__
    except ImportError:
        pyi_ok = False
        pyi_version = "未安装：pip install pyinstaller"
    check("PyInstaller 可用", pyi_ok, pyi_version)

    if not (pyqt_ok and pyi_ok):
        suggest_builder()

    check("普通模式 spec 存在", SPEC_NORMAL.exists(), str(SPEC_NORMAL))
    check("管理员模式 spec 存在", SPEC_ADMIN.exists(), str(SPEC_ADMIN))
    check("管理员清单存在", MANIFEST_ADMIN.exists(), str(MANIFEST_ADMIN))

    print("\n[2] 打包配置检查")
    version = read_version()
    info("版本（VERSION）", version or "读不到 ✗")
    check("VERSION 存在且是 x.y.z", bool(version), str(VERSION_FILE))
    py_version = ""
    try:
        import app.version as app_version  # noqa: F401  (从仓库根导入)

        py_version = getattr(app_version, "__version__", "")
    except ImportError as exc:
        py_version = "导入失败：{}".format(exc)
    check("app/version.py 与 VERSION 一致", py_version == version,
          "{} vs {}".format(py_version, version))

    if SPEC_NORMAL.exists():
        text = SPEC_NORMAL.read_text(encoding="utf-8")
        check("  普通模式：无控制台（console=False）", "console=False" in text)
        check("  普通模式：不请求提权", "requireAdministrator" not in text)
        check("  普通模式：带 version_info（exe 文件属性）", "version_info.txt" in text)
    if SPEC_ADMIN.exists():
        text = SPEC_ADMIN.read_text(encoding="utf-8")
        check("  管理员模式：无控制台（console=False）", "console=False" in text)
        check("  管理员模式：内嵌 admin.manifest", "admin.manifest" in text)
        check("  管理员模式：带 version_info（exe 文件属性）", "version_info.txt" in text)
    if MANIFEST_ADMIN.exists():
        text = MANIFEST_ADMIN.read_text(encoding="utf-8")
        check("  清单里 requestedExecutionLevel = requireAdministrator",
              'level="requireAdministrator"' in text)

    print("\n[3] 隐私检查：**不许把作者本机的东西打进 exe**")
    #  真机事故（2026-10-06）：spec 里原来写的是整目录 (PROJECT_ROOT/"scripts", "scripts")，
    #  于是作者本机专用的 scripts\hydrant_dir.txt（里面是 <bot根目录>\... 这种个人路径）
    #  和 start_hydrant.bat 一起被打进了 exe —— 别人下载到的包里带着作者的本机路径。
    for spec in (SPEC_NORMAL, SPEC_ADMIN):
        if not spec.exists():
            continue
        name = spec.name
        #  ⚠️ 只看代码行：注释/文档字符串里会**说明**"别打某个文件"，
        #  不去掉的话解释文字反而会被判违规（第一次跑就误报 3 条）。
        text = spec_code(spec.read_text(encoding="utf-8"))
        check("  {}：没有整目录打包 scripts/".format(name),
              '(PROJECT_ROOT / "scripts", "scripts")' not in text)
        check("  {}：没有把 bots_config.json 打进包".format(name),
              "bots_config.json" not in text)
        #  白名单里的文件必须真的存在（否则打包会失败，早点说清楚）
        check("  {}：白名单文件都在（scripts/README.md）".format(name),
              (ROOT / "scripts" / "README.md").exists())
    #  本机专用文件绝不能被 spec 引用
    for personal in ("hydrant_dir.txt", "start_hydrant.bat", "README-start_hydrant.md"):
        hits = []
        for spec in (SPEC_NORMAL, SPEC_ADMIN):
            if spec.exists() and personal in spec_code(spec.read_text(encoding="utf-8")):
                hits.append(spec.name)
        check("  本机专用文件没被写进 spec：{}".format(personal), not hits,
              "；".join(hits))


def run_pyinstaller(spec: Path) -> bool:
    """调用 PyInstaller。优先用 `python -m PyInstaller`，避免 PATH 上没有 pyinstaller.exe。"""
    cmd = [sys.executable, "-m", "PyInstaller", str(spec), "--noconfirm", "--clean",
           "--distpath", str(DIST_DIR), "--workpath", str(BUILD_DIR / "work")]
    print("\n$ {}".format(" ".join(cmd)))
    try:
        completed = subprocess.run(cmd, cwd=str(ROOT), check=False)
    except OSError as exc:
        print("  启动 PyInstaller 失败：{}".format(exc))
        return False
    return completed.returncode == 0


# 控制台兜底：中文 Windows 的控制台默认是 cp936，编码不了 ▸ / ⇄ / ✓ 这类符号，
# 直接 print 会抛 UnicodeEncodeError，把检查器自己弄崩（真机踩过：run_all_checks
# 里两个检查器就是这么红的）。这里统一退化成 ?，绝不因为"输出"而中断检查。
try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


def main() -> int:
    args = set(sys.argv[1:])
    preflight()

    if failures:
        print("\n前置检查未通过，已停止。请先解决上面的 [FAIL]。")
        return 1
    if "--check" in args:
        print("\n前置检查全部通过（未打包，因为指定了 --check）。")
        return 0

    version = read_version()
    if not version:
        print("\n读不到 VERSION，停止打包。")
        return 1
    if "--clean-dist" in args:
        print("\n[2.4] 清空 dist\\（--clean-dist）")
        clean_dist()
    info_path = write_version_info(version)
    print("\n[2.5] 已生成版本信息：{}（版本 {}）".format(info_path.name, version))

    want_normal = "--admin" not in args
    want_admin = "--one" not in args

    print("\n[3] 开始打包（首次约 1-3 分钟）")
    results = {}
    if want_normal:
        print("\n---- 普通模式 ----")
        results["普通"] = run_pyinstaller(SPEC_NORMAL)
    if want_admin:
        print("\n---- 管理员模式 ----")
        results["管理员"] = run_pyinstaller(SPEC_ADMIN)

    print("\n[4] 产物")
    for label, ok in results.items():
        info("{}模式".format(label), "成功" if ok else "失败")
    if DIST_DIR.exists():
        for item in sorted(DIST_DIR.glob("*.exe")):
            size_mb = item.stat().st_size / (1024 * 1024)
            info("  " + item.name, "{:.1f} MB".format(size_mb))

    print("\n[5] 发布副本（英文名 + 版本号）与哈希")
    artifacts = publish_artifacts(version)

    print("\n提示：")
    print("  · bot 配置文件 bots_config.json 会生成在 exe **旁边**（首次运行）。")
    print("  · 把 exe 复制到别处也能自洽运行；建议连同 scripts\\ 一起复制。")
    print("  · 管理员版双击会弹一次 UAC —— 这是内嵌清单要求的，属预期行为。")
    print("  · 发布时上传 dist\\ 下的：QQBotLauncher-v{0}.exe / "
          "QQBotLauncher-admin-v{0}.exe / SHA256SUMS.txt".format(version))

    failed = [label for label, ok in results.items() if not ok]
    print("\n结果：", "全部通过" if not failed else "失败：{}".format(failed))
    if not failed and artifacts:
        print("发布产物：{} 个".format(len(artifacts)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
