"""第七十一輪：邊做邊學的 AI（強化學習），網上最多人使用的全自動買賣做法。規則在計算之前寫在 WIN_RATE.md。
用法：python win_robot.py train --data 資料夾 --ai 資料夾 --seed 1 --years 2010 2011    每年訓練三種 AI
      python win_robot.py judge --data 資料夾 --ai 資料夾                              由 2010 年連續操作到 2026 年，與對照比較
學習需要 PyTorch 及 stable-baselines3，只有這個程式用到。結果寫入 results/win_rate_robot.json，只有統計數字。"""
import argparse, json, os, time, warnings
import numpy as np, pandas as pd
import win_data as D

HERE = os.path.dirname(os.path.abspath(__file__)); STEPS = {"A2C": 30000, "PPO": 100000, "DDPG": 10000}; SEEDS = (1, 2, 3); FIRST, LAST = 2010, 2026
TOP, YEAR, YEARS, QUARTER, UNIT, SIDE = 30, 252, 8, 63, .01, .0005; OLD, NEW, ALL, PAPER = "2010-01 至 2018-07", "2018-08 至 2026", "2010 至 2026", "論文的時段（2016-01-04 至 2020-05-08）"
SPANS = {OLD: ("0000", "2018-08-01"), NEW: ("2018-08-01", "9999"), ALL: ("0000", "9999"), PAPER: ("2016-01-04", "2020-05-09")}
ROBOT, HELD, ALARM, MARKET = "AI（三個種子平均）", "甲：同一批 30 隻，平均買入持有一年", "乙：甲加上波動警號", "丙：標普 500 指數"


def signs(H, L, C):
    """股價對 60 日平均、MACD、RSI、CCI、ADX，全部縮放到大約 −1 至 1，缺少的當作 0。"""
    h, l, c = (pd.DataFrame(x.astype(float)) for x in (H, L, C)); e = lambda x, n: x.ewm(span=n, adjust=False).mean(); w = lambda x: x.ewm(alpha=1 / 30, adjust=False).mean(); d = c.diff(); up, down = w(d.clip(lower=0)), w(-d.clip(upper=0)); p = (h + l + c) / 3; q = p.to_numpy(); far = np.full(q.shape, np.nan)
    if len(q) >= 30:
        z = np.lib.stride_tricks.sliding_window_view(q, 30, axis=0); far[29:] = np.abs(z - z.mean(-1, keepdims=True)).mean(-1)
    a, b = h.diff(), -l.diff(); true = np.maximum(h - l, np.maximum((h - c.shift()).abs(), (l - c.shift()).abs())); plus, minus = (w(x.where((x > y) & (x > 0), 0.)) / w(true) for x, y in ((a, b), (b, a)))
    x = [(c / c.rolling(60).mean() - 1) * 5, (e(c, 12) - e(c, 26)) / c * 20, up / (up + down + 1e-12) * 2 - 1, (p - p.rolling(30).mean()) / (.015 * far + 1e-12) / 200, (w((plus - minus).abs() / (plus + minus + 1e-12)) - .25) * 4]
    return np.clip(np.nan_to_num(np.concatenate([v.to_numpy() for v in x], 1), posinf=0, neginf=0), -5, 5).astype(np.float32)


def storm(C, lo, hi, n):
    """每日的回報有多異常：用之前 n 日（不包括當日）的平均及共變異數計算馬氏距離。"""
    r = np.zeros_like(C, dtype=float); r[1:] = C[1:] / C[:-1] - 1; out = np.full(len(C), np.nan)
    for d in range(lo + n + 1, min(hi, len(C))):
        w = r[d - n:d]; x = r[d] - w.mean(0); out[d] = x @ np.linalg.pinv(np.cov(w.T)) @ x
    return out


class View:
    """一年的股票：第 start 日開始使用，第 end 日換下一批。名單及資料只用 start 之前已知的。"""
    def __init__(self, b, start, end):
        self.start, self.end, self.lo = start, end, start - QUARTER - YEARS * YEAR; ok = b.member[start - 1] & np.isfinite(b.AC[self.lo:start]).all(0); v = np.nan_to_num(b.DV[start - YEAR:start].astype(float)).mean(0)
        self.names = np.sort(np.argsort(-np.where(ok, v, -1.), kind="stable")[:TOP]); assert ok[self.names].all(); k = self.names; self.C = pd.DataFrame(b.AC[:, k].astype(float)).ffill().to_numpy(); O, H, L = (np.where(np.isfinite(x[:, k]), x[:, k], self.C) for x in (b.AO, b.AH, b.AL)); self.O = O; self.X = signs(H, L, self.C); self.storm = storm(self.C, self.lo, end, YEAR)

    def gate(self, d):
        """第 d 日收市後決定之後一季的警號門檻。"""
        past = self.storm[self.lo + YEAR + 1:self.start - QUARTER]; high = np.quantile(past, .9); return high if np.nanmean(self.storm[d - QUARTER + 1:d + 1]) > high else past.max()


