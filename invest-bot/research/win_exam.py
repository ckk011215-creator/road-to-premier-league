"""短線勝率研究：由候選之中選出最終版本，再做最後考試。規則見 WIN_RATE.md。

用法：python win_exam.py select --data win_data 的輸出 --preds win_model walk 的輸出      只讀到 2020 年底
      python win_exam.py final  --data 同上 --preds 同上                                  最終版本凍結之後才執行一次：2021 年起
"""
import argparse, json, os
import numpy as np, pandas as pd
import win_model as M, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); DEV, VAL, EXAM = (2003, 2012), (2013, 2020), "2021-01-01"
SETS = {"名次目標（9 個模型）": [n for n in M.MEMBERS if n.startswith("rank")], "風險調整目標（6 個模型）": [n for n in M.MEMBERS if n.startswith("adj")], "全部（15 個模型）": list(M.MEMBERS)}
POOLS = {"全部成分股": 1.0, "較平穩的一半": .5}         # 過去 60 日波動的名次上限


class Desk:
    """逐日估計：每日收市揀分數最高的 k 隻，t+1 日開市買入，各自持有 hold 日。日子重疊但數量多，雜訊比單一戶口細，用來比較候選。"""
    def __init__(self, path, preds, last=VAL[1], spans=None):
        self.tb = tb = M.Table(path); self.path, self.preds, self.spans = path, preds, spans or dict(dev=DEV, val=VAL); self.end = int(np.searchsorted(tb.days, f"{last + 1}-01-01")); self.calm = self.item("vol60"); pn = R.Panel(path, f"{last}-12-31"); n = pn.n
        flat = lambda a: np.concatenate([a[pn.t, pn.i], np.zeros(len(tb.t) - n, a.dtype)]); self.rise, self.high, self.bull = flat(pn.day_ret), flat(pn.high250), np.concatenate([pn.bull, np.zeros(len(tb.days) - pn.T, bool)])

    def item(self, name):
        return np.load(f"{self.path}/r_{name}.npy").astype(float)

    def vote(self, names):
        return M.vote(self.tb, [np.load(f"{self.preds}/{n}.npy") for n in names])

    def test(self, p, k=2, hold=20, pct=None, capital=None, bull=False):
        """p：逐格分數，愈高愈先買，空值代表不可以買。"""
        tb, y = self.tb, self.tb.y[hold]; base = R.costs()["ibkr"]; c = R.round_trip(k, *(base if pct is None else (pct, capital))); g = np.flatnonzero(np.isfinite(p) & tb.full & (tb.t < self.end - 2 - hold) & (self.bull[tb.t] | (not bull))); g = g[np.lexsort((-p[g], tb.t[g]))]; day = tb.t[g]; g = g[np.arange(len(g)) - np.searchsorted(day, day) < k]; r, year = np.asarray(y[g]), tb.year[tb.t[g]]; out = {}
        for part, (a, b) in self.spans.items():
            v = r[(year >= a) & (year <= b) & np.isfinite(r)]; e = v - c; out[part] = dict(trades=len(v), gross=float(v.mean()), gross_win=float((v > 0).mean()), net=float(e.mean()), net_win=float((e > 0).mean()), gain=float(e[e > 0].mean()), loss=float(e[e <= 0].mean()))
        return out

    def chance(self, seeds=20, **k):
        x = [self.test(np.random.default_rng(s).random(len(self.tb.t)), **k) for s in range(seeds)]; return {p: {m: float(np.mean([q[p][m] for q in x])) for m in x[0][p]} for p in x[0]}

    def current(self):
        return self.test(np.where(self.high & (self.rise > 0), self.rise, np.nan), k=5, hold=15, bull=True)

    def rules(self):
        f = lambda n: np.nan_to_num(self.item(n), nan=.5); only = lambda c, s: np.where(c, s, np.nan); up = self.item("sma200"); mix = -(f("ev_ret") + f("ev_gap") + f("skew60") + f("clv1")); new = self.high & (self.rise > 0); rnd = np.random.default_rng(2).random(len(self.tb.t))
        return {"創新高，買最平穩": only(new, -self.calm), "創新高，買當日升最多": only(new, self.rise), "近 5 日跌得最多": -self.item("ret5"), "上次大事反應最差": -(self.item("ev_ret") + f("ev_gap") * 1e-3), "上次大事跳空最差": -(self.item("ev_gap") + f("ev_ret") * 1e-3), "偏度最低": -self.item("skew60"), "四項有證據的資料合計": mix,
                "四項合計，較平穩的一半": only(self.calm <= .5, mix), "最平穩": -self.calm, "較平穩的一半之中隨機": only(self.calm <= .5, rnd), "平穩而且接近一年高位": f("high250") - self.calm}


