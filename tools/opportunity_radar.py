# -*- coding: utf-8 -*-
"""班级竞赛与志愿者机会雷达。

读取公开列表和通知，按学校 81 项名单与电气国际班适配度双维筛选。
公开展示不写聚合平台来源；内部状态保留原始通知，便于核查与去重。

用法：python tools/opportunity_radar.py
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
import unicodedata
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
STATE_DIR = WORKSPACE / ".workbuddy" / "opportunity-radar"
STATE_FILE = STATE_DIR / "state.json"
AUDIT_FILE = STATE_DIR / "latest.json"
SCHOOL_FILE = WORKSPACE / "班级建设" / "学校竞赛名单_81项.md"
OUT_FILE = ROOT / "radar.js"
BASE = "https://www.52jingsai.com/"
NOW = dt.datetime.now().astimezone()
TODAY = NOW.date()
USER_AGENT = "Mozilla/5.0 (compatible; ClassOpportunityRadar/1.0; public-page-monitor)"

LISTINGS = [
    (BASE, "mixed", 35),
    (BASE + "bisai/", "contest", 30),
    (BASE + "bisai/xkjn/bangdan/", "contest", 20),
    (BASE + "bisai/keji/keji/", "contest", 15),
    (BASE + "bisai/yingyujingsai/", "contest", 15),
    (BASE + "gongyi/", "volunteer", 20),
]

HIGH_SCHOOL = {
    1, 2, 3, 4, 5, 6, 7, 8, 13, 15, 17, 19, 24, 27, 28, 31, 32, 34,
    38, 39, 40, 41, 42, 43, 45, 49, 51, 52, 53, 54, 56, 57, 62, 64, 65,
    75, 78, 79, 80, 81,
}
MEDIUM_SCHOOL = {10, 14, 21, 22, 23, 25, 26, 36, 37, 48, 55, 58, 67, 68, 70, 76}

ALIASES = {
    1: ["中国国际大学生创新大赛", "互联网+大学生创新创业大赛"],
    4: ["ACM-ICPC", "ICPC国际大学生程序设计竞赛"],
    6: ["ABU RoboCon", "亚太大学生机器人大赛"],
    7: ["RoboCup"],
    13: ["全国大学生智能汽车竞赛"],
    14: ["全国大学生电子商务创新创意及创业挑战赛", "三创赛"],
    17: ["外研社全国大学生英语系列赛", "外研社国才杯"],
    18: ["华灿奖"],
    24: ["西门子杯", "中国智能制造挑战赛"],
    27: ["中国高校计算机大赛", "团体程序设计天梯赛", "大数据挑战赛", "网络技术挑战赛", "人工智能创意赛"],
    28: ["蓝桥杯"],
    29: ["米兰设计周", "中国高校设计学科师生优秀作品展"],
    38: ["中国软件杯"],
    40: ["睿抗机器人开发者大赛", "RAICOM"],
    41: ["大唐杯"],
    42: ["华为ICT大赛"],
    47: ["全国高校商业精英挑战赛"],
    53: ["21世纪杯全国英语演讲比赛"],
    54: ["iCAN大学生创新创业大赛"],
    56: ["外教社杯"],
    57: ["百度之星"],
    75: ["全球校园人工智能算法精英大赛"],
    78: ["RoboTac"],
    79: ["码蹄杯"],
    81: ["昇腾AI创新大赛"],
}

REASONS = {
    8: "电赛是班级专业主线，直接对应电路、嵌入式、硬件与团队协作。",
    13: "智能车同时训练控制、嵌入式、传感器和工程实践，专业衔接很直接。",
    17: "英语演讲、辩论、写作和阅读与国际班培养方向直接相关。",
    24: "智能制造与电气自动化、控制系统和工业现场高度相关。",
    31: "光电设计可衔接电路、传感器、嵌入式和硬件系统能力。",
    32: "集成电路方向与电子硬件和芯片能力直接相关。",
    42: "ICT 与计算、通信和工程实践结合紧密，适合作为技术能力拓展。",
    43: "嵌入式芯片与系统设计直接服务电赛和后续嵌入式主线。",
    51: "机器人与人工智能兼顾硬件系统和 AI，符合班级技术路线。",
    52: "节能减排与能源、电气和工程技术结合紧密。",
    53: "英语演讲能直接服务国际班语言与表达能力。",
    56: "跨文化能力与国际班培养方向直接相关。",
    64: "物联网与嵌入式、传感器、通信和系统集成高度相关。",
    75: "人工智能算法方向适合向 AI 与智能电网延伸。",
    81: "昇腾 AI 与人工智能工程实践直接相关，适合技术进阶。",
}


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if not self.skip and tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if not self.skip and tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "section"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

    def text(self):
        raw = html.unescape("".join(self.parts)).replace("\xa0", " ")
        lines = [" ".join(x.split()) for x in raw.splitlines()]
        return "\n".join(x for x in lines if x)


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.current = [attrs.get("href", ""), []]
        elif tag == "img" and self.current is not None:
            self.current[1].append(attrs.get("title", "") or attrs.get("alt", ""))

    def handle_data(self, data):
        if self.current is not None:
            self.current[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.current is not None:
            href, pieces = self.current
            self.links.append((href, " ".join(" ".join(pieces).split())))
            self.current = None


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read()
        content_type = response.headers.get("Content-Type", "")
    encoding = "gb18030" if "gb" in content_type.lower() else "utf-8"
    text = raw.decode(encoding, "replace")
    time.sleep(0.12)
    return text


def page_text(source):
    parser = TextParser()
    parser.feed(source)
    return parser.text()


def page_links(source, base):
    parser = LinkParser()
    parser.feed(source)
    return [(urljoin(base, href), text) for href, text in parser.links if href]


def clean_title(title):
    title = html.unescape(title or "")
    title = re.sub(r"\s+-\s+[^-]*我爱竞赛网\s*$", "", title)
    title = re.sub(r"^(?:【[^】]{1,80}】)+", "", title).strip()
    title = re.sub(r"^报名开启[！!]\s*", "", title)
    title = re.sub(r"(?:火热)?报名(?:中|开启|通知)[！!。 ]*$", "", title).strip()
    title = re.sub(r"\s+([！!])", r"\1", title)
    return title or "未命名通知"


def norm(value):
    value = unicodedata.normalize("NFKC", value or "").lower()
    value = re.sub(r"20\d{2}年?", "", value)
    return "".join(ch for ch in value if ch.isalnum())


def load_school():
    text = SCHOOL_FILE.read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        match = re.match(r"\|\s*(\d+)\s*\|\s*(.*?)\s*\|\s*(特级|一级)\s*\|$", line)
        if match:
            rows.append({
                "index": int(match.group(1)),
                "name": match.group(2).strip(),
                "level": match.group(3),
            })
    if len(rows) != 81:
        raise RuntimeError("学校名单读取结果不是 81 项，已停止以避免错误匹配")
    return rows


def school_match(title, school_rows):
    normalized = norm(title)
    best = None
    for row in school_rows:
        base_name = row["name"].split("：", 1)[0]
        aliases = [base_name] + ALIASES.get(row["index"], [])
        # 系列赛的子项目不能单独当别名：例如“英语阅读”并不等于“外研社英语阅读”。
        # 只有明确、足够独特的子赛项才写进 ALIASES，避免普通同名比赛误入校表。
        for alias in aliases:
            key = norm(alias)
            if len(key) < 4 or key not in normalized:
                continue
            score = len(key)
            if best is None or score > best[0]:
                best = (score, row, alias)
    return (best[1], best[2]) if best else (None, "")


def fit_for_school(index):
    if index in HIGH_SCHOOL:
        return "high"
    if index in MEDIUM_SCHOOL:
        return "medium"
    return "low"


def fit_outside(title):
    low = r"免费答题|及格领证书|领证书|国学|普通话|汉语|语言文字|历史知识|摄影|短视频|模特|歌唱|舞蹈|普法|知识竞赛"
    high = r"电子|嵌入式|芯片|集成电路|人工智能|机器人|智能无人|计算机|程序|软件|算法|数学建模|物联网|光电|智能制造|信息安全|信息通信|电气|能源|绿色科技|创客"
    medium = r"英语|翻译|数学|物理|电子商务|市场调查|创新创业|工业设计|数字媒体"
    if re.search(low, title, re.I):
        return "low"
    if re.search(high, title, re.I):
        return "high"
    if re.search(medium, title, re.I):
        return "medium"
    return "low"


def reason_for(row, fit, title):
    if row:
        if row["index"] in REASONS:
            return REASONS[row["index"]]
        if fit == "high":
            return "与电气、计算、智能硬件、英语或创新能力主线直接相关。"
        if fit == "medium":
            return "在学校名单内，可作为跨学科或综合能力补充，按个人方向选择。"
        return "在学校名单内，但与电气国际班当前专业主线关联较弱。"
    if re.search(r"英语|翻译", title):
        return "不在当前学校 81 项名单内；可锻炼英语能力，适合作为个人发展选择。"
    if fit == "high":
        return "不在当前学校 81 项名单内；技术方向契合，适合个人能力与项目经历积累。"
    return "不在当前学校 81 项名单内；有一定成长价值，但不作为班级竞赛重点。"


def parse_date(year, month, day, published):
    year = int(year) if year else published.year
    month, day = int(month), int(day)
    if year == published.year and month < published.month - 6:
        year += 1
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def deadline_info(text, published):
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    explicit_lines = []
    registration_lines = []
    generic_lines = []
    for line in lines:
        if re.search(r"截止[前后]|截至[前后]", line):
            continue
        if re.search(r"(?:报名|招募|参赛|征稿|征集|作品提交).{0,16}(?:截止|截至)", line):
            explicit_lines.append(line)
        elif re.search(r"报名时间|参赛队报名时间|在线报名及练习时间|招募时间|征稿时间|征集时间", line):
            registration_lines.append(line)
        elif re.search(r"报名|参赛|征稿|征集|作品提交|招募", line):
            generic_lines.append(line[:180])
    # 日期前后必须是非数字边界：避免 "2027.1-2027.6"（年月区间）被截成 "1-20"，
    # 也避免电话/ISSN 里的数字串被误读成日期。
    date_pattern = r"(?<!\d)(?:(20\d{2})\s*[年./-]\s*)?(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?(?!\d)"
    for group in (explicit_lines, registration_lines, generic_lines):
        candidates = []
        range_pattern = date_pattern + r"\s*(?:-|—|–|~|～|至|到)\s*" + date_pattern
        for line in group:
            line_candidates = []
            for match in re.finditer(date_pattern, line):
                result = parse_date(match.group(1), match.group(2), match.group(3), published)
                if result:
                    line_candidates.append(result)
            # “报名时间：开始日-截止日”应取区间终点，不能把开始日误标成截止日。
            range_ends = []
            for match in re.finditer(range_pattern, line):
                result = parse_date(match.group(4), match.group(5), match.group(6), published)
                if result:
                    range_ends.append(result)
            candidates.extend(range_ends or line_candidates)
        if not candidates:
            continue
        future = [d for d in candidates if d >= TODAY]
        # 多个赛道或轮次并存时，展示最近一次尚未截止的节点。
        chosen = min(future) if future else max(candidates)
        return chosen, "报名截止 " + chosen.isoformat()
    return None, "时间详见通知"


def published_date(text):
    match = re.search(r"(20\d{2})[-年](\d{1,2})[-月](\d{1,2})日?", text)
    if not match:
        return TODAY
    try:
        return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return TODAY


def official_link(links, source_url):
    ignored = ("beian.miit.gov.cn", "yunaq.com", "qq.com", "weibo.com", "discuz.net")
    candidates = []
    for href, text in links:
        parsed = urlparse(href)
        host = parsed.netloc.lower()
        path = parsed.path.lower()
        if parsed.scheme not in ("http", "https") or not host or any(x in host for x in ignored):
            continue
        if host in ("www.52jingsai.com", "52jingsai.com"):
            continue
        if host.startswith(("cdn", "cp.")) or "/qrcode/" in path or re.search(r"\.(?:jpe?g|png|gif|webp)$", path):
            continue
        score = 0
        if re.search(r"官网|官方|报名|大赛|比赛", text):
            score += 5
        if re.search(r"www\.|官网|报名", text):
            score += 2
        if host.endswith("52jingsai.com"):
            score -= 1
        candidates.append((score, href))
    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def extract_article(aid, source):
    url = BASE + "article-%s-1.html" % aid
    h1_match = re.search(r'<h1[^>]*class=["\']ph["\'][^>]*>(.*?)</h1>', source, re.S | re.I)
    title_match = h1_match or re.search(r"<title>(.*?)</title>", source, re.S | re.I)
    raw_title = html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))) if title_match else ""
    title = clean_title(raw_title)

    meta_match = re.search(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']\s*/?>', source, re.S | re.I)
    summary = html.unescape(meta_match.group(1)).strip() if meta_match else ""
    summary = re.sub(r"[,，]\s*我爱竞赛网\s*$", "", summary)
    pub_match = re.search(r'class=["\']xg1["\'][^>]*>.*?(20\d{2}-\d{1,2}-\d{1,2})', source, re.S | re.I)
    published = published_date(pub_match.group(1)) if pub_match else TODAY

    # 只读 article_content，右侧“热门比赛”和页脚推荐一律不参与日期或链接判断。
    body_match = re.search(r'<td[^>]*id=["\']article_content["\'][^>]*>(.*?)</td>', source, re.S | re.I)
    body_html = body_match.group(1) if body_match else ""
    body_text = page_text(body_html)
    deadline, date_text = deadline_info(title + "\n" + summary, published)
    if not deadline and body_text:
        deadline, date_text = deadline_info(body_text, published)
    links = page_links(body_html, url)
    official = official_link(links, url)
    lines = [line for line in body_text.splitlines() if re.search(r"主办单位|报名时间|截止时间|参赛对象|工作地点|工作时间", line)]
    detail_summary = "；".join(lines[:2])[:220] or summary[:220]
    is_volunteer = bool(re.search(r"志愿者|工作岗招募|工作人员招募", title)) and not re.search(r"竞赛|大赛", title)
    if re.search(r"志愿者招募|工作岗招募", title):
        is_volunteer = True
    location = ""
    when_text = ""
    if is_volunteer:
        loc = re.search(r"(?:工作地点|活动地点)\s*[:：]\s*([^\n。；]{2,50})", body_text)
        tim = re.search(r"(?:工作时间|服务时间|活动时间)\s*[:：]\s*([^\n。；]{2,70})", body_text)
        if loc:
            location = loc.group(1).strip()
        if tim:
            when_text = tim.group(1).strip()
    return {
        "id": "r" + str(aid),
        "title": title,
        "published_at": published.isoformat(),
        "reg_end": deadline.isoformat() if deadline else "",
        "date_text": date_text,
        "summary": detail_summary,
        "kind": "volunteer" if is_volunteer else "contest",
        "url": url if is_volunteer and not official else official,
        "source_url": url,
        "location": location,
        "when_text": when_text,
    }


def active(item):
    published = dt.date.fromisoformat(item["published_at"])
    if item["reg_end"]:
        return dt.date.fromisoformat(item["reg_end"]) >= TODAY
    age = (TODAY - published).days
    return age <= (21 if item["kind"] == "volunteer" else 120)


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    previous = {}
    if STATE_FILE.exists():
        previous = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    previous_items = previous.get("items", {})

    discovered = {}
    errors = []
    for listing, kind, limit in LISTINGS:
        try:
            source = fetch(listing)
        except Exception as exc:
            errors.append("列表读取失败 %s: %s" % (listing, exc))
            continue
        count = 0
        for match in re.finditer(r"article-(\d+)-1\.html", source):
            aid = match.group(1)
            if aid not in discovered:
                discovered[aid] = {"kinds": set(), "order": len(discovered)}
            discovered[aid]["kinds"].add(kind)
            count += 1
            if count >= limit:
                break
    if not discovered:
        raise RuntimeError("没有读到任何公开通知；保留旧文件，不覆盖")

    # 首页优先，其后按列表发现顺序；避免一次请求过多页面。
    selected = sorted(discovered.values(), key=lambda x: x["order"])[:55]
    school_rows = load_school()
    contests = []
    volunteers = []
    audit_items = {}
    for entry in selected:
        aid = None
        for key, value in discovered.items():
            if value is entry:
                aid = key
                break
        try:
            source = fetch(BASE + "article-%s-1.html" % aid)
            item = extract_article(aid, source)
        except Exception as exc:
            errors.append("详情读取失败 %s: %s" % (aid, exc))
            continue
        if not active(item):
            continue
        old = previous_items.get(item["id"], {})
        first_seen = old.get("first_seen", NOW.isoformat(timespec="seconds"))
        try:
            is_new = (NOW.date() - dt.datetime.fromisoformat(first_seen).date()).days <= 3
        except ValueError:
            is_new = True
        item["first_seen"] = first_seen
        item["is_new"] = is_new

        if item["kind"] == "volunteer":
            volunteers.append({
                "id": item["id"], "title": item["title"], "published_at": item["published_at"],
                "reg_end": item["reg_end"], "date_text": item["date_text"],
                "location": item["location"], "when_text": item["when_text"],
                "url": item["url"], "is_new": is_new,
            })
        else:
            row, alias = school_match(item["title"], school_rows)
            fit = fit_for_school(row["index"]) if row else fit_outside(item["title"])
            if not row and fit == "low":
                continue
            category = "priority" if row and fit == "high" else ("school" if row else "personal")
            contests.append({
                "id": item["id"], "name": item["title"], "category": category,
                "school_match": bool(row), "school_index": row["index"] if row else None,
                "school_name": row["name"] if row else "", "school_level": row["level"] if row else "",
                "fit": fit, "reason": reason_for(row, fit, item["title"]),
                "published_at": item["published_at"], "reg_end": item["reg_end"],
                "date_text": item["date_text"], "url": item["url"], "is_new": is_new,
            })
            item["matched_alias"] = alias
        audit_items[item["id"]] = item

    rank = {"priority": 0, "school": 1, "personal": 2}
    fit_rank = {"high": 0, "medium": 1, "low": 2}
    contests.sort(key=lambda x: (rank[x["category"]], fit_rank[x["fit"]], x["reg_end"] or "2099-12-31", x["published_at"]), reverse=False)
    # 同一赛事被多个栏目重复收录时，只保留分类最高的一条。
    unique = []
    seen_names = set()
    for item in contests:
        key = norm(item["name"])
        if key in seen_names:
            continue
        seen_names.add(key)
        unique.append(item)
    contests = [x for x in unique if x["category"] == "priority"][:6] + [x for x in unique if x["category"] == "school"][:6] + [x for x in unique if x["category"] == "personal"][:5]
    volunteers.sort(key=lambda x: (x["reg_end"] or "2099-12-31", x["published_at"]))
    volunteers = volunteers[:8]

    public = {
        "generated_at": NOW.isoformat(timespec="seconds"),
        "contests": contests,
        "volunteers": volunteers,
    }
    signature = json.dumps({"contests": contests, "volunteers": volunteers}, ensure_ascii=False, sort_keys=True)
    changed = signature != previous.get("signature", "")
    js = "/* 自动生成：班级竞赛与志愿者机会雷达。 */\nwindow.__RADAR = " + json.dumps(public, ensure_ascii=False, indent=1) + ";\n"
    OUT_FILE.write_text(js, encoding="utf-8")
    state = {"updated_at": public["generated_at"], "signature": signature, "items": audit_items}
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    AUDIT_FILE.write_text(json.dumps({"public": public, "internal_items": list(audit_items.values()), "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("读取通知", len(audit_items), "条；公开竞赛", len(contests), "条；志愿者", len(volunteers), "条")
    print("分类", {key: sum(1 for x in contests if x["category"] == key) for key in rank})
    print("CONTENT_CHANGED", str(changed))
    if errors:
        print("部分页面失败", len(errors), "条；已成功页面正常更新")
    print("写入", OUT_FILE)


if __name__ == "__main__":
    main()
