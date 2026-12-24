"""第七十四輪：用另一套程式由頭重做一次，檢查主要成績有沒有計錯。規則在計算之前寫在 WIN_RATE.md。

只根據 README 寫下的規則，由原始股價檔、成分股名單及官方每日沽空檔案開始，逐日逐宗計算。
不使用本研究其他程式的任何計法；只借用公司改名的對照表（那是資料），並用成交量檢查有沒有配錯公司。
用法：python win_again.py --raw 原始股價資料夾 --shorts 每日沽空檔案資料夾 --keep 暫存資料夾
      python win_again.py --compare 暫存資料夾 --data 資料夾 --out 資料夾        與現有程式比較（這一步才會載入現有程式）
結果寫入 results/win_rate_again.json，只有統計數字。"""
import argparse, collections, gzip, json, math, os
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
FIRST_SHORT, START, STOP = "2009-08-03", "2018-08-30", "2026-12-21"
POUNDS, DOLLARS = 160.0, 1.2764                                                    # 模擬資金（英鎊）；1 英鎊兌美元
LEAST, SPREAD, EXCHANGE = 0.35, 0.0005, 0.0003                                     # 盈透證券每單最低收費（美元）；每邊差價；每邊兌換費


# ---------------------------------------------------------------- 原始資料

def renames():
    """{現在的代號: [(最後一日, 當時的代號), ...]}，以及改名日期不肯定的公司。由 win_filings.py 的文字抄出，不執行該程式。"""
    text = open(f"{HERE}/win_filings.py", encoding="utf-8").read(); table = {}
    for item in text.split('RENAMED = """')[1].split('"""')[0].split():
        now, past = item.split("="); table[now] = [tuple(p.split(":")) for p in past.split(",")]
    return table, set(eval(text.split("LOOSE = ")[1].split("}")[0] + "}", {"__builtins__": {}}))


def names_on(ticker, day, table, unsure):
    """官方檔案在當日可能使用的代號，依次嘗試。"""
    plain, past = ticker.split("-")[0], table.get(ticker, [])
    for last, old in past:
        if day <= last:
            return [old] + ([plain] + [o for _, o in past] if ticker in unsure else [])
    return [plain] + ([o for _, o in past] if ticker in unsure else [])


def one_file(job):
    """一日的官方檔案：每隻股票的（沽空量, 總成交量）。同一代號在不同市場的數量相加。"""
    path, day, wanted, table, unsure = job; short, total = collections.Counter(), collections.Counter()
    with gzip.open(path, "rt") as f:
        for line in f:
            part = line.strip().split("|")
            if len(part) >= 5 and part[0].isdigit():                               # 檔案最後一行只有總行數；沽空量是第三欄，總成交量是倒數第二欄
                short[part[1]] += float(part[2]); total[part[1]] += float(part[-2])
    if len(total) <= 1000:
        return day, {}
    found = {}
    for ticker in wanted:
        for symbol in names_on(ticker, day, table, unsure):
            if symbol in total:
                found[ticker] = (short[symbol], total[symbol]); break
    return day, found


def read(raw, shorts, keep, since="2008-06-01"):
    """整理成一個一個「日 × 公司」的表格（pandas），放入暫存資料夾。"""
    os.makedirs(keep, exist_ok=True); since = pd.Timestamp(since); m = pd.read_parquet(f"{raw}/membership_intervals.parquet"); m = m[m["end"].isna() | (m["end"] > since)]
    p = pd.read_parquet(f"{raw}/prices.parquet", columns=["date", "ticker", "open", "close", "volume", "adj_close"], filters=[("date", ">=", since), ("date", "<=", pd.Timestamp(STOP)), ("ticker", "in", sorted(set(m["ticker"])) + ["SPY"])])
    calendar = pd.DatetimeIndex(sorted(p.loc[p["ticker"] == "SPY", "date"].unique())); wide = {c: p.pivot(index="date", columns="ticker", values=c).reindex(calendar) for c in ("open", "close", "volume", "adj_close")}; cols = wide["close"].columns
    halted = pd.read_csv(f"{raw}/no_trade_days.csv", parse_dates=["date"]); real = (wide["adj_close"] > 0) & ~((wide["volume"] >= 0) & (wide["volume"] < 1000))
    for d, t in zip(halted["date"], halted["ticker"]):
        if d in real.index and t in real.columns:
            real.at[d, t] = False
    inside = pd.DataFrame(False, index=calendar, columns=cols)
    for r in m.itertuples():
        if r.ticker in inside.columns:
            inside.loc[(calendar >= r.start) & (pd.isna(r.end) | (calendar < r.end)), r.ticker] = True
    wide["open"] = wide["open"].where(wide["open"] > 0) * wide["adj_close"] / wide["close"]; table, unsure = renames(); members = [c for c in cols if c != "SPY" and inside[c].any()]
    short, total = (pd.DataFrame(np.nan, index=calendar, columns=cols) for _ in range(2)); jobs = [(f"{shorts}/{d}.txt.gz", d, members, table, unsure) for d in calendar.strftime("%Y-%m-%d") if d >= FIRST_SHORT and os.path.exists(f"{shorts}/{d}.txt.gz")]
    with ProcessPoolExecutor(3) as pool:
        for day, found in pool.map(one_file, jobs, chunksize=40):
            if found:
                d = pd.Timestamp(day); k = list(found); short.loc[d, k] = [found[x][0] for x in k]; total.loc[d, k] = [found[x][1] for x in k]
    for n, x in dict(open=wide["open"], price=wide["adj_close"], volume=wide["volume"], real=real, inside=inside, short=short, total=total).items():
        x.to_pickle(f"{keep}/{n}.pkl")


