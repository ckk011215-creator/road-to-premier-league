"""AI 選股：用 LightGBM（決策樹模型）預測每隻成分股之後的相對表現。規則見 WIN_RATE.md。

每年重新訓練一次，只用該年之前 8 年的數據，而且最後一批訓練答案在預測開始之前已經全部知道。
只改隨機種子，揀出來的兩隻股票已經很不同，所以不會只靠一個模型，而是把多個模型的名次平均。
用法：python win_model.py walk   --data win_data 的輸出 --out 資料夾 --first 2003 --last 2020 [--only 名稱]
      python win_model.py freeze --data win_data 的輸出 --out 資料夾 --first 2027        只訓練一次並存檔，供之後的虛擬交易使用
"""
import argparse, gzip, os, time
from concurrent.futures import ThreadPoolExecutor
import lightgbm as lgb, numpy as np, pandas as pd
import win_data as D

YEARS, EVERY, ROUNDS = 8, 3, 300                       # 訓練年數；每 3 日取一日（相鄰日子差不多一樣）；樹的數目
PARAMS = dict(objective="regression", learning_rate=.03, num_leaves=31, min_data_in_leaf=2000, feature_fraction=.5, bagging_fraction=.7, bagging_freq=1, lambda_l2=10, max_bin=63, verbose=-1)
TARGETS = {                                            # 訓練目標：之後幾多日的名次；adj 先除以個別股票的波動，偏向平穩的升幅
    "rank5": ("rank", 5), "rank10": ("rank", 10), "rank20": ("rank", 20), "adj10": ("adj", 10), "adj20": ("adj", 20),
}
SEEDS = (1, 2, 3)
MEMBERS = {f"{k}_{s}": (*v, s) for k, v in TARGETS.items() for s in SEEDS}


class Table:
    """逐格資料：第 n 列是第 t[n] 日、第 i[n] 隻公司。"""
    def __init__(self, path):
        z = np.load(f"{path}/rows.npz"); self.path, self.t, self.i, self.full = path, z["t"], z["i"], z["full"]; b = np.load(f"{path}/base.npz"); self.days, self.names = b["days"], b["names"]
        self.year = np.array([int(d[:4]) for d in self.days]); self.start = np.searchsorted(self.t, np.arange(len(self.days) + 1)); self.X = [np.load(f"{path}/r_{f}.npy", mmap_mode="r") for f in D.FEATURES]
        self.M = pd.read_pickle(f"{path}/market.pkl").to_numpy(np.float32); self.vol = np.load(f"{path}/vol60.npy", mmap_mode="r"); self.y = {h: np.load(f"{path}/y{h}.npy", mmap_mode="r") for h in D.HOLDS}

    def rows(self, days):
        return np.concatenate([np.arange(self.start[d], self.start[d + 1]) for d in days]) if len(days) else np.zeros(0, int)

    def matrix(self, k):
        return np.column_stack([*[x[k] for x in self.X], self.M[self.t[k]]])


def training_days(tb, year, hold, seed):
    """預測 year 那年所用的訓練日子。t 日的答案要到 t+1+hold 日開市才知道，所以全部要早於該年第一日。"""
    first = int(np.searchsorted(tb.year, year)); begin = max(int(np.searchsorted(tb.year, year - YEARS)), 260); return np.arange(begin + (seed - 1) % EVERY, first - 1 - hold - 1, EVERY)


def fit(tb, year, kind, hold, seed, threads=2):
    k = tb.rows(training_days(tb, year, hold, seed)); y = np.asarray(tb.y[hold][k]); ok = tb.full[k] & np.isfinite(y); k, y = k[ok], pd.Series(y[ok]); y = y / np.asarray(tb.vol[k]) if kind == "adj" else y
    y = y.groupby(tb.t[k]).rank(pct=True).to_numpy() - .5; return lgb.train(dict(PARAMS, seed=seed, num_threads=threads), lgb.Dataset(tb.matrix(k), y, free_raw_data=True), ROUNDS)


def walk(tb, name, first, last, threads=2):
    out = np.full(len(tb.t), np.nan, np.float32)
    for year in range(first, last + 1):
        days = np.flatnonzero(tb.year == year)
        if len(days):
            k = tb.rows(days); out[k] = fit(tb, year, *MEMBERS[name], threads).predict(tb.matrix(k), num_threads=threads)
    return out


def vote(tb, preds):
    """把每個模型的預測轉成當日名次，再平均。愈高愈好。"""
    return np.mean([pd.Series(p).groupby(tb.t).rank(pct=True).to_numpy() for p in preds], axis=0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["walk", "freeze"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--first", type=int, required=True); ap.add_argument("--last", type=int); ap.add_argument("--only"); a = ap.parse_args()
    tb = Table(a.data); os.makedirs(a.out, exist_ok=True); names = [a.only] if a.only else list(MEMBERS)
    def job(n):
        t0 = time.time()
        if a.stage == "walk":
            np.save(f"{a.out}/{n}.npy", walk(tb, n, a.first, a.last))
        else:
            with gzip.open(f"{a.out}/{n}.txt.gz", "wt", compresslevel=9) as f:
                f.write(fit(tb, a.first, *MEMBERS[n]).model_to_string())
        print(n, round(time.time() - t0), "秒", flush=True)
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(job, names))
