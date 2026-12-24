"""行情來源，以及使用前的檢查。數據過期、缺漏、異常，或兩個來源不一致，一律拒絕交易。"""
import bisect
import csv
import datetime as dt
import math
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from .config import CRYPTO
from .net import HttpError, call

NY = ZoneInfo("America/New_York")  # Windows 如找不到時區資料，請先執行 pip install tzdata


class DataError(Exception):
    """行情不可信：今次不交易。"""


@dataclass
class Quote:
    dates: list                 # 已完結的交易日（ISO 日期字串，由舊至新）
    closes: list                # 對應的收市價，已調整股息及拆股，只用於計訊號
    last_close: float           # 上一個交易日的實際收市價
    price: float                # 現價
    time: dt.datetime           # 現價的時間
    dividends: dict = field(default_factory=dict)  # {除息日: 每股股息}


def completed(rows, now):
    """剔除今日仍在進行中的日線。收市後 30 分鐘才當作完結。"""
    t = now.astimezone(NY)
    last = t.date() if (t.hour, t.minute) >= (16, 30) else t.date() - dt.timedelta(days=1)
    return [r for r in rows if r[0] <= last.isoformat()]


def validate(snap, now, is_open, lookback):
    """全部檢查通過才會返回，否則拋出 DataError。"""
    def need(ok, msg):
        if not ok:
            raise DataError(msg)
    today = now.astimezone(NY).date()
    last = {q.dates[-1] if q.dates else "" for q in snap.values()}
    need(len(last) == 1 and "" not in last, f"各資產的最新日期不一致：{sorted(last)}")
    age = (today - dt.date.fromisoformat(last.pop())).days
    need(0 <= age <= 5, f"日線已過期 {age} 日")
    for s, q in snap.items():
        need(len(q.closes) == len(q.dates) >= lookback, f"{s} 的歷史數據不足 {lookback} 日")
        recent = q.closes[-lookback:]
        need(all(isinstance(x, float) and math.isfinite(x) and x > 0 for x in [*recent, q.price, q.last_close]), f"{s} 有無效價格")
        limit = 0.40 if s in CRYPTO else 0.20
        jump = max(abs(b / a - 1) for a, b in zip(recent, recent[1:]))
        need(jump <= limit, f"{s} 的日線出現 {jump:.0%} 的單日變動，疑似未調整拆股或壞數據")
        need(abs(q.price / q.last_close - 1) <= limit, f"{s} 現價與上日收市相差 {abs(q.price / q.last_close - 1):.0%}，疑似壞報價")
        if is_open:
            need(now - q.time <= dt.timedelta(minutes=30), f"{s} 的報價已過期")


def cross_check(a, b):
    """兩個獨立來源互相核對：最新日期、上日升跌幅及現價都要接近。"""
    for s in a:
        x, y = a[s], b[s]
        if x.dates[-1] != y.dates[-1]:
            raise DataError(f"{s}：兩個數據來源的最新日期不同（{x.dates[-1]} 及 {y.dates[-1]}）")
        gap = max(abs(x.closes[-1] / x.closes[-2] - y.closes[-1] / y.closes[-2]), abs(x.price / y.price - 1))
        if gap > 0.01:
            raise DataError(f"{s}：兩個數據來源相差 {gap:.1%}")


class Yahoo:
    """Yahoo Finance 公開圖表接口。免費、不用密鑰；屬非官方接口，隨時可能改變，改變時 bot 會停止交易而不會亂估。"""

    def __init__(self, url="https://query1.finance.yahoo.com"):
        self.url = url

    def one(self, symbol, now):
        r = call("GET", f"{self.url}/v8/finance/chart/{symbol}", dict(range="2y", interval="1d", events="div,splits"))
        try:
            r = r["chart"]["result"][0]
            meta = r["meta"]
            day = lambda t: dt.datetime.fromtimestamp(t, NY).date().isoformat()
            rows = zip(r["timestamp"], r["indicators"]["adjclose"][0]["adjclose"], r["indicators"]["quote"][0]["close"])
            rows = completed([(day(t), float(a), float(c)) for t, a, c in rows if a is not None and c is not None], now)
            div = {day(d["date"]): float(d["amount"]) for d in (r.get("events") or {}).get("dividends", {}).values()}
            q = Quote([x[0] for x in rows], [x[1] for x in rows], rows[-1][2], float(meta["regularMarketPrice"]),
                      dt.datetime.fromtimestamp(meta["regularMarketTime"], dt.timezone.utc), div)
            return q, meta["currentTradingPeriod"]["regular"]
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise DataError(f"{symbol}：Yahoo 回覆的格式不符（{type(e).__name__}）") from None

    def snapshot(self, symbols, now):
        got = {s: self.one(s, now) for s in symbols}
        q, hours = got[symbols[0]]
        # 假期當日報價時間會停留在上一個交易日，所以同時要求報價是新鮮的
        is_open = hours["start"] <= now.timestamp() < hours["end"] and now - q.time <= dt.timedelta(minutes=30)
        return is_open, {s: x[0] for s, x in got.items()}


