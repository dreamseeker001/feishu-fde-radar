"""Install site-radar and start the personal Feishu deployment by default."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


SOURCE = Path(__file__).absolute().parents[1]
# Feishu Community strips binary assets from Skill downloads. Only the two
# README illustrations may be absent. Preserve either one when included.
OPTIONAL_IMAGES = ("docs/images/panel.png", "docs/images/preferences.png")
# Never walk the checkout. It can also contain private config, exports and Git data.
FILES = (
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "docs/USER_GUIDE.md",
    *OPTIONAL_IMAGES,
    "config.example.json",
    "references/panel.md",
    "references/runbook.md",
    "references/source.md",
    "references/setup.md",
    "references/tables.json",
    "scripts/demo.py",
    "scripts/baseline.py",
    "scripts/deploy.py",
    "scripts/install.py",
    "scripts/plan.py",
    "scripts/preflight.py",
    "scripts/prepare.py",
    "scripts/rescore.py",
    "scripts/scoring.py",
    "tests/test_install.py",
    "tests/test_baseline.py",
    "tests/test_deploy.py",
    "tests/test_logic.py",
    "tests/test_preflight.py",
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
    files = []
    for name in FILES:
        try:
            data = source_bytes(SOURCE, name)
        except FileNotFoundError:
            if name not in OPTIONAL_IMAGES:
                raise
            continue
        files.append((name, data))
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


def preflight(target, environment, state_dir):
    # Check the installed copy. deploy.py verifies the actual user only once.
    cmd = [sys.executable, "-B", str(target / "scripts/preflight.py"),
           "--environment", environment]
    if state_dir is not None:
        cmd += ["--state-dir", str(state_dir)]
    code = 1
    try:
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=30,
                                env={**os.environ, "PYTHONUTF8": "1"})
        code = result.returncode or 1
        report = json.loads(result.stdout)
        if not isinstance(report, dict) or report.get("status") not in ("compatible", "blocked"):
            raise ValueError("无效的预检结果")
        if result.returncode == 0 and report["status"] == "compatible":
            return 0
        if report["status"] != "blocked":
            raise ValueError("预检未正常退出")
    except (OSError, ValueError, subprocess.SubprocessError):
        # Do not relay raw process errors, which may include local paths.
        report = {"status": "blocked", "environment": environment,
                  "issues": ["未能完成运行环境检查，请在已安装目录中重新预检。"]}
    print(json.dumps(report, ensure_ascii=False))
    print("技能文件已复制，未启动飞书部署。请在已安装目录重跑 scripts/preflight.py，"
          "通过后继续 scripts/deploy.py，无需重复安装。", file=sys.stderr)
    return code


def main():
    parser = argparse.ArgumentParser(description="安装 site-radar 并启动飞书部署检查。")
    parser.add_argument("--skills-dir", required=True, help="宿主存放技能的根目录")
    parser.add_argument("--environment", choices=("local", "cloud"), default="local",
                        help="仅标记当前运行环境，默认 local。不切换机器或启动云电脑。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="只体验虚构数据，不接入飞书")
    mode.add_argument("--files-only", action="store_true", help="只复制程序，不启动后续步骤")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--total", type=int)
    parser.add_argument("--apply", action="store_true", help="授权写入私人表和首轮")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--name", help="经本人确认的自定义个人表标题")
    args = parser.parse_args()
    if (args.files_only or args.offline) and any((args.snapshot, args.total is not None, args.apply, args.state_dir, args.name)):
        parser.error("仅复制或离线体验不能混用飞书参数。")
    try:
        target = install(args.skills_dir)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"安装未完成。{exc}\n")
    if not (args.files_only or args.offline):
        status = preflight(target, args.environment, args.state_dir)
        if status:
            return status
    print(f"已复制技能文件到 {target}", flush=True)
    if args.files_only:
        return
    if args.offline:
        return subprocess.call([sys.executable, "-B", str(target / "scripts/demo.py")])
    cmd = [sys.executable, "-B", str(target / "scripts/deploy.py")]
    for flag, value in (("--snapshot", args.snapshot), ("--total", args.total),
                        ("--state-dir", args.state_dir), ("--name", args.name)):
        if value is not None:
            cmd += [flag, str(value)]
    if args.apply:
        cmd.append("--apply")
    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main())
