"""Offline walkthrough with fictional FDE opportunities. No user config or network access."""
import argparse
from datetime import datetime
from plan import make_plan, ORIGIN, APP, ZONE

def example(uid, title, place, closed=False):
    return dict(key="project/"+uid, url=ORIGIN+APP+"market/g/"+uid,
                title=title, kind="客户项目", source="个人", category="场景定制",
                issuer="个人", place=place, summary="虚构练习", eligible=True, closed=closed,
                deadline="已截止" if closed else "还剩 3 天", clarity=90, industry="零售")

def simulate(city="杭州", paused=False):
    now = datetime(2030,1,2,10,0,tzinfo=ZONE)
    prefs = {"当前轮次":0,"偏好版本":1,"最低星级":4,"暂停提醒":paused,
             "地点偏好":[city,"远程"],"清晰度下限":70,"黑名单关键词":"驻场,全职",
             "白名单关键词":"产品,远程"}
    old = [example("demo-a","产品需求梳理","远程"),example("demo-b","样衣借还登记","线上聊")]
    live = old + [example("demo-c","产品需求梳理","杭州到场"),example("demo-d","产品培训答疑","远程",True),
                  example("demo-e","门店全职驻场","杭州到场")]
    saved, result = [], []
    for i, entries in enumerate([old,live,live]):
        q=make_plan(entries,saved,{**prefs,"当前轮次":i},now.date().isoformat(),now,scan=True)
        saved=[{**r,"record_id":r.get("record_id") or "demo-row-"+r["任务键"].split("/")[-1]} for r in q["rows"]]
        result.append(q)
    expected = ["project/demo-c"] if city=="杭州" and not paused else []
    if [q["new"] for q in result]!=[2,3,0] or [q["alert_keys"] for q in result]!=[[],expected,[]]:
        raise RuntimeError("演示校验失败，别把结果当成成功。")
    if len(result[-1]["rows"])!=5 or any(q["rows"][0]["本轮新增"] is False for q in result[:2]):
        raise RuntimeError("清单保留或排序异常。")
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", choices=["杭州","上海"],default="杭州")
    parser.add_argument("--paused",action="store_true")
    args=parser.parse_args()
    print("FDE 机会雷达 | 虚构样例 | 全程离线 | 实发 0 条")
    print("偏好：%s或远程，排除全职和驻场，4 星起。暂停提醒：%s"%(args.city,"是" if args.paused else "否"))
    for label,q in zip(("建库","新增","复跑"),simulate(args.city,args.paused)):
        print("%s | 清单 %d | 本轮新增 %d | 模拟提醒候选 %d"%(label,len(q["rows"]),q["new"],len(q["alert_keys"])))
        if label=="新增":
            for r in q["rows"]:
                flag = "候选" if r["任务键"] in q["alert_keys"] else ("已见" if not r["本轮新增"] else "静默")
                print("  %s | %s | %d星 | %s | %s"%(r["任务键"][-1].upper(),flag,r["星级"],r["标题"],r["推荐理由"]))
    print("完成。这里只验证本地判断，不证明上线、自动检查或飞书送达。")
if __name__=="__main__": main()
