"""No network, live CLI, messages, or private data."""
import unittest
from datetime import datetime
from test_prepare import DAY, sample
from prepare import verified,_clean
from scoring import normalized_config,grade,weights
from plan import make_plan
from rescore import Base,evaluate

NOW=datetime.fromisoformat(DAY+'T12:00')
P={"当前轮次":1,"最低星级":3,"偏好版本":2,"暂停提醒":False,"白名单关键词":"导览,远程",
   "清晰度下限":70,"黑名单关键词":"全职,驻场","地点偏好":["杭州","远程"]}

def data():
    return verified({**sample(),"captured":DAY},DAY,2)

def run(items,known,cfg=P,**kw): return make_plan(items,known,cfg,DAY,NOW,**kw)

def baseline(items):
    return [dict(r,record_id="rec"+str(i)) for i,r in enumerate(
        run(items,[],{**P,"当前轮次":0},scan=True)["rows"])]

class LogicTest(unittest.TestCase):
    def setUp(self):
        self.live = data()
        self.known = baseline(self.live)

    def test_first_silent(self):
        q=run(self.live,[],{**P,"当前轮次":0},scan=True)
        self.assertEqual((q["new"],q["alert_keys"]),(2,[]))

    def test_clarity_floor_from_exported_text(self):
        for floor in (70, "70", "70.00", "85.5"):
            other = {**P, "清晰度下限":floor}
            with self.subTest(floor=floor):
                self.assertEqual(run(self.live, self.known, other),
                                 run(self.live, self.known, {**P, "清晰度下限":float(floor)}))
        for floor in (True, [], "nan", "101", "无效"):
            with self.subTest(floor=floor), self.assertRaises(ValueError):
                normalized_config({**P, "清晰度下限":floor})

    def test_partial_stop(self):
        for patch in [{"complete":False},{"complete":None},{"total":1},{"captured":None}]:
            with self.assertRaises(ValueError):verified({**sample(),"captured":DAY,**patch},DAY,2)

    def test_deadlines(self):
        self.assertEqual(_clean("2031-01-03 11:59"),"2031-01-03 11:59")
        for dead in ["2031-01-03 11:59","1月3日 12:00","1 月 2 日","2月31日","1月3日 24:03","","待定"]:
            q=run([self.live[0],dict(self.live[1],deadline=dead)],baseline(self.live[:1]),scan=True)
            self.assertEqual(q["alert_keys"],[],dead)
        self.assertTrue(run([self.live[0],dict(self.live[1],deadline="1月3日 12:01")],
                            baseline(self.live[:1]),scan=True)["alert_keys"])

    def test_repeated_rounds(self):
        q=run(self.live,self.known,scan=True)
        self.assertEqual((q["new"],q["batch"],len(q["rows"])),(0,"",2))
        self.assertTrue(all(r["轮次"]==2 and not r["本轮新增"] for r in q["rows"]))
        r=run(self.live,q["rows"],dict(P,当前轮次=2),scan=True)
        self.assertFalse(r["alert_keys"])
        self.assertEqual(len(r["rows"]),2)

    def test_missing_reappears(self):
        q=run(self.live[:1],self.known,scan=True)
        self.assertEqual((q["missing"],len(q["rows"])),(1,2))
        old=[r for r in q["rows"] if r["报名状态"]=="本轮未见"][0]
        self.assertFalse(old["资格符合"])
        r=run(self.live,q["rows"],dict(P,当前轮次=2),scan=True)
        self.assertEqual((r["new"],r["alert_keys"]),(0,[]))

    def test_strict_key_and_order(self):
        items=[self.live[0],dict(self.live[1],title=self.live[0]["title"],eligible=False)]
        q=run(items,baseline(items[:1]),scan=True)
        self.assertEqual(q["new"],1)
        self.assertEqual(q["rows"][0]["任务键"],items[1]["key"])
        self.assertLess(q["rows"][0]["星级"],q["rows"][1]["星级"])
        self.assertFalse(q["alert_keys"])
        with self.assertRaises(ValueError):run(items+items,self.known)

    def test_safe_batch(self):
        old=baseline(self.live[:1])
        a=run(self.live,old,scan=True)
        b=run(self.live[::-1],old,scan=True)
        self.assertEqual(len(a["alert_keys"]),1)
        self.assertTrue(a["batch"] and a["batch"]==b["batch"])
        self.assertFalse(run(self.live,old,dict(P,暂停提醒=True),scan=True)["alert_keys"])
        self.assertFalse(run(self.live,old,dict(P,最低星级=5),scan=True)["alert_keys"])

    def test_precedence(self):
        fb={"exclude":["导览"]}
        p=normalized_config(P,fb)
        self.assertTrue(grade(self.live[1],p,NOW)["资格符合"])
        del p["黑名单关键词"]
        self.assertFalse(grade(self.live[1],normalized_config(p,fb),NOW)["资格符合"])
        self.assertTrue(grade(self.live[1],normalized_config(dict(p,黑名单关键词=None),fb),NOW)["资格符合"])

    def test_exclusion_beats_star(self):
        for x in [dict(self.live[0],title="远程全职"),dict(self.live[0],clarity=69),
                  dict(self.live[0],eligible=False),dict(self.live[0],place="异地到场"),
                  dict(self.live[0],closed=True),dict(self.live[0],eligible=None)]:
            r=grade(x,normalized_config(P),NOW)
            self.assertFalse(r["资格符合"])
            self.assertEqual(r["星级"],1)

    def test_time_filters(self):
        for patch in [{"开始时间偏好":"2031-01-09"},{"交付时间偏好":["一周内"]}]:
            r=grade(dict(self.live[0],delivery="1 月 16 日前交"),normalized_config({**P,**patch}),NOW)
            self.assertFalse(r["资格符合"])

    def test_invalid_settings(self):
        for w in ["专长:1", "专长:0,地点:0,报酬:0,资格:0","专长:4,专长:5,资格:9,地点:3,报酬:4"]:
            with self.assertRaises(ValueError): weights(w)
        for v in [0,6,True]:
            with self.assertRaises(ValueError): normalized_config(dict(P,最低星级=v))

    def test_repeat_rescore_no_writes(self):
        q=run(self.live,self.known,clear_new=True)
        self.assertFalse(q["alert_keys"])
        self.assertEqual(run(self.live,q["rows"],clear_new=True)["update_records"],{})
        for k in ("轮次","待提醒","已提醒","原链接","任务键"):
            self.assertEqual(sorted(r[k] for r in self.known),sorted(r[k] for r in q["rows"]))

    def test_rescore_safety(self):
        for known in [[],self.known[:1],self.known+self.known,
                      [dict(self.known[0],待提醒=True),self.known[1]],
                      [dict(self.known[0],轮次=2),self.known[1]],
                      [dict(self.known[0],原链接="https://example.org/"),self.known[1]]]:
            with self.assertRaises(ValueError):run(self.live,known)

    def test_paging(self):
        client=Base.__new__(Base)
        def page(t,m,extra):
            i=int(extra[-1])
            return {"data":[[i]],"record_id_list":[str(i)],"has_more":i<201,"fields":["编号"]}
        client.basecall=page
        self.assertEqual(client.read("opportunity")[-1],{"record_id":"201","编号":201})
        client.basecall=lambda *args:page(None,None,["0"])
        with self.assertRaises(ValueError):client.read("opportunity")

if __name__=="__main__": unittest.main()
