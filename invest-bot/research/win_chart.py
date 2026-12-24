"""第六十一輪：看圖 AI。用過去 20 日的陰陽燭圖，預測之後 5 日及 20 日哪些股票較好。規則在計算之前寫在 WIN_RATE.md。
做法取自 Jiang、Kelly、Xiu（2023，Journal of Finance），自行重寫；模型只見到圖的形狀，見不到股價水平及波動大小。
用法：python win_chart.py train --data 資料夾 --ai 資料夾 --kind 數字版 --seed 1 --years 2009 2010      每年重新訓練，可以分開多個程序同時執行
      python win_chart.py train --data 資料夾 --ai 資料夾 --kind 圖片版 --seed 1                        只訓練一次，之後不再改
      python win_chart.py judge --data 資料夾 --out 資料夾 --ai 資料夾                                  比較及判斷，不需要 PyTorch
train 需要 PyTorch（pip install torch）。資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_chart.json，只有統計數字。"""
import argparse, json, os, time, warnings
import numpy as np, pandas as pd
import win_data as D, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW = N.OLD, N.NEW
WIDTH, ANSWERS, APART, BACK = 20, (5, 20), 22, 8                          # 一張圖有幾多日；兩個答案；答案要 21 個交易日之後才知道，所以訓練與預測之間留空 22 日；每年用之前 8 年
NUMBERS, PICTURE = "數字版", "圖片版"; SEEDS, YEARS, BUILD = (1, 2, 3), range(2009, 2027), ("1996-07-01", "2008-12-31")
SET = {NUMBERS: dict(every=3, batch=1024, rate=1e-3), PICTURE: dict(every=5, batch=256, rate=2e-4)}; PATIENCE, MOST = 2, 10          # 每幾日取一日來訓練；驗證連續兩次沒有進步就停
TOP, FEE = 10, .001                                                       # 每次買 10 隻；戶口保留美元，一買一賣 0.10%


# ---------------------------------------------------------------- 圖

class Charts:
    """每格（日, 公司）的圖。沒有真實開市、最高、最低價的日子不用：這種公司之後都已除牌，讓 AI 看見就等於偷看未來。"""
    def __init__(self, b):
        self.b, (self.T, self.N) = b, b.AC.shape; C = pd.DataFrame(b.AC); real = np.isfinite(b.AO) & np.isfinite(b.AH) & np.isfinite(b.AL) & (b.DV > 0); mean = C.rolling(WIDTH, min_periods=WIDTH).mean().to_numpy(np.float32)
        good = pd.DataFrame((real & np.isfinite(mean)).astype(np.float32)).rolling(WIDTH, min_periods=WIDTH).sum().to_numpy() == WIDTH; self.can = b.full & good
        x = np.stack([np.nan_to_num(np.asarray(x, np.float32)).T for x in (b.AO, b.AH, b.AL, b.AC, mean, b.DV / b.AC)], 1); self.X = np.lib.stride_tricks.sliding_window_view(x, WIDTH, axis=2)      # （公司, 6, 最後一日, 20 日）

    def take(self, t, i):
        """傳回（個數, 6, 20）：開、高、低、收、20 日平均線、成交量。價格以圖內最高及最低價縮放到 0 至 1，成交量以圖內最高的一日縮放。"""
        x = self.X[np.asarray(i), :, np.asarray(t) - WIDTH + 1]; low, high = x[:, 2].min(1), x[:, 1].max(1); x[:, :5] = (x[:, :5] - low[:, None, None]) / np.maximum(high - low, 1e-9)[:, None, None]; x[:, 5] /= x[:, 5].max(1, keepdims=True); return x


def draw(x):
    """把 take 的數字畫成 64 × 60 的黑白圖：每日闊 3 點，左邊一點是開市價，中間直線由最高到最低，右邊一點是收市價，再加平均線；上面 51 行是價格，下面 12 行是成交量。"""
    n = len(x); row = np.round((1 - x[:, :5]) * 50).astype(np.int16); r = np.arange(51)[None, :, None]; g = np.zeros((n, 64, 60), np.float32); o, h, l, c, m = (row[:, k][:, None, :] for k in range(5)); mean = r == m
    g[:, :51, 0::3] = (r == o) | mean; g[:, :51, 1::3] = ((r >= h) & (r <= l)) | mean; g[:, :51, 2::3] = (r == c) | mean; g[:, 52:, 1::3] = np.arange(12)[None, :, None] >= 12 - np.round(x[:, 5] * 12)[:, None, :]; return g


def better(b, can):
    """答案：之後 5 日及 20 日（次日開市買，期滿開市賣）的回報是否高於當日全部可以選的公司的中位數。未知就是 nan。"""
    r = []
    for h in ANSWERS:
        y = D.forward(b, h).astype(np.float32); y[~can] = np.nan; y[len(b.days) - h - 1:] = np.nan; r.append(np.where(np.isfinite(y), y > np.nanmedian(y, axis=1, keepdims=True), np.nan).astype(np.float32))
    return np.stack(r, -1)


