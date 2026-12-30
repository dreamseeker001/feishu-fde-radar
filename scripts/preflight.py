"""Check the current runtime only. No provisioning, scheduler, market or IM calls."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "SKILL.md", "config.example.json", "references/tables.json", "references/setup.md",
    "references/source.md", "references/runbook.md", "scripts/install.py", "scripts/demo.py",
    "scripts/baseline.py", "scripts/deploy.py", "scripts/plan.py", "scripts/prepare.py",
    "scripts/rescore.py", "scripts/scoring.py",
)


def state_access(state_dir):
    """Estimate access without writing a probe file or reading any private config."""
    try:
        path = Path(state_dir).expanduser().resolve()
        if path == ROOT or ROOT in path.parents:
            return "blocked"
        parent = path
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if parent.is_dir() and os.access(parent, os.R_OK | os.W_OK | os.X_OK):
            return "accessible" if parent == path else "parent_accessible"
    except (OSError, RuntimeError, ValueError):
        pass
    return "blocked"


def auth_support():
    try:
        command = shutil.which("lark-cli")
        if not command:
            return "missing"
        result = subprocess.run(
            [command, "auth", "status", "--help"], capture_output=True, timeout=12,
            stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
            env={**os.environ, "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1",
                 "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1"},
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    # Some bundled CLIs return top-level help even for unsupported commands.
    help_text = result.stdout + "\n" + result.stderr
    flags = set(re.findall(r"(?<!\S)--[\w-]+", help_text))
    if (result.returncode or not re.search(r"\bauth\s+status\b", help_text)
            or not {"--json", "--verify"} <= flags):
        return "unsupported"
    return "supported"


def check(environment="local", state_dir="~/.site-radar", verify_identity=False):
    issues = []
    if sys.version_info[:2] < (3, 9):
        issues.append("请在当前环境使用 Python 3.9 或更高版本。")
    missing = []
    for name in REQUIRED:
        try:
            path = ROOT / name
            if path.is_file() and os.access(path, os.R_OK):
                continue
        except OSError:
            pass  # Report only the known bundle name, not an absolute path.
        missing.append(name)
    if missing:
        issues.append("技能运行文件缺失或不可读，请检查安装包与文件权限。说明图片可以省略。")
    state = state_access(state_dir)
    if state == "blocked":
        issues.append("请用 --state-dir 指定技能目录外、本人可读写的持久目录。")
    auth = auth_support()
    if auth == "missing":
        issues.append("当前环境找不到 lark-cli，请在实际执行端检查安装和 PATH。")
    elif auth == "unavailable":
        issues.append("lark-cli 未响应或无法启动，请检查当前执行端的工具环境。")
    elif auth == "unsupported":
        issues.append("请确认当前 lark-cli auth status 支持 --json 和 --verify。无法核验本人时停止部署。")

    identity = "not_checked"
    if verify_identity:
        identity = "skipped"
        if not issues:
            try:
                import deploy
                # Never serialize the returned identifier, even on a successful check.
                if not deploy.identity():
                    raise ValueError("Identity unavailable")
                identity = "verified"
            except (ImportError, OSError, ValueError, RuntimeError, AttributeError, SyntaxError,
                    TypeError, subprocess.SubprocessError):
                identity = "blocked"
                issues.append("未能核验本人。请在当前环境检查网络、飞书登录及本人授权，再次核验。")
    pending = [
        "确认技能及私有状态可在下次运行时复用。",
        "核对本人数据使用许可、市场浏览器登录或获准的完整快照，以及个人表访问权限。",
        "如需定时或推送，另行核实授权、执行额度、调度和本人消息送达。",
    ]
    if environment == "cloud":
        pending.insert(0, "cloud 仅标记运行环境。请在豆包云电脑新会话中重新检查技能、CLI 和登录状态。")
    return {
        "status": "blocked" if issues else "compatible",
        "environment": environment, "python": "%d.%d" % sys.version_info[:2],
        "missing_files": missing, "state_dir": state, "auth_status": auth,
        "identity": identity, "issues": issues, "host_checks": pending,
    }


def main():
    parser = argparse.ArgumentParser(description="仅检查当前执行端的运行条件，不部署或发信。")
    parser.add_argument("--environment", choices=("local", "cloud"), default="local",
                        help="标记当前执行环境，不切换机器或启动云电脑。")
    parser.add_argument("--state-dir", default="~/.site-radar", help="与后续部署使用同一私有目录。")
    parser.add_argument("--verify-identity", action="store_true", help="额外联网核验当前飞书本人身份。")
    args = parser.parse_args()
    result = check(args.environment, args.state_dir, args.verify_identity)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "compatible" else 1


if __name__ == "__main__":
    sys.exit(main())
