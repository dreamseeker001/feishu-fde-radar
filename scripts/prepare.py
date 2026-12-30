"""Convert a private FDE list/detail export into one minimal, validated snapshot.

Usage: python prepare.py RAW.json YYYY-MM-DD OUTPUT.json
No browser, network, storage credentials, message sending or scoring.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path


ORIGIN = "https://bytedance.feishu.link"
APP = "/app/app_17gu258rydm/"
SOURCES = {"customer": "老板", "partner": "伙伴", "individual": "个人"}
CONTACT = re.compile(
    r"https?://\S+|[\w.+-]+@[\w.-]+\.\w+|(?<!\d)(?!\d{4}-\d{2}-\d{2}(?!\d))(?:\d[ -]*){7,}|"
    r"(?:微信号|手机号|电话|联系我|QQ号|vx|wechat)\s*[:：]?\s*[\w.-]+", re.I
)
TOPICS = (
    "全职", "驻场", "培训", "产品", "电商", "服装", "服饰", "新媒体", "自媒体",
    "口播", "公众号", "工作流", "智能体", "飞书", "豆包", "多维表格", "内容创作",
    "数据分析", "知识库", "课程", "线下", "宣讲", "私域", "低代码", "AI", "RAG",
)


def _text(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("文本字段格式错误")
    return value.strip()


def _clean(value) -> str:
    return CONTACT.sub("[已遮盖]", " ".join(_text(value).split()))


def _after(lines, label):
    if label in lines:
        i = lines.index(label) + 1
        if i < len(lines):
            return _clean(lines[i])
    return ""


def _published(lines, captured):
    for line in lines:
        match = re.fullmatch(r"(\d{4})[.-](\d{1,2})[.-](\d{1,2})", line)
        if match:
            day = date(*map(int, match.groups()))
            if day > captured:
                raise ValueError("发布时间晚于快照日期")
            return day.isoformat()
    for line in lines:
        match = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日(?:贴出来的|发布)$", line)
        if match:
            month, day = map(int, match.groups())
            year = captured.year - int((month, day) > (captured.month, captured.day))
            return date(year, month, day).isoformat()
    return ""


def _gig(g, lines, title_index):
    source = SOURCES.get(g.get("source"))
    category = _clean(g.get("kind"))
    header = lines[:title_index]
    if not source or not category or source not in header or category not in header:
        raise ValueError("项目来源或类型与详情不一致")
    end = next((i for i, x in enumerate(lines) if x.endswith("贴出来的")), None)
    if end is None or end <= title_index:
        raise ValueError("项目详情缺少正文结束标志")
    # Never copy names, comments, member profiles, phone controls or free-form body text.
    body = lines[title_index + 1:end]
    footer = lines[end + 1:]
    footer = footer[:footer.index("发单人")] if "发单人" in footer else footer
    facts = [_clean(x).lstrip("· ") for x in g.get("facts", [])]
    place = _after(body, "方式") or next(
        (v for v in facts if re.fullmatch(r"[\u4e00-\u9fff]{2,14}", v)
         and not re.search(r"名额|招募|贴着|在聊|半天|更长|截止", v)), ""
    )
    deadline = _after(body, "截止") or next(
        (x[2:].strip() for x in footer if re.fullmatch(r"贴到\s*\d+\s*月\s*\d+\s*日.*", x)),
        next((x for x in facts if re.search("招募还剩|贴着|已截止", x)), "")
    )
    full = any(x in ("名额已经满了", "名额已满", "名额满了") for x in facts + footer)
    blocked = any(x.startswith(("不够这张单的门槛", "还差：")) for x in footer)
    action = "我来聊聊" in footer or "报名" in footer
    closed = full or "已截止" in deadline or "报名已截止" in footer
    if not (action or blocked or closed):
        raise ValueError("项目详情缺少明确状态或未加载完成")
    level = _after(body, "门槛")
    slots = _after(body, "名额")
    points = _after(body, "悬赏积分")
    reward = points + " 悬赏积分" if re.fullmatch(r"[\d,]+", points) else (
        _after(body, "悬赏") or _clean(g.get("reward"))
    )
    if not reward and any(x.startswith("双方自行结算") for x in lines[end:]):
        reward = "自行结算（金额未标明）"
    clarity = None
    # The detailed template has a domain after 报名 and an optional industry.
    tags = header[header.index(category) + 1:]
    if "清晰度" in tags:
        score = _after(tags, "清晰度")
        if not score.isascii() or not score.isdecimal() or int(score) > 100:
            raise ValueError("清晰度超出范围")
        clarity = int(score)
        tags = tags[:tags.index("清晰度")]
    if tags[:1] == ["报名"]:
        tags = tags[2:]
    industry = _clean(tags[0]) if len(tags) == 1 else ""
    return dict(
        source=source, category=category, issuer=source, industry=industry, clarity=clarity,
        scale=_after(body, "规模"), place=place, start=_after(body, "开始"),
        delivery=_after(body, "交付"), gate=level, reward=reward, deadline=_clean(deadline),
        slots="名额已满" if full else slots, eligible=False if blocked else (True if action else None),
        closed=closed,
    ), body


def _official(t, lines, title_index):
    category = _clean(t.get("category"))
    if not category or category not in lines[:title_index] or "积分怎么到账" not in lines:
        raise ValueError("官方任务类型与详情不一致或页面未加载完成")
    deadline = _after(lines, "报名截止")
    gate = _after(lines, "等级")
    if not deadline or not gate or "做什么" not in lines:
        raise ValueError("官方任务详情不完整")
    body = lines[lines.index("做什么") + 1:lines.index("积分怎么到账")]
    if not body:
        raise ValueError("官方任务正文为空")
    closed = any("已截止" in x for x in (_text(t.get("status")), deadline, *lines[:title_index]))
    blocked = any(x.startswith(("等级不足", "还差：", "不满足报名条件")) for x in lines)
    action = "去飞书表格报名" in lines
    if not (closed or blocked or action):
        raise ValueError("官方任务报名状态未确认")
    restricted = re.search(r"伙伴\s*[&和、及]\s*字节员工不可参与", " ".join([lines[title_index], *body]))
    if restricted:
        gate += "，伙伴及字节员工不可参与"
    reward = next((x for x in lines if re.fullmatch(r"每次\s*[\d,]+\s*积分", x)), _clean(t.get("reward")))
    return dict(
        source="官方", category=category, issuer="官方", industry="", clarity=None, scale="",
        start="", delivery="", place="", slots="", gate=gate, reward=reward, deadline=deadline,
        eligible=False if blocked else (True if action and not restricted else None), closed=closed,
    ), body


def prepare(raw: dict, captured: str) -> list[dict]:
    """Require both listing/detail maps. A partial snapshot must never replace the last good one."""
    day = date.fromisoformat(captured)
    if not isinstance(raw, dict) or raw.get("complete", True) is not True:
        raise ValueError("输入不完整")
    out = []
    for group, details, prefix, path, kind, extract in (
        ("gigs", "gigDetails", "project", "market/g/", "客户项目", _gig),
        ("tasks", "taskDetails", "official", "tasks/", "官方任务", _official),
    ):
        cards, pages = raw.get(group), raw.get(details)
        if not isinstance(cards, dict) or not isinstance(pages, dict) or cards.keys() != pages.keys():
            raise ValueError("清单与详情键集不一致")
        for uid, card in cards.items():
            page = pages[uid]
            if not isinstance(card, dict) or not isinstance(page, dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", uid):
                raise ValueError("无效的条目或任务标识")
            href = APP + path + uid
            if card.get("uuid") != uid or card.get("href") != href or page.get("url") != ORIGIN + href:
                raise ValueError("条目、来源链接与详情不匹配")
            lines = [x.strip() for x in _text(page.get("text")).splitlines() if x.strip()]
            title = _text(card.get("title"))
            if not title or title not in lines:
                raise ValueError("标题为空或与详情不一致")
            index = lines.index(title)
            attrs, body = extract(card, lines, index)
            published = _published([*lines[:index], *(x for x in lines if x.endswith(("贴出来的", "日发布")))], day)
            body_text = "\n".join(body)
            tags = [v for v in TOPICS if v in body_text]
            status = "名额已满" if attrs["slots"] == "名额已满" else "报名已截止"
            notes = [status if attrs["closed"] else "",
                     "页面提示门槛不符" if attrs["eligible"] is False else "", attrs["gate"], *tags]
            out.append(dict(
                key=f"{prefix}/{uid}", title=_clean(title), kind=kind, url=ORIGIN + href,
                published=published, notes=" · ".join(filter(None, notes)), summary=_clean(card.get("summary")),
                **attrs,
            ))
    if not out or ("total" in raw and raw["total"] != len(out)):
        raise ValueError("列表为空或总数不符")
    return out


def _unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("JSON 中有重复键")
        data[key] = value
    return data

def verified(raw, captured, total):
    if type(total) is not int or total <= 0 or raw.get("complete") is not True or \
       type(raw.get("total")) is not int or raw["total"] != total or raw.get("captured") != captured:
        raise ValueError("需要已核对完整性、总量、日期的快照")
    return prepare(raw,captured)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("raw", type=Path)
    cli.add_argument("captured", help="YYYY-MM-DD")
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    data = json.loads(args.raw.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    rows = prepare(data, args.captured)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"已转换 {len(rows)} 条。请另行核对来源总数和分页完整性。")


if __name__ == "__main__":
    main()