def select(path, preds):
    d = Desk(path, preds); cur, rnd = d.current(), d.chance(); part = ("dev", "val"); out = dict(data_until=str(d.tb.days[d.end - 1]), current=cur, chance=rnd, rules={n: d.test(p) for n, p in d.rules().items()}, ai={}, single={})
    for s, names in SETS.items():
        v = d.vote(names)
        for q, cap in POOLS.items():
            out["ai"][f"{s}，{q}"] = d.test(np.where(d.calm <= cap, v, np.nan)) | dict(members=s, calm=cap)
    out["single"] = {n: d.test(np.load(f"{preds}/{n}.npy")) for n in M.MEMBERS}
    for x in [*out["rules"].values(), *out["ai"].values()]:
        x["score"] = 1e4 * x["val"]["net"] * (x["val"]["net_win"] - cur["val"]["net_win"]); x["beats_chance"] = all(x[p][m] > rnd[p][m] for p in part for m in ("net", "net_win"))
    best = lambda g: max((n for n in g if g[n]["beats_chance"]), key=lambda n: g[n]["score"], default=None); out["best_rule"], out["best_ai"] = best(out["rules"]), best(out["ai"]); return out


def show(n, x):
    print(f"{n:30s}", " | ".join(f"毛勝 {100 * x[p]['gross_win']:.1f} 淨勝 {100 * x[p]['net_win']:.1f} 淨 {100 * x[p]['net']:+.2f}% 贏 {100 * x[p]['gain']:+.1f} 輸 {100 * x[p]['loss']:+.1f}" for p in ("dev", "val")), f"| 分數 {x['score']:.1f} {'✓' if x['beats_chance'] else '✗'}" if "score" in x else "")


def versions(path, preds, frozen, until=None):
    """已凍結的應考版本。frozen：results/win_rate_final.json 的 versions。"""
    pn, tb = R.Panel(path, until), M.Table(path); item = lambda n: np.load(f"{path}/r_{n}.npy").astype(float); calm = pn.grid(item("vol60")); pools = {n: pn.full & (calm <= c) if c < 1 else pn.full for n, c in POOLS.items()}; out = {"現有模型": (pn.current(), "ibkr")}
    for n, v in frozen.items():
        p = M.vote(tb, [np.load(f"{preds}/{m}.npy") for m in SETS[v["members"]]]) if "members" in v else -(item("ev_gap") + np.nan_to_num(item("ev_ret"), nan=.5) * 1e-3)
        out[n] = (R.Version(pn.grid(-p), pools[v["pool"]], v["k"], v["hold"], pn.always, v["pool"]), v["cost"])
    return pn, out


def final(path, preds, frozen, dry=False):
    pn, v = versions(path, preds, frozen["versions"], f"{VAL[1]}-12-31" if dry else None); r = R.exam(pn, v, f"{VAL[0]}-01-01" if dry else EXAM); r["main"] = frozen["main"]; r["conditions"], r["passed"] = R.verdict(r, frozen["main"]); return r


def show_exam(r):
    f = lambda x: f"總回報 {100 * x['total']:+7.1f}% 每年 {100 * x['yearly']:+6.1f}% 最大跌幅 {100 * x['drawdown']:6.1f}% 宗數 {x['trades']:4.0f} 毛勝 {100 * x['gross_win']:.1f} 淨勝 {100 * x['net_win']:.1f} 每宗淨 {100 * x['net']:+.2f}% 贏 {100 * x['gain']:+.1f} 輸 {100 * x['loss']:+.1f}"
    print("時段", r["days"], "大市", {k: round(100 * v, 1) for k, v in r["index"].items()})
    for n, v in r["versions"].items():
        [print(f"{n:22s} {c:5s}{'*' if c == v['home'] else ' '}", f(v[c])) for c in ("ibkr", "free", "zero")]; [print("    贏到幾多隨機選股：", " ".join(f"{k} {100 * x:.0f}%" for k, x in v[q].items() if k != "control"), "｜對照：", v[q]["control"]) for q in ("beats", "beats_pool")]
    for k, v in r["chance"].items():
        print("隨機", k, "（5／50／90／95 百分位）", {m: [round(100 * q, 2) for q in v[m]] for m in ("total", "net_win", "net", "gross_win", "drawdown")})
    print("主版本：", r["main"], r["conditions"], "→", "有證據顯示改善" if r["passed"] else "未證明有用")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["select", "final"]); ap.add_argument("--data", required=True); ap.add_argument("--preds", required=True); ap.add_argument("--dry", action="store_true", help="用 2013 至 2020 年試行最後考試的程式，不碰 2021 年之後"); a = ap.parse_args()
    if a.stage == "select":
        r = select(a.data, a.preds); json.dump(r, open(f"{HERE}/results/win_rate_select.json", "w"), ensure_ascii=False, indent=1); print("數據只讀到", r["data_until"], "；2 注、持有 20 日、£160 模擬資金收費"); show("現有模型（5 注 15 日）", r["current"]); show("隨機選股", r["chance"])
        for g in ("rules", "ai", "single"):
            print("---", g); [show(n, x) for n, x in r[g].items()]
        print("規則版：", r["best_rule"], "；AI 版：", r["best_ai"])
    else:
        r = final(a.data, a.preds, json.load(open(f"{HERE}/results/win_rate_final.json")), a.dry); show_exam(r)
        if not a.dry:
            json.dump(r, open(f"{HERE}/results/win_rate_exam.json", "w"), ensure_ascii=False, indent=1)
