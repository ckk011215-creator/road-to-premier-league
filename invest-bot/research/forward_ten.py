"""「十隻分開買」的虛擬交易：假錢、真實市價。規則及登記見 WIN_RATE.md「新的前瞻參考版本：十隻分開買」。

揀股與低沽空版（forward_short.py）完全相同：標普 500 成分股較平穩的一半之中，撇除幾乎不動的，買過去 20 日場外沽空比例最低而未持有的一隻。
資金分為 10 份，每隔幾個交易日用一份在開市時買入；持有滿日數後在開市時賣出，同一個開市再買下一隻。昨日收市時仍持有的（包括當日期滿的一隻）不會再買。
對照：同一批可以選的公司、同樣做法的 200 套隨機評分，以及標準普爾 500 指數（連股息）。
另有六個參考戶口，只作記錄，沒有合格標準：
「丙」：買賣與甲完全相同，但每次買入只用戶口總值的 5%，即約一半資金（第九十八輪的做法）。
「丁」：揀股及買入次序與甲相同，但期滿仍然虧蝕，就等到扣除收費後不蝕才賣，最長 120 日（第一百零三輪合格的做法）。
「戊」：與丁相同，另外每日收市後看一次，扣除收費後賺夠 3% 就在下一個開市賣出（第一百零八輪合格的做法）。
「己」：最穩守的組合（第一百一十五輪）。賣法與戊相同，但每次買入只用戶口總值的 5%；而且標準普爾 500 指數（連股息）收市低於 200 日平均線，下一個開市就不買入，返回線上才補買，手上的股票照原有賣法。
「庚」：資金只分為 5 份，每 12 個交易日用一份買入一隻，各持有 60 日（第一百四十九輪通過核對的做法）。
「辛」：資金只分為 5 份，賣法與戊相同（第一百四十九輪通過核對的做法）。
丁、戊、己及辛的勝率主要由賣法決定，所以同樣列出 200 套隨機評分用同一賣法的結果；已過 60 日而仍未賣出的，另外當作輸計一次。
每次都由頭重新計算，不用保存狀態。這個程式不會連接券商，也不會落單。
用法：python stocks_data.py --raw 全新資料夾 --out 任意名稱.npz --start 2025-01-01      下載最新股價
      python win_data.py --raw 同一資料夾 --out 資料夾 --start 2018-06-01
      python forward_ten.py --data 資料夾 --shorts 存放沽空檔案的資料夾 --agent "程式名稱" --out ten.json
"""
import argparse, datetime as dt, json
from types import SimpleNamespace
import numpy as np
import forward_short as F, win_data as D, win_map as M, win_order as X, win_rate as R, win_share as P, win_short as H, win_steady as Y

START, JUDGE, K, SETS, BACK = "2026-12-28", "2027-12-28", 10, 200, 20; WAYS = {"甲：各持有 60 日": dict(hold=60, step=6), "乙：短炒版，各持有 20 日": dict(hold=20, step=2)}
HALF, PART = "丙：甲的買賣，但每次買入只用戶口總值的 5%", .5
CALM = "己：戊的賣法，但每次買入只用戶口總值的 5%，而且標普 500 低於 200 日線就停止買入"
FIVE, FIVE_LATER = "庚：只買 5 隻，各持有 60 日", "辛：只買 5 隻，戊的賣法"; SIZE = {FIVE: 5, FIVE_LATER: 5}
LATER = {"丁：期滿仍然虧蝕，就等到不蝕才賣，最長 120 日": (None, 60, 120), "戊：賺 3% 就賣；期滿仍然虧蝕，就等到不蝕才賣，最長 120 日": (.03, 60, 120), CALM: (.03, 60, 120), FIVE: (None, 60, 60), FIVE_LATER: (.03, 60, 120)}
MAIN = "每邊 0.05%"; FEES = {MAIN: .0005, "每邊 0.20%": .002}                                                    # 戶口保留美元；每次兌換英鎊


def signal(b, short):
    """評分（愈低愈先買）及每日可以選的公司，與低沽空版相同，全部在當日收市後已知。"""
    s = H.ratio(short, BACK, 15); return s, b.full & np.isfinite(s) & (H.place(D.roll(b.R, 60).std().to_numpy(), b.full) <= .5) & H.moving(b.AC)


def longer(b, more):
    """最後一日之後補上 more 個價錢不變的假想日子，只為了列出仍然持有的股票，以及下一個開市日要買的一隻。不影響最後一日或之前的數字。"""
    add = lambda x, v: np.concatenate([x, np.repeat(v[None], more, axis=0)]); T, C = len(b.days), b.AC.astype(float); live = b.last >= T - 1
    return SimpleNamespace(T=T + more, AC=add(C, C[-1]), PX=add(b.PX.astype(float), b.PX[-1].astype(float)), trade=add(b.trade, live), last=np.where(live, T + more - 1, b.last), **{k: add(getattr(b, k).astype(float), C[-1]) for k in ("AO", "AH", "AL")})


