"""Deterministic scoring for a complete, user-authorized task snapshot. No side effects."""
from datetime import date
import math
import re

DEFAULT_WEIGHTS = {"专长": 40, "地点": 20, "报酬": 20, "资格": 20}
SCALES = {"1 到 2 天": "1-2 天", "3 到 5 天": "3-5 天", "半天": "半天", "更长": "更长",
          "1-2 天": "1-2 天", "3-5 天": "3-5 天"}
OPTIONS = {"来源":"老板 官方 伙伴 个人","发单人":"老板 官方 伙伴 个人",
           "类型":"场景定制 陪跑辅导 共建 分享 评测 其他","行业":"互联网与软件 教育培训 企业服务 消费零售 制造 其他",
           "地点":"远程 杭州 上海 北京 沈阳 南通 大连 合肥 广州 线上聊",
           "报酬":"积分 悬赏 自行结算 现金"}
def tokens(v):
    if v is None: return []
    values = v if isinstance(v, list) else re.split(r"[,，、;；|\n]", str(v))
    return list(dict.fromkeys(a.strip() for a in values if a.strip()))

def weights(s):
    if not s: return DEFAULT_WEIGHTS.copy()
    result = {}
    for kv in tokens(s):
        k, v = re.split(r"[:：]", kv)
        k = k.strip()
        if k in result or k not in DEFAULT_WEIGHTS or not v.strip().isdigit():
            raise ValueError("请核对星级权重")
        result[k] = int(v)
    if result.keys() != DEFAULT_WEIGHTS.keys() or not 0 < sum(result.values()) <= 10000:
        raise ValueError("四项权重必须齐全且总和为正")
    return result

def normalized_config(c, fallback=None):
    p = dict(c)
    other = fallback or {}
    for k, key, default in [("最低星级","min_score",4), ("白名单关键词","keywords",[]), ("黑名单关键词","exclude",[])]:
        if k not in p: p[k] = other.get(key, default)
    if type(p["最低星级"]) is not int or p["最低星级"] not in range(1,6) or type(p.get("暂停提醒")) is not bool:
        raise ValueError("缺少有效的最低星级或暂停提醒")
    if type(p.get("是否提醒已截止",False)) is not bool: raise ValueError("截止开关无效")
    floor = p.get("清晰度下限")
    if floor is None or floor == "": floor = 0
    if type(floor) not in (str, int, float): raise ValueError("清晰度下限无效")
    floor = float(floor)
    if not 0 <= floor <= 100: raise ValueError("清晰度下限无效")
    p["清晰度下限"] = int(floor) if floor.is_integer() else floor
    p["weights"] = weights(p.get("星级权重"))
    return p

def day_value(s, day):
    """Resolve a month/day to the nearest calendar year, including year boundaries."""
    if not s: return None
    m = re.search(r"(?:(\d{4})[-年./])?\s*(\d{1,2})\s*[-月./]\s*(\d{1,2})", s)
    if not m: return None
    y, month, d = m.groups()
    choices = []
    for year in ([int(y)] if y else [day.year-1,day.year,day.year+1]):
        try: choices.append(date(year,int(month),int(d)))
        except ValueError: pass
    return min(choices,key=lambda x: abs((x-day).days)) if choices else None

def status(x, now):
    if "满" in x.get("slots","") or "名额已满" in x.get("notes",""): return "名额已满"
    deadline = x.get("deadline","")
    if x.get("closed") is True or "已截止" in deadline: return "已截止"
    # Never roll a relative deadline forward when an old snapshot is re-scored.
    if not deadline: return "待核实"
    if re.search(r"\d\s*[-月./]\s*\d",deadline):
        end = day_value(deadline,now.date())
        hm = re.search(r"(?<!\d)(\d{1,2})[:：](\d{2})",deadline)
        if not end or (hm and (int(hm[1])>23 or int(hm[2])>59)): return "待核实"
        if end < now.date() or (end == now.date() and hm and (now.hour,now.minute)>=tuple(map(int,hm.groups()))):
            return "已截止"
    elif not re.search(r"(?:还剩|剩余)\s*[1-9]\d*\s*(天|小时|分钟)",deadline):
        return "待核实"
    if x.get("eligible") is False: return "资格不足"
    if x.get("eligible") is not True or x.get("closed") is not False: return "待核实"
    return "在招"