class Purse:
    """一個戶口。第 d 日收市後決定，第 d + 1 日開市成交，先賣後買。"""
    def __init__(self, v, cash=1., side=SIDE):
        self.v, self.cash, self.side, self.q, self.turn = v, cash, side, np.zeros(len(v.names)), 0.

    def worth(self, d):
        return self.cash + float(self.q @ self.v.C[d])

    def see(self, d):
        w = self.worth(d); return np.concatenate([[self.cash / w], self.q * self.v.C[d] / w * 10, self.v.X[d]]).astype(np.float32)

    def act(self, a, d, out=False):
        p, w = self.v.O[d + 1], self.worth(d); have = self.q * p; sell = have if out else np.minimum(np.clip(-a, 0, 1) * UNIT * w, have); self.cash += sell.sum() * (1 - self.side); buy = np.zeros(len(p))
        if not out:                                                                                       # 現金不夠時，想買得最多的先買
            want = np.clip(a, 0, 1) * UNIT * w; k = np.argsort(-want, kind="stable"); c = np.cumsum(want[k]); buy[k] = np.clip(self.cash / (1 + self.side) - (c - want[k]), 0, want[k]); self.cash -= buy.sum() * (1 + self.side)
        self.q = np.zeros(len(p)) if out else self.q + (buy - sell) / p; self.turn += (sell.sum() + buy.sum()) / w

    def even(self, d):
        """第 d 日開市，平均持有每一隻。"""
        p = self.v.O[d]; have = self.q * p; w = self.cash + have.sum(); moved = np.abs(w / len(p) - have).sum(); self.q = np.full(len(p), (w - moved * self.side) / len(p)) / p; self.cash = 0.; self.turn += moved / w

    def move(self, v, d):
        """換上新一年的名單：不在新名單的，第 d 日開市賣出。"""
        q, old = np.zeros(len(v.names)), dict(zip(self.v.names, range(len(self.q))))
        for j, n in enumerate(v.names):
            if n in old:
                q[j] = self.q[old[n]]
        gone = ~np.isin(self.v.names, v.names); x = float((self.q * self.v.O[d])[gone].sum()); self.turn += x / max(self.worth(d - 1), 1e-9); self.cash += x * (1 - self.side); self.v, self.q = v, q


def follow(p, think, days, gate):
    """每日收市後照 think 的決定操作；達到警號門檻就全部賣出。傳回每日之後的總值。"""
    r = []
    for d in days:
        out = bool(p.v.storm[d] >= gate); p.act(np.zeros(len(p.q)) if out else think(p.see(d)), d, out); r.append(p.worth(d + 1))
    return r


def sharpe(w):
    r = np.diff(np.concatenate([[1.], w])) / np.concatenate([[1.], w[:-1]]); return float(r.mean() / r.std()) if r.std() > 1e-12 else 0.


def terms(v):
    """一年分為幾季：每季的決定日。第一個決定日是新一年之前的收市。"""
    k = np.arange(v.start - 1, v.end - 1); return [k[n:n + QUARTER] for n in range(0, len(k), QUARTER)]


def live(views, minds):
    """由第一年連續操作到最後一年。minds(year)：該年三種 AI 的決定函數。傳回每日總值、每季由誰操作、每年買賣總額、平均投入比例。"""
    p, w, who, used = None, [1.], [], []
    for year, v in views.items():
        ai = minds(year); p = Purse(v) if p is None else p; p.move(v, v.start)
        for days in terms(v):
            gate = v.gate(days[0]); past = np.arange(days[0] - QUARTER, days[0]); s = {n: sharpe(follow(Purse(v), f, past, gate)) for n, f in ai.items()}; best = max(s, key=s.get); who.append(best); w += follow(p, ai[best], days, gate); used.append(1 - p.cash / p.worth(days[-1] + 1))
    return np.array(w), who, p.turn, float(np.mean(used))


def hold(views, alarm):
    """甲、乙兩種對照。"""
    p, w = None, [1.]
    for v in views.values():
        p = Purse(v) if p is None else p; p.move(v, v.start); inside = False
        for days in terms(v):
            gate = v.gate(days[0]) if alarm else np.inf
            for d in days:
                out = bool(v.storm[d] >= gate)
                if out and p.q.any():
                    p.act(np.zeros(len(p.q)), d, True)
                elif not out and not inside:
                    p.even(d + 1)
                inside = not out; w.append(p.worth(d + 1))
    return np.array(w), p.turn


def tell(w, days):
    """days：每個總值的日子，第一個是開始之前的收市。"""
    r = {}
    for n, (a, z) in SPANS.items():
        k = np.flatnonzero((days >= a) & (days < z)); k = np.arange(max(k[0] - 1, 0), k[-1] + 1); v = w[k] / w[k[0]]; g = lambda d: float((v[d:] / v[:-d] > 1).mean()) if len(v) > d else np.nan; y, f = float(v[-1] ** (252 / (len(v) - 1)) - 1), float((v / np.maximum.accumulate(v) - 1).min()); r[n] = dict(total=float(v[-1] - 1), yearly=y, drawdown=f, ratio=y / -f if f < 0 else np.inf, good_20=g(20), good_year=g(252))
    return r


