"""「低沽空版」的虛擬交易：假錢、真實市價。規則及登記見 WIN_RATE.md「低沽空版的虛擬交易」。

做法：在標普 500 成分股較平穩的一半之中，撇除過去 15 日幾乎不動的，買過去 20 日場外沽空比例最低的 2 隻，次日開市買入，持有滿日數後在開市賣出。
同一批買入會用兩種持有日數（60 日及 20 日）計算成績，並記下買入前標普 500 是否高於 200 日線，所以只需要一份紀錄就可以比較幾個版本。另有兩個參考版本：盤中升 5% 就賣，否則持有滿 60 日；短炒版，盤中升 4% 就賣，否則持有滿 20 日，IBKR 及免佣券商兩種收費都計。
籃子版（參考）：每日把沽空比例最低的 10 隻及 20 隻當作一批，每隻金額相同，免佣券商，持有滿 60 日，整批合計才算賺蝕；對照是同一範圍每間公司各買一份。
整籃止賺（參考）：每日把沽空比例最低的 10 隻當作一籃，收市時整籃升幅達到 3%，下一個開市全部賣出，否則持有滿 60 日；對照是同一範圍隨機抽 10 隻，用同一個賣出方法。
觀察欄 market：當日全部成分股的沽空比例平均，與過去 250 日比較是高於（正數）還是低於（負數）平常。只作記錄，不影響買賣。
一個戶口每年只買賣幾次，次數太少，所以每個交易日都記錄一次當日會買的股票；另外記錄沽空比例最低的五分之一與全部成分股的分別，即是訊號本身。
每次都由頭重新計算，不用保存狀態。這個程式不會連接券商，也不會落單。
用法：python stocks_data.py --raw 全新資料夾 --out 任意名稱.npz --start 2025-01-01      下載最新股價
      python win_data.py --raw 同一資料夾 --out 資料夾 --start 2018-06-01
      python forward_short.py --data 資料夾 --shorts 存放沽空檔案的資料夾 --agent "程式名稱" --out short.json
"""
import argparse, datetime as dt, json, os
import numpy as np
import forward_win as F, win_data as D, win_filings as S, win_rate as R, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); BACK = 20 + 249                 # 第一個訊號日之前要多少個交易日的沽空數據（連訊號日在內）：選股要 20 日，觀察欄要再多 249 日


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


def quick(b, t, i, hold, take, stake, cost):
    """止賺的參考版本：盤中升到 take 就賣出，否則持有滿 hold 日。傳回（未扣費回報, 扣費後回報, 持有日數, 是否已賣出）。"""
    T = len(b.days); g, _, done = F.outcome(b, t, i, hold, stake, cost); g, held, sold = np.array(g, float), np.full(len(i), min(hold, T - t)), np.full(len(i), done)
    for n, j in enumerate(i):
        p = float(b.AO[t, j] if np.isfinite(b.AO[t, j]) else b.AC[t, j]); hit = Y.target(b, t, min(t + hold, T), j, p, take, 0)
        if hit:
            g[n], held[n], sold[n] = hit[1] / p - 1, hit[0] - t + 1, True
    last = b.PX[np.minimum(t + held, T - 1), i]; return g, g - (F.fees(stake, stake / b.PX[t, i], *cost) + F.fees(stake * (1 + g), stake * (1 + g) / last, *cost)) / stake, held, sold



def together(b, t, i, goal, hold):
    """整籃止賺：t 日開市買入 i（每隻金額相同），收市時整籃升幅達到 goal，下一個開市全部賣出，否則持有滿 hold 日。未賣出的用最新收市價計。傳回（未扣費回報, 持有日數, 是否已賣出）。"""
    T = len(b.days); price = lambda d: np.where(np.isfinite(b.AO[d, i]), b.AO[d, i], b.AC[d, i]).astype(float); p = price(t); gain = (b.AC[t:min(t + hold, T), i] / p).mean(1); hit = np.flatnonzero(gain[:hold - 1] - 1 >= goal); x = t + (int(hit[0]) + 1 if len(hit) else hold)
    return (float((price(x) / p).mean()) - 1, x - t, True) if x < T else (float(gain[-1]) - 1, T - t, False)


