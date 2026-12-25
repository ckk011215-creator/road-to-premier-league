"""第一百二十八輪：定期按最近的成績重新揀模型，有沒有用。規則在計算之前寫在 WIN_RATE.md。
用法：python win_yearly.py walk --data 資料夾 --out 資料夾 --span short 或 long
      python win_yearly.py judge
short：2009-09 至 2026，六種揀股方法；long：1996-07 至 2026，沒有沽空數據，五種揀股方法。
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_yearly.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_map as M, win_order as X, win_rate as R, win_ruler as U, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SPANS = {"short": H.FIRST, "long": "1996-07-01"}; COST, LEAST = .001, .01                          # COST：每次換模型，一買一賣的收費
SHORT = "沽空比例最低"; SELLS = {"持有滿 60 日": X.BASE, "持有滿 20 日": M.SHORT, "新賣法": X.PICK, "短炒賣法": X.FAST}; NOW = f"{SHORT}，新賣法"
WALKS = {"每年揀過去 1 年最好的": ("年", 1), "每年揀過去 3 年最好的": ("年", 3), "每年揀由開始至今最好的": ("年", None), "每月揀過去 12 個月最好的": ("月", 12)}; EVEN, BEST, INDEX = "全部模型平均投入，每年調整一次", "事後才知道最好的一個（實際做不到）", "標準普爾 500 指數（連股息）"


def merge(r):
    p = f"{HERE}/results/win_rate_yearly.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def styles(pn, can, vol, short=None):
    """每種揀股方法的評分，愈低愈先買；全部只用當日或之前的資料。另外傳回全部方法都有評分的公司。"""
    C = pd.DataFrame(pn.AC); r = {} if short is None else {SHORT: short}; r |= {"追一年升勢": (C.shift(252) / C.shift(21)).to_numpy(), "追一個月升勢": (C.shift(21) / C).to_numpy(), "撈底": (C / C.shift(20)).to_numpy(), "波動最小": vol}; return r, can & np.logical_and.reduce([np.isfinite(v) for v in r.values()])


def curves(pn, r, can, i0, seed=19):
    """每個開始日、每個模型的每日戶口總值；未開始之前是 1。傳回（模型名稱, 開始日 × 模型 × 日）。"""
    names = [f"{s}，{w}" for s in (*r, "隨便買") for w in SELLS]; V = np.ones((len(U.STARTS), len(names), pn.T))
    for a, j in enumerate(U.STARTS):
        luck = np.random.default_rng([105, seed, a]).random(can.shape)
        for b, (s, rule) in enumerate((s, rule) for s in (*r, None) for rule in SELLS.values()):
            g, d, c = X.days(rule, 1); V[a, b, i0 + j:] = X.account(pn, X.plan(pn, luck if s is None else r[s], can, i0 + j, g, d, c), i0 + j)
    return names, V


def points(days, i0, unit, wait=120):
    """每年（或每月）最後一個交易日，由買齊股票之後開始；最後一點是數據的最後一日。"""
    n = 4 if unit == "年" else 7; k = np.array([d[:n] for d in days]); e = np.flatnonzero(np.r_[k[1:] != k[:-1], True]); return e[e >= i0 + wait]


def walk(V, pts, look, first, cost=COST):
    """V：模型 × 日。每到 pts 的一日收市，揀過去 look 個時段（None：由第一點至今）升得最多的模型，一直用到下一點。傳回（由第一次揀選起的每日總值, 每次揀中哪一個）。"""
    now, path, chosen = 1., [np.ones(1)], []
    for k in range(first, len(pts) - 1):
        a, b = pts[k], pts[k + 1]; c = int(np.argmax(V[:, a] / V[:, pts[0 if look is None else k - look]])); now *= 1 - cost if chosen and c != chosen[-1] else 1; path.append(now * V[c, a + 1:b + 1] / V[c, a]); now = path[-1][-1]; chosen.append(c)
    return np.concatenate(path), chosen


def even(V, pts, first):
    now, path = 1., [np.ones(1)]
    for a, b in zip(pts[first:-1], pts[first + 1:]):
        path.append(now * (V[:, a + 1:b + 1] / V[:, [a]]).mean(0)); now = path[-1][-1]
    return np.concatenate(path)


def tell(v):
    return dict(yearly=float(v[-1] ** (252 / (len(v) - 1)) - 1), drawdown=float((v / np.maximum.accumulate(v) - 1).min()))


def keep(V, pts, first):
    """今年的排名，下一年還剩多少：每兩個相連年份的名次相關，以及今年第一名在下一年的名次（1 是最好）。"""
    G = V[:, pts[1:]] / V[:, pts[:-1]]; rank = pd.DataFrame(-G).rank().to_numpy(); c = [float(np.corrcoef(rank[:, k], rank[:, k + 1])[0, 1]) for k in range(rank.shape[1] - 1)]; return float(np.mean(c)), float(np.mean([rank[np.argmin(rank[:, k]), k + 1] for k in range(rank.shape[1] - 1)]))


def compare(names, V, days, i0, m):
    year, month = points(days, i0, "年"), points(days, i0, "月"); start = year[3]; at = {"年": (year, 3), "月": (month, int(np.flatnonzero(month == start)[0]))}; r, picked, same = {}, {}, []
    for a, v in enumerate(V):
        put = lambda n, x: r.setdefault(n, []).append(tell(x))
        for n, (unit, look) in WALKS.items():
            pts, first = at[unit]; path, c = walk(v, pts, look, first); put(n, path); put(f"{n}，但第一次揀了就不再改", v[c[0], start:] / v[c[0], start]); r[n][-1] |= dict(changes=float(np.count_nonzero(np.diff(c))), times=len(c))
            if a == 0 and unit == "年":
                picked[n] = {days[p][:4]: names[q] for p, q in zip(pts[first + 1:], c)}
        put(EVEN, even(v, year, 3)); put(BEST, max((x[start:] / x[start] for x in v), key=lambda x: x[-1])); put(INDEX, m[start:] / m[start]); same.append(keep(v, year, 3))
        if NOW in names:
            put(f"現有做法：{NOW}（看過全部歷史才揀出）", v[names.index(NOW), start:] / v[names.index(NOW), start])
    return dict(成績={n: {k: float(np.median([x[k] for x in v])) for k in v[0]} for n, v in r.items()}, 每年揀中的例子=picked, 今年與下一年的名次相關=float(np.mean([x[0] for x in same])), 今年第一名在下一年的平均名次=float(np.mean([x[1] for x in same])), 模型數目=len(names), 由=str(days[start]))


def judge(r):
    """登記的標準：兩段時間都要符合，才算定期改模型有用。"""
    ok = lambda base: all(sum(r[s]["成績"][n]["yearly"] >= r[s]["成績"][base(n)]["yearly"] + LEAST for n in WALKS) >= 3 for s in SPANS); c = {"四種改法之中最少三種，每年高過全部模型平均投入最少 1 點": ok(lambda n: EVEN), "四種改法之中最少三種，每年高過第一次揀了就不再改最少 1 點": ok(lambda n: f"{n}，但第一次揀了就不再改")}; return dict(checks={k: bool(v) for k, v in c.items()}, result="有用" if all(c.values()) else "沒有證據有用")


def run(data, out, span):
    pn = R.Panel(data, None); can = B.fair(data)(pn); vol = pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)); r, can = styles(pn, can, vol, M.scores(pn, out)[1][0] if span == "short" else None); i0 = int(np.searchsorted(pn.days, SPANS[span])); names, V = curves(pn, r, can, i0); return compare(names, V, pn.days, i0, pn.AC[:, pn.spy].astype(float))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["walk", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(SPANS)); a = ap.parse_args()
    r = dict(judged=judge(json.load(open(f"{HERE}/results/win_rate_yearly.json")))) if a.stage == "judge" else {a.span: run(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
