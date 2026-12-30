"""Re-score an existing single-row-per-key Feishu ledger. Preview by default, never sends IM."""
from pathlib import Path
import argparse, json, re, shutil, subprocess, tempfile, time
from datetime import datetime
from plan import read_json, verified, make_plan, ZONE

def require(value, message):
    if not value: raise ValueError(message)

def safe(value, pattern):
    require(isinstance(value,str) and re.fullmatch(pattern,value),"私有配置标识不合法")
    return value

class Base:
    def __init__(self, config):
        self.bin=shutil.which("lark-cli")
        require(self.bin,"未找到 lark-cli")
        self.base=safe(config["app_token"],r"[a-zA-Z0-9_-]{10,80}")
        self.tabs={k:safe(config["tables"][k+"_table_id"],r"tbl[A-Za-z0-9]+")
                   for k in ("config","opportunity","run_log")}
        self.rec=safe(config["tables"]["config_record"],r"rec[A-Za-z0-9]+")
        require(len(set(self.tabs.values()))==3,"个人表标识重复")
        auth=self.command(["auth","status","--json"]).get("identities",{}).get("user",{})
        self.owner=safe(auth.get("openId"),r"ou_[A-Za-z0-9]+")
        require(auth.get("status")=="ready","用户身份未就绪")

    def command(self, args, cwd=None):
        r = subprocess.run([self.bin,*args],cwd=cwd,capture_output=True,timeout=55)
        if r.returncode:
            raise RuntimeError(args[1]+" 退出码 "+str(r.returncode)+"。请检查身份、权限和执行结果，禁止盲重试。")
        return json.loads(r.stdout.decode("utf-8-sig"))

    def basecall(self, t, method, extra, cwd=None):
        args=["base",method,"--as","user","--base-token",self.base]
        if t: args+=["--table-id",self.tabs[t]]
        obj=self.command(args+extra,cwd)
        require(obj.get("ok") is True and obj.get("identity")=="user","缺少可靠的用户响应")
        return obj["data"]

    def read(self,table):
        out=[]
        while True:
            page=self.basecall(table,"+record-list",["--format","json","--limit","200","--offset",str(len(out))])
            require(all(isinstance(page.get(k),list) for k in ("fields","record_id_list","data")),
                    "未收到完整的记录矩阵，不能当作空表")
            values=page.get("data") or []
            ids=page.get("record_id_list") or []
            require(len(ids)==len(values) and all(len(x)==len(page["fields"]) for x in values),"读取记录不完整")
            out.extend({"record_id":i,**dict(zip(page["fields"],r))} for i,r in zip(ids,values))
            require(len(out)==len(set(r["record_id"] for r in out)),"分页出现重复记录")
            if page["has_more"] is False: return out
            require(page["has_more"] is True and values and len(out)<10000,"分页中断")

    def config(self):
        row,=self.read("config")
        require(row["record_id"]==self.rec and row["归属"]==self.owner and
                row["安装标记"]=="fde-radar-personal" and row["版本"]=="1" and row["部署状态"]=="已安装",
                "表归属或安装状态未核实，请检查登录身份和应用范围")
        return row

    def update(self,table,changes,dry_run):
        for start in range(0,len(changes),200):
            chunk=dict(list(changes.items())[start:start+200])
            with tempfile.TemporaryDirectory() as tmp:
                f=Path(tmp)/"patch.json"
                f.write_text(json.dumps({"update_records":chunk},ensure_ascii=False),encoding="utf-8")
                data=self.basecall(table,"+record-batch-update",["--json","@patch.json"]+
                                   (["--dry-run"] if dry_run else []),tmp)
                if dry_run:
                    require(data.get("api"),"预览失败")
                else:
                    require(not data.get("ignored_fields"),"部分字段被忽略，请先对账")
    def verify(self,table,changes):
        for delay in (0,1,3,6):
            if delay: time.sleep(delay)
            got={r["record_id"]:r for r in self.read(table)}
            if all(r in got and all(got[r].get(k)==v for k,v in patch.items()) for r,patch in changes.items()):
                return
        raise RuntimeError("回读不一致，请核对备份与实际记录，不要直接重发")

def evaluate(client, data, captured, profile):
    cfg=client.config()
    rows=client.read("opportunity")
    logs=[r for r in client.read("run_log") if r["轮次"]==cfg["当前轮次"]]
    require(len(logs)==1 and logs[0]["状态"]=="已完成","当前轮没有唯一的已完成运行记录")
    n=logs[0]["新增数"]
    require(n==0 or n==sum(r["本轮新增"] is True for r in rows),"新增数冲突，不能猜测新增对象")
    plan=make_plan(data,rows,cfg,captured,datetime.now(ZONE),clear_new=n==0,fallback=profile)
    require(not (plan["create_records"] or plan["alert_keys"] or plan["batch"]),"禁止在重评时新增或提醒")
    return cfg, rows, plan

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("raw",type=Path)
    cli.add_argument("date")
    cli.add_argument("--total",type=int,required=True)
    cli.add_argument("--config",type=Path,default=Path(__file__).resolve().parents[1]/"config.json")
    cli.add_argument("--apply",action="store_true")
    args=cli.parse_args()
    raw=read_json(args.raw)
    data=verified(raw,args.date,args.total)
    private=read_json(args.config.expanduser())
    client=Base(private["base"])
    cfg, rows, plan=evaluate(client,data,args.date,private.get("profile"))
    require(args.date==datetime.now(ZONE).date().isoformat() or not args.apply,"旧日期只做预览，请使用当天完整快照")
    delta=plan["update_records"]
    ver=cfg["偏好版本"]
    require(0<=cfg["生效版本"]<=ver,"版本冲突")
    commit={} if cfg["生效版本"]==ver else {cfg["record_id"]:{"生效版本":ver}}
    print(json.dumps({"round":plan["round"],"version":ver,"rows":len(rows),"updates":len(delta),
                      "seen":plan["seen"],"missing":plan["missing"],"matched":len(plan["matched"]),
                      "new":0,"alerts":0,"apply":args.apply},ensure_ascii=False))
    if not delta and not commit:
        print("无需更改。")
        return
    client.update("opportunity",delta,True)
    client.update("config",commit,True)
    if not args.apply: return
    state=Path.home()/".site-radar"/"backups"/datetime.now(ZONE).strftime("%Y%m%d-%H%M%S-%f")
    state.mkdir(mode=0o700,parents=True)
    with (state/"before.json").open("x",encoding="utf-8") as f:
        json.dump({"settings":cfg,"opportunity":rows,"plan":plan},f,ensure_ascii=False,indent=2)
    print("本地私有备份",state)
    flows=client.basecall(None,"+workflow-list",[])
    require(flows.get("has_more") is not True and all(f.get("status")=="disabled" for f in flows.get("items") or []),
            "有未核验的工作流，请先检查是否会触发消息")
    require(client.config()==cfg and client.read("opportunity")==rows,"预览后数据有变化，已停止")
    client.update("opportunity",delta,False)
    client.verify("opportunity",delta)
    require(client.config()==cfg,"个人配置有变化，尚未标为生效")
    if commit:
        client.update("config",commit,False)
        client.verify("config",commit)
    require(client.config()=={**cfg,"生效版本":ver},"设置发生变化，请复核")
    print("重评已回读，不改变当前轮次，未调用消息通道。")

if __name__=="__main__": main()
