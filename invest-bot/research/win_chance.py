"""短線勝率研究，第四、七輪改進：用 AI 直接預測「買入後 20（或 60）個交易日，升幅會不會大過收費」。規則見 WIN_RATE.md。

用法：python win_chance.py train --data win_data 的輸出 --out win_filings 的輸出 --ai 資料夾 --seed 1      每個種子各自訓練；加 --hold 60 是第七輪
      python win_chance.py test  --data … --out … --ai …                                               第四輪：三個版本比較，寫入結果檔
      python win_chance.py far   --data … --out … --ai …                                               第七輪：預測 60 日，四個候選比較，寫入結果檔
"""
import argparse, json, os, time, warnings
import lightgbm as lgb, numpy as np
import win_blend as B, win_data as D, win_filings_test as T, win_model as M, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SURE = .6; COST = R.round_trip(2, *R.costs()["ibkr"]); WAY = "全部，2 隻，IBKR 收費"
FAR, FAR_LOW, BASE = 60, "低沽空版", "低沽空版｜較平穩的一半"
ONE, TWO, THREE, LOW = "丁一：機會最高", "丁二：機會六成以上才買", "丁三：機會與沽空比例合計", "低沽空版"


def table(p, hold=H.HOLD):
    tb = M.Table(p.data); tb.X += [p.rank(v).astype(np.float32) for v in B.short_items(p).values()]
    if hold not in tb.y:
        tb.y[hold] = D.forward(D.load(p.data), hold)[tb.t, tb.i]
    return tb


def fit(tb, year, seed, threads=2, hold=H.HOLD):
    """訓練日子與 AI 穩守版相同：只用該年之前 8 年，而且答案在該年第一日之前已經全部知道。"""
    k = tb.rows(M.training_days(tb, year, hold, seed)); y = np.asarray(tb.y[hold][k]); ok = tb.full[k] & np.isfinite(y); k = k[ok]
    return lgb.train(dict(M.PARAMS, objective="binary", seed=seed, num_threads=threads), lgb.Dataset(tb.matrix(k), (y[ok] > COST).astype(np.float32), free_raw_data=True), M.ROUNDS)


def train(p, out, seed, hold=H.HOLD):
    tb = table(p, hold); r = np.full(len(tb.t), np.nan, np.float32); os.makedirs(out, exist_ok=True); t0 = time.time()
    for y in range(B.FIRST, B.LAST + 1):
        k = tb.rows(np.flatnonzero(tb.year == y)); r[k] = fit(tb, y, seed, hold=hold).predict(tb.matrix(k), num_threads=2)
    np.save(f"{out}/{seed}.npy", r); print("種子", seed, round(time.time() - t0), "秒", flush=True)


def levels(chance, win, year, cuts=10):
    """預測準不準：把預測機會由低至高分成十級，比較預測與實際的勝率。"""
    r = {}
    for n, (a, b) in {"2013 至 2020": (2013, 2020), "2021 至 2026": (2021, 2026)}.items():
        k = (year >= a) & (year <= b) & np.isfinite(chance) & np.isfinite(win); c, w = chance[k], win[k]; e = np.quantile(c, np.linspace(0, 1, cuts + 1)[1:-1]); q = np.searchsorted(e, c, side="right"); r[n] = [dict(predicted=float(c[q == j].mean()), actual=float(w[q == j].mean())) for j in range(cuts)]
    return r


def compare(p, chance):
    """每日買 2 隻、各自持有 20 日。全部版本用同一批公司及同一批隨便抽的對照。"""
    b = D.load(p.data); low = p.rank(B.short_items(p)["沽空比例（20 日）"]); good = np.isfinite(chance) & np.isfinite(low) & p.full; grid = lambda v: B.spread(b, p, v, good); can, y = grid(np.ones(len(good))) == 1, D.forward(b, H.HOLD).astype(float); vol, moves = D.roll(b.R, 60).std().to_numpy(), H.moving(b.AC); r = {}
    for n, v in {ONE: chance, TWO: np.where(chance >= SURE, chance, np.nan), THREE: (p.rank(chance) + low) / 2, LOW: low}.items():
        g = H.Group(b.days, can, y, -grid(v), vol, moves) if n != TWO else H.Group(b.days, can & np.isfinite(grid(v)), y, -grid(v), vol, moves); x = g.small(B.SPANS, name="評分最高", draws=0 if r else 20); r[n] = {w: q | {"隨便抽": q.get("隨便抽") or r[ONE][w]["隨便抽"]} for w, q in x.items()}
    return r, levels(chance, np.where(np.isfinite(p.y[H.HOLD]) & p.full, p.y[H.HOLD] > COST, np.nan).astype(float), p.year[p.t])