def account(pn, T, s, can, start, way, side):
    """一個戶口。傳回每日總值（開始時是 1）、已賣出、仍持有，以及下一個開市日要買的。每項是（買入日, 賣出日, 公司, 未扣費, 扣費後）。"""
    v, log = Y.ladder(pn, s, can, None, start, way["step"], k=K, hold=way["hold"], fee=(side, 0.)); return v[:T - start] / (R.CAPITAL * R.FX), [x for x in log if x[1] < T], [x for x in log if x[0] < T <= x[1]], [x for x in log if x[0] == T]


def luck(b, can, first, j):
    """第 j 套隨機評分。每日按日期及代號次序抽出，所以之後加入新的日子或新的公司，已經抽出的都不會改變。"""
    r = np.full(can.shape, np.nan)
    for t in range(first, len(can)):
        i = np.flatnonzero(can[t]); i = i[np.argsort(b.names[i])]; r[t, i] = np.random.default_rng([97, j, int(str(b.days[t]).replace("-", ""))]).random(len(i))
    return r


def patient(b, s, can, i0, random):
    """丁、戊、己、庚及辛。由第一日起用 win_map.plan 決定買賣，只用昨日或之前的收市價。庚及辛只分 5 份資金，每 12 日開始用一份。strict：已過期滿日而仍未賣出的，當作輸。己另外看指數：low 是該日收市低於 200 日平均線，下一個開市就不買入。"""
    T, out, name, day = len(b.days), {}, lambda i: str(b.names[i]), lambda t: str(b.days[t]); price = lambda t, i: float(b.AO[t, i] if np.isfinite(b.AO[t, i]) else b.AC[t, i]); fall = lambda v: float((np.r_[1., v] / np.maximum.accumulate(np.r_[1., v]) - 1).min())
    low = Y.alarms(SimpleNamespace(AC=b.AC.astype(float), spy=b.spy))["標普 500 低於 200 日線"]
    for n, (goal, hold, cap) in LATER.items():
        more = cap + 5; k = SIZE.get(n, K); part = PART if n == CALM else 1.; gate = np.r_[~low, np.zeros(more, bool)] if n == CALM else None; pn = longer(b, more); pad = lambda x, v: np.concatenate([x, np.full((more, x.shape[1]), v)]); ok = pad(can, False); r = {}

        def run(score, side):
            deals = M.plan(pn, pad(score, np.nan), ok, i0, goal, hold, cap, k, side) if gate is None else [x[:5] for x in X.plan(pn, pad(score, np.nan), ok, i0, goal, hold, cap, k, side, gate=gate)]; v = P.account(pn, deals, i0, part, k, side, pooled=part < 1)[:T - i0]; sold = [x for x in deals if x[1] < T]; late = sum(x[0] < T <= x[1] and T - x[0] > hold for x in deals)
            net = [(1 - side) * (float(b.AC[e, i]) if gone else (1 - side) * price(e, i)) / price(t, i) - 1 for t, e, _, i, gone in sold]; won = sum(q > 0 for q in net); return deals, v, net, won, late
        for f, side in FEES.items():
            deals, v, net, won, late = run(s, side); r[f] = dict(sold=len(net), late=late, win=won / len(net) if net else None, strict=won / (len(net) + late) if len(net) + late else None, net=float(np.mean(net)) if net else None)
            if T > i0:
                x = [run(q, side) for q in random]; w = [q[3] / len(q[2]) for q in x if q[2]]; z = [q[3] / (len(q[2]) + q[4]) for q in x if len(q[2]) + q[4]]; end = [q[1][-1] - 1 for q in x]; r[f] |= dict(gain=float(v[-1] - 1), drawdown=fall(v), random={f"{a:g}": float(np.quantile(end, a / 100)) for a in (10, 50, 90)}, random_win=float(np.mean(w)) if w else None, random_strict=float(np.mean(z)) if z else None)
            if f == MAIN:
                have = [x for x in deals if x[0] < T <= x[1]]; r["trades"] = [dict(bought=day(t), sold=day(e), ticker=name(i), gross=(float(b.AC[e, i]) if gone else price(e, i)) / price(t, i) - 1) for t, e, _, i, gone in deals if e < T]; r["holding"] = [dict(bought=day(t), ticker=name(i), gross=float(b.AC[-1, i]) / price(t, i) - 1) for t, _, _, i, _ in have]; r["next"] = dict(sell=[name(x[3]) for x in have if x[1] == T], buy=[name(x[3]) for x in deals if x[0] == T])
        out[n] = dict(fees={f: r[f] for f in FEES}, trades=r["trades"], holding=r["holding"], next=r["next"]) | (dict(paused=bool(low[-1])) if n == CALM else {})
    return out


