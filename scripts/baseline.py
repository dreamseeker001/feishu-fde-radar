"""First silent round for an authorized full snapshot. No discovery, IM or scheduling."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time

from plan import ZONE, make_plan
from prepare import verified
from rescore import Base


class _Stop(ValueError):
    """Only raise with fixed, public messages. CLI exceptions can contain private argv."""


def _check(ok, message):
    if not ok:
        raise _Stop(message)


def _now():
    return datetime.now(ZONE)


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _silent(client):
    flows = client.basecall(None, "+workflow-list", [])
    items = flows.get("items")
    if items is None and type(flows.get("total")) is int and flows["total"] == 0:
        items = []
    _check(isinstance(items, list) and flows.get("has_more", False) is False
           and flows.get("total", len(items)) == len(items)
           and all(f.get("status") == "disabled" for f in items),
           "工作流未停用或列表不完整，请先检查")
    _check(client.read("reminder") == [], "提醒表非空，请先对账")


def _guard(client, cfg, captured, *, empty=False):
    _silent(client)
    if empty:
        _check(client.read("opportunity") == [] and client.read("run_log") == [],
               "首轮要求机会清单和运行记录均为空")
    _check(client.config() == cfg, "个人配置发生变化，请先核对")
    _check(captured == _now().date().isoformat(), "首轮只接受北京时间当天的完整快照")


def _schema(client, table, label, records):
    definitions = Path(__file__).resolve().parents[1] / "references" / "tables.json"
    expected = {f["name"]: f["type"] for f in json.loads(definitions.read_text("utf-8"))[label]}
    fields = client.basecall(table, "+field-list", [])["fields"]
    actual = {f["name"]: f["type"] for f in fields}
    names = set().union(*(r.keys() for r in records))
    _check(len(actual) == len(fields) and all(k in expected and actual.get(k) == expected[k] for k in names),
           "待写字段缺失、重名或类型不匹配，请先检查表结构")


def _create(client, table, rows, preview):
    with tempfile.TemporaryDirectory() as tmp:
        payload = json.dumps({"create_records": rows}, ensure_ascii=False)
        (Path(tmp) / "rows.json").write_text(payload, encoding="utf-8")
        args = ["--json", "@rows.json"] + (["--dry-run"] if preview else [])
        data = client.basecall(table, "+record-batch-create", args, tmp)
    _check(not data.get("ignored_fields"), "飞书忽略了部分字段")
    if preview:
        _check(data.get("api"), "未取得新增预览")
        return
    ids = data.get("record_id_list")
    _check(isinstance(ids, list) and len(ids) == len(rows) == len(set(ids))
           and all(isinstance(i, str) and i for i in ids), "新增回执不完整")
    return ids


def _instant(value):
    if type(value) in (int, float):
        return value
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZONE)
    return int(parsed.timestamp() * 1000)


def _matches(table, actual, expected):
    for k, v in expected.items():
        got = actual.get(k)
        if table == "run_log" and k in ("开始时间", "完成时间"):
            if not got or _instant(got) != _instant(v):
                return False
        elif got != v or (isinstance(got, bool) != isinstance(v, bool)):
            return False
    return True


def _confirm(client, table, rows, ids):
    # A read may lag a successful create. Only reads can be retried.
    key = "任务键" if table == "opportunity" else "运行编号"
    for delay in (0, 1, 3, 6):
        if delay:
            time.sleep(delay)
        got = client.read(table)
        by_key = {r[key]: r for r in got}
        if (len(got) == len(by_key) == len(rows) == len(set(ids))
                and {r["record_id"] for r in got} == set(ids)
                and all(_matches(table, by_key.get(r[key], {}), r) for r in rows)):
            return
    raise _Stop("新增后回读不一致")


def _note(journal, stage, **details):
    journal.write(json.dumps({"stage": stage, **details}) + "\n")
    journal.flush()
    os.fsync(journal.fileno())


def _apply(client, cfg, captured, batches, log, commit, path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = path.parent.lstat()
    _check(stat.S_ISDIR(flags.st_mode) and not getattr(flags, "st_file_attributes", 0) & 0x400,
           "请提供私有状态目录，不使用链接或重解析点")
    # A durable, exclusive journal is also the local lock. It is never auto-cleared.
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise _Stop("本地已有首轮记录，请先对账，不要重复提交") from None
    rows, ids = [], []
    with os.fdopen(fd, "w", encoding="utf-8") as journal:
        _note(journal, "prepared", run=log["运行编号"], version=log["偏好版本"],
              snapshot=captured, count=log["新增数"], settings=_digest(cfg), plan=_digest(batches))
        for i, batch in enumerate(batches):
            _guard(client, cfg, captured, empty=i == 0)
            if i:
                _confirm(client, "opportunity", rows, ids)
            _note(journal, "creating", batch=i, count=len(batch), expected=_digest(batch))
            result = _create(client, "opportunity", batch, False)
            ids.extend(result)
            rows.extend(batch)
            _note(journal, "created", batch=i, receipt=_digest(sorted(result)))
        _confirm(client, "opportunity", rows, ids)
        log["完成时间"] = _now().isoformat(timespec="seconds")
        _create(client, "run_log", [log], True)
        _guard(client, cfg, captured)
        _check(client.read("run_log") == [], "发现并发日志")
        _note(journal, "logging", expected=_digest(log))
        log_ids = _create(client, "run_log", [log], False)
        _confirm(client, "run_log", [log], log_ids)
        _confirm(client, "opportunity", rows, ids)
        _guard(client, cfg, captured)
        _note(journal, "committing", receipt=_digest(log_ids))
        client.update("config", commit, False)
        client.verify("config", commit)
        _check(client.config() == {**cfg, **commit[client.rec]}, "提交后配置不一致")
        _silent(client)
        _note(journal, "verified")


def seed(client: Base, raw, captured, total, state_dir, apply=False):
    """Preview or initialize one empty personal Base. Supply the same private state_dir on every call."""
    writing = False
    try:
        _check(type(apply) is bool and isinstance(raw, dict), "需要布尔写入开关及完整快照对象")
        now = _now()
        _check(captured == now.date().isoformat(), "首轮只接受北京时间当天的完整快照")
        # Base.read refuses a continuation after 10,000 rows. Do not start
        # a write that can never pass the mandatory full read-back.
        _check(type(total) is int and 0 < total <= 10000, "快照总量超出可完整回读的范围")
        items = verified(raw, captured, total)
        tabs = [client.tabs[k] for k in ("config", "opportunity", "run_log", "reminder")]
        _check(all(tabs) and len(set(tabs)) == 4, "请核对四个独立的表标识")
        cfg = client.config()  # Base.config verifies the single row, installation and user ownership.
        _check(cfg["部署状态"] == "已安装" and cfg["归属"] == client.owner and cfg["record_id"] == client.rec
               and cfg["暂停提醒"] is True and type(cfg["当前轮次"]) is int and cfg["当前轮次"] == 0
               and type(cfg["生效版本"]) is int and cfg["生效版本"] == 0 and "最低星级" in cfg,
               "只允许已安装、暂停提醒、当前轮次和生效版本均为零的本人配置")
        _check(str(state_dir).strip(), "请指定持久的私有状态目录")
        path = Path(state_dir).expanduser() / ("baseline-" + _digest(client.base)[:24] + ".jsonl")
        _check(not os.path.lexists(path), "已有首轮记录，请先对账")
        plan = make_plan(items, [], cfg, captured, now, scan=True)
        rows = plan["create_records"]
        _check(plan["round"] == 1 and len(rows) == total == plan["new"] and not plan["update_records"]
               and not plan["batch"] and not plan["alert_keys"]
               and all(r["待提醒"] is False and r["已提醒"] is False for r in rows), "首轮静默校验失败")
        _guard(client, cfg, captured, empty=True)
        version, matched = plan["version"], len(plan["matched"])
        stats = dict(round=1, version=version, rows=total, seen=total, new=total,
                     matched=matched, alerts=0, apply=apply)
        stamp = now.isoformat(timespec="seconds")
        log = {"运行编号": "baseline-" + captured + "-" + _digest(rows)[:12], "轮次": 1,
               "偏好版本": version, "开始时间": stamp, "完成时间": stamp, "状态": "已完成",
               "新增数": total, "合并数": 0, "匹配数": matched, "提醒结果": "首轮静默"}
        commit = {client.rec: {"当前轮次": 1, "生效版本": version}}
        _schema(client, "opportunity", "机会清单", rows)
        _schema(client, "run_log", "运行记录", [log])
        _schema(client, "config", "个人配置", commit.values())
        batches = [rows[i:i+200] for i in range(0, total, 200)]
        for batch in batches:
            _create(client, "opportunity", batch, True)
        _create(client, "run_log", [log], True)
        client.update("config", commit, True)
        if apply:
            writing = True
            _apply(client, cfg, captured, batches, log, commit, path)
        return stats
    except Exception as exc:
        if writing:
            reason = str(exc) if isinstance(exc, _Stop) else "首轮未能完整确认"
            raise RuntimeError(reason + "。请按私有状态记录和实际各表对账，不要自动重试。") from None
        if isinstance(exc, _Stop):
            raise
        raise ValueError("首轮预检失败，请核对日期与快照、身份权限、个人偏好和表结构。") from None