def record(b, short, rule, start, capital):
    """逐日記錄。每宗都扣除買賣兩邊的收費，次日停牌的不買。訊號：沽空比例最低的五分之一減去全部成分股（未扣費，兩邊相同）。"""
    first, T = int(np.searchsorted(b.days, start)), len(b.days); s, moves = H.ratio(short, rule["days"], rule["need"]), H.moving(b.AC); calm = H.place(D.roll(b.R, 60).std().to_numpy(), b.full) <= .5; cost = R.costs(capital)["ibkr"]; stake = cost[1] / rule["k"]; fast, basket, goal = rule["fast"], rule["basket"], rule["goal"]; side = R.round_trip(2, *R.costs(capital)["free"]) / 2; mood = [round(float(z), 3) if np.isfinite(z) else None for z in H.unusual(b.full, s)]; rows, days, nxt = [], [], None
    m = b.AC[:, b.spy].astype(float); up = [bool(m[d] > m[d - 199:d + 1].mean()) for d in range(first - 1, T)]
    for d in range(first - 1, T):
        i = np.flatnonzero(b.full[d] & np.isfinite(s[d])); ok = (calm & moves)[d, i]; many = i[ok][np.argsort(s[d, i][ok], kind="stable")[:max(basket["sizes"])]]; best = many[:rule["k"]]
        if d + 1 == T:
            nxt = dict(after=str(b.days[d]), up=up[d - first + 1], market=mood[d], buy=[str(b.names[j]) for j in best], basket=[str(b.names[j]) for j in many]); break
        on = b.trade[d + 1, i]; low = H.place(-s[d:d + 1], np.isin(np.arange(len(b.names)), i)[None])[0, i] > .8; day = dict(bought=str(b.days[d + 1]), up=up[d - first + 1], market=mood[d], companies=len(i)); buy = {j: dict(bought=day["bought"], up=day["up"], market=day["market"], ticker=str(b.names[j]), ratio=round(float(s[d, j]), 4)) for j in best[b.trade[d + 1, best]]}
        for h in rule["holds"]:
            g, n, done = F.outcome(b, d + 1, i, h, stake, cost); day[str(h)] = dict(done=done, low_fifth=float(g[on & low].mean()), everyone=float(g[on].mean()), low_win=float((g[on & low] > 0).mean()), everyone_win=float((g[on] > 0).mean()), pool=float(n[on & ok].mean()), pool_win=float((n[on & ok] > 0).mean()))
            for j, x in buy.items():
                e = int(np.flatnonzero(i == j)[0]); x[str(h)] = dict(gross=float(g[e]), net=float(n[e]), done=done)
        g, n, held, sold = quick(b, d + 1, i, rule["holds"][0], rule["take"], stake, cost); day["take"] = dict(done=day[str(rule["holds"][0])]["done"], pool=float(n[on & ok].mean()), pool_win=float((n[on & ok] > 0).mean()))
        for j, x in buy.items():
            e = int(np.flatnonzero(i == j)[0]); x["take"] = dict(gross=float(g[e]), net=float(n[e]), held=int(held[e]), sold=bool(sold[e]), done=day["take"]["done"])
        x = {w: quick(b, d + 1, i, fast["hold"], fast["take"], stake, R.costs(capital)[w]) for w in fast["cost"]}; done = d + 1 + fast["hold"] < T; day["fast"] = dict(done=done) | {w: dict(pool=float(v[1][on & ok].mean()), pool_win=float((v[1][on & ok] > 0).mean())) for w, v in x.items()}
        for j, y in buy.items():
            e = int(np.flatnonzero(i == j)[0]); g, _, held, sold = x[fast["cost"][0]]; y["fast"] = dict(gross=float(g[e]), held=int(held[e]), sold=bool(sold[e]), done=done) | {w: float(v[1][e]) for w, v in x.items()}
        n, done = F.outcome(b, d + 1, i, basket["hold"], stake, R.costs(capital)[basket["cost"]])[1:]; day["basket"] = dict(done=done, tickers=[str(b.names[j]) for j in many], pool=float(n[on & ok].mean())) | {str(k): float(n[on & np.isin(i, many[:k])].mean()) for k in basket["sizes"]}
        pool = i[on & ok]; keep = lambda g: float((1 - side) ** 2 * (1 + g) - 1); g, held, sold = together(b, d + 1, i[on & np.isin(i, many[:goal["size"]])], goal["rise"], goal["hold"]); luck = np.random.default_rng(int(day["bought"].replace("-", ""))); q = [keep(together(b, d + 1, luck.choice(pool, goal["size"], replace=False), goal["rise"], goal["hold"])[0]) for _ in range(goal["draws"])]
        day["goal"] = dict(done=d + 1 + goal["hold"] < T, sold=sold, held=held, net=keep(g), luck=float(np.mean(q)), luck_win=float(np.mean(np.array(q) > 0)))
        days.append(day); rows += buy.values()
    return rows, days, nxt


