import urllib.request, urllib.error, time, json, re
from concurrent.futures import ThreadPoolExecutor

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'

TARGETS = [
    ('agg', '中新网RSS目录', 'https://www.chinanews.com.cn/rss/'),
    ('regional', '中新网-RSS-china', 'https://www.chinanews.com.cn/rss/china.xml'),
    ('regional', '中新网-RSS-world', 'https://www.chinanews.com.cn/rss/world.xml'),
    ('regional', '中新网-RSS-finance', 'https://www.chinanews.com.cn/rss/finance.xml'),
    ('intl', 'WSJ-RSS-markets', 'https://feeds.a.dj.com/rss/RSSMarketsMain.xml'),
    ('intl', 'WSJ-RSS-usnews', 'https://feeds.a.dj.com/rss/RSSUSNews.xml'),
    ('intl', 'WSJ-RSS-marketpulse', 'https://feeds.a.dj.com/rss/RSSMarketPulse.xml'),
    ('intl', 'FT中文网', 'https://www.ftchinese.com/'),
    ('intl', 'FT中文网-RSS', 'https://www.ftchinese.com/rss/news'),
    ('intl', '日经中文网', 'https://cn.nikkei.com/'),
    ('intl', '联合早报', 'https://www.zaobao.com/'),
    ('intl', '联合早报-中国', 'https://www.zaobao.com/news/china'),
    ('intl', '金十数据', 'https://www.jin10.com/'),
    ('intl', '金十快讯', 'https://flash.jin10.com/'),
    ('intl', 'CNBC', 'https://www.cnbc.com/world/?region=world'),
    ('regional', '中央社', 'https://www.cna.com.tw/'),
    ('regional', '中央社-RSS', 'https://feeds.feedburner.com/rsscna/intworld'),
    ('regional', '联合报', 'https://udn.com/news/index'),
    ('regional', '中时新闻网', 'https://www.chinatimes.com/'),
    ('regional', '香港经济日报', 'https://www.hkej.com/'),
    ('regional', '证券时报', 'https://www.stcn.com/'),
    ('regional', 'cn.investing', 'https://cn.investing.com/'),
    ('regional', '华尔街见闻', 'https://wallstreetcn.com/'),
    ('agg', 'BingNews-rss-cn', 'https://cn.bing.com/news/search?q=%E5%AF%B9%E5%8D%8E&format=rss'),
    ('agg', 'BaiduNews', 'https://news.baidu.com/'),
    ('official', '海关总署(http)', 'http://www.customs.gov.cn/'),
    ('official', '外汇局', 'https://www.safe.gov.cn/'),
    ('official', '国务院政策文件库', 'https://www.gov.cn/zhengce/zhengceku/'),
    ('official', '外交部发言人', 'https://www.mfa.gov.cn/web/fyrbt_673021/'),
    ('official', '统计局-RSS', 'https://www.stats.gov.cn/rss/'),
]

def probe(item):
    layer, name, url = item
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Encoding': 'identity'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read(300_000)
            ms = int((time.time() - t0) * 1000)
            head = raw[:4000].decode('utf-8', 'ignore')
            kind = 'rss' if re.search(r'<(rss|feed|rdf:RDF)', head, re.I) else 'html'
            title = ''
            m = re.search(r'<title[^>]*>(.*?)</title>', head, re.S | re.I)
            if m:
                title = re.sub(r'\s+', ' ', m.group(1)).strip()[:50]
            return {'layer': layer, 'name': name, 'url': url, 'status': r.status, 'ms': ms,
                    'ctype': r.headers.get('content-type', ''), 'bytes': len(raw),
                    'kind': kind, 'title': title}
    except urllib.error.HTTPError as e:
        return {'layer': layer, 'name': name, 'url': url, 'status': e.code, 'ms': int((time.time()-t0)*1000),
                'ctype': '', 'bytes': 0, 'kind': 'http-error', 'title': str(e.reason)[:40]}
    except Exception as e:
        return {'layer': layer, 'name': name, 'url': url, 'status': 0, 'ms': int((time.time()-t0)*1000),
                'ctype': '', 'bytes': 0, 'kind': type(e).__name__ + ':' + str(e)[:50], 'title': ''}

with ThreadPoolExecutor(max_workers=12) as ex:
    rows = list(ex.map(probe, TARGETS))
ok = [r for r in rows if r['status'] == 200]
print(f"OK {len(ok)}/{len(rows)}")
for r in rows:
    print(f"{r['status']:3} {r['ms']:6}ms {r['bytes']:7} {r['kind']:12} {r['name']:20} {r['title']}")
json.dump(rows, open(r'D:\dsh\daily-news\collector\_probe2.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
