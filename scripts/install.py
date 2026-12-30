"""Install the public site-radar files offline, without merging an existing skill."""
import argparse
import os
from pathlib import Path
import stat


SOURCE = Path(__file__).absolute().parents[1]
# Never walk the checkout. It can also contain private config, exports and Git data.
FILES = (
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "docs/USER_GUIDE.md",
    "docs/images/panel.png",
    "docs/images/preferences.png",
    "config.example.json",
    "references/panel.md",
    "references/runbook.md",
    "references/setup.md",
    "references/tables.json",
    "scripts/demo.py",
    "scripts/install.py",
    "scripts/plan.py",
    "scripts/prepare.py",
    "scripts/rescore.py",
    "scripts/scoring.py",
    "tests/test_install.py",
    "tests/test_logic.py",
    "tests/test_prepare.py",
    "panel_src/client/src/app.tsx",
    "panel_src/client/src/api/radar.ts",
    "panel_src/client/src/pages/Radar/demo.ts",
    "panel_src/client/src/pages/Radar/index.tsx",
    "panel_src/client/src/pages/Radar/OpportunityList.tsx",
    "panel_src/client/src/pages/Radar/radar.css",
    "panel_src/client/src/pages/Radar/RadarPanels.tsx",
    "panel_src/client/src/pages/Radar/rules.ts",
    "panel_src/client/src/pages/Radar/useRadar.ts",
    "panel_src/shared/api.interface.ts",
    "SKILL.md",  # Keep the discovery marker last in case a write fails.
)


def checked_stat(path):
    info = path.lstat()
    # Python 3.9 lacks Path.is_junction(). Refuse Windows reparse points as well.
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"拒绝使用符号链接或重解析点 {path}")
    return info


def source_bytes(source, name):
    path = source
    for part in Path(name).parts:
        if not stat.S_ISDIR(checked_stat(path).st_mode):
            raise NotADirectoryError(path)
        path /= part
    info = checked_stat(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"只能复制普通文件 {path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError(f"读取期间源文件发生替换 {path}")
        return stream.read()


def ensure_directory(path):
    try:
        info = checked_stat(path)
    except FileNotFoundError:
        if path.parent == path:
            raise
        ensure_directory(path.parent)
        path.mkdir(mode=0o700)
    else:
        if not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(path)


def install(skills_dir):
    if not str(skills_dir).strip():
        raise ValueError("请指定宿主的技能根目录")
    root = Path(skills_dir).expanduser().absolute()
    target = root / "site-radar"
    # Validate the entire small bundle before writing anything. mkdir and xb
    # both reject existing names, including dangling links and concurrent installs.
    files = [(name, source_bytes(SOURCE, name)) for name in FILES]
    ensure_directory(root)
    try:
        target.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise FileExistsError(f"目标已存在，已保留原目录和个人配置 {target}") from exc
    for name, data in files:
        dest = target / name
        ensure_directory(dest.parent)
        with dest.open("xb") as stream:
            stream.write(data)
    return target


def main():
    parser = argparse.ArgumentParser(description="离线安装 site-radar，仅在新目录写入公开文件。")
    parser.add_argument("--skills-dir", required=True, help="宿主存放技能的根目录")
    args = parser.parse_args()
    try:
        target = install(args.skills_dir)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"安装未完成。{exc}\n")
    print(f"已离线安装到 {target}")
    print(f'运行示例请执行 python -B "{target / "scripts" / "demo.py"}"')


if __name__ == "__main__":
    main()