def summary(rows, days, holds):
    """每種持有日數各自計算，只計已滿日數的交易。signal：最低五分之一比全部成分股多賺多少；pool：同一範圍隨便買一隻的平均結果；up：只計標普 500 高於 200 日線的買入日。
    take：止賺參考版本。done 是整批已滿日數；先賣出的一定是賺錢的，所以未滿日數的批次一律不計入勝率。
    fast：短炒參考版本，兩種收費分開計算。
    basket：籃子版，每批合計才算賺蝕；pool 是同一範圍每間公司各買一份。
    goal：整籃止賺，luck 是隨機抽的對照。先賣出的多數賺錢，所以未滿日數的批次一律不計。
    market：按買入前全市場沽空比例低於或高於平常分開計算最長的一種持有日數，只作觀察。"""
    mean = lambda v: float(np.mean(v)) if len(v) else None; r = {}
    for h in map(str, holds):
        f, q = [x for x in rows if x[h]["done"]], [x[h] for x in days if x[h]["done"]]; u = [x[h]["net"] for x in f if x["up"]]
        r[h] = dict(finished=len(f), open=len(rows) - len(f), win=mean([x[h]["net"] > 0 for x in f]), net=mean([x[h]["net"] for x in f]), up_win=mean([v > 0 for v in u]), up_net=mean(u), signal=mean([x["low_fifth"] - x["everyone"] for x in q]), signal_win=mean([x["low_win"] - x["everyone_win"] for x in q]), pool=mean([x["pool"] for x in q]), pool_win=mean([x["pool_win"] for x in q]))
    f, q = [x["take"] for x in rows if x["take"]["done"]], [x["take"] for x in days if x["take"]["done"]]
    r["take"] = dict(finished=len(f), open=len(rows) - len(f), win=mean([x["net"] > 0 for x in f]), net=mean([x["net"] for x in f]), held=mean([x["held"] for x in f]), pool=mean([x["pool"] for x in q]), pool_win=mean([x["pool_win"] for x in q])); h = str(max(holds)); r["market"] = {}
    f, q = [x["fast"] for x in rows if x["fast"]["done"]], [x["fast"] for x in days if x["fast"]["done"]]; ways = [w for w in (days[0]["fast"] if days else {}) if w != "done"]
    r["fast"] = dict(finished=len(f), open=len(rows) - len(f), held=mean([x["held"] for x in f])) | {w: dict(win=mean([x[w] > 0 for x in f]), net=mean([x[w] for x in f]), pool=mean([x[w]["pool"] for x in q]), pool_win=mean([x[w]["pool_win"] for x in q])) for w in ways}
    q = [x["basket"] for x in days if x["basket"]["done"]]; r["basket"] = dict(finished=len(q), open=len(days) - len(q)) | {k: dict(win=mean([x[k] > 0 for x in q]), net=mean([x[k] for x in q])) for k in (days[0]["basket"] if days else {}) if k not in ("done", "tickers")}
    q = [x["goal"] for x in days if x["goal"]["done"]]; r["goal"] = dict(finished=len(q), open=len(days) - len(q), win=mean([x["net"] > 0 for x in q])) | {k: mean([x[k] for x in q]) for k in ("net", "held", "luck", "luck_win")}
    for name, side in (("低於平常", -1), ("高於平常", 1)):
        f, q = ([x[h] for x in v if x[h]["done"] and x["market"] is not None and (1 if x["market"] > 0 else -1) == side] for v in (rows, days)); r["market"][name] = dict(finished=len(f), win=mean([x["net"] > 0 for x in f]), net=mean([x["net"] for x in f]), pool=mean([x["pool"] for x in q]), pool_win=mean([x["pool_win"] for x in q]))
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--shorts", required=True); ap.add_argument("--agent", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", help="只供試行"); a = ap.parse_args()
    f = json.load(open(f"{HERE}/results/win_rate_short.json"))["forward"]; b = D.load(a.data); start = a.start or f["start"]; first = int(np.searchsorted(b.days, start)) - BACK
    fetch([str(d) for d in b.days[first:]], a.shorts, a.agent); rows, days, nxt = record(b, shares(b, a.shorts, first), f, start, f["capital"])
    r = dict(updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), data_until=str(b.days[-1]), summary=summary(rows, days, f["holds"]), next=nxt, trades=rows, days=days); json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1); print(r["data_until"], r["summary"], nxt)
