"""Plan changes without logging in, writing to Feishu or sending messages."""
import argparse, hashlib, json, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from prepare import APP, ORIGIN, _unique, verified
from scoring import enrich, normalized_config

ZONE = timezone(timedelta(hours=8))
def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)

def keyset(rows, field):
    out = {}
    for r in rows:
        key = r.get(field)
        if not isinstance(key,str) or not re.fullmatch(r"(project|official)/[a-zA-Z0-9_-]{1,96}",key) or key in out:
            raise ValueError("发现重复、空或非法任务键，请先核对清单")
        out[key] = r
    return out

def make_plan(items, known, settings, captured, now, *, scan=False, clear_new=False, fallback=None):
    day = date.fromisoformat(captured)
    if day>now.date() or (scan and day!=now.date()): raise ValueError("快照日期不符合本次用途")
    if not items: raise ValueError("不使用空快照覆盖已有结果")
    p = normalized_config(settings, fallback)
    n = p["当前轮次"]
    if type(n) is not int or n<0 or type(p["偏好版本"]) is not int or p["偏好版本"]<1: raise ValueError("版本异常")
    past, live = keyset(known,"任务键"), keyset(items,"key")
    if not scan and not live.keys() <= past.keys(): raise ValueError("重评不能混入新的任务")
    if n and not past: raise ValueError("读取不到历史清单，停止")
    if any(v["轮次"]!=n for v in known): raise ValueError("清单含其他轮次，停止并先检查数据布局")
    if any(v.get("待提醒") is not False for v in known): raise ValueError("存在未对账提醒，停止")
    output, delta, create = [], {}, []
    target = n + int(scan)
    for key in sorted(past.keys() | live.keys()):
        old = past.get(key)
        patch = {}
        if scan or clear_new: patch["本轮新增"]=old is None
        if scan: patch["轮次"]=target
        if key not in live:
            patch.update({"星级":1,"资格符合":False,"报名状态":"本轮未见",
                          "推荐理由":"完整快照未见，保留历史，不提醒",
                          "注意事项":f"{captured} 快照未见，当前状态请到原任务核实。"})
        else:
            x = live[key]
            typ, uid = key.split("/")
            url = ORIGIN+APP+("market/g/" if typ=="project" else "tasks/")+uid
            if x.get("url")!=url or not x["title"].strip() or (old and old["原链接"]!=url):
                raise ValueError("清单存在空标题或来源地址与任务键不一致")
            if x["kind"]!=("客户项目" if typ=="project" else "官方任务"): raise ValueError("任务类型与键不符")
            patch.update(enrich(x,p,now))
            if scan:
                for col in ("地点","清晰度","行业","任务子类","门槛","名额","交付时间","开始时间","规模","摘要","报酬"):
                    if col not in patch and old and old.get(col): patch[col]=None
                patch.update({"标题":x["title"],"类型":x["kind"],"任务键":key,"原链接":url,
                              "发布时间":x.get("published") or None,"截止时间":x.get("deadline") or None})
            if old is None: patch.update({"待提醒":False,"已提醒":False})
        row = {**(old or {}),**patch}
        output.append(row)
        if old is None: create.append(patch)
        else:
            changes={k:v for k,v in patch.items() if v!=old.get(k)}
            if changes: delta[old["record_id"]]=changes
    if len({r["record_id"] for r in known})!=len(known): raise ValueError("记录 ID 重复")
    output.sort(key=lambda r:(-int(r["本轮新增"]),-r["星级"],r["任务键"]))
    matched = [r["任务键"] for r in output if r["资格符合"] and r["星级"]>=p["最低星级"]]
    alerts = [r["任务键"] for r in output if scan and n>0 and not p["暂停提醒"] and
              r["本轮新增"] and r["任务键"] in matched and not r["已提醒"]]
    batch = "sr-"+hashlib.sha256("\n".join(sorted(alerts)).encode()).hexdigest()[:32] if alerts else ""
    return {"round":target,"version":p["偏好版本"],"snapshot":captured,"seen":len(live),
            "missing":len(past.keys()-live.keys()),"new":len(create),"matched":matched,
            "alert_keys":alerts,"batch":batch,"create_records":create,"update_records":delta,"rows":output}

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("raw",type=Path)
    cli.add_argument("date")
    cli.add_argument("config_rows",type=Path)
    cli.add_argument("opportunity_rows",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--scan",action="store_true",help="Plan a new round from today's verified full snapshot")
    cli.add_argument("--total",type=int,required=True)
    cli.add_argument("--config",type=Path,default=Path(__file__).resolve().parents[1]/"config.json")
    args = cli.parse_args()
    def ndjson(path):
        return [json.loads(line,object_pairs_hook=_unique) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    settings, = ndjson(args.config_rows)
    raw=read_json(args.raw)
    data=verified(raw,args.date,args.total)
    profile=read_json(args.config.expanduser()).get("profile") if args.config.expanduser().exists() else {}
    result=make_plan(data,ndjson(args.opportunity_rows),settings,args.date,datetime.now(ZONE),
                     scan=args.scan,fallback=profile)
    with args.output.open("x",encoding="utf-8") as f: json.dump(result,f,ensure_ascii=False,indent=2)
    print("仅预览。新增",result["new"],"未见",result["missing"],"达到门槛",len(result["matched"]),"待提醒",len(result["alert_keys"]))

if __name__=="__main__": main()
