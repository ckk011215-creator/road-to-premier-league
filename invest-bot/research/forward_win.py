"""短線勝率模型的虛擬交易：用已凍結的 AI 模型、假錢及真實市價計分。規則及登記見 WIN_RATE.md。

一個戶口每 20 日只買賣兩隻，次數太少，看不出好壞。所以由第一日起，每個交易日都記錄一次當日會買的股票，
各自持有 20 個交易日，再與同一日「隨便買一隻成分股」的平均結果比較；另外記錄 AI 給全部成分股的評分與之後升跌的關係。
每次都由頭重新計算，不用保存狀態。這個程式不會連接券商，也不會落單。
用法：python stocks_data.py --raw 全新資料夾 --out 任意名稱.npz --start 2025-01-01      下載最新數據
      python win_data.py --raw 同一資料夾 --out 資料夾 --start 2018-06-01
      python forward_win.py --data 資料夾 --out win.json
"""
import argparse, datetime as dt, glob, gzip, hashlib, json, os
import lightgbm as lgb, numpy as np, pandas as pd
import win_data as D, win_exam as X, win_model as M, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); MODELS = f"{HERE}/models"; fees = np.vectorize(R.fee, otypes=[float])


def fingerprint(path=MODELS):
    """全部模型檔案的指紋，登記在 results/win_rate_final.json。改動任何一個，計分程式就會拒絕執行。"""
    h = hashlib.sha256()
    for f in sorted(glob.glob(f"{path}/*.txt.gz")):
        h.update(os.path.basename(f).encode()); h.update(gzip.open(f).read())
    return h.hexdigest()


def predict(tb, k, path=MODELS):
    """每個模型各自預測，再把當日名次平均。k：要預測的逐格編號。"""
    Q, t, out = tb.matrix(k), tb.t[k], []
    for f in sorted(glob.glob(f"{path}/*.txt.gz")):
        out.append(pd.Series(lgb.Booster(model_str=gzip.open(f, "rt").read()).predict(Q, num_threads=2)).groupby(t).rank(pct=True).to_numpy())
    return np.mean(out, axis=0)


def outcome(b, t, i, hold, stake, cost):
    """t 日開市買入 i（可以是一批），持有 hold 日。未滿日數的，用最新收市價計。傳回（未扣費回報, 扣費後回報, 是否已完成）。"""
    T, end = len(b.days), t + hold; done = end < T; at = lambda d: np.where(np.isfinite(b.AO[d, i]), b.AO[d, i], b.AC[d, i]).astype(float); p = at(end) if done else b.AC[T - 1, i].astype(float); g = p / at(t) - 1; last = b.PX[min(end, T - 1), i]
    return g, g - (fees(stake, stake / b.PX[t, i], *cost) + fees(stake * (1 + g), stake * (1 + g) / last, *cost)) / stake, done


def record(b, tb, rule, start, capital, score=predict):
    """逐日記錄。每宗都扣除買賣兩邊的收費，次日停牌的不買。"""
    first, T = int(np.searchsorted(b.days, start)), len(b.days); k = tb.rows(range(first - 1, T)); s, calm = score(tb, k), np.load(f"{tb.path}/r_vol60.npy", mmap_mode="r")[k]; cost = R.costs(capital)["ibkr"]; stake = cost[1] / rule["k"]; rows, days, nxt = [], [], None
    for d in range(first - 1, T):
        m = np.flatnonzero((tb.t[k] == d) & tb.full[k]); i = tb.i[k][m]; ok = calm[m] <= X.POOLS[rule["pool"]]; best = i[ok][np.argsort(-s[m][ok], kind="stable")[:rule["k"]]]
        if d + 1 == T:
            nxt = dict(after=str(b.days[d]), buy=[str(b.names[j]) for j in best]); break
        on = b.trade[d + 1, i]; g, n, done = outcome(b, d + 1, i, rule["hold"], stake, cost); rank = lambda v: pd.Series(v).rank().to_numpy()
        days.append(dict(bought=str(b.days[d + 1]), done=done, others=float(n[on].mean()), others_win=float((n[on] > 0).mean()), pool=float(n[on & ok].mean()), pool_win=float((n[on & ok] > 0).mean()), link=float(np.corrcoef(rank(s[m][on]), rank(g[on]))[0, 1])))
        for j in best[b.trade[d + 1, best]]:
            e = int(np.flatnonzero(i == j)[0]); rows.append(dict(bought=str(b.days[d + 1]), ticker=str(b.names[j]), gross=float(g[e]), net=float(n[e]), done=done))
    return rows, days, nxt


def summary(rows, days):
    """只計已滿持有日數的交易。link：AI 評分與之後升跌的名次相關，0 代表沒有預測能力。"""
    f, q = [x for x in rows if x["done"]], [x for x in days if x["done"]]; mean = lambda v: float(np.mean(v)) if len(v) else None
    return dict(finished=len(f), open=len(rows) - len(f), win=mean([x["net"] > 0 for x in f]), net=mean([x["net"] for x in f])) | {k: mean([x[k] for x in q]) for k in ("others", "others_win", "pool", "pool_win", "link")}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", help="只供試行"); a = ap.parse_args()
    reg = json.load(open(f"{HERE}/results/win_rate_final.json")); f = reg["forward"]
    if fingerprint() != f["models"]:
        raise SystemExit("模型檔案與登記的不同，拒絕計分")
    b, tb = D.load(a.data), M.Table(a.data); rows, days, nxt = record(b, tb, reg["versions"][reg["main"]], a.start or f["start"], f["capital"])
    r = dict(updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), data_until=str(b.days[-1]), summary=summary(rows, days), next=nxt, trades=rows, days=days); json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1); print(r["data_until"], r["summary"], nxt)
