"""新聞測試：由 GDELT 公開新聞資料庫抽樣，計每日每間公司的新聞篇數及語氣，再看之後的股價表現。規則見 WIN_RATE.md。

每個交易日讀四個時段（世界時間 13、15、17、19 時），全部早於美股收市。這個資料庫的公開下載只覆蓋 2015 年 3 月至 2019 年 4 月。
公司名稱對照表 news_names.txt 包括之後被剔除、收購或改名的公司。「!」代表名稱太普通（例如 Target），要連同 Inc、Corp 等字尾出現才算。
用法：python win_news.py read --data win_data 的輸出 --out 資料夾      約讀 170 GB，15 分鐘；只存每篇文章的語氣，不存原文
      python win_news.py test --data win_data 的輸出 --out 同一資料夾
"""
import argparse, functools, glob, json, os, re, time, urllib.error, urllib.request
from multiprocessing import Pool
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); URL = "https://gdelt-open-data.s3.amazonaws.com/v2/gkg/"
SPAN, HOURS = ("2015-03-02", "2019-04-18"), ("1300", "1500", "1700", "1900")
ENDINGS = {b"inc", b"corp", b"corporation", b"co", b"company", b"companies", b"cos", b"ltd", b"limited", b"plc", b"group", b"holdings", b"holding", b"llc", b"lp", b"nv", b"sa", b"incorporated", b"the"}
FIRM = ENDINGS - {b"group", b"the"}


def tidy(name):
    """統一公司名稱寫法：細楷、去標點、去字尾。傳回 (名稱, 有沒有公司字尾)。"""
    w = re.sub(rb"[^a-z0-9]+", b" ", name.lower()).split(); firm = False; w = w[1:] if w and w[0] == b"the" else w
    while len(w) > 1 and w[-1] in ENDINGS:
        firm |= w[-1] in FIRM; w = w[:-1]
    return b" ".join(w), firm


def book(names):
    pos, out = {n: i for i, n in enumerate(names)}, {}
    for line in open(f"{HERE}/news_names.txt", encoding="utf-8"):
        ticker, words = line.strip().split("=", 1)
        if ticker in pos:
            for w in words.split(";"):
                out.setdefault(w.lstrip("!").encode(), []).append((pos[ticker], w.startswith("!")))
    return out


def setup(path, out):
    global _names, _member, _day, _out, _find; z = np.load(f"{path}/base.npz"); _names, _member, _out = book(z["names"]), z["member"], out; _day = {d: i for i, d in enumerate(z["days"])}
    @functools.lru_cache(2_000_000)
    def find(raw):
        name, firm = tidy(raw); return tuple(i for i, strict in _names.get(name, ()) if firm or not strict)
    _find = find


def articles(raw, member):
    """逐篇抽出提到的成分股。一篇文章提到超過 8 間就不用（多數是股價列表）。"""
    rows, n = [], 0
    for line in raw.split(b"\n"):
        p = line.split(b"\t", 17)
        if len(p) < 17:
            continue
        n += 1; hit = {i for x in p[14].split(b";") if x for i in _find(x.rsplit(b",", 1)[0]) if member[i]}
        if hit and len(hit) <= 8:
            try:
                tone = float(p[15].split(b",")[0])
            except ValueError:
                continue
            rows += [(i, len(hit), tone, b"ECON_STOCKMARKET" in p[7]) for i in hit]
    return np.array(rows, np.float32).reshape(-1, 4), n


def read_one(a):
    day, hour = a; f = f"{_out}/{day}_{hour}.npz"
    if os.path.exists(f):
        return 0, 0
    for _ in range(3):
        try:
            raw = urllib.request.urlopen(f"{URL}{day.replace('-', '')}{hour}00.gkg.csv", timeout=60).read(); break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 0, 0
        except OSError:
            time.sleep(2)
    else:
        return 0, 0
    r, n = articles(raw, _member[_day[day]]); np.savez_compressed(f, r=r, n=n); return len(r), n


def newey(x, lag):
    """平均數及 t 值；持有期重疊，所以用 Newey-West 調整。"""
    x = x[np.isfinite(x)]; n = len(x); e = x - x.mean(); s = e @ e / n
    for h in range(1, lag + 1):
        s += 2 * (1 - h / (lag + 1)) * (e[h:] @ e[:-h]) / n
    return float(x.mean()), float(x.mean() / np.sqrt(s / n))


