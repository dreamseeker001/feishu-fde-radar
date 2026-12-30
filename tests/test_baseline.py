"""Offline-only baseline checks with the real planner and an in-memory Base."""
import copy
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_prepare import DAY, G, T, sample
from baseline import seed
from plan import ZONE
from rescore import Base


NOW = datetime.fromisoformat(DAY + "T12:09:42").replace(tzinfo=ZONE)
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "references/tables.json").read_text("utf-8"))


class MemoryBase(Base):
    def __init__(self, fault=None):
        self.fault = fault
        self.owner, self.rec, self.base = "fiction-owner", "fiction-row", "fiction-base"
        self.tabs = dict(config="个人配置", opportunity="机会清单", run_log="运行记录", reminder="提醒")
        self.cfg = {"record_id": self.rec, "归属": self.owner, "安装标记": "fde-radar-personal",
                    "版本": "1", "部署状态": "已安装", "当前轮次": 0, "偏好版本": 3,
                    "最低星级": 3, "生效版本": 0, "暂停提醒": True, "白名单关键词": "导览"}
        self.db = dict(config=[self.cfg], opportunity=[], run_log=[], reminder=[])
        self.flows = {"items": None, "total": 0}
        self.writes, self.previews = [], []

    def command(self, *args, **kwargs):
        raise AssertionError("Offline tests must not reach the CLI")

    def read(self, table):
        if self.fault == "lag" and table == "opportunity" and self.db[table]:
            self.fault = None
            return []
        return copy.deepcopy(self.db[table][::-1])

    def basecall(self, table, method, extra, cwd=None):
        if method == "+workflow-list":
            return self.flows
        if method == "+field-list":
            fields = SCHEMA[self.tabs[table]]
            return {"fields": fields[1:] if self.fault == "schema" else fields}
        if method not in ("+record-batch-create", "+record-batch-update") or table == "reminder":
            raise AssertionError("Unexpected operation")
        body = json.loads((Path(cwd) / extra[1].removeprefix("@")).read_text("utf-8"))
        if "--dry-run" in extra:
            self.previews.append(table)
            return {} if self.fault == "preview" else {"api": "preview"}
        if table == "config":
            self.writes.append((table, 1))
            if self.fault != "commit":
                self.cfg.update(body["update_records"][self.rec])
            return {}
        rows = body["create_records"]
        self.writes.append((table, len(rows)))
        if self.fault == "timeout":
            raise TimeoutError(self.base)
        ids = []
        for row in rows:
            ids.append("r" + str(len(self.db[table])))
            self.db[table].append(dict(row, record_id=ids[-1]))
        if self.fault == "changed":
            self.cfg["偏好版本"] += 1
        if self.fault == "workflow":
            self.flows = {"items": [{"status": "enabled"}], "total": 1}
        if self.fault == "pending":
            self.db["reminder"].append({"状态": "发送中"})
        if self.fault == "mismatch":
            self.db[table][0]["已提醒"] = True
        if table == "run_log":
            for k in ("开始时间", "完成时间"):
                self.db[table][0][k] = int(datetime.fromisoformat(rows[0][k]).timestamp() * 1000)
            if self.fault == "log":
                self.db[table][0]["状态"] = "异常"
        return {"record_id_list": ids if self.fault != "receipt" else [],
                "ignored_fields": ["标题"] if self.fault == "ignored" else []}


