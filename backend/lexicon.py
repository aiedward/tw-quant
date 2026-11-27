"""台股財經新聞標題情緒詞典(規則式)。權重 1=一般、2=強。

這是啟發式詞典,不是訓練出來的模型:只看標題、不懂反諷與複雜語境,準確度有限,
因此消息面分數會向中性收縮、且只佔綜合分 15%。要更準可啟用選配的 LLM 評分(見 news.llm_sentiment)。
"""
from __future__ import annotations

import math
import re

POS = {
    # 強
    "漲停": 2, "創新高": 2, "創高": 2, "暴增": 2, "大漲": 2, "狂飆": 2, "亮眼": 2, "創紀錄": 2, "翻倍": 2,
    "優於預期": 2, "超乎預期": 2, "超越預期": 2, "好於預期": 2, "大賺": 2, "轉盈": 2, "利多": 2, "供不應求": 2,
    # 一般
    "看好": 1, "調升": 1, "上調": 1, "升評": 1, "加碼": 1, "買進": 1, "買超": 1, "搶進": 1, "突破": 1, "成長": 1,
    "增溫": 1, "回升": 1, "回溫": 1, "受惠": 1, "擴產": 1, "接單": 1, "滿載": 1, "旺季": 1, "強勁": 1,
    "增長": 1, "漲價": 1, "回購": 1, "配息": 1, "上看": 1, "樂觀": 1, "大單": 1, "得標": 1,
    "漲": 1, "彈升": 1, "反彈": 1, "走強": 1, "熱銷": 1, "打入": 1, "布局": 1, "認列": 0,
}
NEG = {
    "跌停": 2, "暴跌": 2, "重挫": 2, "崩跌": 2, "大跌": 2, "崩盤": 2, "虧損": 2, "轉虧": 2, "掏空": 2, "弊案": 2,
    "下市": 2, "違約": 2, "不如預期": 2, "低於預期": 2, "不及預期": 2, "未達預期": 2, "利空": 2, "跳水": 2, "爆雷": 2,
    "下修": 1, "下調": 1, "調降": 1, "降評": 1, "減碼": 1, "賣超": 1, "賣出": 1, "砍單": 1, "減產": 1, "裁員": 1,
    "衰退": 1, "下滑": 1, "疲弱": 1, "疲軟": 1, "疑慮": 1, "示警": 1, "警示": 1, "處置": 1, "調查": 1, "罰款": 1,
    "庫存": 1, "跌": 1, "下挫": 1, "走弱": 1, "承壓": 1, "壓力": 1, "衝擊": 1, "風險": 1, "悲觀": 1, "停牌": 1,
    "減資": 0, "財測不佳": 2, "虧": 1, "賠": 1, "下殺": 1, "出貨": 0,
}
POS = {k: v for k, v in POS.items() if v}
NEG = {k: v for k, v in NEG.items() if v}

# 否定詞緊貼在情緒詞前一字時反轉(「未見衰退」→正、「不看好」→負)
NEGATORS = set("不未無沒難")

_ALL = sorted(set(POS) | set(NEG), key=len, reverse=True)
_RX = re.compile("|".join(map(re.escape, _ALL)))


_NOT_NEGATION = ("未來", "不僅", "不但", "不只", "不論", "無論")
_BREAK = re.compile(r"[\s,，。、;；:：!！?？()（）\[\]【】]")


def _negated(title: str, start: int) -> bool:
    """情緒詞前 3 字內有否定字(且中間無標點/空白)。排除「未來」「不僅」等非否定用法。"""
    win = title[max(0, start - 3): start]
    m = None
    for m in _BREAK.finditer(win):
        pass
    if m:
        win = win[m.end():]
    for bad in _NOT_NEGATION:
        win = win.replace(bad, "")
    return any(ch in NEGATORS for ch in win)


def raw_score(title: str) -> float:
    """標題內情緒詞的加總(正=利多)。長詞優先、不重複計算子詞。"""
    total = 0.0
    for m in _RX.finditer(title):
        w = m.group(0)
        val = POS.get(w, 0) - NEG.get(w, 0)
        if len(w) <= 3 and _negated(title, m.start()):
            val = -val * 0.8           # 否定:「未見衰退」「不看好」「不再虧損」
        total += val
    return total


def sentiment(title: str) -> float:
    """-1 ~ +1;0 代表無情緒詞或多空相抵。"""
    return round(math.tanh(0.8 * raw_score(title)), 3)