def wrong_company(volume, total, inside):
    """每間公司每年：官方場外成交量與全部成交量的每日變化，相關系數應該很高。太低的可能配錯公司。"""
    a, b = (np.log(x.where((x > 0) & inside)).diff() for x in (volume, total)); rows = []
    for year, k in a.groupby(a.index.year).groups.items():
        if year >= 2010:
            x, y = a.loc[k], b.loc[k]; n = (x.notna() & y.notna()).sum(); c = x.corrwith(y); rows += [(t, year, float(c[t])) for t in c.index[(n >= 100)]]
    return rows


# ---------------------------------------------------------------- 規則（README「低沽空版的規則」）

class Market:
    def __init__(self, keep):
        self.open, self.price, self.volume, self.real, self.inside, self.short, self.total = (pd.read_pickle(f"{keep}/{n}.pkl") for n in ("open", "price", "volume", "real", "inside", "short", "total")); self.days = self.price.index
        self.last = self.price.ffill(); day = self.last.pct_change(fill_method=None); self.bumpy = day.rolling(60, min_periods=48).std(); self.alive = np.log(self.last).diff().rolling(15).std()     # 第 1 條：60 日波動；是否幾乎不動
        self.old = self.last.shift(251).notna(); known = self.short.notna() & self.total.notna(); a, b = (x.where(known).rolling(20, min_periods=15).sum() for x in (self.short, self.total)); self.ratio = (a / b).where(b > 0)     # 第 2 條：20 日沽空量除以 20 日總成交量

    def order(self, t):
        """t 日收市之後：可以買的公司，由沽空比例最低排到最高。"""
        team = [c for c in self.inside.columns[self.inside.iloc[t].to_numpy() & self.real.iloc[t].to_numpy() & self.old.iloc[t].to_numpy()] if c != "SPY"]; shake = self.bumpy.iloc[t][team].dropna().sort_values(kind="stable")
        calm = shake.index[:len(shake) // 2]; live = self.alive.iloc[t][calm]; r = self.ratio.iloc[t][live.index[live >= .004]].dropna(); return r.sort_values(kind="stable")


def fee(parts):
    """盈透證券，本金分 parts 份，一買一賣合計。"""
    return 2 * (LEAST / (POUNDS * DOLLARS / parts) + SPREAD + EXCHANGE)


def trades(m, picks, hold=60, k=2):
    """每個交易日都當作訊號日：下一日開市買入，持有 hold 日之後開市賣出。逐宗計算。"""
    op, last, cost, rows = m.open.to_numpy(), m.last.to_numpy(), fee(k), []; at = {c: i for i, c in enumerate(m.open.columns)}
    for t, names in picks.items():
        if t + 1 + hold >= len(m.days):
            continue
        for n in names[:k]:
            i = at[n]; buy = op[t + 1, i] if not math.isnan(op[t + 1, i]) else last[t + 1, i]; sell = op[t + 1 + hold, i] if not math.isnan(op[t + 1 + hold, i]) else last[t + 1 + hold, i]; rows.append((t, sell / buy - 1 - cost))
    return pd.DataFrame(rows, columns=["t", "net"])


def basket(m, orders, start, goal=.03, k=10, hold=60, side=.0005):
    """一個戶口，由 start 日開市起：買最低的 k 隻，收市時整籃升 goal 就在下一個開市賣出，否則持有滿 hold 日。賣出的同一個開市買下一籃。"""
    op, last, real = m.open.to_numpy(), m.last.to_numpy(), m.real.to_numpy(); at = {c: i for i, c in enumerate(m.open.columns)}; quote = lambda d, i: op[d, i] if not math.isnan(op[d, i]) else last[d, i]
    cash, holding, worth, won, sell = 1.0, None, [], [], False
    for d in range(start, len(m.days)):
        if holding is not None and (sell or d - holding["day"] >= hold):
            value = sum(s * quote(d, i) for i, s in holding["shares"].items()); cash = value * (1 - side); won.append(cash / holding["paid"] - 1); holding = None
        if holding is None:
            names = [at[n] for n in orders[d - 1] if real[d, at[n]]][:k]
            if len(names) == k:
                paid, spend = cash, cash * (1 - side) / k; holding = dict(day=d, paid=paid, shares={i: spend / quote(d, i) for i in names}, cost=spend * k); cash = 0.0
        if holding is None:
            worth.append(cash); sell = False
        else:
            value = sum(s * last[d, i] for i, s in holding["shares"].items()); worth.append(value); sell = value / holding["cost"] - 1 >= goal
    w = np.array(worth); peak, deepest = 1e-9, 0.0
    for x in w:
        peak = max(peak, x); deepest = min(deepest, x / peak - 1)
    return dict(yearly=w[-1] ** (252 / len(w)) - 1, drawdown=deepest, net_win=float(np.mean([x > 0 for x in won])), baskets=len(won))


def merge(r):
    p = f"{HERE}/results/win_rate_again.json"; old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)


