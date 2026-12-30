"""Provision or resume a personal Feishu radar, then verify its first silent batch."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import tempfile
from datetime import datetime
from urllib.parse import urlsplit

from plan import ZONE, make_plan, read_json, verified
from rescore import Base, require, safe

ROOT = Path(__file__).resolve().parents[1]
TITLE = "FDE 机会雷达 · 个人版"
TABLES = {"config": "个人配置", "opportunity": "机会清单", "run_log": "运行记录", "reminder": "提醒"}
SCHEMA = read_json(ROOT / "references/tables.json")


def initial(owner):
    return {"安装标记": "fde-radar-personal", "版本": "1", "部署状态": "已安装", "归属": owner,
            "偏好版本": 1, "生效版本": 0, "当前轮次": 0, "最低星级": 4, "暂停提醒": True,
            "是否提醒已截止": False, "星级权重": "专长:40,地点:20,报酬:20,资格:20"}


def cli(*args):
    cmd = shutil.which("lark-cli")
    require(cmd, "未找到 lark-cli。请在具备飞书用户授权的豆包工作环境继续。")
    argv = list(args)
    with tempfile.TemporaryDirectory() as tmp:
        for flag in ("--fields", "--json"):
            if flag not in argv or args[0] != "base":
                continue
            i = argv.index(flag) + 1
            if i < len(argv) and argv[i].startswith(("[", "{")):
                (Path(tmp) / "payload.json").write_text(argv[i], encoding="utf8")
                argv[i] = "@payload.json"
        r = subprocess.run([cmd, *argv], cwd=tmp, capture_output=True, timeout=75)
    if r.returncode:
        hint = "请在官方界面检查本人登录和相关权限。"
        if r.returncode == 10:
            hint = "需要用户确认该操作。"
        raise RuntimeError(f"{args[1]} 未完成。{hint}若请求可能已提交，请先对账。")
    try:
        return json.loads(r.stdout.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError(f"{args[1]} 返回不可识别。请先对账。") from exc


def identity():
    obj = cli("auth", "status", "--json", "--verify")
    u = obj.get("identities", {}).get("user", {})
    require(obj.get("verified") is True and u.get("status") == "ready",
            "飞书本人身份尚未核验，请先完成官方登录。")
    return safe(u.get("openId"), r"ou_[A-Za-z0-9]+")


def ask(domain, action, *args):
    obj = cli(domain, action, "--as", "user", *args)
    require(obj.get("ok") is True and obj.get("identity") == "user" and isinstance(obj.get("data"), dict),
            action + " 未返回有效的用户结果")
    return obj["data"]


def mutate(action, *args):
    require(ask("base", action, *args, "--dry-run").get("api"), action + " 预览失败")
    result = ask("base", action, *args)
    require(not result.get("ignored_fields"), "存在忽略字段，先核对已写内容")
    return result


def discover(owner, name):
    # Search within owned Base files only. Never assume similarly named files are interchangeable.
    res = ask("drive", "+search", "--query", name, "--only-title", "--mine",
              "--doc-types", "bitable", "--page-size", "20")
    require(res.get("has_more") is False and "results" in res and
            (isinstance(res["results"], list) or (res["results"] is None and res.get("total") == 0)),
            "同名表检索不完整，不能自动新建。")
    tokens = set()
    for item in res["results"] or []:
        title = re.sub(r"</?h[b]?>", "", item["title_highlighted"]).strip()
        if title != name:
            continue
        meta = item["result_meta"]
        require(meta.get("owner_id") == owner, "同名表归属不符")
        tokens.add(safe(meta.get("token"), r"[A-Za-z0-9_-]{10,80}"))
    require(len(tokens) <= 1, "存在多份同名个人表，请先核对使用哪一份。")
    return next(iter(tokens), None)


def privacy(token, owner, new=False):
    args = ["--type", "bitable", "--token", token]
    policy = ask("drive", "+permission-get-setting", *args)["permission_public"]
    acl = ask("drive", "+member-list", *args)
    people = acl.get("items")
    require(acl.get("has_more") is not True and people and
            all(m.get("member_type") == "openid" and m.get("member_id") == owner for m in people)
            and any(m.get("perm") == "full_access" for m in people),
            "发现其他协作者或无法确认本人权限。请先核对访问范围，不自动移除协作者。")
    if new and policy.get("link_share_entity") in ("tenant_readable", "tenant_editable",
                                                     "anyone_readable", "anyone_editable"):
        return False
    require(policy.get("link_share_entity") == "closed",
            "已有表的链接分享未关闭或不明确。请先核对权限。未改动原表。")
    return True


def tabmap(token):
    info = ask("base", "+table-list", "--base-token", token)
    tabs = info["tables"]
    require(info.get("has_more") is not True and info.get("total", len(tabs)) == len(tabs),
            "表清单不完整")
    found = {}
    for x in tabs:
        if x["name"] not in TABLES.values():
            continue
        require(x["name"] not in found, "同名子表冲突")
        found[x["name"]] = safe(x["id"], r"tbl[A-Za-z0-9]+")
    require(len(set(found.values())) == len(found), "表标识冲突")
    return found


def fields_ok(token, tid, title):
    res = ask("base", "+field-list", "--base-token", token, "--table-id", tid)
    fields = {x["name"]: x for x in res["fields"]}
    for field in SCHEMA[title]:
        got = fields.get(field["name"], {})
        require(got.get("type") == field["type"] and
                (field["type"] != "select" or got.get("multiple") == field.get("multiple", False)),
                f"{title} 字段不兼容，请先核对 {field['name']}。")


def save(path, data):
    # Only the private state directory is written. Replace atomically, never write to the Skill.
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def new_token(data):
    base = data.get("base") or data.get("app") or {}
    token = base.get("base_token") or base.get("app_token") or data.get("base_token") or \
        data.get("app_token") or data.get("created_base_token")
    return safe(token, r"[a-zA-Z0-9_-]{10,80}") if token else None


def personal_url(token, title):
    data = ask("base", "+base-get", "--base-token", token)["base"]
    require(data.get("base_token") == token and data["name"] == title, "目标表名称或标识冲突")
    u = urlsplit(data["url"])
    require(u.scheme == "https" and (u.hostname or "").endswith((".feishu.cn", ".larksuite.com"))
            and u.path.rstrip("/") == "/base/" + token and not u.username and not u.password,
            "个人表链接未通过核对。")
    return f"https://{u.hostname}/base/{token}"


def first_config(token, tid, owner, ours):
    args = ["--base-token", token, "--table-id", tid]
    def rows():
        r = ask("base", "+record-list", *args, "--limit", "2", "--format", "json")
        require(all(isinstance(r.get(k), list) for k in ("record_id_list","data","fields")),
                "无法确认实际配置行数。")
        ids = r.get("record_id_list") or []
        records = r.get("data") or []
        require(r.get("has_more") is False and len(ids) == len(records) <= 1, "个人配置行数量异常")
        return ids
    ids = rows()
    if not ids:
        require(ours, "同名表无可核对的配置，不能写入。")
        workflows = ask("base", "+workflow-list", "--base-token", token)
        require(workflows.get("total") == 0 and not workflows.get("items"), "请先核查新表的工作流")
        mutate("+record-batch-create", *args, "--json",
               json.dumps({"create_records": [initial(owner)]}, ensure_ascii=False))
        for wait in (0, 1, 3):
            if wait:
                time.sleep(wait)
            ids = rows()
            if ids:
                break
    require(len(ids) == 1, "未能确认唯一配置行，停止重试。")
    return safe(ids[0], r"rec[A-Za-z0-9]+")


def connect(token, owner, name, ours):
    tabs = tabmap(token)
    for title in TABLES.values():
        if title not in tabs:
            require(ours and title != TABLES["config"], "同名表结构不完整，请先核对。")
            mutate("+table-create", "--base-token", token, "--name", title,
                   "--fields", json.dumps(SCHEMA[title], ensure_ascii=False))
            tabs = tabmap(token)
            require(title in tabs, "建表结果不明，请先核对。")
        fields_ok(token, tabs[title], title)
    rec = first_config(token, tabs[TABLES["config"]], owner, ours)
    config = read_json(ROOT / "config.example.json")
    table_ids = {k + "_table_id": tabs[t] for k, t in TABLES.items()}
    config["base"].update(app_token=token, name=name)
    config["base"]["tables"].update(**table_ids, config_record=rec)
    return config


def verified_client(config, owner):
    client = Base(config["base"])
    require(client.owner == owner, "身份有变化，停止安装。")
    client.tabs["reminder"] = safe(config["base"]["tables"]["reminder_table_id"], r"tbl[A-Za-z0-9]+")
    require(len(set(client.tabs.values())) == 4, "表标识冲突")
    settings = client.config()
    return client, settings


def stats(client, cfg):
    n = cfg["当前轮次"]
    require(type(n) is int and n > 0, "当前轮次异常")
    rows = client.read("opportunity")
    logs = [r for r in client.read("run_log") if r["轮次"] == n]
    require(len(logs) == 1 and logs[0]["状态"] == "已完成" and rows and
            len({r["任务键"] for r in rows}) == len(rows) and all(r["轮次"] == n for r in rows),
            "已有记录待对账，不自动重置或追加轮次。")
    return {"status": "existing", "round": n, "rows": len(rows), "paused": cfg["暂停提醒"]}


def schedule_offer(cfg, *, existing):
    """Describe the host's next question. Never infer a job from a table or cron example."""
    stars = cfg.get("最低星级")
    threshold = f"{stars} 星及以上" if type(stars) is int and 1 <= stars <= 5 else "达到个人门槛的"
    return {
        "action": "check_existing_jobs_first" if existing else "ask_once",
        "default": "keep_current",
        "timezone": "Asia/Shanghai",
        "options": [
            {"id": "daily_notify", "time": "09:00", "notify": True,
             "label": f"每天早上 9 点查，有符合条件的{threshold}新任务就发飞书提醒我"},
            {"id": "daily_list", "time": "09:00", "notify": False,
             "label": "每天早上 9 点只更新清单，不发消息"},
            {"id": "keep_current", "label": "保留现状，不新建定时任务" if existing
             else "先不开，我想看的时候再查"},
            {"id": "custom", "label": "自己选时间、频率和要不要提醒"},
        ],
        "note": "按北京时间执行，每次检查会消耗豆包工作额度。未选择就保留现状。",
    }