class BaselineTest(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.state = Path(private.name) / "state"
        for mock in (patch("baseline._now", return_value=NOW), patch("baseline.time.sleep")):
            mock.start()
            self.addCleanup(mock.stop)

    def test_preview_no_write_or_state(self):
        client = MemoryBase()
        client.flows = {"items": [{"status": "disabled"}], "total": 1}
        stats = seed(client, sample(), DAY, 2, self.state)
        self.assertEqual(client.previews, ["opportunity", "run_log", "config"])
        self.assertEqual(client.writes, [])
        self.assertFalse(self.state.exists())
        self.assertEqual(set(stats), {"round", "version", "rows", "seen", "new", "matched", "alerts", "apply"})
        self.assertFalse(stats["apply"])
        self.assertEqual((stats["alerts"], stats["round"], stats["new"]), (0, 1, 2))

    def test_apply_read_lag_silent_then_refuse_second_call(self):
        c = MemoryBase("lag")
        before = c.cfg.copy()
        stats = seed(c, sample(), DAY, 2, self.state, apply=True)
        self.assertTrue(stats["apply"])
        self.assertEqual(c.cfg, {**before, "当前轮次": 1, "生效版本": 3})
        self.assertEqual(c.writes, [("opportunity", 2), ("run_log", 1), ("config", 1)])
        self.assertEqual(c.db["reminder"], [])
        self.assertTrue(all(r["轮次"] == 1 and not r["待提醒"] and not r["已提醒"]
                            for r in c.db["opportunity"]))
        log, = c.db["run_log"]
        self.assertEqual((log["状态"], log["匹配数"], log["新增数"]), ("已完成", stats["matched"], 2))
        file, = self.state.glob("baseline-*.jsonl")
        journal = file.read_text("utf-8")
        self.assertEqual(json.loads(journal.splitlines()[-1])["stage"], "verified")
        for private in (c.owner, c.rec, c.base, G, T, "https://"):
            self.assertNotIn(private, journal + json.dumps(stats))
        with self.assertRaises(ValueError):
            seed(c, sample(), DAY, 2, self.state, True)
        self.assertEqual(len(c.writes), 3)

    def test_two_batches_of_opportunities(self):
        c, raw = MemoryBase(), sample()
        for i in range(199):
            name = G + str(i)
            for key, field in (("gigs", "href"), ("gigDetails", "url")):
                row = raw[key][name] = raw[key][G].copy()
                row[field] = row[field].replace(G, name)
            raw["gigs"][name]["uuid"] = name
        raw["total"] = 201
        seed(c, raw, DAY, 201, self.state, True)
        self.assertEqual(c.writes, [("opportunity", 200), ("opportunity", 1), ("run_log", 1), ("config", 1)])

    def test_fresh_complete_snapshot_only(self):
        c = MemoryBase()
        for changes, day, total in [({"captured": "2031-01-02"}, "2031-01-02", 2),
                                    ({"complete": False}, DAY, 2), ({"taskDetails": {}}, DAY, 2),
                                    ({"captured": None}, DAY, 2), ({}, DAY, 1)]:
            with self.subTest(day=day, total=total), self.assertRaises(ValueError):
                seed(c, {**sample(), **changes}, day, total, self.state, True)
        self.assertEqual(c.previews + c.writes, [])

    def test_wrong_owner_config_or_version(self):
        for change in [{"归属": "other"}, {"当前轮次": 1}, {"生效版本": 1}, {"暂停提醒": False},
                       {"部署状态": "未完成"}, {"最低星级": 6}, {"偏好版本": 0}, {"星级权重": "unknown"}]:
            c = MemoryBase()
            c.cfg.update(change)
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                seed(c, sample(), DAY, 2, self.state, True)
            self.assertEqual(c.writes, [])

    def test_existing_records_workflows_or_invalid_preflight(self):
        cases = []
        for table in ("config", "opportunity", "run_log", "reminder"):
            c = MemoryBase()
            c.db[table].append({})
            cases.append(c)
        for flows in ({"items": [{"status": "enabled"}]}, {"items": [], "has_more": True},
                      {"items": None, "total": 1}, {}):
            c = MemoryBase()
            c.flows = flows
            cases.append(c)
        c = MemoryBase()
        c.tabs["reminder"] = c.tabs["config"]
        for c in [*cases, c, MemoryBase("preview"), MemoryBase("schema")]:
            with self.assertRaises(ValueError):
                seed(c, sample(), DAY, 2, self.state, True)
            self.assertEqual(c.writes, [])
        self.assertFalse(self.state.exists())

    def test_interruptions_never_repeat_unconfirmed_writes(self):
        for fault in ("timeout", "ignored", "receipt", "mismatch", "changed", "workflow", "pending", "log", "commit"):
            c, state = MemoryBase(fault), self.state / fault
            with self.subTest(fault=fault), self.assertRaisesRegex(RuntimeError, "对账") as fail:
                seed(c, sample(), DAY, 2, state, True)
            self.assertNotIn(c.base, str(fail.exception))
            self.assertEqual(c.cfg["当前轮次"], 0)
            self.assertEqual(len(c.writes), {"log": 2, "commit": 3}.get(fault, 1))
            file, = state.glob("baseline-*.jsonl")
            self.assertNotIn("verified", file.read_text("utf-8"))
            fresh = MemoryBase()
            with self.assertRaises(ValueError):
                seed(fresh, sample(), DAY, 2, state, True)
            self.assertEqual(fresh.writes, [])


if __name__ == "__main__":
    unittest.main()