def test(path, out):
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); days, N, T = z["days"], len(z["names"]), len(z["days"]); at = {d: i for i, d in enumerate(days)}; kinds = ("全部文章", "提及少過四間公司", "股市文章"); C, S = ({k: np.zeros((T, N), np.float32) for k in kinds} for _ in range(2)); total = 0; seen = np.zeros(T, bool)
    for f in sorted(glob.glob(f"{out}/*_*.npz")):
        d = at[os.path.basename(f)[:10]]; q = np.load(f); a = q["r"]; total += int(q["n"]); seen[d] = True; j = a[:, 0].astype(int)
        for k, m in zip(kinds, (np.ones(len(a), bool), a[:, 1] <= 3, a[:, -1].astype(int) % 2 == 1)):
            np.add.at(C[k][d], j[m], 1); np.add.at(S[k][d], j[m], a[m, 2])
    d0, d1 = np.flatnonzero(seen)[[0, -1]]; g = r["full"] & (r["t"] >= d0 + 60) & (r["t"] <= d1); t, i = r["t"][g], r["i"][g]; mid = (d0 + 60 + d1) // 2; roll = lambda a, n: pd.DataFrame(a).rolling(n, min_periods=n).sum().to_numpy(); Y = {h: np.load(f"{path}/y{h}.npy")[g] for h in (5, 10, 20)}; res = []
    def score(name, pick, hold, base=None):
        """pick 選中的股票與當日對照組（base，預設全部成分股）比較：之後回報及勝率。"""
        y = Y[hold]; ok = np.isfinite(y) & (True if base is None else base); d = pd.DataFrame(dict(t=t[ok], y=y[ok], s=pick[ok])); d["win"] = (d.y > 0).astype(float); q = d.groupby("t"); d["x"], d["w"] = d.y - q.y.transform("mean"), d.win - q.win.transform("mean"); e = d[d.s].groupby("t").x.mean().reindex(range(d0, d1 + 1)).to_numpy(); m, tv = newey(e, hold)
        res.append(dict(name=name, hold=hold, per_day=float(d.s.sum() / d.t.nunique()), extra=m, t=tv, first=float(np.nanmean(e[:mid - d0])), second=float(np.nanmean(e[mid - d0:])), win=float(d.w[d.s].mean())))
    top = lambda v, ok: pd.Series(np.where(ok, v, np.nan)).groupby(t).rank(pct=True).to_numpy()
    for k in kinds:
        for n, need in ((5, 3), (20, 8)):
            c = roll(C[k], n); tone = np.where(c >= need, roll(S[k], n) / np.maximum(c, 1), np.nan)[t, i]; has = np.isfinite(tone)
            for h in (5, 20):
                q = top(tone, has & np.isfinite(Y[h])); score(f"{k}，過去 {n} 日語氣最好五分之一", q > .8, h, has); score(f"{k}，過去 {n} 日語氣最差五分之一", q <= .2, h, has)
    c5, c60 = roll(C[kinds[0]], 5), roll(C[kinds[0]], 60); surge = np.where(c60 >= 12, c5 / np.maximum(c60 / 12, 1e-9), np.nan)[t, i]
    for look in (1, 5):
        q = np.load(f"{path}/r_ret{look}.npy")[g]
        for side, m in (("升得最多一成", q > .9), ("跌得最多一成", q <= .1)):
            for lab, s in (("新聞突然增加", surge >= 1.5), ("新聞沒有增加", surge < 1), ("平時少新聞", ~np.isfinite(surge))):
                for h in (5, 10, 20):
                    score(f"過去 {look} 日{side}，{lab}", m & s, h)
    return dict(days=[str(days[d0]), str(days[d1])], trading_days=int(seen.sum()), articles=total, mentions=int(C[kinds[0]].sum()), tests=res)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["read", "test"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--workers", type=int, default=10); ap.add_argument("--span", nargs=2, default=SPAN); a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    if a.stage == "read":
        jobs = [(str(d), h) for d in np.load(f"{a.data}/base.npz")["days"] if a.span[0] <= d <= a.span[1] for h in HOURS]
        with Pool(a.workers, setup, (a.data, a.out)) as p:
            done = list(p.imap_unordered(read_one, jobs, chunksize=2))
        print("檔案", len(jobs), "提及", sum(x[0] for x in done), "文章", sum(x[1] for x in done))
    else:
        r = test(a.data, a.out); json.dump(r, open(f"{HERE}/results/win_rate_news.json", "w"), ensure_ascii=False, indent=1); print({k: v for k, v in r.items() if k != "tests"})
        for x in r["tests"]:
            print(f"{x['name']:34s} {x['hold']:2d} 日 每日 {x['per_day']:.0f} 間 相差 {100 * x['extra']:+.2f}%（前 {100 * x['first']:+.2f}／後 {100 * x['second']:+.2f}） t={x['t']:+.1f} 勝率相差 {100 * x['win']:+.1f}")
