"""Offline tests. All cards and detail pages below are synthetic."""
import json
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare import APP, ORIGIN, _unique, prepare, verified


DAY = "2031-01-03"
G = "fake-project"
T = "fake-task"


def sample():
    gig = dict(uuid=G, href=APP + "market/g/" + G, source="partner", kind="场景定制",
               title="虚构样品清点小工具", summary="每周核对展示样品数量", facts=["远程"])
    task = dict(uuid=T, href=APP + "tasks/" + T, category="共建", title="虚构园区导览活动",
                reward="+1,234 每次 1,234 积分", status="正在招", summary="整理导览图例")
    project_page = "\n".join([
        "伙伴", "场景定制", "报名", "演示领域", "演示行业", "清晰度", "85", gig["title"],
        "规模", "半天", "方式", "远程", "截止", "招募还剩 8 天", "名额", "1 个名额",
        "悬赏积分", "75", "悬赏积分", "背景", "演示用工作流", "门槛", "示例等级起",
        "开始", "1 月 6 日开始", "交付", "1 月 9 日前交", "12 月 30 日贴出来的",
        "报名", "发单人", "示例主页标记", "评论", "非任务正文标记",
    ])
    official_page = "\n".join([
        "回布告栏", "共建", "正在招", task["title"], "1 月 2 日发布", "完成后到账",
        "+1,234", "每次 1,234 积分", "报名截止", "1 月 14 日 22:05", "等级", "示例等级",
        "去飞书表格报名", "做什么", "提交图例", "怎么算完成", "图例可用", "积分怎么到账",
    ])
    return {
        "captured": DAY, "complete": True, "total": 2, "gigs": {G: gig}, "tasks": {T: task},
        "gigDetails": {G: dict(text=project_page, url=ORIGIN + gig["href"])},
        "taskDetails": {T: dict(text=official_page, url=ORIGIN + task["href"])},
    }


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.raw = sample()
        self.project = self.raw["gigDetails"][G]
        self.official = self.raw["taskDetails"][T]

    def result(self):
        rows = prepare(self.raw, DAY)
        self.assertEqual(len(rows), 2)
        return {row["key"]: row for row in rows}

    def test_documented_snapshot_is_usable_and_date_bound(self):
        self.assertEqual(verified(self.raw, DAY, 2), prepare(self.raw, DAY))
        for recorded in ("2031-01-02", None):
            with self.subTest(recorded=recorded), self.assertRaises(ValueError):
                verified({**self.raw, "captured": recorded}, DAY, 2)

    def test_project_fields(self):
        row = self.result()["project/" + G]
        expected = {
            "source": "伙伴", "issuer": "伙伴", "kind": "客户项目", "category": "场景定制",
            "industry": "演示行业", "clarity": 85, "place": "远程", "scale": "半天",
            "reward": "75 悬赏积分", "start": "1 月 6 日开始", "delivery": "1 月 9 日前交",
            "deadline": "招募还剩 8 天", "slots": "1 个名额", "gate": "示例等级起",
            "eligible": True, "closed": False, "url": self.project["url"],
        }
        self.assertEqual({k: row[k] for k in expected}, expected)
        self.assertIn("工作流", row["notes"])

    def test_year_rollover_and_same_year(self):
        data = self.result()
        self.assertEqual(data["project/" + G]["published"], "2030-12-30")
        self.assertEqual(data["official/" + T]["published"], "2031-01-02")

    def test_explicit_future_publish_date_is_invalid(self):
        self.project["text"] = "2031.01.04\n" + self.project["text"]
        with self.assertRaises(ValueError):
            self.result()

    def test_full_slots_override_time_remaining(self):
        self.project["text"] = self.project["text"].replace("报名\n发单人", "名额已经满了\n发单人")
        row = self.result()["project/" + G]
        self.assertTrue(row["closed"])
        self.assertEqual(row["slots"], "名额已满")
        self.assertIsNone(row["eligible"])

    def test_rejected_level_is_not_a_closed_task(self):
        self.project["text"] = self.project["text"].replace("报名\n发单人", "还差：示例等级\n发单人")
        row = self.result()["project/" + G]
        self.assertIs(row["eligible"], False)
        self.assertIs(row["closed"], False)

    def test_official_reward_is_counted_once(self):
        for visible in ("+1,234", "+0"):
            with self.subTest(visible=visible):
                self.official["text"] = self.official["text"].replace("+1,234", visible)
                row = self.result()["official/" + T]
                self.assertEqual(row["reward"], "每次 1,234 积分")
                self.assertEqual(row["deadline"], "1 月 14 日 22:05")
                self.assertIs(row["eligible"], True)
                self.assertIs(row["closed"], False)

    def test_official_closed_with_role_restriction(self):
        self.official["text"] = self.official["text"].replace(
            "去飞书表格报名", "报名已截止").replace("提交图例", "伙伴&字节员工不可参与")
        self.raw["tasks"][T]["status"] = "报名已截止"
        row = self.result()["official/" + T]
        self.assertTrue(row["closed"])
        self.assertIsNone(row["eligible"])
        self.assertIn("字节员工不可参与", row["gate"])

    def test_does_not_copy_contacts_profiles_or_comments(self):
        self.raw["gigs"][G]["summary"] += " 电话 00000000000 test@example.invalid https://test.invalid/profile"
        self.project["text"] = self.project["text"].replace("背景", "背景\n隐藏正文标记")
        self.official["text"] = self.official["text"].replace("做什么", "领取人标记\n做什么")
        result = json.dumps(self.result(), ensure_ascii=False)
        for marker in ["00000000000", "test@example.invalid", "test.invalid", "隐藏正文标记",
                       "示例主页标记", "非任务正文标记", "领取人标记"]:
            self.assertNotIn(marker, result)

    def test_partial_snapshot_rejected(self):
        for key, value in [("complete", False), ("total", 3), ("gigDetails", {}), ("taskDetails", {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                prepare({**self.raw, key: value}, DAY)

    def test_detail_identity_checked(self):
        for column, value in (("url", self.official["url"]), ("url", "https://invalid.example/"),
                              ("text", self.project["text"].replace("虚构样品清点小工具", "串页")),
                              ("text", "")):
            raw = sample()
            raw["gigDetails"][G][column] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                prepare(raw, DAY)

    def test_truncated_official_page_rejected(self):
        self.official["text"] = self.official["text"].split("积分怎么到账")[0]
        with self.assertRaises(ValueError):
            self.result()

    def test_duplicate_json_key_rejected_before_dict_conversion(self):
        with self.assertRaises(ValueError):
            json.loads('{"tasks":{"fake":{}, "fake":{}}}', object_pairs_hook=_unique)


if __name__ == "__main__":
    unittest.main()