def redo(keep, shifts=60):
    m = Market(keep); first = m.days.get_loc(pd.Timestamp(START)); orders = {t: list(m.order(t).index[:30]) for t in range(first - 1, len(m.days))}; x = trades(m, {t: v for t, v in orders.items() if t >= first}); day = x.groupby("t")["net"]
    json.dump({m.days[t].strftime("%Y-%m-%d"): v for t, v in orders.items()}, open(f"{keep}/orders.json", "w")); a = pd.DataFrame([basket(m, orders, first + j) for j in range(shifts)]).mean(); c = wrong_company(m.volume, m.total, m.inside); low = sorted((r for r in c if r[2] < .5), key=lambda r: r[2])
    return dict(兩隻=dict(net_win=float(day.apply(lambda v: (v > 0).mean()).mean()), net=float(day.mean().mean()), days=int(day.ngroups)), 一籃={k: float(v) for k, v in a.items()}, 配對=dict(company_years=len(c), median=float(np.median([r[2] for r in c])), below_half=len(low), lowest=[[t, y, round(v, 2)] for t, y, v in low[:25]]))


# ---------------------------------------------------------------- 與現有程式比較

def compare(keep, data, out):
    """這一步才載入現有程式，取它每日揀中的 2 隻，以及同一段日子的成績。"""
    import win_basket as B, win_entry as E, win_goal as G, win_next as N, win_quick as Q
    mine = json.load(open(f"{keep}/orders.json")); p = N.Pool(data, out, fix=B.whole); days, names = p.b.days.astype(str), p.b.names.astype(str); two, crowd = E.picks(p, 60); theirs = {}
    for t, i in zip(*two):
        theirs.setdefault(days[t], set()).add(names[i])
    both = [d for d in theirs if d in mine and d >= START]; same = [len(theirs[d] & set(mine[d][:2])) / 2 for d in both]; off = [d for d, s in zip(both, same) if s < 1]
    q = Q.deal(p, two, crowd, {"a": (START, "2100-01-01")}, 60, 9., N.COST)["a"]; pn, s, can = B.prepare(data, out); a = G.account(pn, s, can, START, goal=.03, hold=60, side=.0005)
    return dict(現有_兩隻={k: q[k] for k in ("net_win", "net", "days")}, 現有_一籃={k: a[k] for k in ("yearly", "drawdown", "net_win")}, 揀中相同=dict(share=float(np.mean(same)), days=len(both), whole_days=float(np.mean([s == 1 for s in same])), examples={d: [sorted(theirs[d]), mine[d][:3]] for d in off[:12]}))


def judge(r):
    """登記的標準。"""
    a, b, x, y = r["兩隻"], r["現有_兩隻"], r["一籃"], r["現有_一籃"]; return {"揀中的股票有 95% 或以上相同": r["揀中相同"]["share"] >= .95, "勝率相差不超過 1 點，每宗平均相差不超過 0.2 個百分點": abs(a["net_win"] - b["net_win"]) <= .01 and abs(a["net"] - b["net"]) <= .002, "一籃的每年回報、最大跌幅及勝率相差都不超過 1.5 點": all(abs(x[k] - y[k]) <= .015 for k in ("yearly", "drawdown", "net_win"))}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("raw", "shorts", "keep", "compare", "data", "out"):
        ap.add_argument(f"--{k}")
    a = ap.parse_args()
    if a.compare:
        merge(compare(a.compare, a.data, a.out)); r = json.load(open(f"{HERE}/results/win_rate_again.json")); merge(dict(標準=judge(r)))
    else:
        if a.raw:
            read(a.raw, a.shorts, a.keep)
        merge(redo(a.keep))
    print(json.dumps(json.load(open(f"{HERE}/results/win_rate_again.json")), ensure_ascii=False, indent=1))