class AlpacaData:
    """Alpaca 行情接口（免費帳戶已足夠）。不提供股息資料。"""

    def __init__(self, headers, trade_url, url="https://data.alpaca.markets"):
        self.headers, self.trade_url, self.url = headers, trade_url, url

    def get(self, path, **params):
        return call("GET", f"{self.url}/v2/stocks/{path}", params, headers=self.headers)

    def bars(self, symbols, now, feed):
        t = now.astimezone(NY)
        ask = dict(symbols=",".join(symbols), timeframe="1Day", start=(t.date() - dt.timedelta(days=730)).isoformat(),
                   end=(now - dt.timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all", feed=feed, limit=10000)
        out = {s: [] for s in symbols}
        while True:
            r = self.get("bars", **ask)
            for s, rows in (r.get("bars") or {}).items():
                out[s] += [(dt.datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY).date().isoformat(), float(b["c"])) for b in rows]
            if not r.get("next_page_token"):
                return {s: completed(rows, now) for s, rows in out.items()}
            ask["page_token"] = r["next_page_token"]

    def snapshot(self, symbols, now):
        try:
            try:
                bars = self.bars(symbols, now, "sip")
            except HttpError as e:
                if e.status != 403:
                    raise
                bars = self.bars(symbols, now, "iex")  # 帳戶無權使用全市場數據時，改用單一交易所數據
            quotes = self.get("quotes/latest", symbols=",".join(symbols), feed="iex")["quotes"]
            trades = self.get("trades/latest", symbols=",".join(symbols), feed="iex")["trades"]
            is_open = bool(call("GET", f"{self.trade_url}/v2/clock", headers=self.headers)["is_open"])
            out = {}
            for s in symbols:
                bid, ask, last = float(quotes[s]["bp"]), float(quotes[s]["ap"]), float(trades[s]["p"])
                fair = 0 < bid <= ask and ask / bid - 1 <= 0.005  # 買賣差價合理才用中間價，否則用最近成交價
                stamp = max(quotes[s]["t"], trades[s]["t"]) if fair else trades[s]["t"]
                out[s] = Quote([d for d, _ in bars[s]], [c for _, c in bars[s]], bars[s][-1][1], (bid + ask) / 2 if fair else last,
                               dt.datetime.fromisoformat(stamp[:19] + "+00:00"))
            return is_open, out
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise DataError(f"Alpaca 回覆的格式不符（{type(e).__name__}）") from None


class Checked:
    """以第一個來源為準，其餘來源只用作核對。"""

    def __init__(self, feeds):
        self.feeds = feeds

    def snapshot(self, symbols, now):
        is_open, main = self.feeds[0].snapshot(symbols, now)
        for f in self.feeds[1:]:
            cross_check(main, f.snapshot(symbols, now)[1])
        return is_open, main


class History:
    """歷史回放：讀取 research/fetch_data.py 產生的 etf.csv。價格已包含股息，國庫券 ETF 由每日利率合成。"""

    def __init__(self, path, symbols, cash_symbol):
        self.days, cols, level = [], {s: [] for s in symbols if s != cash_symbol}, 100.0
        cols[cash_symbol] = []
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                if all(r[s] for s in cols if s != cash_symbol):
                    self.days.append(r["date"])
                    level *= 1 + float(r["CASH"] or 0)
                    for s in cols:
                        cols[s].append(level if s == cash_symbol else float(r[s]))
        self.cols = cols

    def snapshot(self, symbols, now):
        day = now.astimezone(NY).date().isoformat()
        i = bisect.bisect_left(self.days, day)
        is_open = i < len(self.days) and self.days[i] == day
        j = max(0, i - 400)
        return is_open, {s: Quote(self.days[j:i], self.cols[s][j:i], self.cols[s][i - 1], self.cols[s][i if is_open else i - 1], now) for s in symbols}