def tell(b, short, start=START, sets=SETS, judge=JUDGE):
    s, can = signal(b, short); T, i0 = len(b.days), int(np.searchsorted(b.days, start)); win = lambda x: float(np.mean([q[4] > 0 for q in x])) if x else None; fall = lambda v: float((np.r_[1., v] / np.maximum.accumulate(np.r_[1., v]) - 1).min()); name = lambda i: str(b.names[i]); day = lambda t: str(b.days[t]); m = b.AC[:, b.spy].astype(float); out = {}
    random = [luck(b, can, i0 - 1, j) for j in range(sets)]
    for n, way in WAYS.items():
        more = way["hold"] + 5; pn = longer(b, more); pad = lambda x, v: np.concatenate([x, np.full((more, x.shape[1]), v)]); ok = pad(can, False); r = {}
        for f, side in FEES.items():
            v, sold, have, nxt = account(pn, T, pad(s, np.nan), ok, i0, way, side); x = [account(pn, T, pad(q, np.nan), ok, i0, way, side)[:2] for q in random]; r[f] = dict(sold=len(sold), win=win(sold), net=float(np.mean([q[4] for q in sold])) if sold else None)
            if len(v):
                end = np.array([q[0][-1] - 1 for q in x]); w = [win(q[1]) for q in x if q[1]]; r[f] |= dict(gain=float(v[-1] - 1), drawdown=fall(v), random={f"{a:g}": float(np.quantile(end, a / 100)) for a in (10, 50, 90)}, above=float((end < v[-1] - 1).mean()), random_win=float(np.mean(w)) if w else None)
        out[n] = dict(fees=r, trades=[dict(bought=day(a), sold=day(e), ticker=name(i), gross=float(g)) for a, e, i, g, _ in sold], holding=[dict(bought=day(a), ticker=name(i), gross=float(b.AC[-1, i] / (b.AO[a, i] if np.isfinite(b.AO[a, i]) else b.AC[a, i]) - 1)) for a, _, i, _, _ in have], next=dict(sell=[name(x[2]) for x in have if x[1] == T], buy=[name(x[2]) for x in nxt]))
    if T > i0:
        way = WAYS["甲：各持有 60 日"]; more = way["hold"] + 5; pn = longer(b, more); deals = P.plan(pn, np.r_[s, np.full((more, s.shape[1]), np.nan)], np.r_[can, np.zeros((more, can.shape[1]), bool)], i0, way["step"], K, way["hold"]); half = {f: (lambda v: dict(gain=float(v[-1] - 1), drawdown=fall(v)))(P.account(pn, deals, i0, PART, K, side)[:T - i0]) for f, side in FEES.items()}
    q = np.flatnonzero(can[-1]); r = dict(start=start, days=T - i0, ways=out, lowest=[name(i) for i in q[np.argsort(s[-1, q], kind="stable")[:K + 2]]])
    if T > i0:
        p = float(b.AO[i0, b.spy]) if np.isfinite(b.AO[i0, b.spy]) else m[i0]; r["market"] = dict(gain=float(m[-1] / p - 1), drawdown=fall(m[i0:] / p)); r["half"] = {HALF: half}
    return r | dict(patient=patient(b, s, can, i0, random), verdict=verdict(out) if day(-1) >= judge else None)


def verdict(out):
    """登記的標準，用每邊 0.05% 的一組：回報高過隨機評分的中位數，而且已賣出的勝率高過隨機評分的平均勝率。"""
    return {n: (lambda x: {"回報高過隨機評分的中位數": x["gain"] > x["random"]["50"], "勝率高過隨機評分": x["win"] > x["random_win"]})(v["fees"][MAIN]) for n, v in out.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--shorts", required=True); ap.add_argument("--agent", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", default=START, help="只供試行"); ap.add_argument("--sets", type=int, default=SETS, help="只供試行"); a = ap.parse_args()
    b = D.load(a.data); first = int(np.searchsorted(b.days, a.start)) - BACK; F.fetch([str(d) for d in b.days[first:]], a.shorts, a.agent); r = dict(updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), data_until=str(b.days[-1])) | tell(b, F.shares(b, a.shorts, first), a.start, a.sets)
    json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1); print(json.dumps({k: v for k, v in r.items() if k not in ("ways", "patient")} | {n: v["fees"] | dict(next=v["next"], holding=len(v["holding"])) for n, v in (r["ways"] | r["patient"]).items()}, ensure_ascii=False, indent=1))
