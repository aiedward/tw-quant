import datetime as dt

import pandas as pd

from backend.lexicon import sentiment
from backend.news import (Article, aggregate, build_index, extract_target, llm_sentiment, make_llm_scorer, match_stocks,
                          parse_rss, shrunk_score, split_source)

NOW = dt.datetime(2026, 11, 27, 6, 0, tzinfo=dt.timezone.utc)
UNI = pd.DataFrame([
    dict(code="2330", name="台積電", close=1000.0, volume=1e7), dict(code="2002", name="中鋼", close=25.0, volume=1e7),
    dict(code="2013", name="中鋼構", close=30.0, volume=1e6), dict(code="2317", name="鴻海", close=200.0, volume=1e7),
    dict(code="0050", name="元大台灣50", close=180.0, volume=1e6), dict(code="2026", name="東鋼", close=40.0, volume=1e6),
    dict(code="1101", name="台泥", close=33.0, volume=1e6), dict(code="2412", name="中華", close=120.0, volume=1e6),
    dict(code="00878", name="國泰永續高股息", close=22.0, volume=9e7), dict(code="006208", name="富邦台50", close=110.0, volume=1e7),
    dict(code="00679B", name="元大美債20年", close=30.0, volume=1e7)])


def art(title, hours=2, src="t"):
    return Article(title, src, NOW - dt.timedelta(hours=hours))


# ── 詞典 ──
def test_sentiment_direction_and_neutral():
    assert sentiment("營收創新高 外資看好") > 0.9
    assert sentiment("財測不佳 外資下修目標價") < -0.9
    assert sentiment("今日召開法說會") == 0.0
    assert sentiment("股價大漲 但外資賣超") == 0 or abs(sentiment("股價大漲 但外資賣超")) < 0.8   # 多空相抵不極端


def test_negation_flips():
    assert sentiment("公司不看好後市") < 0
    assert sentiment("營收未見衰退") > 0
    assert sentiment("獲利優於預期") > 0.9 and sentiment("獲利不如預期") < -0.9
    assert sentiment("營收大漲 不再虧損") > sentiment("營收大漲")                # 否定虧損 → 加分
    assert sentiment("未來看好") > 0 and sentiment("不僅營收創新高") > 0.9        # 「未來」「不僅」不是否定
    assert sentiment("法人不,看好") > 0                                         # 否定字與情緒詞被標點隔開 → 不翻轉


# ── 比對 ──
def test_match_longest_first_and_no_double_count():
    idx = build_index(UNI)
    assert match_stocks("中鋼構 接單滿載 股價大漲", idx) == {"2013"}          # 不會同時比到 中鋼
    assert match_stocks("中鋼與台積電 外資買超", idx) == {"2002", "2330"}


def test_two_char_name_needs_context_and_ambiguous_skipped():
    idx = build_index(UNI)
    assert match_stocks("鴻海 外資買超", idx) == {"2317"}
    assert match_stocks("鴻海是個好名字", idx) == set()                       # 2 字名稱沒有財經語境不比對
    assert match_stocks("中華 電信 外資買超", idx) == set()                     # 泛稱(中華)不比對


def test_etf_matched_by_name_and_code_like_stocks():
    idx = build_index(UNI)
    assert {"0050", "00878", "006208", "00679B"} <= set(idx["names"].values())              # ETF 名稱進入索引(不再排除 00 開頭)
    assert match_stocks("元大台灣50 外資買超 規模創高", idx) == {"0050"}
    assert match_stocks("國泰永續高股息 本週配息公布", idx) == {"00878"}
    assert match_stocks("富邦台50 受惠大盤走強", idx) == {"006208"}
    assert match_stocks("元大美債20年 殖利率下滑 買超", idx) == {"00679B"}
    assert match_stocks("(00878)除息在即", idx) == {"00878"}                                # 5 碼代號
    assert match_stocks("006208.TW 成交量放大", idx) == {"006208"}                          # 6 碼代號
    assert match_stocks("[00679B]殖利率下滑", idx) == {"00679B"}                            # 英文字尾
    assert match_stocks("台積電與富邦台50 同步走強", idx) == {"2330", "006208"}              # 與一般股票混合


def test_etf_in_aggregate_gets_its_own_news_score():
    d = aggregate([art("元大台灣50 外資買超 創新高 看好", 1)], UNI, NOW)
    assert d["stocks"]["0050"]["n"] == 1 and d["stocks"]["0050"]["score"] > 55
    assert d["market"] is None                                                            # 已歸屬 ETF,不再算市場新聞