def passed(one, held, alarm):
    """第七十一輪登記的標準。one：每個種子的結果。"""
    mean = lambda s, m: np.mean([x[s][m] for x in one]); good = lambda x, s: x[s]["yearly"] > held[s]["yearly"] and x[s]["ratio"] > max(held[s]["ratio"], alarm[s]["ratio"]); c = {}
    for s in (OLD, NEW):
        c |= {f"{s}：每年回報高於甲": bool(mean(s, "yearly") > held[s]["yearly"]), f"{s}：回報除以跌幅高於甲及乙": bool(mean(s, "ratio") > max(held[s]["ratio"], alarm[s]["ratio"])), f"{s}：最少兩個種子同時符合": sum(good(x, s) for x in one) >= 2}
    return dict(checks=c, result="合格" if all(c.values()) else "不合格")


# ---------------------------------------------------------------- 學習

def views(b, years=range(FIRST, LAST + 1)):
    y = np.array([int(str(d)[:4]) for d in b.days]); f = {k: int(np.searchsorted(y, k)) for k in (*years, max(years) + 1)}; return {k: View(b, f[k], f[k + 1] if k + 1 in f else int(np.searchsorted(y, k + 1))) for k in years}


def school(v):
    """學習環境：由訓練期第一日，用現金重複做到驗證期之前。獎勵是戶口總值的變化（1% 等於 1 分）。"""
    import gymnasium as gym
    class School(gym.Env):
        observation_space = gym.spaces.Box(-np.inf, np.inf, (1 + 6 * len(v.names),), np.float32); action_space = gym.spaces.Box(-1, 1, (len(v.names),), np.float32); last = v.start - QUARTER - 1

        def reset(self, *, seed=None, options=None):
            super().reset(seed=seed); self.d, self.p, self.w = v.lo, Purse(v), 1.; return self.p.see(self.d), {}

        def step(self, a):
            self.p.act(a, self.d); self.d += 1; w = self.p.worth(self.d); r, self.w = (w - self.w) * 100, w; return self.p.see(self.d), float(r), False, self.d >= self.last, {}
    return School()


def train(data, ai, seed, years, steps=STEPS):
    import torch, stable_baselines3 as S; from stable_baselines3.common.noise import OrnsteinUhlenbeckActionNoise as Noise
    torch.set_num_threads(1); os.makedirs(ai, exist_ok=True); every = views(D.load(data), years)
    for year, v in every.items():
        for n, k in steps.items():
            path = f"{ai}/{n}_{year}_{seed}.zip"
            if os.path.exists(path):
                continue
            t = time.time(); more = dict(buffer_size=k, action_noise=Noise(np.zeros(len(v.names)), .5 * np.ones(len(v.names)))) if n == "DDPG" else {}; m = getattr(S, n)("MlpPolicy", school(v), seed=seed, device="cpu", **more); m.learn(k); m.save(path + ".part.zip"); os.replace(path + ".part.zip", path); print(year, n, seed, round(time.time() - t), "秒", flush=True)


def judge(data, ai):
    import torch, stable_baselines3 as S
    torch.set_num_threads(1); b = D.load(data); every = views(b); first, last = every[FIRST].start - 1, every[LAST].end - 1; days = b.days[first:last + 1].astype(str); m = b.AC[first:last + 1, b.spy].astype(float); r, one, w = {}, [], []

    def minds(seed):
        def of(year):
            x = {n: getattr(S, n).load(f"{ai}/{n}_{year}_{seed}.zip", device="cpu") for n in STEPS}; return {n: (lambda s, m=m: m.predict(s, deterministic=True)[0].astype(float)) for n, m in x.items()}
        return of
    for s in SEEDS:
        v, who, turn, used = live(every, minds(s)); w.append(v); one.append(tell(v, days)); r[f"AI，種子 {s}"] = one[-1] | {"每年買賣總額是戶口的幾倍": turn / (len(v) / 252), "平均投入比例": used, "由誰操作（季）": {n: who.count(n) for n in STEPS}}; print(f"種子 {s} 完成", flush=True)
    (held, a), (alarm, c) = hold(every, False), hold(every, True); r[ROBOT] = {s: {m: float(np.mean([x[s][m] for x in one])) for m in one[0][s]} for s in SPANS}; r[HELD], r[ALARM], r[MARKET] = tell(held, days) | {"每年買賣總額是戶口的幾倍": a / (len(held) / 252)}, tell(alarm, days) | {"每年買賣總額是戶口的幾倍": c / (len(alarm) / 252)}, tell(m / m[0], days); r["結論"] = passed(one, r[HELD], r[ALARM])
    json.dump(r, open(f"{HERE}/results/win_rate_robot.json", "w"), ensure_ascii=False, indent=1); return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "judge"]); ap.add_argument("--data", required=True); ap.add_argument("--ai", required=True); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--years", type=int, nargs="+", default=list(range(FIRST, LAST + 1))); a = ap.parse_args()
    if a.stage == "train":
        train(a.data, a.ai, a.seed, a.years)
    else:
        q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
        for n, x in judge(a.data, a.ai).items():
            print("==", n); [print("  ", k, q(v)) for k, v in x.items()]
