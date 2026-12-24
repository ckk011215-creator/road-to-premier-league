"""「低沽空版」的虛擬交易：假錢、真實市價。規則及登記見 WIN_RATE.md「低沽空版的虛擬交易」。

做法：在標普 500 成分股較平穩的一半之中，撇除過去 15 日幾乎不動的，買過去 20 日場外沽空比例最低的 2 隻，次日開市買入，持有 20 個交易日。
一個戶口每 20 日只買賣兩隻，次數太少，所以每個交易日都記錄一次當日會買的股票；另外記錄沽空比例最低的五分之一與全部成分股的分別，即是訊號本身。
每次都由頭重新計算，不用保存狀態。這個程式不會連接券商，也不會落單。
用法：python stocks_data.py --raw 全新資料夾 --out 任意名稱.npz --start 2025-01-01      下載最新股價
      python win_data.py --raw 同一資料夾 --out 資料夾 --start 2018-06-01
      python forward_short.py --data 資料夾 --shorts 存放沽空檔案的資料夾 --agent "程式名稱" --out short.json
"""
import argparse, datetime as dt, json, os
import numpy as np
import forward_win as F, win_data as D, win_filings as S, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); BACK = 20                        # 第一個訊號日之前要多少個交易日的沽空數據（連訊號日在內）


def fetch(days, folder, agent):
    """只下載需要的日子。官方仍未公布的日子就停止，不會用不齊全的數據計分。"""
    os.makedirs(folder, exist_ok=True)
    for d in days:
        p = f"{folder}/{d}.txt.gz"
        if not os.path.exists(p):
            x = S.get(f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d.replace('-', '')}.txt", agent)
            if not x or len(x) < 100_000:
                raise SystemExit(f"{d} 的沽空檔案仍未公布或者不齊全，未能計分")
            S.save(p, x)


def shares(b, folder, first):
    """由 first 那日起的沽空量及總成交量，之前的日子留空。"""
    A = np.full((2, *b.full.shape), np.nan); names = [str(n) for n in b.names]
    for t in range(first, len(b.days)):
        A[:, t] = S._short_day((f"{folder}/{b.days[t]}.txt.gz", str(b.days[t]), names))
    return A


def record(b, short, rule, start, capital):
    """逐日記錄。每宗都扣除買賣兩邊的收費，次日停牌的不買。訊號：沽空比例最低的五分之一減去全部成分股（未扣費，兩邊相同）。"""
    first, T = int(np.searchsorted(b.days, start)), len(b.days); s, moves = H.ratio(short, rule["days"], rule["need"]), H.moving(b.AC); calm = H.place(D.roll(b.R, 60).std().to_numpy(), b.full) <= .5; cost = R.costs(capital)["ibkr"]; stake = cost[1] / rule["k"]; rows, days, nxt = [], [], None
    for d in range(first - 1, T):
        i = np.flatnonzero(b.full[d] & np.isfinite(s[d])); ok = (calm & moves)[d, i]; best = i[ok][np.argsort(s[d, i][ok], kind="stable")[:rule["k"]]]
        if d + 1 == T:
            nxt = dict(after=str(b.days[d]), buy=[str(b.names[j]) for j in best]); break
        on = b.trade[d + 1, i]; g, n, done = F.outcome(b, d + 1, i, rule["hold"], stake, cost); low = H.place(-s[d:d + 1], np.isin(np.arange(len(b.names)), i)[None])[0, i] > .8
        days.append(dict(bought=str(b.days[d + 1]), done=done, companies=len(i), low_fifth=float(g[on & low].mean()), everyone=float(g[on].mean()), low_win=float((g[on & low] > 0).mean()), everyone_win=float((g[on] > 0).mean()), pool=float(n[on & ok].mean()), pool_win=float((n[on & ok] > 0).mean())))
        for j in best[b.trade[d + 1, best]]:
            e = int(np.flatnonzero(i == j)[0]); rows.append(dict(bought=str(b.days[d + 1]), ticker=str(b.names[j]), ratio=round(float(s[d, j]), 4), gross=float(g[e]), net=float(n[e]), done=done))
    return rows, days, nxt


def summary(rows, days):
    """只計已滿持有日數的交易。signal：最低五分之一比全部成分股多賺多少；pool：同一範圍隨便買一隻的平均結果。"""
    f, q = [x for x in rows if x["done"]], [x for x in days if x["done"]]; mean = lambda v: float(np.mean(v)) if len(v) else None
    return dict(finished=len(f), open=len(rows) - len(f), win=mean([x["net"] > 0 for x in f]), net=mean([x["net"] for x in f]), signal=mean([x["low_fifth"] - x["everyone"] for x in q]), signal_win=mean([x["low_win"] - x["everyone_win"] for x in q]), pool=mean([x["pool"] for x in q]), pool_win=mean([x["pool_win"] for x in q]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--shorts", required=True); ap.add_argument("--agent", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", help="只供試行"); a = ap.parse_args()
    f = json.load(open(f"{HERE}/results/win_rate_short.json"))["forward"]; b = D.load(a.data); start = a.start or f["start"]; first = int(np.searchsorted(b.days, start)) - BACK
    fetch([str(d) for d in b.days[first:]], a.shorts, a.agent); rows, days, nxt = record(b, shares(b, a.shorts, first), f, start, f["capital"])
    r = dict(updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), data_until=str(b.days[-1]), summary=summary(rows, days), next=nxt, trades=rows, days=days); json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1); print(r["data_until"], r["summary"], nxt)
