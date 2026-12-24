"""短線勝率研究，第十二至十六輪改進。規則見 WIN_RATE.md「第十二至十六輪改進」。

用法：python win_next.py windows --data win_data 的輸出 --out win_filings 的輸出      第十二輪：沽空比例用多少日計算
      python win_next.py recheck …                                                第十三輪：每 20 日檢查一次，不再合格就賣出
      python win_next.py dip …                                                    第十四輪：在沽空比例低的股票之中，買剛剛回落的
      python win_next.py crowd …                                                  第十五輪：整個市場的沽空比例
      python win_next.py notices …                                                第十六輪：公司公告（8-K）
每個階段都把每一個交易日當作買入日，結果寫入 results/win_rate_next.json。
"""
import argparse, fcntl, gzip, json, os, warnings
from datetime import date
import numpy as np, pandas as pd
import win_data as D, win_filings as F, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); COST = R.round_trip(2, *R.costs()["ibkr"])                       # £160 分 2 注，一買一賣的收費
OLD, NEW = "2009-09 至 2018-07", "2018-08 至 2026"; TWO = {OLD: (H.FIRST, H.MIDDLE), NEW: ("2018-08-30", H.LAST)}      # 揀選段、確認段
WINDOWS, NOW = (5, 10, 20, 40, 60), "現有"
KEEP = {"最低 10% 才續揸": .1, "最低 20% 才續揸": .2, "最低 30% 才續揸": .3}
KINDS = {"1.01": "重大合約", "1.02": "終止合約", "2.01": "完成收購或出售", "2.03": "新增債務", "2.05": "重組裁員", "2.06": "資產減值", "3.02": "發新股", "3.03": "股東權利改動", "5.02": "董事或高層變動", "5.03": "修改章程", "5.07": "股東投票", "7.01": "自願披露", "8.01": "其他事項"}
NOTICES = {"2004-10 至 2018-07": ("2004-10-01", H.MIDDLE), NEW: (H.MIDDLE, H.LAST)}


class Pool:
    """現有低沽空版可以選的公司：標普 500 成分股之中較平穩的一半、不是幾乎不動、有沽空數據。"""
    def __init__(self, data, out, holds=(20, 40, 60)):
        self.b = b = D.load(data); self.S = np.load(f"{out}/short.npy").astype(float); self.short = H.ratio(self.S); self.vol, self.moves = D.roll(b.R, 60).std().to_numpy(), H.moving(b.AC)
        self.can = b.full & (H.place(self.vol, b.full) <= .5) & self.moves & np.isfinite(self.short); self.y = {h: D.forward(b, h).astype(float) for h in holds}

    def group(self, hold, can=None, score=None):
        return H.Group(self.b.days, self.can if can is None else can, self.y[hold], self.short if score is None else score, self.vol, self.moves, hold)

    def buy(self, hold, can=None, score=None, need=30):
        """每個交易日買評分最低的 2 隻，與同一日全部可以選的公司比較，已扣費。"""
        return H.each_day(self.group(hold, can, score), 2, COST, TWO, hold, need=need)


def inside(days, spans):
    return {n: (days >= a) & (days < b) for n, (a, b) in spans.items()}


# ---------------------------------------------------------------- 第十二輪

def windows(p):
    short = {n: H.ratio(p.S, n, int(np.ceil(.75 * n))) for n in WINDOWS}; can = p.can & np.logical_and.reduce([np.isfinite(x) for x in short.values()]); r = {}
    for n, s in short.items():
        r[f"{n} 日"] = {}
        for h in (60, 20):
            d = p.group(h, can, s).gap(); r[f"{n} 日"][f"持有 {h} 日"] = dict(fifth={k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], h)) for k, z in inside(p.b.days, TWO).items()}, two=p.buy(h, can, s))
    return r | dict(verdict=steadiest(r))


def steadiest(r):
    """第十二輪登記的規則。"""
    x = {n: v["持有 60 日"] for n, v in r.items()}; best = max(x, key=lambda n: x[n]["fifth"][OLD]["t"]); a, b = x[best], x["20 日"]
    return decide(best, "20 日", {"最低五分之一的額外回報較高": a["fifth"][NEW]["extra"] > b["fifth"][NEW]["extra"], "2 隻的勝率較高": a["two"][NEW]["net_win"] > b["two"][NEW]["net_win"], "2 隻的每宗平均較高": a["two"][NEW]["net"] > b["two"][NEW]["net"]})


def decide(best, now, checks):
    return dict(chosen=best, checks=checks, result="有改善，值得用新數據驗證" if best != now and all(checks.values()) else "保留現有做法")


# ---------------------------------------------------------------- 第十三輪