# ---------------------------------------------------------------- 訓練

def split(days, year, every, seed):
    """數字版：用該年之前 8 年訓練，最後一年用來決定何時停止；訓練、驗證、預測三段之間都留空。傳回三組日子。"""
    a, z = np.searchsorted(days, [f"{year}-01-01", f"{year + 1}-01-01"]); first = max(int(np.searchsorted(days, f"{year - BACK}-01-01")), 2 * WIDTH); stop = a - APART; middle = stop - 252
    return np.arange(first + seed % every, middle - APART, every), np.arange(middle, stop, every), np.arange(a, z)


def once(days, every, seed):
    """圖片版：1996-07 至 2008-12 只訓練一次，隨機抽三成日子決定何時停止。之後的日子全部用來預測。"""
    a, z = np.searchsorted(days, BUILD); t = np.arange(a + seed % every, z - APART, every); hold = np.random.default_rng(seed).random(len(t)) < .3; return t[~hold], t[hold], np.arange(z, len(days))


def network(kind, wide=1):
    from torch import nn
    if kind == NUMBERS:
        f, a = [], 6
        for w in (32, 64, 128):
            f += [nn.Conv1d(a, w * wide, 3, padding=1), nn.BatchNorm1d(w * wide), nn.LeakyReLU(.01)]; a = w * wide
        return nn.Sequential(*f, nn.Flatten(), nn.Dropout(.5), nn.Linear(a * WIDTH, len(ANSWERS)))
    f, a = [], 1                                                          # 結構與原文的 20 日圖相同，但每層的通道是四分之一（16、32、64），因為只用普通處理器
    for k, w in enumerate((16, 32, 64)):
        f += [nn.Conv2d(a, w * wide, (5, 3), stride=(3, 1) if k == 0 else 1, dilation=(2, 1) if k == 0 else 1, padding=(12, 1) if k == 0 else (2, 1)), nn.BatchNorm2d(w * wide), nn.LeakyReLU(.01), nn.MaxPool2d((2, 1))]; a = w * wide
    return nn.Sequential(*f, nn.Flatten(), nn.Dropout(.5), nn.Linear(a * 3 * 60, len(ANSWERS)))


def feed(c, kind, t, i):
    import torch
    x = c.take(t, i); return torch.from_numpy(draw(x)[:, None] if kind == PICTURE else np.clip(x, -.5, 1.5) - .5)


def cells(can, ts):
    t, i = np.nonzero(can[ts]); return ts[t], i


def guess(net, c, kind, t, i, size=4096):
    import torch
    net.eval()
    with torch.inference_mode():
        return np.concatenate([net(feed(c, kind, t[k:k + size], i[k:k + size])).numpy() for k in range(0, len(t), size)]) if len(t) else np.zeros((0, len(ANSWERS)), np.float32)


def miss(z, y):
    """平均誤差（交叉熵），未知的答案不計；以及估中的比例。"""
    k = np.isfinite(y); p = np.logaddexp(0, z) - np.where(k, y, 0) * z; return float(p[k].mean()), [float(((z > 0) == (y > .5))[k[:, h], h].mean()) for h in range(y.shape[1])]


def fit(c, y, kind, train, check, seed, most=MOST, say=False):
    """傳回驗證誤差最低一刻的模型，以及訓練紀錄。"""
    import torch
    torch.manual_seed(seed); g = np.random.default_rng(seed); w = SET[kind]; net = network(kind); step = torch.optim.Adam(net.parameters(), lr=w["rate"]); (t, i), (u, j) = cells(c.can, train), cells(c.can, check); best, keep, log, bad, t0 = np.inf, None, [], 0, time.time()
    for e in range(most):
        net.train(); o = g.permutation(len(t))
        for k in range(0, len(o) - w["batch"] + 1, w["batch"]):
            q = o[k:k + w["batch"]]; a = torch.from_numpy(y[t[q], i[q]]); m = torch.isfinite(a); z = net(feed(c, kind, t[q], i[q])); loss = torch.nn.functional.binary_cross_entropy_with_logits(z[m], a[m]); step.zero_grad(set_to_none=True); loss.backward(); step.step()
        v, right = miss(guess(net, c, kind, u, j), y[u, j]); log.append(dict(check=v, right=right, seconds=time.time() - t0)); bad = 0 if v < best else bad + 1
        if say:
            print(e, log[-1], flush=True)
        if v < best:
            best, keep = v, {n: x.clone() for n, x in net.state_dict().items()}
        if bad >= PATIENCE:
            break
    net.load_state_dict(keep); return net, dict(cells=len(t), best=best, log=log)


