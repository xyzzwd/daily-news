import urllib.request, urllib.error, time, json, sys, re
from concurrent.futures import ThreadPoolExecutor

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'

TARGETS = [
    # layer, name, url
    ('official', '中国政府网', 'https://www.gov.cn/'),
    ('official', '中国政府网-最新政策', 'https://www.gov.cn/zhengce/zuixin/'),
    ('official', '新华网-时政', 'http://www.news.cn/politics/'),
    ('official', '统计局-最新发布', 'https://www.stats.gov.cn/sj/zxfb/'),
    ('official', '人民银行', 'https://www.pbc.gov.cn/'),
    ('official', '外交部', 'https://www.mfa.gov.cn/'),
    ('official', '商务部', 'https://www.mofcom.gov.cn/'),
    ('official', '海关总署', 'https://www.customs.gov.cn/'),
    ('official', '发改委', 'https://www.ndrc.gov.cn/'),
    ('official', '证监会', 'https://www.csrc.gov.cn/'),
    ('intl', 'Reuters', 'https://www.reuters.com/'),
    ('intl', 'AP', 'https://apnews.com/'),
    ('intl', 'FT', 'https://www.ft.com/'),
    ('intl', 'WSJ', 'https://www.wsj.com/'),
    ('intl', 'Bloomberg', 'https://www.bloomberg.com/'),
    ('intl', 'BBC-world-rss', 'https://feeds.bbci.co.uk/news/world/rss.xml'),
    ('intl', 'Guardian-world-rss', 'https://www.theguardian.com/world/rss'),
    ('intl', 'Nikkei', 'https://www.nikkei.com/'),
    ('intl', 'NAR-rss', 'https://asia.nikkei.com/rss/feed/nar'),
    ('intl', 'WSJ-rss', 'https://feeds.a.dj.com/rss/RSSWorldNews.xml'),
    ('intl', 'FT-rss', 'https://www.ft.com/rss/home'),
    ('regional', 'SCMP', 'https://www.scmp.com/'),
    ('regional', 'SCMP-rss', 'https://www.scmp.com/rss/91/feed'),
    ('regional', '中新网', 'https://www.chinanews.com.cn/'),
    ('regional', '中新网-rss', 'https://www.chinanews.com.cn/rss/scroll-news.xml'),
    ('regional', '澎湃', 'https://www.thepaper.cn/'),
    ('regional', '财联社', 'https://www.cls.cn/'),
    ('regional', '财新', 'https://www.caixin.com/'),
    ('regional', '第一财经', 'https://www.yicai.com/'),
    ('regional', '36氪', 'https://www.36kr.com/'),
    ('regional', '界面', 'https://www.jiemian.com/'),
    ('agg', 'GoogleNews-rss', 'https://news.google.com/rss/search?q=china&hl=zh-CN&gl=CN&ceid=CN:zh-Hans'),
    ('agg', 'BingNews-rss', 'https://www.bing.com/news/search?q=%E5%AF%B9%E5%8D%8E&format=rss'),
    ('agg', 'RSSHub-public', 'https://rsshub.app/reuters/world'),
]

def probe(item):
    layer, name, url = item
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Encoding': 'identity'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read(400_000)
            ms = int((time.time() - t0) * 1000)
            ct = r.headers.get('content-type', '')
            head = raw[:3000].decode('utf-8', 'ignore')
            kind = 'rss' if re.search(r'<(rss|feed|rdf:RDF)', head, re.I) else 'html'
            return {'layer': layer, 'name': name, 'url': url, 'status': r.status, 'ms': ms,
                    'ctype': ct, 'bytes': len(raw), 'kind': kind}
    except urllib.error.HTTPError as e:
        return {'layer': layer, 'name': name, 'url': url, 'status': e.code, 'ms': int((time.time()-t0)*1000),
                'ctype': '', 'bytes': 0, 'kind': 'http-error'}
    except Exception as e:
        return {'layer': layer, 'name': name, 'url': url, 'status': 0, 'ms': int((time.time()-t0)*1000),
                'ctype': '', 'bytes': 0, 'kind': type(e).__name__ + ':' + str(e)[:60]}

with ThreadPoolExecutor(max_workers=10) as ex:
    rows = list(ex.map(probe, TARGETS))
for r in rows:
    print(f"{r['layer']:8} {r['status']:3} {r['ms']:6}ms {r['bytes']:7} {r['kind']:14} {r['name']:22} {r['ctype'][:40]}")
json.dump(rows, open(r'D:\dsh\daily-news\collector\_probe.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
