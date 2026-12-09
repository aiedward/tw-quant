"""新聞抓取 → 個股比對 → 情緒評分 → 目標價抽取 → 消息面分數。"""
from __future__ import annotations

import datetime as dt
import email.utils
import logging
import math
import re
import statistics
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass

import pandas as pd

from .config import HEADERS, HTTP_TIMEOUT
from .lexicon import sentiment as lexicon_sentiment

log = logging.getLogger("news")

DAYS = 7            # 消息面分數使用最近幾天
TARGET_DAYS = 30    # 目標價最長回溯天數
HALF_LIFE = 3.0     # 情緒權重半衰期(天)
PRIOR = 2.0         # 向中性收縮:等同加入 2 則中性新聞
PER_STOCK_TOP = 120  # 每檔個別搜尋 Google News 的檔數(成交值前 N)

FEEDS = [  # 網址可能改版,抓不到會在 log 看到該來源 0 則
    ("Google新聞-台股", "https://news.google.com/rss/search?q=" + urllib.parse.quote("台股 when:2d") + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ("Google新聞-法人", "https://news.google.com/rss/search?q=" + urllib.parse.quote("外資 目標價 when:3d") + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ("Yahoo股市", "https://tw.stock.yahoo.com/rss?category=tw-market"),
    ("自由財經", "https://news.ltn.com.tw/rss/business.xml"),
    ("經濟日報", "https://money.udn.com/rssfeed/news/1001/5591/12017?ch=money"),
    ("鉅亨網", "https://news.cnyes.com/rss/news/cat/tw_stock"),
]

AMBIGUOUS = {"台灣", "中華", "亞洲", "國際", "世界", "環球", "東洋", "大眾", "中興"}
CONTEXT = re.compile(r"股|外資|投信|自營|法人|營收|財報|財測|獲利|虧損|營運|毛利|目標價|漲|跌|買超|賣超|台股|EPS|配息|殖利率|概念|掛牌|法說|評等|庫藏|接單|訂單|出貨|產能|供應鏈|增資|減資|上修|下修|調升|調降|看好|看壞")
MARKET_KW = re.compile(r"台股|加權|大盤|櫃買|外資|三大法人|台積電ADR|費半|美股")


@dataclass
class Article:
    title: str
    source: str
    published: dt.datetime  # UTC aware
    link: str = ""


# ───────────────────────── RSS 解析/抓取 ─────────────────────────
def _parse_date(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def split_source(title: str) -> tuple[str, str | None]:
    """Google News 標題格式為「標題 - 媒體」。"""
    if " - " in title:
        head, tail = title.rsplit(" - ", 1)
        if 0 < len(tail) <= 20:
            return head.strip(), tail.strip()
    return title.strip(), None


def parse_rss(text: str, default_source: str = "") -> list[Article]:
    try:
        root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except ET.ParseError as e:
        log.warning("RSS parse error (%s): %s", default_source, e)
        return []
    out = []
    for it in root.iter("item"):
        title, src = split_source(it.findtext("title") or "")
        d = _parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        if title and d:
            out.append(Article(title, (it.findtext("source") or src or default_source).strip(), d, (it.findtext("link") or "").strip()))
    ns = "{http://www.w3.org/2005/Atom}"
    for it in root.iter(ns + "entry"):
        title, src = split_source(it.findtext(ns + "title") or "")
        d = _parse_date(it.findtext(ns + "updated") or it.findtext(ns + "published"))
        link = it.find(ns + "link")
        if title and d:
            out.append(Article(title, src or default_source, d, (link.get("href") if link is not None else "") or ""))
    return out


def _fetch(url: str) -> str | None:
    import requests
    for i in range(2):
        try:
            r = requests.get(url, headers=HEADERS, timeout=HTTP_TIMEOUT)
            r.raise_for_status()
            return r.text
        except Exception as e:  # noqa: BLE001
            log.warning("GET %s failed: %s", url, e)
            time.sleep(1.5)
    return None


def fetch_articles(universe: pd.DataFrame, per_stock_top: int = PER_STOCK_TOP) -> list[Article]:
    arts: list[Article] = []
    for name, url in FEEDS:
        txt = _fetch(url)
        got = parse_rss(txt, name) if txt else []
        log.info("feed %-14s %3d 則", name, len(got))
        arts += got
    if per_stock_top and {"volume", "close"} <= set(universe.columns):
        top = universe.assign(v=universe["close"] * universe["volume"]).nlargest(per_stock_top, "v")
        n = 0
        for r in top.itertuples():
            q = urllib.parse.quote(f"{r.name} 股 when:7d")
            txt = _fetch(f"https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant")
            if txt:
                got = parse_rss(txt, "Google新聞")
                n += len(got)
                arts += got
            time.sleep(0.4)
        log.info("per-stock Google 新聞 %d 檔 → %d 則", len(top), n)
    return arts


# ───────────────────────── 個股比對 ─────────────────────────
def build_index(universe: pd.DataFrame) -> dict:
    names: dict[str, str | None] = {}
    for r in universe.itertuples():
        if len(r.name) < 2 or r.name in AMBIGUOUS:
            continue
        names[r.name] = None if r.name in names else r.code      # 重名者不比對
    return dict(names={k: v for k, v in names.items() if v}, codes=set(universe["code"]))


_CODE = r"(00\d{2,4}[A-Z]?|\d{4})"   # ETF(00xxx、006208、00679B)與一般 4 碼股票
_CODE_RX = re.compile(r"[（(【\[]\s*" + _CODE + r"\s*[）)】\]]|(?<!\d)" + _CODE + r"(?:\.TWO?|-TW)")


def match_stocks(title: str, idx: dict) -> set[str]:
    out = {c for m in _CODE_RX.finditer(title) for c in m.groups() if c and c in idx["codes"]}
    text, ctx = title, bool(CONTEXT.search(title))
    for name in sorted(idx["names"], key=len, reverse=True):
        if name in text and (len(name) >= 3 or ctx):
            out.add(idx["names"][name])
            text = text.replace(name, "　" * len(name))   # 避免子字串重複比對(中鋼 vs 中鋼構)
    return out


# ───────────────────────── 目標價抽取 ─────────────────────────
_NUM = r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?"


def extract_target(title: str) -> float | None:
    """從標題抽出「目標價」數字;「由 900 元調升至 1000 元」取終點。無法確定回 None。"""
    i = title.find("目標價")
    if i < 0:
        return None
    win = title[i: i + 28]
    ends = re.findall(r"(?:至|上看|看到|看|為|達|喊)\s*" + _NUM + r"\s*(元|美元)?", win)
    cands = ends or re.findall(_NUM + r"()\s*(元|美元)?", win)
    if not cands:
        return None
    m = cands[-1]
    if m[-1] == "美元":   # 外幣報價(ADR/美元)不與台股股價比較
        return None
    try:
        return float((m[0] + (m[1] or "")).replace(",", ""))
    except ValueError:
        return None


# ───────────────────────── 彙整 ─────────────────────────
def _norm(t: str) -> str:
    return re.sub(r"[\s\W]+", "", t).lower()


def shrunk_score(vals: list[tuple[float, float]], prior: float = PRIOR) -> float:
    """vals=[(情緒, 權重)] → 0~100;向 50 收縮,避免少量新聞造成極端分數。"""
    sw = sum(w for _, w in vals)
    return 50 + 50 * sum(s * w for s, w in vals) / (sw + prior)


def aggregate(articles: list[Article], universe: pd.DataFrame, now: dt.datetime | None = None,
              scorer=lexicon_sentiment, items_per_stock: int = 6) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    idx = build_index(universe)
    close = dict(zip(universe["code"], universe["close"]))
    seen, by, market, ntot = set(), defaultdict(list), [], 0
    for a in sorted(articles, key=lambda x: x.published, reverse=True):
        key = _norm(a.title)
        age = (now - a.published).total_seconds() / 86400
        if key in seen or age > TARGET_DAYS or age < -1:
            continue
        seen.add(key)
        ntot += 1
        codes = match_stocks(a.title, idx)
        s, w = scorer(a.title), 0.5 ** (max(age, 0) / HALF_LIFE)
        rec = dict(t=a.published.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), title=a.title, src=a.source, s=s, w=w, link=a.link, age=age)
        if codes:
            tp = extract_target(a.title) if len(codes) == 1 else None
            for c in codes:
                by[c].append(dict(rec, tp=tp))
        elif MARKET_KW.search(a.title) and age <= DAYS:
            market.append(rec)

    stocks = {}
    for c, rows in by.items():
        recent = [r for r in rows if r["age"] <= DAYS]
        tps = [r["tp"] for r in rows if r["tp"] and 0.3 * close.get(c, 0) <= r["tp"] <= 3 * close.get(c, 0)]
        if not recent and not tps:
            continue
        entry = dict(n=len(recent))
        if recent:
            entry.update(score=round(shrunk_score([(r["s"], r["w"]) for r in recent]), 1),
                         mean=round(statistics.fmean(r["s"] for r in recent), 3))
        if tps:
            entry.update(tp=round(statistics.median(tps), 2), tp_n=len(tps))
        entry["items"] = [dict(t=r["t"], title=r["title"], src=r["src"], s=r["s"], link=r["link"], tp=r.get("tp"))
                          for r in rows[:items_per_stock]]
        stocks[c] = entry
    mk = None
    if market:
        mk = dict(n=len(market), score=round(shrunk_score([(r["s"], r["w"]) for r in market], 3.0), 1),
                  items=[dict(t=r["t"], title=r["title"], src=r["src"], s=r["s"], link=r["link"]) for r in market[:10]])
    return dict(meta=dict(generated=now.strftime("%Y-%m-%dT%H:%M:%SZ"), articles=ntot, matched_stocks=len(stocks),
                          days=DAYS, method="lexicon"), market=mk, stocks=stocks)


# ───────────────────────── 選配:LLM 評分 ─────────────────────────
def llm_sentiment(titles: list[str], client=None, model: str = "claude-haiku-5-5", batch: int = 40) -> list[float | None]:
    """以 Claude 對標題打分(-1~1)。需 ANTHROPIC_API_KEY;任何失敗回 None(呼叫端退回詞典)。"""
    import json
    out: list[float | None] = [None] * len(titles)
    try:
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        for i in range(0, len(titles), batch):
            chunk = titles[i: i + batch]
            prompt = ("以下是台股新聞標題。請對每則判斷對『標題主角公司股價』的短期影響,給 -1(強烈利空)到 1(強烈利多)的分數,"
                      "與股價無關或無法判斷給 0。只輸出 JSON 數字陣列,長度必須是 %d。\n" % len(chunk)
                      + "\n".join(f"{j + 1}. {t}" for j, t in enumerate(chunk)))
            msg = client.messages.create(model=model, max_tokens=1200, messages=[{"role": "user", "content": prompt}])
            text = "".join(getattr(b, "text", "") for b in msg.content)
            arr = json.loads(text[text.index("["): text.rindex("]") + 1])
            if len(arr) == len(chunk):
                out[i: i + len(chunk)] = [max(-1.0, min(1.0, float(x))) for x in arr]
    except Exception as e:  # noqa: BLE001
        log.warning("LLM sentiment failed: %s", e)
    return out


def make_llm_scorer(articles: list[Article], **kw):
    """回傳可當 aggregate(scorer=...) 用的函式:先批次打分,查不到時退回詞典。"""
    titles = sorted({a.title for a in articles})
    cache = dict(zip(titles, llm_sentiment(titles, **kw)))
    return lambda t: cache.get(t) if cache.get(t) is not None else lexicon_sentiment(t)