def validate_input(raw, total, owner):
    if raw is None:
        require(total is None, "存在总数但未指定快照")
        return
    now = datetime.now(ZONE)
    date = now.date().isoformat()
    require(isinstance(raw, dict), "快照应为对象")
    require(type(total) is int and 0 < total <= 10000, "首轮总数应在 1 到 10000 之间")
    items = verified(raw, date, total)
    plan = make_plan(items, [], initial(owner), date, now, scan=True)
    require(plan["new"] == total and not plan["alert_keys"], "输入未通过首次检查")

def provision(state_dir, name=TITLE, raw=None, total=None, apply=False):
    """Read-only unless apply is explicit. Creation also requires valid first-round data."""
    from baseline import seed
    require(type(apply) is bool, "写入选项应为布尔值")
    state_dir = Path(state_dir).expanduser().resolve()
    require(state_dir != ROOT and ROOT not in state_dir.parents, "请使用技能目录外的私有状态路径。")
    require(isinstance(name, str) and name.strip() == name and re.fullmatch(r"[\w ·-]{1,30}", name),
            "请使用 1 至 30 个汉字、字母、数字、空格、间隔号或短横线作为表名。")
    owner = identity()
    validate_input(raw, total, owner)
    mark = state_dir / "provision.json"
    path = state_dir / "config.json"
    previous = read_json(path) if path.exists() else None
    journal = read_json(mark) if mark.exists() else None
    if journal is not None:
        require(journal["name"] == name and journal["owner"] == owner, "已切换身份或目标，请核对私有目录。")
        require(journal.get("token"), "存在未确认的建表请求。先查本人云空间，禁止重复提交。")
    if previous is not None:
        require(previous["base"]["name"] == name, "私有配置已用于其他表。")
    token = (journal or {}).get("token") or (previous or {}).get("base", {}).get("app_token")
    ours = bool(journal)
    if not token:
        require(previous is None, "已有配置缺少表标识，先核对。")
        token = discover(owner, name)
    if not token and (not apply or raw is None):
        return {"status": "ready_to_create" if raw else "needs_snapshot", "writes": 0}
    if apply:
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not token:
        require(identity() == owner, "飞书身份已变化")
        # The exclusive receipt precedes the create request, including retries after a timeout.
        first = TABLES["config"]
        args = ["--name", name, "--time-zone", "Asia/Shanghai", "--table-name", first,
                "--fields", json.dumps(SCHEMA[first], ensure_ascii=False)]
        require(ask("base", "+base-create", *args, "--dry-run").get("api"), "建表预览失败")
        journal = {"owner": owner, "name": name}
        with mark.open("x", encoding="utf8") as f:
            json.dump(journal, f)
            f.flush()
            os.fsync(f.fileno())
        created = ask("base", "+base-create", *args)
        token = new_token(created) or discover(owner, name)
        require(token, "首次建表结果不明，请先查云空间。")
        save(mark, {**journal, "token": token})
        ours = True

    token = safe(token, r"[a-zA-Z0-9_-]{10,80}")
    if previous is not None:
        require(previous["base"]["app_token"] == token, "私有配置与建表回执不符")
    url = personal_url(token, name)
    if not privacy(token, owner, new=ours and not previous):
        listing = ask("base", "+table-list", "--base-token", token)
        records = listing["tables"]
        require(len(records) == listing.get("total") == 1 and records[0]["name"] == TABLES["config"]
                and records[0].get("records_count") == 0, "链接分享未关闭，表非空，停止自动安装。")
        return {"status": "needs_private_link", "base": url, "rows": 0}
    if ours and not previous and (not apply or raw is None):
        return {"status": "resume_setup", "writes": 0}
    config = connect(token, owner, name, ours and not previous and apply and raw is not None)
    if previous is not None:
        prior = previous["base"]["tables"]
        current = config["base"]["tables"]
        for key in ("config_record", *(key + "_table_id" for key in TABLES)):
            if key == "reminder_table_id" and not prior.get(key):
                prior[key] = current[key]
            require(current[key] == prior.get(key), "原表绑定不一致，停止。")
        config = previous
    client, cfg = verified_client(config, owner)
    links = {"list": url + "?table=" + client.tabs["opportunity"],
             "preferences": url + "?table=" + client.tabs["config"]}
    if cfg["当前轮次"] != 0:
        summary = stats(client, cfg)
        if apply and not previous:
            save(path, config)
        return {**summary, **links, "new_round": False,
                "schedule_offer": schedule_offer(cfg, existing=True)}
    if not raw:
        return {"status": "needs_snapshot", "writes": 0}
    if apply:
        if not previous:
            save(path, config)
        require(identity() == owner, "已切换账号，停止写入。")
        privacy(token, owner)
    summary = seed(client, raw, raw["captured"], total, state_dir, apply=apply)
    if not apply:
        return {"status": "preview", **summary}
    return {"status": "initialized", **summary, **links, "paused": True,
            "schedule_offer": schedule_offer(cfg, existing=False)}


def main():
    p = argparse.ArgumentParser(description="本人飞书部署。默认只读预检，授权后传入当天的完整快照并加 --apply。")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--total", type=int)
    p.add_argument("--state-dir", type=Path, default=Path.home() / ".site-radar")
    p.add_argument("--name", default=TITLE)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    try:
        raw = read_json(args.snapshot.expanduser()) if args.snapshot else None
        require(not args.snapshot or isinstance(raw, dict), "快照格式不正确")
        result = provision(args.state_dir, args.name, raw, args.total, args.apply)
    except (FileExistsError, subprocess.TimeoutExpired):
        p.exit(1, "存在并行安装或请求超时，请先对账，切勿重复建表。\n")
    except (OSError, KeyError, IndexError, TypeError, json.JSONDecodeError, UnicodeError):
        p.exit(1, "部署未完成，请核对输入文件、私有状态目录和飞书返回结构。\n")
    except (ValueError, RuntimeError) as e:
        msg = str(e)
        if not re.search(r"[\u4e00-\u9fff]", msg) or len(msg) > 160:
            msg = "请检查本人的许可、快照和私有表结构。"
        p.exit(1, "部署未完成。" + msg + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