def train(data, ai, kind, seed, years):
    import torch
    torch.set_num_threads(1); b = D.load(data); c = Charts(b); y = better(b, c.can); os.makedirs(ai, exist_ok=True)
    for year in years if kind == NUMBERS else [0]:
        f = f"{ai}/{'numbers' if kind == NUMBERS else 'picture'}_{seed}_{year}"
        if os.path.exists(f"{f}.npy"):
            continue
        a, v, z = split(b.days, year, SET[kind]["every"], seed) if kind == NUMBERS else once(b.days, SET[kind]["every"], seed); net, log = fit(c, y, kind, a, v, seed); t, i = cells(c.can, z); np.save(f"{f}.part.npy", guess(net, c, kind, t, i)); json.dump(log, open(f"{f}.json", "w")); os.replace(f"{f}.part.npy", f"{f}.npy"); print(kind, seed, year, len(t), [round(x["check"], 5) for x in log["log"]], f"{log['log'][-1]['seconds']:.0f} 秒", flush=True)


# ---------------------------------------------------------------- 比較

def scores(b, can, ai, kind):
    """三個種子的平均機會。傳回每個答案一個「日 × 公司」矩陣。"""
    r = np.zeros((*b.AC.shape, len(ANSWERS))); every = [(y, split(b.days, y, 3, 0)[2]) for y in YEARS] if kind == NUMBERS else [(0, once(b.days, 5, 0)[2])]; have = np.zeros(b.AC.shape, bool)
    for year, ts in every:
        t, i = cells(can, ts); have[t, i] = True
        for s in SEEDS:
            r[t, i] += 1 / (1 + np.exp(-np.load(f"{ai}/{'numbers' if kind == NUMBERS else 'picture'}_{s}_{year}.npy").astype(float))) / len(SEEDS)
    return {h: np.where(have, r[..., k], np.nan) for k, h in enumerate(ANSWERS)}


def judge(data, out, ai):
    p = N.Pool(data, out, holds=ANSWERS); b = p.b; can = Charts(b).can; r = {}; spans = N.TWO | {"2021 至 2026": ("2021-01-01", H.LAST)}
    def look(h, ok, low):
        g = H.Group(b.days, ok, p.y[h], low, p.vol, p.moves, h); d = g.gap(); two = H.each_day(g, TOP, FEE, spans, h); return {n: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], h), ten=two[n]) for n, z in N.inside(b.days, spans).items()}
    for kind in (NUMBERS, PICTURE):
        s = scores(b, can, ai, kind)
        for h in ANSWERS:
            y = np.where(can, p.y[h], np.nan); q = lambda x: x > np.nanmedian(x, axis=1, keepdims=True); same = np.where(np.isfinite(y) & np.isfinite(s[h]), q(s[h]) == q(y), np.nan); r[f"{kind}，{h} 日"] = look(h, can & np.isfinite(s[h]), -s[h])
            for n, z in N.inside(b.days, spans).items():
                r[f"{kind}，{h} 日"][n]["right"] = float(np.nanmean(same[z]))
    return r | {f"低沽空版，{h} 日": look(h, p.can & can, p.short) for h in ANSWERS}


def verdict(r):
    """第六十一輪登記的規則。"""
    best = max((f"{k}，{h} 日" for k in (NUMBERS, PICTURE) for h in ANSWERS), key=lambda n: r[n][OLD]["t"]); a, c = r[best][NEW], r["低沽空版，" + best.split("，")[1]][NEW]
    return N.decide(best, None, {"最高五分之一的額外回報，t 值達到 2.5": a["t"] >= 2.5 and a["extra"] > 0, "每次 10 隻，勝率及每宗平均都高過隨便買": a["ten"]["net_win"] > a["ten"]["pool_win"] and a["ten"]["net"] > a["ten"]["pool_net"], "每次 10 隻，每宗平均高過低沽空版": a["ten"]["net"] > c["ten"]["net"]})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "judge"]); ap.add_argument("--data", required=True); ap.add_argument("--out"); ap.add_argument("--ai", required=True); ap.add_argument("--kind", choices=[NUMBERS, PICTURE], default=NUMBERS); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--years", type=int, nargs="*", default=list(YEARS)); a = ap.parse_args()
    if a.stage == "train":
        train(a.data, a.ai, a.kind, a.seed, a.years)
    else:
        x = judge(a.data, a.out, a.ai); x["verdict"] = verdict(x); json.dump(x, open(f"{HERE}/results/win_rate_chart.json", "w"), ensure_ascii=False, indent=1)
        for n, u in x.items():
            print(n, u if n == "verdict" else "；".join(f"{k} 額外 {100 * z['extra']:+.3f}%（t {z['t']:.2f}）估中 {100 * z.get('right', float('nan')):.2f}% 十隻 {100 * z['ten']['net_win']:.1f}%（{100 * z['ten']['pool_win']:.1f}%）{100 * z['ten']['net']:+.3f}%（{100 * z['ten']['pool_net']:+.3f}%）" for k, z in u.items()))