def test_code_matching_ignores_years():
    idx = build_index(UNI)
    assert match_stocks("2026 年展望", idx) == set()                          # 年份不是股票代號
    assert match_stocks("東鋼(2026)公布財報", idx) == {"2026"}
    assert match_stocks("台泥 1101.TW 外資", idx) == {"1101"}
    assert match_stocks("0050 與 2026 年", idx) == set()                                   # 沒有括號/後綴的裸數字一律不比對


# ── 目標價 ──
def test_extract_target_cases():
    assert extract_target("外資調升聯發科目標價由900元調升至1,100元") == 1100
    assert extract_target("目標價上看1200元") == 1200
    assert extract_target("目標價 850 元") == 850
    assert extract_target("高盛喊台積電目標價 85 美元") is None
    assert extract_target("沒有相關資訊") is None


# ── RSS ──
RSS = """<?xml version="1.0"?><rss><channel><title>Feed</title>
<item><title>台積電營收創新高 - 經濟日報</title><link>http://x/1</link><pubDate>Fri, 27 Nov 2026 04:00:00 GMT</pubDate></item>
<item><title>壞日期</title><pubDate>not a date</pubDate></item></channel></rss>"""


def test_parse_rss_and_source_split():
    a = parse_rss(RSS, "預設")
    assert len(a) == 1 and a[0].title == "台積電營收創新高" and a[0].source == "經濟日報" and a[0].published.tzinfo
    assert split_source("沒有媒體後綴的標題") == ("沒有媒體後綴的標題", None)
    assert parse_rss("<not xml", "x") == []


# ── 分數 ──
def test_shrunk_score_properties():
    assert shrunk_score([]) == 50 and shrunk_score([(0, 1)]) == 50
    one, many = shrunk_score([(1, 1)]), shrunk_score([(1, 1)] * 20)
    assert 50 < one < 70 < many < 100                         # 1 則不會直接飆到極端,多則才靠近 100
    assert shrunk_score([(-1, 1)] * 20) < 30


def test_aggregate_dedupe_recency_and_no_data():
    arts = [art("台積電營收創新高 外資看好", 1), art("台積電營收創新高 外資看好", 2, "另一家媒體"),     # 重複標題
            art("鴻海 財測不佳 下修", 30), art("中鋼 外資調升目標價至 30 元", 24 * 20)]               # 20 天前:不入分數但保留目標價
    d = aggregate(arts, UNI, NOW)
    assert d["stocks"]["2330"]["n"] == 1 and d["stocks"]["2330"]["score"] > 60
    assert d["stocks"]["2317"]["score"] < 40
    assert "score" not in d["stocks"]["2002"] and d["stocks"]["2002"]["tp"] == 30          # 只有目標價、無近期情緒
    assert "2013" not in d["stocks"]                                                      # 沒新聞=不出現(≠50分)


def test_aggregate_target_sanity_and_multi_stock_titles():
    arts = [art("台積電目標價 9000 元 外資喊", 1), art("台積電 鴻海 外資調升目標價至 1,100 元", 1)]
    d = aggregate(arts, UNI, NOW)
    assert "tp" not in d["stocks"]["2330"]          # 9000 偏離現價 >3 倍;多檔標題不抽目標價


def test_recent_news_weighs_more():
    new_pos_old_neg = aggregate([art("台積電 大漲 創新高", 1), art("台積電 重挫 利空", 24 * 5)], UNI, NOW)["stocks"]["2330"]["score"]
    old_pos_new_neg = aggregate([art("台積電 大漲 創新高", 24 * 5), art("台積電 重挫 利空", 1)], UNI, NOW)["stocks"]["2330"]["score"]
    assert new_pos_old_neg > 50 > old_pos_new_neg


# ── LLM 選配 ──
class FakeClient:
    def __init__(self, reply=None, boom=False):
        self.reply, self.boom = reply, boom
        self.messages = self

    def create(self, **kw):
        if self.boom:
            raise RuntimeError("api down")
        blk = type("B", (), {"text": self.reply})()
        return type("M", (), {"content": [blk]})()


def test_llm_sentiment_parse_clip_and_failures():
    assert llm_sentiment(["a", "b"], client=FakeClient('好的:[0.5, 3]')) == [0.5, 1.0]      # 超出範圍被截斷
    assert llm_sentiment(["a", "b"], client=FakeClient("[0.1]")) == [None, None]            # 長度不符→視為失敗
    assert llm_sentiment(["a"], client=FakeClient(boom=True)) == [None]


def test_llm_scorer_falls_back_to_lexicon():
    arts = [art("台積電 營收創新高"), art("鴻海 財測不佳")]
    sc = make_llm_scorer(arts, client=FakeClient(boom=True))
    assert sc("台積電 營收創新高") == sentiment("台積電 營收創新高") > 0