def verdict(r):
    """登記的揀選及確認規則。低沽空版用自己的範圍（較平穩的一半）。"""
    old, new = B.SPANS; s = lambda n, k, m, w=WAY, who="評分最高": r[n][w][who][k][m]; luck = lambda k, m: s(ONE, k, m, who="隨便抽"); ready = [n for n in (ONE, TWO, THREE) if s(n, old, "net") > luck(old, "net")]
    if not ready:
        return dict(chosen=None, result="保留原本版本")
    best = max(ready, key=lambda n: s(n, old, "net_win")); base = "較平穩的一半，2 隻，IBKR 收費"; c = {"勝率及每宗平均高於隨便抽": all(s(best, new, m) > luck(new, m) for m in ("net_win", "net")), "勝率及每宗平均高於低沽空版": all(s(best, new, m) > s(LOW, new, m, base) for m in ("net_win", "net"))}
    return dict(chosen=best, checks=c, result="有改善，值得用新數據驗證" if all(c.values()) else "保留原本版本")


def far(p, chance):
    """第七輪：預測 60 日。每一個交易日都當作買入日，2 隻，IBKR 收費，與同一日同一範圍的平均比較。"""
    b = D.load(p.data); low = p.rank(B.short_items(p)["沽空比例（20 日）"]); good = np.isfinite(chance) & np.isfinite(low) & p.full; grid = lambda v: B.spread(b, p, v, good); vol, moves, y = D.roll(b.R, 60).std().to_numpy(), H.moving(b.AC), D.forward(b, FAR).astype(float); can = (grid(np.ones(len(good))) == 1) & moves
    r = {f"{n}｜{w}": H.each_day(H.Group(b.days, c, y, -grid(v), vol, moves, FAR), 2, COST, B.SPANS, FAR) for n, v in (("戊一：只用 AI 的機會", chance), ("戊二：機會與沽空比例合計", (p.rank(chance) + low) / 2), (FAR_LOW, low)) for w, c in (("全部", can), ("較平穩的一半", can & (H.place(vol, b.full) <= .5)))}
    q = y[p.t, p.i]; return r, levels(chance, np.where(np.isfinite(q) & p.full, q > COST, np.nan).astype(float), p.year[p.t])


def far_verdict(r):
    """登記的揀選及確認規則。"""
    old, new = B.SPANS; ready = [n for n, x in r.items() if not n.startswith(FAR_LOW) and x[old]["net"] > x[old]["pool_net"]]
    if not ready:
        return dict(chosen=None, result="保留低沽空版")
    best = max(ready, key=lambda n: r[n][old]["net_win"]); x, a = r[best][new], r[BASE][new]; c = {"勝率及每宗平均高於同一範圍的平均": x["net_win"] > x["pool_win"] and x["net"] > x["pool_net"], "勝率及每宗平均高於低沽空版": x["net_win"] > a["net_win"] and x["net"] > a["net"]}
    return dict(chosen=best, checks=c, result="有改善，值得用新數據驗證" if all(c.values()) else "保留低沽空版")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "test", "far"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--ai", required=True); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--hold", type=int, default=H.HOLD); a = ap.parse_args(); p = T.Panel(a.data, a.out)
    if a.stage == "train":
        train(p, a.ai, a.seed, a.hold)
    else:
        chance = np.mean([np.load(f"{a.ai}/{s}.npy") for s in M.SEEDS], axis=0).astype(float); r, q = (compare if a.stage == "test" else far)(p, chance); v = (verdict if a.stage == "test" else far_verdict)(r)
        for n, x in r.items():
            if a.stage == "far":
                print(n, "；".join(f"{k} 勝率 {100 * u['net_win']:.1f}%（平均 {100 * u['pool_win']:.1f}%，t {u['win_t']:.2f}）每宗 {100 * u['net']:+.2f}%（{100 * u['pool_net']:+.2f}%，t {u['net_t']:.2f}）" for k, u in x.items()))
            for w in (WAY, "較平穩的一半，2 隻，IBKR 收費") if a.stage == "test" else ():
                print(f"{n}｜{w}：" + "；".join(f"{k} {100 * u['net_win']:.1f}% {100 * u['net']:+.2f}%（{u['trades']:.0f} 宗；隨便抽 {100 * z['net_win']:.1f}% {100 * z['net']:+.2f}%）" for (k, u), z in zip(x[w]["評分最高"].items(), x[w]["隨便抽"].values())))
        for n, x in q.items():
            print("預測對實際", n, "、".join(f"{100 * u['predicted']:.0f}→{100 * u['actual']:.0f}" for u in x))
        print(v); json.dump(dict(versions=r, levels=q, verdict=v), open(f"{HERE}/results/win_rate_chance{'60' * (a.stage == 'far')}.json", "w"), ensure_ascii=False, indent=1)
