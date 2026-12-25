"""第一百二十四輪：35 種賣法的排名，換一個年代仍然一樣嗎。規則在計算之前寫在 WIN_RATE.md。
用法：python win_ranks.py part --data 資料夾 --part 0、1、2 或 3      1996-07 至 2009-08，隨機評分；分開四份，可以同時計算
      python win_ranks.py judge                                  與第一百零五輪隨便買的兩段結果比較
資料夾由 win_data.py 產生。結果寫入 results/win_rate_ranks.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_map as M, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); PARTS = 4; EARLY, OLD, NEW = "1996-07 至 2009-08", "2009-09 至 2018-07", "2018-08 至 2026"; WIN, YEARLY, FALL = "勝率", "每年回報", "最大跌幅"; KINDS = {WIN: "net_win", YEARLY: "yearly", FALL: "drawdown"}


def merge(r):
    p = f"{HERE}/results/win_rate_ranks.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def part(data, n):
    """每種賣法的隨機評分只由設定決定，所以分開計算與一次過計算相同。"""
    first, until = M.FRESH; pn = R.Panel(data, until); return M.every(pn, [(None, True)] * 3, B.fair(data)(pn), first, pn.AC[:, pn.spy].astype(float), M.RULES[n::PARTS], M.random(pn, 16))


def rank(x):
    """名次，由 1 起；相同的取平均。"""
    x = np.asarray(x, float); return np.array([(x < v).sum() + ((x == v).sum() + 1) / 2 for v in x])


def alike(x, y):
    """名次相關。"""
    return float(np.corrcoef(rank(x), rank(y))[0, 1])


def judge(early, old, new):
    """登記的判斷。三段時間兩兩比較。"""
    x, names = {EARLY: early, OLD: old, NEW: new}, [M.name(q) for q in M.RULES]; assert all(set(v) == set(names) for v in x.values()); pairs = {k: {f"{a}；{b}": alike(*([x[s][n][key] for n in names] for s in (a, b))) for a, b in itertools.combinations(x, 2)} for k, key in KINDS.items()}
    best = max(names, key=lambda n: early[n]["yearly"]); place = lambda s: int(sum(x[s][n]["yearly"] > x[s][best]["yearly"] for n in names)) + 1; widest = {k: {s: [min(v[n][key] for n in names), max(v[n][key] for n in names)] for s, v in x.items()} for k, key in KINDS.items()}
    return dict(alike=pairs, range=widest, checks={"勝率的排名穩定（全部有 0.95 或以上）": min(pairs[WIN].values()) >= .95, "每年回報的排名不穩定（有一個低於 0.5）": min(pairs[YEARLY].values()) < .5}, picked=dict(name=best, places={s: place(s) for s in x}, of=len(names)))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["part", "judge"]); ap.add_argument("--data"); ap.add_argument("--part", type=int, choices=range(PARTS)); a = ap.parse_args()
    if a.stage == "judge":
        r, q = json.load(open(f"{HERE}/results/win_rate_ranks.json")), json.load(open(f"{HERE}/results/win_rate_map.json")); r = {"judged": judge({k: v for n in range(PARTS) for k, v in r[f"part_{n}"].items()}, q["luck_old"], q["luck_new"])}
    else:
        r = {f"part_{a.part}": part(a.data, a.part)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
