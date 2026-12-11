#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
每日要闻·渠道抓取器 v2（fetch.py）

从 sources.json 配置的渠道并发抓取标题，按时间窗口过滤、去重、关键词初筛打分，输出：
  data/YYYY-MM-DD/items-HHMM.json   原始条目（供分析环节读取）
  candidates/YYYY-MM-DD-HH.md       人工/LLM 可读候选池
  errors/YYYY-MM-DD.log             失败源记录
  logs/fetch-YYYY-MM-DD.log         运行日志

时间取值优先级：RSS pubDate > URL 日期 > 列表页邻接日期 > 详情页发布时间（二次抓取兜底）。
取不到时间的条目标为「时间待确认」，不计入窗口统计，但高分的仍进候选池。

用法：
  python fetch.py                # 24 小时窗口
  python fetch.py --hours 72     # 补报窗口
  python fetch.py --hours 24 --top 80 --resolve 60
"""
import argparse
import difflib
import json
import re
import socket
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

try:
    from lxml import html as lxml_html
except Exception:  # pragma: no cover
    lxml_html = None

CST = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASE = Path(__file__).resolve().parent.parent
CFG = Path(__file__).resolve().parent / "sources.json"

NAV_WORDS = {
    "首页", "更多", "登录", "注册", "关于我们", "联系我们", "网站地图", "English", "无障碍",
    "下载", "APP", "扫一扫", "返回", "上一页", "下一页", "尾页", "热点", "专题", "图片",
    "视频", "直播", "帮助", "版权声明", "隐私政策", "广告服务", "举报", "客户端", "小程序",
    "微博", "微信", "邮箱", "RSS订阅", "部门网站", "网站导航", "地方网站", "友情链接",
    "网站声明", "数据开放", "政务公开", "政务服务", "互动交流", "走进中国",
}
BAD_SUFFIX = (".jpg", ".jpeg", ".png", ".gif", ".pdf", ".mp4", ".zip", ".rar", ".apk")
BAD_URL_HINTS = ("/download/", "/app/", "app.www.gov.cn", "/list.shtml", "/node_")

CATEGORIES = {
    "trade": ["关税", "贸易战", "301", "反倾销", "反补贴", "出口管制", "贸易壁垒", "配额",
              "双反", "贸易摩擦", "WTO", "贸易协议", "最惠国", "转口"],
    "semiconductor": ["芯片", "半导体", "光刻", "台积电", "英伟达", "晶圆", "集成电路",
                      "算力", "GPU", "EDA", "存储器", "先进制程"],
    "geopolitics": ["台海", "台湾", "对台", "军售", "台独", "南海", "军演", "两岸", "驻台",
                    "国防部", "东部战区"],
    "finance": ["美联储", "加息", "降息", "利率", "汇率", "人民币", "美股", "A股", "港股",
                "债市", "资本市场", "央行", "社融", "信贷", "国债", "LPR", "美元指数"],
    "policy": ["政治局", "中央经济工作会议", "国务院", "发改委", "财政部", "降准", "稳增长",
               "扩内需", "十五五", "两会", "深化改革", "高质量发展"],
    "energy_minerals": ["稀土", "矿产", "锂", "石油", "原油", "天然气", "光伏", "储能",
                        "电网", "动力煤", "铀", "铜", "镍", "钴"],
    "macro": ["CPI", "PPI", "GDP", "PMI", "进出口", "外贸", "社零", "固定资产投资",
              "失业率", "赤字率", "通胀", "通缩", "顺差"],
    "us_politics": ["白宫", "特朗普", "国会", "参议院", "众议院", "制裁", "实体清单",
                    "关税豁免", "中期选举", "财政部长"],
    "security": ["国家安全", "反间谍", "数据安全", "网络攻击", "军事", "国防", "情报"],
}
CHINA_HINTS = ["中国", "中方", "北京", "对华", "两岸", "台海", "大陆", "中共", "解放军",
               "习近平", "全国人大", "国务院", "人民币", "海关总署"]
LAYER_BONUS = {"official": 0.5, "intl": 0.4, "regional": 0.3, "agg": 0.1}


def log(line, path=None):
    stamp = datetime.now(CST).strftime("%H:%M:%S")
    text = f"[{stamp}] {line}"
    print(text)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def now_cst():
    return datetime.now(CST)


def fetch(url, timeout=15):
    req = Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
        "Connection": "close",
    })
    with urlopen(req, timeout=timeout) as r:
        raw = r.read()
        charset = r.headers.get_content_charset()
    return raw, charset


def decode(raw, charset):
    if charset:
        try:
            return raw.decode(charset, "replace")
        except LookupError:
            pass
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:2048], re.I)
    if m:
        try:
            return raw.decode(m.group(1).decode("ascii", "ignore"), "replace")
        except LookupError:
            pass
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def clean_text(s):
    s = re.sub(r"\s+", " ", (s or "").replace("\u3000", " ")).strip()
    s = re.sub(r"^\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}\s*", "", s)
    s = re.sub(r"\s+\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}$", "", s)
    return s.strip()


DATE_URL_PATTERNS = [
    re.compile(r"/(20\d{2})/(\d{2})-(\d{2})/"),                # 中新网 /2026/12-10/
    re.compile(r"/(20\d{2})(\d{2})/t(20\d{2})(\d{2})(\d{2})_"),  # 政府站 /202612/t20261209_
    re.compile(r"/(20\d{2})(\d{2})(\d{2})/"),                   # /20261209/
    re.compile(r"/(20\d{2})-(\d{2})-(\d{2})/"),                 # /2026-12-09/
    re.compile(r"story(20\d{2})(\d{2})(\d{2})-"),               # 联合早报 story20261210-
]


def date_from_url(url):
    for pat in DATE_URL_PATTERNS:
        m = pat.search(url)
        if not m:
            continue
        g = m.groups()
        if len(g) == 3:
            y, mo, d = g
        else:
            y, mo, d = g[2], g[3], g[4]
        try:
            return datetime(int(y), int(mo), int(d), 0, 0, tzinfo=CST)
        except ValueError:
            return None
    return None


def date_from_text(txt, ref=None):
    """从一段文本里找日期，支持 2026-12-09 / 2026年12月9日 / 2026.12.09 / 12月9日。"""
    if not txt:
        return None
    ref = ref or now_cst()
    m = re.search(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})", txt)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=CST)
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", txt)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        y = ref.year
        if mo > ref.month + 1:  # 跨年：12 月看到 1 月的稿
            y -= 1
        try:
            return datetime(y, mo, d, tzinfo=CST)
        except ValueError:
            return None
    return None


PAGE_DATE_PATTERNS = [
    re.compile(r'(?:article:published_time|article:modified_time|pubdate|publishdate|PubDate)["\']?\s*'
               r'content=["\']([^"\']+)'),
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"'),
    re.compile(r'发布时间[：:]\s*([0-9]{4}[-/年][0-9]{1,2}[-/月][0-9]{1,2}[^<]{0,10})'),
    re.compile(r'(?:time|date)["\']?\s*[>：:]\s*(20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}[^<]{0,10})'),
]


def page_published(text):
    for pat in PAGE_DATE_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        raw = m.group(1).strip()
        iso = raw.replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
        iso = re.sub(r"[^\d\-:\sT\.]", " ", iso).strip()
        m2 = re.match(r"(20\d{2})-(\d{1,2})-(\d{1,2})", iso)
        if not m2:
            continue
        try:
            d = datetime(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)), tzinfo=CST)
        except ValueError:
            continue
        tm = re.search(r"(\d{1,2}):(\d{2})", iso)
        if tm:
            d = d.replace(hour=int(tm.group(1)), minute=int(tm.group(2)))
        return d
    return None


def parse_rss(text, src):
    items = []
    try:
        root = ET.fromstring(text.encode("utf-8", "replace"))
    except ET.ParseError:
        return items
    ns = {"a": "http://www.w3.org/2005/Atom"}
    nodes = root.findall(".//item")
    atom = False
    if not nodes:
        nodes = root.findall(".//a:entry", ns)
        atom = True
    for node in nodes:
        if atom:
            title = node.findtext("a:title", "", ns)
            link = ""
            le = node.find("a:link", ns)
            if le is not None:
                link = le.get("href", "")
            pub = node.findtext("a:updated", "", ns) or node.findtext("a:published", "", ns)
            pub_dt = None
            if pub:
                try:
                    pub_dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
                except ValueError:
                    pub_dt = None
        else:
            title = node.findtext("title", "")
            link = node.findtext("link", "")
            if not link:
                guid = node.findtext("guid", "")
                link = guid if guid.startswith("http") else ""
            pub = node.findtext("pubDate", "")
            pub_dt = None
            if pub:
                try:
                    pub_dt = parsedate_to_datetime(pub.strip())
                except (TypeError, ValueError):
                    pub_dt = None
        title = clean_text(title)
        link = (link or "").strip()
        if not title or not link.startswith("http"):
            continue
        if pub_dt is not None:
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            pub_dt = pub_dt.astimezone(CST)
        items.append({"title": title, "url": link, "published": pub_dt, "source": src["name"],
                      "layer": src["layer"], "time_src": "rss" if pub_dt else ""})
    return items


def nearby_date(anchor):
    node = anchor.getparent()
    for _ in range(3):
        if node is None:
            return None
        try:
            txt = node.text_content() or ""
        except Exception:
            txt = ""
        if len(txt) < 500:
            d = date_from_text(txt)
            if d:
                return d
        node = node.getparent()
    return None


def parse_html(text, src):
    if lxml_html is None:
        return []
    try:
        doc = lxml_html.fromstring(text)
    except Exception:
        return []
    base_host = urlparse(src["url"]).hostname or ""
    root_domain = base_host.split(".", 1)[-1] if base_host.count(".") >= 1 else base_host
    items, seen = [], set()
    for a in doc.iter("a"):
        title = clean_text(a.text_content())
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue
        if len(title) < 6 or len(title) > 100:
            continue
        if title in NAV_WORDS or any(w in title for w in NAV_WORDS if len(w) >= 4):
            continue
        if any(w in title for w in ("客户端", "小程序", "扫一扫", "下载")):
            continue
        if href.lower().endswith(BAD_SUFFIX) or any(h in href for h in BAD_URL_HINTS):
            continue
        url = urljoin(src["url"], href)
        host = urlparse(url).hostname or ""
        if not host or not (host == base_host or host.endswith("." + root_domain)):
            continue
        path = urlparse(url).path
        if path in ("", "/") or path.count("/") <= 1:
            continue
        if path.count("/") <= 2 and re.search(r"/index\.(?:html?|shtml|php)$", path):
            continue
        if not re.search(r"(20\d{2})|content_|/news/|/article/|/detail|\.htm|\.shtml", url):
            continue
        if len(re.findall(r"[\u4e00-\u9fff]", title)) < 5 and src["layer"] != "intl":
            continue
        key = re.sub(r"[^\w\u4e00-\u9fff]", "", title)[:30]
        if key in seen:
            continue
        seen.add(key)
        d = date_from_url(url)
        time_src = "url" if d else ""
        if d is None:
            d = nearby_date(a)
            time_src = "list" if d else ""
        items.append({"title": title, "url": url, "published": d, "source": src["name"],
                      "layer": src["layer"], "time_src": time_src})
    return items


def grab(src):
    last_err = ""
    for attempt in range(1, 4):
        try:
            raw, charset = fetch(src["url"])
            text = decode(raw, charset)
            head = text[:3000].lower()
            if src["type"] == "rss" or "<rss" in head or "<feed" in head:
                items = parse_rss(text, src)
                if not items:
                    items = parse_html(text, src)
            else:
                items = parse_html(text, src)
            return {"src": src, "ok": True, "items": items, "attempts": attempt,
                    "err": "", "bytes": len(raw)}
        except HTTPError as e:
            last_err = f"HTTP {e.code}"
        except URLError as e:
            last_err = f"URLError {e.reason}"
        except (socket.timeout, TimeoutError):
            last_err = "timeout"
        except Exception as e:  # noqa
            last_err = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(1.5)
    return {"src": src, "ok": False, "items": [], "attempts": 3, "err": last_err, "bytes": 0}


def resolve_page(it):
    try:
        raw, charset = fetch(it["url"], timeout=10)
        d = page_published(decode(raw, charset))
        if d:
            it["published"] = d
            it["time_src"] = "page"
    except Exception:
        pass
    return it


def score_item(it):
    title = it["title"]
    cats = sum(1 for kws in CATEGORIES.values() if any(k in title for k in kws))
    china = 1 if any(k in title for k in CHINA_HINTS) else 0
    it["cats"] = cats
    it["china"] = china
    it["score"] = round(min(5.0, 0.6 * cats + 1.2 * china + LAYER_BONUS.get(it["layer"], 0.1)), 2)
    return it


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--resolve", type=int, default=60, help="详情页二次取时间的上限")
    ap.add_argument("--config", default=str(CFG))
    args = ap.parse_args()

    started = now_cst()
    day, hhmm = started.strftime("%Y-%m-%d"), started.strftime("%H%M")
    data_dir = BASE / "data" / day
    cand_dir, err_dir, log_dir = BASE / "candidates", BASE / "errors", BASE / "logs"
    for d in (data_dir, cand_dir, err_dir, log_dir):
        d.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"fetch-{day}.log"
    err_path = err_dir / f"{day}.log"
    log(f"启动 窗口={args.hours}h 时间={started.strftime('%Y-%m-%d %H:%M')} CST", log_path)

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    sources = [s for s in cfg["sources"] if s.get("enabled", True)]
    log(f"渠道 {len(sources)} 个（禁用 {len(cfg['sources']) - len(sources)}）", log_path)

    results = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(grab, s): s for s in sources}
        for fut in as_completed(futs):
            results.append(fut.result())

    win_start = started - timedelta(hours=args.hours)
    kept, run_log = [], []
    n_unknown = 0
    for res in results:
        src = res["src"]
        n_win = 0
        for it in res["items"]:
            it = score_item(it)
            if it["published"] is not None and it["published"] < win_start:
                continue
            if it["published"] is None:
                if it["score"] < (1.5 if it["layer"] == "official" else 2.0):
                    continue
                n_unknown += 1
            n_win += 1
            kept.append(it)
        run_log.append({"source": src["name"], "layer": src["layer"],
                        "status": "OK" if res["ok"] else "FAIL", "items": len(res["items"]),
                        "in_window": n_win, "attempts": res["attempts"], "error": res["err"],
                        "bytes": res["bytes"], "url": src["url"]})
        if not res["ok"]:
            with open(err_path, "a", encoding="utf-8") as f:
                f.write(f"{started.strftime('%Y-%m-%d %H:%M')}\t{src['name']}\t{res['err']}\t{src['url']}\n")
        log(f"{'OK' if res['ok'] else 'FAIL':4} {src['name']:20} 条目={len(res['items']):3} "
            f"窗口内={n_win:3} {res['err']}", log_path)

    # 详情页兜底：对高分但时间未知的条目二次取时间
    pending = [it for it in kept if it["published"] is None][:args.resolve]
    if pending:
        log(f"详情页补时间 {len(pending)} 条", log_path)
        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(resolve_page, pending))

    # 清理异常时间：晚于当前时间 1 天以上的视为列表页误提取
    horizon = started + timedelta(days=1)
    bad_time = 0
    for it in kept:
        if it["published"] and it["published"] > horizon:
            it["published"] = None
            it["time_src"] = ""
            bad_time += 1
    if bad_time:
        log(f"剔除异常时间 {bad_time} 条", log_path)

    kept.sort(key=lambda x: (-x["score"], -(x["published"].timestamp() if x["published"] else 0)))
    uniq, seen = [], set()
    for it in kept:
        key = re.sub(r"[^\w\u4e00-\u9fff]", "", it["title"])[:24]
        if key in seen:
            continue
        if any(difflib.SequenceMatcher(None, it["title"], u["title"]).ratio() > 0.88
               for u in uniq[-400:]):
            continue
        seen.add(key)
        uniq.append(it)

    in_win = [i for i in uniq if i["published"] and i["published"] >= win_start]
    unknown = [i for i in uniq if not i["published"]]
    top = in_win[:args.top]
    payload = {
        "generated_at": started.isoformat(), "window_hours": args.hours,
        "window_start": win_start.isoformat(), "window_end": started.isoformat(),
        "sources_configured": len(sources),
        "sources_ok": sum(1 for r in run_log if r["status"] == "OK"),
        "raw_items": sum(r["items"] for r in run_log),
        "in_window": len(in_win), "time_unknown": len(unknown), "unique": len(uniq),
        "items": [{"title": it["title"], "url": it["url"],
                   "published": it["published"].isoformat() if it["published"] else "",
                   "time_src": it["time_src"], "source": it["source"], "layer": it["layer"],
                   "score": it["score"], "cats": it["cats"], "china": it["china"]} for it in top],
        "sources": run_log,
    }
    json_path = data_dir / f"items-{hhmm}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    def fmt(it):
        t = it["published"].strftime("%m-%d %H:%M") if it["published"] else "待确认"
        title = it["title"]
        if len(title) > 80:
            title = title[:80] + "…"
        title = title.replace("|", "｜").replace("\n", " ")
        return (f"| {it['score']:.2f} | {t} | {it['layer']} | [{title}]({it['url']}) | "
                f"{it['source']} |")

    high = [i for i in in_win if i["score"] >= 1.5]
    mid = [i for i in in_win if 1.0 <= i["score"] < 1.5][:20]
    unk_high = [i for i in unknown if i["score"] >= 1.5][:20]
    lines = [
        f"# 渠道候选池 {day} {hhmm[:2]}:{hhmm[2:]}（窗口 {args.hours}h）", "",
        f"- 生成：{started.strftime('%Y-%m-%d %H:%M')} CST；窗口起点 {win_start.strftime('%m-%d %H:%M')}",
        f"- 渠道：{len(sources)} 个，成功 {payload['sources_ok']} 个；原始 {payload['raw_items']} 条，"
        f"窗口内 {len(in_win)} 条，时间待确认 {len(unknown)} 条，去重后 {len(uniq)} 条",
        "- 打分：关键词类别命中×0.6 + 对华命中×1.2 + 来源层加分（官方 .5 / 国际 .4 / 区域 .3 / 聚合 .1）",
        "- 说明：时间待确认的条目无法判定是否在窗口内，单独列出，未计入窗口统计", "",
        f"## A. 窗口内高相关（score ≥ 1.5，共 {len(high)} 条）", "",
        "| 分 | 时间 | 层 | 标题 | 来源 |", "|---|---|---|---|---|",
    ]
    lines += [fmt(i) for i in high]
    lines += ["", f"## B. 时间待确认的高相关（最多 20 条）", "",
              "| 分 | 时间 | 层 | 标题 | 来源 |", "|---|---|---|---|---|"]
    lines += [fmt(i) for i in unk_high]
    lines += ["", f"## C. 窗口内其他显著条目（1.0 ≤ score < 1.5，取前 {len(mid)} 条）", "",
              "| 分 | 时间 | 层 | 标题 | 来源 |", "|---|---|---|---|---|"]
    lines += [fmt(i) for i in mid]
    lines += ["", "## D. 渠道状态", "", "| 渠道 | 层 | 状态 | 条目 | 窗口内 | 尝试 | 备注 |",
              "|---|---|---|---|---|---|---|"]
    for r in sorted(run_log, key=lambda x: (x["status"] != "OK", x["layer"])):
        note = r["error"] if r["error"] else f"{r['bytes'] // 1024}KB"
        lines.append(f"| {r['source']} | {r['layer']} | {r['status']} | {r['items']} | "
                     f"{r['in_window']} | {r['attempts']} | {note} |")
    md_path = cand_dir / f"{day}-{hhmm[:2]}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"完成：窗口内 {len(in_win)} 条（高相关 {len(high)}）→ {md_path.name}", log_path)
    print(f"\n输出:\n  {json_path}\n  {md_path}")


if __name__ == "__main__":
    main()
