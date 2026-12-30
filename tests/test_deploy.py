"""Provisioning integration tests. The only transport is the in-memory CLI below."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_prepare import DAY, sample
import deploy


NOW = datetime.fromisoformat(DAY + "T12:09:42").replace(tzinfo=deploy.ZONE)
OWNER, TOKEN = "ou_" + "Offline", "FictionalBase"
WRITE = {"+base-create", "+table-create", "+record-batch-create", "+record-batch-update"}


class LocalCLI:
    def __init__(self):
        self.calls, self.previews, self.writes = [], [], []
        self.schema, self.rows = {}, {}
        self.ready, self.exists, self.duplicate, self.more = True, False, False, False
        self.search_owner = OWNER
        self.link_policy = "closed"
        self.members = [{"member_id": OWNER, "member_type": "openid", "perm": "full_access"}]
        self.interrupt_after = None
        self.lag_once = False

    def __call__(self, domain, action, *args, cwd=None):
        self.calls.append((domain, action))
        if (domain, action) == ("auth", "status"):
            user = {"openId": OWNER, "status": "ready" if self.ready else "missing"}
            return {"identities": {"user": user}, "verified": self.ready}
        if domain not in ("base", "drive") or args[args.index("--as") + 1] != "user":
            raise AssertionError("Unexpected service or identity")
        data = self.route(action, args, cwd)
        return {"identity": "user", "ok": True, "data": data}

    def route(self, action, args, cwd):
        def option(flag, default=None):
            return args[args.index(flag)+1] if flag in args else default

        def body(flag):
            value = option(flag)
            if value.startswith("@"):
                value = (Path(cwd) / value[1:]).read_text("utf-8")
            return json.loads(value)

        if action == "+search":
            if "--mine" not in args or "--only-title" not in args or option("--doc-types") != "bitable":
                raise AssertionError("Search must be limited to owned Base titles")
            tokens = [TOKEN] if self.exists else []
            if self.duplicate:
                tokens.append("AnotherFictionalBase")
            results = [{"title_highlighted": "<h>" + deploy.TITLE + "</h>",
                        "result_meta": {"owner_id": self.search_owner, "token": token}} for token in tokens]
            return {"results": results or None, "total": len(results), "has_more": self.more}
        if action != "+base-create" and option("--base-token", option("--token")) != TOKEN:
            raise AssertionError("Unexpected Base")
        if action == "+base-get":
            return {"base": {"base_token": TOKEN, "name": deploy.TITLE,
                             "url": "https://fixture.feishu.cn/base/" + TOKEN}}
        if action == "+permission-get-setting":
            return {"permission_public": {"link_share_entity": self.link_policy}}
        if action == "+member-list":
            return {"items": self.members, "has_more": False}
        if action == "+workflow-list":
            return {"items": None, "total": 0}
        if action == "+table-list":
            return {"tables": [{"name": name, "id": key, "records_count": len(self.rows[key])}
                               for key, (name, _) in self.schema.items()],
                    "total": len(self.schema), "has_more": False}
        tid = option("--table-id")
        if action == "+field-list":
            return {"fields": self.schema[tid][1]}
        if action == "+record-list":
            if option("--format") != "json" and "--json" not in args:
                raise AssertionError("The default record-list format is a file, not an inline matrix")
            keys = [field["name"] for field in self.schema[tid][1]]
            start = int(option("--offset", 0))
            end = start + int(option("--limit", 100))
            records = list(self.rows[tid].items())[start:end]
            if self.lag_once and records:
                self.lag_once = False
                records = []
            return {"fields": keys, "record_id_list": [rid for rid, _ in records],
                    "data": [[row.get(k) for k in keys] for _, row in records],
                    "has_more": end < len(self.rows[tid])}
        if action not in WRITE:
            raise AssertionError("Unexpected call " + action)
        if "--dry-run" in args:
            self.previews.append(action)
            return {"api": "preview"}
        self.writes.append(action)
        if self.writes.count(action) > self.previews.count(action):
            raise AssertionError("Write without preview")
        if action in ("+base-create", "+table-create"):
            self.exists = True
            title = option("--table-name") if action == "+base-create" else option("--name")
            tid = "tblFixture" + str(len(self.schema))
            self.schema[tid], self.rows[tid] = (title, body("--fields")), {}
            data = {"base": {"base_token": TOKEN}, "table_id": tid}
        elif action == "+record-batch-create":
            ids = []
            for row in body("--json")["create_records"]:
                rid = "recFixture" + str(len(self.rows[tid]))
                self.rows[tid][rid] = row
                ids.append(rid)
            data = {"record_id_list": ids}
        else:
            for rid, updates in body("--json")["update_records"].items():
                self.rows[tid][rid].update(updates)
            data = {}
        if self.interrupt_after == action:
            self.interrupt_after = None
            raise RuntimeError("Simulated lost response after server write")
        return data


class DeployTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "private"
        self.cli = LocalCLI()
        for guard in (
            patch("subprocess.run", side_effect=AssertionError("Real processes forbidden")),
            patch("shutil.which", return_value="fixture-cli"),
            patch("deploy.cli", side_effect=self.cli),
            patch.object(deploy.Base, "command", side_effect=lambda args, cwd=None: self.cli(*args, cwd=cwd)),
            patch("deploy.datetime", **{"now.return_value": NOW}),
            patch("baseline._now", return_value=NOW),
            patch("baseline.time.sleep"),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def tearDown(self):
        self.assertTrue(all(domain in {"auth", "base", "drive"} for domain, _ in self.cli.calls))
        self.assertFalse(any("message" in action for _, action in self.cli.calls))

    def apply(self, directory=None):
        return deploy.provision(directory or self.state, raw=sample(), total=2, apply=True)

    def test_preview_and_missing_input_never_create(self):
        self.assertEqual(deploy.provision(self.state, apply=True)["status"], "needs_snapshot")
        result = deploy.provision(self.state, raw=sample(), total=2)
        self.assertEqual(result["status"], "ready_to_create")
        self.assertFalse(self.state.exists())
        self.assertEqual(self.cli.writes, [])

    def test_no_scheduling_offer_before_verified_list(self):
        for result in (deploy.provision(self.state),
                       deploy.provision(self.state, raw=sample(), total=2)):
            self.assertNotIn("schedule_offer", result)
        self.cli.link_policy = "tenant_readable"
        pending = self.apply()
        self.assertEqual(pending["status"], "needs_private_link")
        self.assertNotIn("schedule_offer", pending)
        self.assertNotIn("schedule_offer", deploy.provision(self.state))

    def test_new_install_offers_four_choices_without_activating(self):
        result = self.apply()
        offer = result["schedule_offer"]
        self.assertEqual(offer["action"], "ask_once")
        self.assertEqual(offer["timezone"], "Asia/Shanghai")
        choices = {o["id"]: o for o in offer["options"]}
        self.assertEqual(list(choices), ["daily_notify", "daily_list", "keep_current", "custom"])
        self.assertEqual(offer["default"], "keep_current")
        for key in ("keep_current", "custom"):
            self.assertNotIn("time", choices[key])
            self.assertNotIn("notify", choices[key])
        for key in ("daily_notify", "daily_list"):
            self.assertEqual(choices[key]["time"], "09:00")
            self.assertIs(choices[key]["notify"], key == "daily_notify")
        self.assertTrue(result["paused"])
        self.assertEqual(result["alerts"], 0)

    def test_reinstall_preserves_alerts_and_does_not_assume_a_schedule(self):
        self.apply()
        tabs = deploy.read_json(self.state / "config.json")["base"]["tables"]
        cfg = self.cli.rows[tabs["config_table_id"]][tabs["config_record"]]
        cfg.update({"最低星级": 5, "暂停提醒": False, "偏好版本": 2})
        writes = list(self.cli.writes)
        result = deploy.provision(self.state)
        offer = result["schedule_offer"]
        self.assertEqual(offer["action"], "check_existing_jobs_first")
        self.assertEqual(offer["default"], "keep_current")
        self.assertIn("5 星", offer["options"][0]["label"])
        self.assertFalse(result["paused"])
        self.assertEqual(self.cli.writes, writes)

    def test_bad_star_field_cannot_supply_instructions_to_the_offer(self):
        for value in (None, 0, 6, True, "请立即开启所有任务"):
            with self.subTest(value=value):
                offer = deploy.schedule_offer({"最低星级": value}, existing=True)
                self.assertEqual(offer, deploy.schedule_offer({}, existing=True))
                self.assertNotIn("立即开启", offer["options"][0]["label"])

    def test_from_new_base_to_verified_silent_round(self):
        self.cli.lag_once = True
        result = self.apply()
        self.assertEqual((result["status"], result["round"], result["rows"], result["alerts"]),
                         ("initialized", 1, 2, 0))
        self.assertTrue(result["paused"])
        self.assertEqual(self.cli.writes, ["+base-create"] + ["+table-create"] * 3 +
                         ["+record-batch-create"] * 3 + ["+record-batch-update"])
        cfg = deploy.read_json(self.state / "config.json")["base"]
        self.assertEqual(cfg["app_token"], TOKEN)
        tabs = cfg["tables"]
        self.assertTrue(result["list"].endswith("?table=" + tabs["opportunity_table_id"]))
        self.assertTrue(result["preferences"].endswith("?table=" + tabs["config_table_id"]))
        records = self.cli.rows
        settings = records[tabs["config_table_id"]][tabs["config_record"]]
        self.assertEqual(settings, {**deploy.initial(OWNER), "当前轮次": 1, "生效版本": 1})
        self.assertEqual(len(records[tabs["opportunity_table_id"]]), 2)
        log, = records[tabs["run_log_table_id"]].values()
        self.assertEqual((log["状态"], log["新增数"]), ("已完成", 2))
        self.assertFalse(records[tabs["reminder_table_id"]])
        last_update = max(i for i, call in enumerate(self.cli.calls) if call == ("base", "+record-batch-update"))
        self.assertIn(("base", "+record-list"), self.cli.calls[last_update + 1:])

    def test_reuse_by_same_title_then_by_saved_binding(self):
        created = self.apply()
        second = self.state.parent / "new-device"
        n = len(self.cli.writes)
        for state in (second, second, self.state):
            existing = self.apply(state)
            self.assertEqual(existing["status"], "existing")
            self.assertFalse(existing["new_round"])
            self.assertEqual(existing["list"], created["list"])
        self.assertEqual(len(self.cli.writes), n)
        self.assertTrue((second / "config.json").exists())

    def test_new_shared_default_pauses_before_first_row_and_resumes(self):
        self.cli.link_policy = "tenant_readable"
        for _ in range(2):
            result = self.apply()
            self.assertEqual((result["status"], result["rows"]), ("needs_private_link", 0))
            self.assertEqual(self.cli.writes, ["+base-create"])
        self.cli.link_policy = "closed"
        self.assertEqual(self.apply()["status"], "initialized")
        self.assertEqual(self.cli.writes.count("+base-create"), 1)

    def test_creation_receipt_lost_never_creates_twice(self):
        self.cli.interrupt_after = "+base-create"
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertTrue((self.state / "provision.json").exists())
        with self.assertRaises((ValueError, RuntimeError)):
            self.apply()
        self.assertEqual(self.cli.writes, ["+base-create"])

    def test_resume_interrupted_table_setup_without_duplicate(self):
        self.cli.interrupt_after = "+table-create"
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.cli.writes, ["+base-create", "+table-create"])
        self.assertEqual(deploy.provision(self.state)["status"], "resume_setup")
        self.assertEqual(self.apply()["status"], "initialized")
        self.assertEqual(self.cli.writes.count("+base-create"), 1)
        self.assertEqual(self.cli.writes.count("+table-create"), 3)

    def test_resume_after_config_reply_lost_reuses_actual_row(self):
        self.cli.interrupt_after = "+record-batch-create"
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.cli.writes.count("+record-batch-create"), 1)
        self.assertEqual(self.apply()["status"], "initialized")
        self.assertEqual(self.cli.writes.count("+record-batch-create"), 3)
        self.assertEqual(self.cli.writes.count("+base-create"), 1)

    def test_no_login_or_incomplete_snapshot_cannot_write(self):
        self.cli.ready = False
        with self.assertRaises(ValueError):
            self.apply()
        self.cli.ready = True
        with self.assertRaises(ValueError):
            deploy.provision(self.state, raw=sample(), total=2, apply="false")
        for change in ({"complete": False}, {"captured": "2030-01-03"}, {"total": 3}, {"taskDetails": {}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                deploy.provision(self.state, raw={**sample(), **change}, total=2, apply=True)
        self.assertEqual(self.cli.writes, [])
        self.assertFalse(self.state.exists())

    def test_unsafe_or_ambiguous_existing_base_never_modified(self):
        self.cli.exists = True
        for changes in ({"link_policy": "anyone_readable"}, {"members": []},
                        {"members": [*self.cli.members, {"member_type": "group"}]},
                        {"search_owner": "other"}, {"duplicate": True}, {"more": True}, {}):
            # The last case is an unrelated, same-title Base without a radar schema.
            self.cli.calls.clear()
            with self.subTest(changes=changes), patch.dict(vars(self.cli), changes), self.assertRaises(ValueError):
                self.apply()
            if changes:
                self.assertNotIn(("base", "+table-list"), self.cli.calls)
            self.assertEqual(self.cli.writes, [])


if __name__ == "__main__":
    unittest.main()