def grade(x, p, now):
    state = status(x, now)
    block, warn, hits = [], [], []
    if state != "在招": block.append(state)
    def prefs(k):
        values = tokens(p.get(k+"偏好"))
        all_values = set(SCALES.values()) if k == "规模" else set(OPTIONS.get(k,"").split())
        return [] if all_values and all_values == set(values) else values
    def note(s):
        if s not in hits: hits.append(s)
    body = " ".join(x.get(k,"") or "" for k in ("title","summary","category","industry","notes"))
    place, reward, gate = (x.get(k,"") or "" for k in ("place","reward","gate"))
    full = " ".join([body,place,reward,x.get("source","")]).casefold()
    blocked = [t for t in tokens(p["黑名单关键词"]) if t.casefold() in full]
    if blocked: block.append("排除词 " + "、".join(blocked[:3]))
    allow = [t for t in tokens(p["白名单关键词"]) if t.casefold() in full]
    if allow: note("关键词 " + "、".join(allow[:4]))
    scale = SCALES.get(x.get("scale"),"")
    if x.get("scale") and not scale: warn.append("规模待核实")
    fit = []
    for dim,v in [("来源",x.get("source")),("类型",x.get("category")),("行业",x.get("industry")),
                  ("规模",scale),("发单人",x.get("issuer"))]:
        wanted = prefs(dim)
        if not wanted or not v: continue
        alias = {"教育":"教育培训","制造业":"制造"}.get(v,v)
        if v in wanted or alias in wanted:
            fit.append(1)
            if dim != "发单人" or not prefs("来源"): note(v)
        else: fit.append(0)
    # A broad category match cannot substitute for subject expertise.
    specialty = (.65*min(1, len(allow)*.75) + .35*(sum(fit)/len(fit) if fit else .5)
                 if tokens(p["白名单关键词"]) else (sum(fit)/len(fit) if fit else .5))
    local = prefs("地点")
    where = [v for v in local if v in place]
    if where: note("地点 " + "、".join(where))
    elif place and local: warn.append("地点不匹配")
    if "到场" in place and "远程" not in place and local and not where: block.append("异地到场")
    location = float(bool(where)) if local and place else .5
    money = prefs("报酬")
    actual = reward.replace("不挂悬赏","").replace("无悬赏","")
    paid = [v for v in money if v in actual]
    compensation = float(bool(paid)) if money and actual else .5
    if paid: note("报酬 " + "、".join(paid))
    if "自行结算" in reward or not reward: warn.append("金额待确认")
    level = re.sub(r"\s","",gate)
    if gate and prefs("门槛"):
        matches = any(re.sub(r"\s","",g).replace("&","及") in level.replace("&","及") or
                      (g=="认证 FDE 起" and "认证FDE" in level) for g in prefs("门槛"))
        if not matches: block.append("门槛偏好不符")
    if gate: warn.append(gate)
    clarity = x.get("clarity")
    floor = p.get("清晰度下限") or 0
    if clarity is not None:
        if type(clarity) not in (int,float) or not 0<=clarity<=100: raise ValueError("无效清晰度")
        if clarity < floor: block.append(f"清晰度 {clarity} 低于 {floor}")
        else: note(f"清晰度 {clarity}")
    elif floor: warn.append("未标清晰度")
    start = (p.get("开始时间偏好") or "").strip()
    if start and start not in ("随时","不限"):
        available = date.fromisoformat(start)
        need = day_value(x.get("start"), now.date())
        if not need or need < available: block.append("开工时间不符或待确认")
    periods = prefs("交付时间")
    if periods and "不限" not in periods:
        caps = {"一周内":7,"两周内":14,"一个月内":30,"三个月内":90}
        end = day_value(x.get("delivery"), now.date())
        if not end or not 0 <= (end-now.date()).days <= max(caps[v] for v in periods):
            block.append("交付时间不符或待确认")
    w = p["weights"]
    q = (w["专长"]*specialty + w["地点"]*location + w["报酬"]*compensation +
         w["资格"]*float(state=="在招"))/sum(w.values())
    stars = 1 if block else max(1,min(5,1+math.floor(4*q+.5)))
    reason = "，".join(block or hits or ["资格可参与，未命中特定偏好"])
    if state=="已截止" and p.get("是否提醒已截止"):
        warn.append("仅作截止状态提示，不作为可报名机会")
    return {"星级":stars,"推荐理由":reason,"资格符合":not block,"报名状态":state,
            "注意事项":"；".join(dict.fromkeys(block+warn)) or "请在原任务核对报名条件"}

def enrich(x,p,now):
    detail = {"来源":[x["source"]],"任务子类":x["category"],"发单人":x["issuer"]}
    for key,name in [("industry","行业"),("clarity","清晰度"),("gate","门槛"),("start","开始时间"),
                     ("delivery","交付时间"),("summary","摘要"),("slots","名额"),("place","地点"),
                     ("reward","报酬"),("published","发布时间")]:
        if x.get(key) not in (None,""): detail[name] = x[key]
    if x.get("scale") in SCALES: detail["规模"]=[SCALES[x["scale"]]]
    return {**detail,**grade(x,p,now)}