def leave(low, t, i):
    """t 日收市決定買入 i；持有滿 20 日及 40 日時檢查當日收市的資料，不合格就在下一個開市賣出。傳回持有日數。low：當日收市時是否仍然合格。"""
    return np.where(~low[t + 20, i], 20, np.where(~low[t + 40, i], 40, 60))


def recheck(p):
    b, g, rank = p.b, p.group(60), H.place(-p.short, p.can); t, i = g.pick(g.short, g.can, 2); ok = (np.bincount(t, minlength=len(b.days)) == 2)[t] & (g.can.sum(1) > 30)[t] & (b.days[t] >= H.FIRST); t, i = t[ok], i[ok]
    net = {h: p.y[h][t, i] - COST for h in p.y}; hold = {NOW: np.full(len(t), 60), "揸滿 40 日": np.full(len(t), 40), "揸滿 20 日": np.full(len(t), 20)} | {n: leave(rank > 1 - x, t, i) for n, x in KEEP.items()}; r = {}
    for n, h in hold.items():
        v = np.select([h == 20, h == 40], [net[20], net[40]], net[60]); r[n] = {}
        for k, z in inside(b.days, TWO).items():
            m = z[t]; share = {int(q): float((h[m] == q).mean()) for q in (20, 40, 60)}; gap = np.bincount(t[m], (v - net[60])[m] / 2, len(b.days)); gap = np.where(np.bincount(t[m], minlength=len(b.days)) > 0, gap, np.nan)[z]
            r[n][k] = dict(net_win=float((v[m] > 0).mean()), net=float(v[m].mean()), days=float(h[m].mean()), per_day=float(v[m].mean() / h[m].mean()), share=share, blind=float(sum(s * net[q][m].mean() for q, s in share.items())), change=float((v - net[60])[m].mean()), change_t=H.apart(gap, 60) if n != NOW else 0., trades=int(m.sum()))
    return r | dict(verdict=quickest(r))


def quickest(r):
    """第十三輪登記的規則：勝率不可以低超過 3 點，選每日平均回報最高的。"""
    fine = lambda n, k: r[n][k]["net_win"] >= r[NOW][k]["net_win"] - .03; ok = [n for n in KEEP if fine(n, OLD)]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: r[n][OLD]["per_day"]); return decide(best, NOW, {"每日平均回報不低於現有": r[best][NEW]["per_day"] >= r[NOW][NEW]["per_day"], "勝率沒有低超過 3 點": fine(best, NEW)})


# ---------------------------------------------------------------- 第十四輪

def dip(p):
    low = H.place(-p.short, p.can) > .9; r = {}; C = pd.DataFrame(p.b.AC.astype(float))
    for h in (20, 60):
        x = {NOW: p.buy(h)} | {f"過去 {n} 日跌得最多": p.buy(h, p.can & low & np.isfinite(back), back, need=10) for n in (5, 20) for back in [(C / C.shift(n) - 1).to_numpy()]}; best = max(list(x)[1:], key=lambda n: x[n][OLD]["net"]); a, c = x[best][NEW], x[NOW][NEW]
        r[f"持有 {h} 日"] = x | dict(verdict=decide(best, NOW, {"勝率高於現有": a["net_win"] > c["net_win"], "每宗平均高於現有": a["net"] > c["net"], "兩者都高於同一份名單的平均": a["net_win"] > a["pool_win"] and a["net"] > a["pool_net"]}))
    return r


# ---------------------------------------------------------------- 第十五輪

def unusual(p, n=250):
    """每日全部成分股的沽空比例平均，與自己過去 n 日比較：高於平常是正數，低於平常是負數。只用當日或之前的數據。"""
    x = np.where(p.b.full, p.short, np.nan); m = pd.Series(np.where(np.isfinite(x).sum(1) > 100, np.nansum(x, 1) / np.maximum(np.isfinite(x).sum(1), 1), np.nan)); return ((m - m.rolling(n).mean()) / m.rolling(n).std()).to_numpy()


def crowd(p):
    z = unusual(p)[:, None]; r = {n: p.buy(60, p.can & gate) for n, gate in (("任何時候", np.isfinite(z)), ("低於平常才買", z < 0), ("高於平常才買", z > 0))}; best = max(list(r)[1:], key=lambda n: r[n][OLD]["net"]); a, c = r[best][NEW], r["任何時候"][NEW]
    return r | dict(verdict=decide(best, NOW, {"勝率高至少 2 點": a["net_win"] >= c["net_win"] + .02, "每宗平均較高": a["net"] > c["net"], "隨便買的每宗平均亦較高": a["pool_net"] > c["pool_net"]}))


# ---------------------------------------------------------------- 第十六輪

