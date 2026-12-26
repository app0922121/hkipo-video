#!/usr/bin/env python3
"""本周动态：从官方公开页面列出最近 N 天的标题和链接。只列清单，不下判断。
用法：python3 weekly.py [天数，默认 10]。退出码：0 都取到；1 有来源取不到；2 参数写错
只读公开网页，不登录、不提交任何用户信息。某个来源打不开会明说，不当作「没有新消息」。"""
import argparse, datetime as dt, html, json, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

TODAY = dt.date.today()
SINCE = TODAY - dt.timedelta(days=10)
UA = {"User-Agent": "Mozilla/5.0"}


def get(url, data=None):
    h = dict(UA)
    if data is not None:
        data = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=40) as r:
        return r.read().decode("utf-8", "ignore")


class Short(Exception):
    """列表页没列到起始日：已拿到的照列，另说一句没取全"""


def check(days):
    """按日期过滤之前先看解析到几条：一条都没有是页面改版或被拦，不是没有新消息"""
    if not days:
        raise ValueError("页面里一条都没认出来，可能改版或被拦")
    if min(days) > SINCE:
        raise Short(f"这个页面最早只列到 {min(days)}，更早的没看到")


def links(page):
    for href, x in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        yield href, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def hkex(path):
    seen, days = set(), []
    for href, t in links(get(f"https://www.hkex.com.hk/News/{path}?sc_lang=en")):
        m = re.search(r"/20\d\d/(\d{2})(\d{2})(\d{2})\d*news", href)
        if not m or href in seen or len(t) < 12:
            continue
        seen.add(href)
        d = dt.date(2000 + int(m[1]), int(m[2]), int(m[3]))
        days.append(d)
        if SINCE <= d <= TODAY:
            yield d, t, "https://www.hkex.com.hk" + href if href.startswith("/") else href
    check(days)


def sfc():
    got = 0
    for year in range(TODAY.year, SINCE.year - 1, -1):  # 接口按年查，跨年两年都要
        for page in range(10):
            items = json.loads(get("https://apps.sfc.hk/edistributionWeb/api/news/search",
                                   {"lang": "EN", "category": "all", "year": year, "pageNo": page, "pageSize": 40}))["items"]
            got += len(items)
            days = [dt.date.fromisoformat(i["issueDate"][:10]) for i in items]
            for d, i in zip(days, items):
                if SINCE <= d <= TODAY:
                    yield d, i["title"], ("https://apps.sfc.hk/edistributionWeb/gateway/EN/news-and-announcements/news/doc?refNo="
                                          + i["newsRefNo"])
            if len(items) < 40 or min(days) < SINCE:
                break
        else:
            raise Short("条数太多，只翻了 10 页")
    if not got:
        raise ValueError("接口一条都没返回")


def csrc():
    base, days = "https://www.csrc.gov.cn", []
    for href, t in links(get(base + "/csrc/c100098/common_list.shtml")):
        ds = re.findall(r"(20\d\d)年(\d+)月(\d+)日", t)
        if "补充材料要求" in t and ds:
            d = dt.date(*map(int, ds[-1]))
            days.append(d)
            if SINCE <= d <= TODAY:
                yield d, t, base + href
    check(days)


SRC = [("港交所 监管公告（规则、咨询、纪律）", lambda: hkex("Regulatory-Announcements")),
       ("港交所 市场通讯（每月上市数据在这里）", lambda: hkex("Market-Communications")),
       ("港交所 新闻稿", lambda: hkex("News-Release")),
       ("香港证监会 新闻稿", sfc),
       ("中国证监会 境外上市备案补充材料要求", csrc)]


def run(f):
    """返回（条目, 取不到的原因, 没取全的说明）"""
    rows, err, short = [], None, None
    try:
        for r in f():
            rows.append(r)
    except Short as e:
        short = str(e)
    except Exception as e:  # 页面改版或打不开时明说
        err = f"{type(e).__name__}: {e}"
    return sorted(rows, key=lambda r: r[0], reverse=True), err, short


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("days", nargs="?", type=int, default=10)
    n = ap.parse_args().days
    if not 1 <= n <= 366:
        ap.error("天数写 1 到 366")
    SINCE = TODAY - dt.timedelta(days=n)
    print(f"{SINCE} 至 {TODAY}（来源页面的标题，未读正文）")
    with ThreadPoolExecutor(len(SRC)) as ex:
        res = list(ex.map(lambda s: run(s[1]), SRC))
    for (name, _), (rows, err, short) in zip(SRC, res):
        print(f"\n## {name}")
        for d, x, u in rows:
            print(f"- {d}｜{x}｜{u}")
        if err:
            print(f"- 取不到（{err}）。请人工打开该网站看，别当作没有消息")
        elif not rows:
            print("- 这段时间没有列出新条目")
        if short:
            print(f"- 没取全：{short}，要补就人工打开该网站")
    print("\n## 新递表的招股书（自己打开看，这里不统计数量）\n- https://www1.hkexnews.hk/app/appindex.html")
    sys.exit(1 if any(e for _, e, _ in res) else 0)
