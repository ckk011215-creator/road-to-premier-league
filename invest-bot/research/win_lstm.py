"""第一百零二輪：網上教學最常見的 LSTM 估股價。規則在計算之前寫在 WIN_RATE.md，只作描述。
用法：python win_lstm.py train --data 資料夾 --keep 資料夾 --seed 1      每隻股票各自訓練，中途停了可以接着做；需要 PyTorch
      python win_lstm.py judge --data 資料夾 --keep 資料夾
--data 由 win_data.py 產生。結果寫入 results/win_rate_lstm.json，只有統計數字。"""
import argparse, json, os, time, warnings
import numpy as np
import win_data as D

HERE = os.path.dirname(os.path.abspath(__file__)); BEGIN, TOP, YEAR, YEARS, LOOK, SEEDS, SIDE = "2023-01-01", 30, 252, 16, 60, (1, 2, 3), .0005; AI, SAME = "LSTM", "明日等於今日"


def chosen(b, begin=BEGIN, top=TOP):
    """開始計分的第一日，之前 252 日平均成交金額最大的成分股；只用當日之前的資料。傳回（第一日的位置, 公司）。"""
    d = int(np.searchsorted(b.days, begin)); v = np.nan_to_num(b.DV[d - YEAR:d].astype(float)).mean(0); v = np.where(b.full[d - 1] & np.isfinite(b.PX[d - 1]), v, -1.); v[b.spy] = -1; return d, np.argsort(-v, kind="stable")[:top]


def series(b, i, d):
    """一隻股票：訓練期最多之前 16 年，計分期由第 d 日至最後一日或除牌。傳回（收市價, 計分期第一日在當中的位置）。"""
    p = b.PX[:, i].astype(float); ok = np.flatnonzero(np.isfinite(p) & (p > 0)); ok = ok[ok >= d - YEARS * YEAR]; return p[ok], int(np.searchsorted(ok, d))


def windows(x, look=LOOK):
    """每日之前 look 日的價格，以及當日的價格。"""
    return np.lib.stride_tricks.sliding_window_view(x[:-1], look), x[look:]


def predict(p, cut, seed, most=15, batch=64, units=50):
    """只用計分期之前的價格訓練及縮放。傳回計分期每日的估計收市價（用到前一日為止的價格）。"""
    import torch
    torch.manual_seed(seed); g = np.random.default_rng(seed); lo, hi = p[:cut].min(), p[:cut].max(); x = ((p - lo) / (hi - lo)).astype(np.float32); X, y = windows(x); n = cut - LOOK

    class Net(torch.nn.Module):
        def __init__(self):
            super().__init__(); self.body, self.head = torch.nn.LSTM(1, units, 2, batch_first=True), torch.nn.Linear(units, 1)

        def forward(self, z):
            return self.head(self.body(z)[0][:, -1])[:, 0]
    net = Net(); step = torch.optim.Adam(net.parameters()); A, B = torch.from_numpy(X.copy())[..., None], torch.from_numpy(y.copy())
    for _ in range(most):
        for q in np.array_split(g.permutation(n), max(n // batch, 1)):
            loss = torch.nn.functional.mse_loss(net(A[q]), B[q]); step.zero_grad(set_to_none=True); loss.backward(); step.step()
    with torch.no_grad():
        return net(A[n:]).numpy().astype(float) * (hi - lo) + lo


def train(data, keep, seed):
    import torch
    torch.set_num_threads(1); b = D.load(data); d, firms = chosen(b); os.makedirs(keep, exist_ok=True)
    for i in firms:
        f = f"{keep}/{b.names[i]}_{seed}.npy"
        if not os.path.exists(f):
            t0 = time.time(); p, cut = series(b, i, d); np.save(f, predict(p, cut, seed)); print(seed, b.names[i], cut, len(p) - cut, round(time.time() - t0), "秒", flush=True)


def marks(p, cut, guess):
    """一隻股票的成績。guess[k] 是用到前一日為止的價格，估第 cut + k 日的收市價。"""
    real, last = p[cut:], p[cut - 1:-1]; up, said = real > last, guess > last; moved = real != last; r2 = lambda z: 1 - ((real - z) ** 2).sum() / ((real - real.mean()) ** 2).sum()
    move, hold = real / last - 1, said.astype(float); change = np.abs(np.diff(np.r_[0., hold, 0.])); v = np.cumprod(1 + hold * move) * np.cumprod((1 - SIDE) ** change[:-1]) * (1 - SIDE) ** change[-1]
    return dict(r2=r2(guess), r2_same=r2(last), error=np.mean(np.abs(guess / real - 1)), error_same=np.mean(np.abs(last / real - 1)), right=float((said == up)[moved].mean()), always_up=float(up[moved].mean()), said_up=float(said.mean()), follow=float(v[-1] - 1), hold=float(real[-1] / last[0] * (1 - SIDE) ** 2 - 1), trades=float(change.sum()), days=len(real))


def judge(data, keep):
    b = D.load(data); d, firms = chosen(b); r = {}
    for s in SEEDS:
        for i in firms:
            p, cut = series(b, i, d); r[f"{b.names[i]}_{s}"] = marks(p, cut, np.load(f"{keep}/{b.names[i]}_{s}.npy"))
    keys = list(next(iter(r.values()))); by = {s: {k: float(np.mean([v[k] for n, v in r.items() if n.endswith(f"_{s}")])) for k in keys} for s in SEEDS}; every = {k: float(np.mean([v[k] for v in r.values()])) for k in keys}
    return dict(start=str(b.days[d]), end=str(b.days[-1]), firms=len(firms), seeds=by, mean=every, better_error=int(sum(v["error"] < v["error_same"] for v in r.values())), better_follow=int(sum(v["follow"] > v["hold"] for v in r.values())), r2_middle=float(np.median([v["r2"] for v in r.values()])), r2_same_middle=float(np.median([v["r2_same"] for v in r.values()])), right_range=[float(np.quantile([v["right"] for v in r.values()], q)) for q in (.1, .5, .9)], count=len(r))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "judge"]); ap.add_argument("--data", required=True); ap.add_argument("--keep", required=True); ap.add_argument("--seed", type=int, default=1); a = ap.parse_args()
    if a.stage == "train":
        train(a.data, a.keep, a.seed)
    else:
        r = judge(a.data, a.keep); json.dump(r, open(f"{HERE}/results/win_rate_lstm.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