def recent(names, days, out, n=20, since="2004-08-23"):
    """每類公告：t 日收市時，公司過去 n 個交易日之內有沒有公布（與業績同一份的不計）。傳回（{類別: 日 × 公司}, 有公告名單的公司）。"""
    no = np.array([date.fromisoformat(str(d)).toordinal() for d in days]); T = len(days); hit = {k: np.zeros((T, len(names)), bool) for k in KINDS}; listed = np.zeros(len(names), bool); who = F.companies()
    for j, name in enumerate(names):
        ids = who.get(str(name), []); listed[j] = bool(ids)
        for q, (cik, start) in enumerate(ids):
            until = ids[q + 1][1] if q + 1 < len(ids) else "9999"
            for form, filed, _, when, items in json.load(gzip.open(f"{out}/lists/{cik}.json.gz"))["rows"]:
                kinds = (items or "").split(",")
                if form == "8-K" and max(since, start) <= filed < until and "2.02" not in kinds:
                    k = F.first_close(when, no)
                    for x in kinds:
                        if x in hit:
                            hit[x][k:k + n, j] = True
    return hit, listed


def notices(p, out):
    b = p.b; hit, listed = recent(b.names, b.days, out); y = {h: D.forward(b, h).astype(float) for h in (20, 60)}; r = {}
    for k, name in KINDS.items():
        r[name] = {}
        for h, v in y.items():
            can = b.full & listed & np.isfinite(v); can[len(b.days) - h - 2:] = False; m = can & hit[k]; n, c = can.sum(1), m.sum(1); d, w = (np.where((c > 4) & (n > 100), np.where(m, u, 0).sum(1) / np.maximum(c, 1) - np.where(can, u, 0).sum(1) / np.maximum(n, 1), np.nan) for u in (v, (v > 0).astype(float)))
            r[name][f"持有 {h} 日"] = {s: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], h), win=float(np.nanmean(w[z])), days=int(np.isfinite(d[z]).sum()), companies=float(c[z & np.isfinite(d)].mean())) if np.isfinite(d[z]).sum() > 250 else None for s, z in inside(b.days, NOTICES).items()}
    return r | dict(verdict=found(r))


def found(r):
    """第十六輪登記的規則：揀選段的 t 值絕對值達到 2.5；確認段方向相同，而且達到 2。"""
    a, b = NOTICES; x = {n: v["持有 20 日"] for n, v in r.items()}; first = [n for n, v in x.items() if v[a] and abs(v[a]["t"]) >= 2.5]; return dict(chosen=first, passed=[n for n in first if x[n][b] and x[n][a]["t"] * x[n][b]["t"] > 0 and abs(x[n][b]["t"]) >= 2])


# ---------------------------------------------------------------- 輸出

def merge(new):
    with open(f"{HERE}/results/win_rate_next.json", "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); old = f.read(); r = (json.loads(old) if old else {}) | new; f.seek(0); f.truncate(); json.dump(r, f, ensure_ascii=False, indent=1); return r


def show(r, title=""):
    pct = lambda x: f"{100 * x:+.2f}%"
    for n, v in r.items():
        if n == "verdict":
            print(title, "結論：", v)
        elif NEW in v and v[NEW] and "pool_win" in v[NEW]:
            print(title, n, "；".join(f"{k} 勝率 {100 * z['net_win']:.1f}%（平均 {100 * z['pool_win']:.1f}%，t {z['win_t']:.2f}）每宗 {pct(z['net'])}（{pct(z['pool_net'])}，t {z['net_t']:.2f}）{z['days']} 日" for k, z in v.items()))
        elif NEW in v and v[NEW] and "per_day" in v[NEW]:
            print(title, n, "；".join(f"{k} 勝率 {100 * z['net_win']:.1f}% 每宗 {pct(z['net'])} 持有 {z['days']:.0f} 日，每日 {10000 * z['per_day']:.2f} 點子，不看訊號 {pct(z['blind'])}，改變 {pct(z['change'])}（t {z['change_t']:.2f}）" for k, z in v.items()))
        elif NEW in v:
            print(title, n, "；".join(f"{k} " + (f"{pct(z['extra'])}（t {z['t']:.2f}）" + (f"勝率 {100 * z['win']:+.1f}，每日 {z['companies']:.0f} 間" if "win" in z else "") if z else "太少") for k, z in v.items()))
        else:
            show(v, f"{title}{n}｜")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["windows", "recheck", "dip", "crowd", "notices"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); p = Pool(a.data, a.out)
    x = notices(p, a.out) if a.stage == "notices" else dict(windows=windows, recheck=recheck, dip=dip, crowd=crowd)[a.stage](p); merge({a.stage: x}); show(x)
