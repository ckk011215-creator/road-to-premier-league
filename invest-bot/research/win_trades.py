"""第九十九及一百零一輪：逐宗場外沽空成交，分開散戶及大戶的沽空，以及一日之內甚麼時候沽空。規則在計算之前寫在 WIN_RATE.md。
用法：gcc -O2 -o trades trades.c -lz
      python win_trades.py fetch --data 資料夾 --keep 資料夾 --tool 編譯好的程式 --agent "程式名稱" --first 2009-08 --last 2018-07
      python win_trades.py pack  --data 資料夾 --keep 資料夾 --out 資料夾
      python win_trades.py first --data 資料夾 --keep 資料夾 --out 資料夾          2018-07 之前：決定是否下載之後的檔案
      python win_trades.py second --data 資料夾 --keep 資料夾 --out 資料夾         2018-08 之後：確認
      python win_trades.py clock --data 資料夾 --keep 資料夾 --out 資料夾          第一百零一輪，2018-07 之前；確認用 clock_late
--data 及 --out 由 win_data.py 及 win_short.py 產生；--keep 存放每月合計。結果寫入 results/win_rate_trades.json，只有統計數字。
fetch 由 cdn.finra.org 下載每月檔案，邊下載邊加總，不留下原始檔案；每月每個代號只留下各組的股數及宗數。pack 按當時的代號對回公司，並與每日檔案核對。"""
import argparse, fcntl, json, os, subprocess, time, warnings
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import numpy as np, pandas as pd
import win_basket as B, win_filings as S, win_flow as F, win_next as N, win_short as H, win_sift as W

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW = N.OLD, N.NEW; SITE, CELLS, WIDE = "https://cdn.finra.org/equity/regsho/monthly", 64, 129


def months(first, last):
    """由 first 至 last 的月份，寫法是 2009-08。"""
    a, b = (int(x[:4]) * 12 + int(x[5:7]) - 1 for x in (first, last)); return [f"{m // 12}-{m % 12 + 1:02d}" for m in range(a, b + 1)]


def tickers(names):
    """每間公司用過的全部代號，不重複，按字母排列。"""
    return sorted({s for n in names for d in ["0000-00-00"] + [x.split(":")[0] for r in S.RENAMED.split() if r.split("=")[0] == n for x in r.split("=")[1].split(",")] for s in S.symbols(n, d)} | {n.split("-")[0] for n in names if n not in ("BRK-B", "BF-B")})


def one(name, keep, tool, agent, tries=3):
    """一個檔案。沒有這個檔案就傳回 None；否則傳回（行數、用了的宗數、不合理的宗數、檔案自己寫的宗數）及輸出檔案。"""
    out = f"{keep}/{name}.bin"
    for k in range(tries):
        p = subprocess.run(["bash", "-c", 'set -o pipefail; curl -sf -A "$1" --connect-timeout 20 --speed-limit 50000 --speed-time 60 "$2" | "$3" "$4" "$5"', "x", agent, f"{SITE}/{name}.zip", tool, f"{keep}/tickers.txt", out], capture_output=True, text=True)
        if p.returncode == 0:
            n = [int(x) for x in p.stdout.split()]
            if n[3] < 0 or n[0] - n[3] in (1, 2):
                return n, out
            raise SystemExit(f"{name}：檔案寫 {n[3]} 宗，實際讀到 {n[0]} 行")
        if k == 0 and subprocess.run(["curl", "-s", "-o", "/dev/null", "-I", "-A", agent, "-w", "%{http_code}", f"{SITE}/{name}.zip"], capture_output=True, text=True).stdout in ("403", "404"):
            return None                                                                                                 # 官方網站對不存在的檔案傳回 403
        time.sleep(5 * (k + 1))
    raise SystemExit(f"{name}：下載失敗 {p.stderr[:200]}")


def month(ym, keep, tool, agent):
    """一個月的全部檔案，合計之後存檔。Nasdaq 設施的檔案由 2010 年起分為幾份。"""
    p = f"{keep}/{ym}.npz"
    if os.path.exists(p):
        return ym, None
    q, total, info, t0 = ym.replace("-", ""), 0., {}, time.time(); parts = [f"FNSQsh{q}"] + [f"FNSQsh{q}_{k}" for k in range(1, 13)]
    for group in (parts[:1], parts[1:], [f"FNYXsh{q}"], [f"FNQCsh{q}"], [f"FNRAsh{q}"]):
        for name in group:
            r = one(name, keep, tool, agent)
            if r is None:
                break
            info[name] = r[0]; total = total + np.fromfile(r[1], np.float32).reshape(31, -1, WIDE); os.remove(r[1])
    if not any(n.startswith("FNSQ") for n in info) or not any(n.startswith("FNYX") for n in info):
        raise SystemExit(f"{ym}：欠缺檔案 {sorted(info)}")
    np.savez_compressed(f"{p}.tmp.npz", x=total); os.replace(f"{p}.tmp.npz", p); json.dump(info, open(f"{keep}/{ym}.json", "w")); return ym, (len(info), sum(n[1] for n in info.values()), round(time.time() - t0))


def fetch(data, keep, tool, agent, first, last, workers=3):
    os.makedirs(keep, exist_ok=True); names = [str(n) for n in np.load(f"{data}/base.npz")["names"]]; s = tickers(names); p = f"{keep}/tickers.txt"
    if os.path.exists(p) and open(p).read().split() != s:
        raise SystemExit("代號清單與之前不同，請用新的資料夾")
    open(p, "w").write("\n".join(s) + "\n"); print(len(s), "個代號", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        for ym, r in pool.map(lambda m: month(m, keep, tool, agent), months(first, last)):
            print(ym, "已有" if r is None else "{} 份檔案，{} 宗，{} 秒".format(*r), flush=True)


# ---------------------------------------------------------------- 對回公司

def own(x, ym, names, spots, daily=None):
    """一個月的「31 日 × 代號 × 格」按當時的代號對回公司，全月合計。daily：每日檔案的沽空量（31 日 × 公司），用來核對正常交易時間的股數。傳回（公司 × 格, 每日正常時間合計）。"""
    M, D = np.zeros((len(names), WIDE)), np.full((31, len(names)), np.nan); has = x[:, :, CELLS:2 * CELLS].sum(2) > 0
    for i, n in enumerate(names):
        for d in range(31):
            j = next((spots[s] for s in S.symbols(n, f"{ym}-{d + 1:02d}") if s in spots and has[d, spots[s]]), None)
            if j is not None:
                M[i] += x[d, j]; D[d, i] = x[d, j, :CELLS].reshape(4, 4, 4)[:, :, :3].sum()
    return M, D


def _own(job):
    ym, keep, names, spots = job; return own(np.load(f"{keep}/{ym}.npz")["x"].astype(float), ym, names, spots)


def pack(data, keep, out, workers=2):
    """傳回每月每間公司各格的合計，並與每日檔案核對。存為 trades.npz：months、x（月 × 公司 × 格）、same（每月：逐宗合計 ÷ 每日檔案的中位數，以及相差一成以內的比例）。"""
    f = np.load(f"{data}/base.npz"); names, days = [str(n) for n in f["names"]], [str(d) for d in f["days"]]; spots = {s: j for j, s in enumerate(open(f"{keep}/tickers.txt").read().split())}; ms = sorted(p[:-4] for p in os.listdir(keep) if p.endswith(".npz") and p[4] == "-"); short = np.load(f"{out}/short.npy", mmap_mode="r")[0]; X, same = np.zeros((len(ms), len(names), WIDE), np.float32), []
    with ProcessPoolExecutor(workers) as pool:
        for m, (M, D) in enumerate(pool.map(_own, [(ym, keep, names, spots) for ym in ms])):
            X[m] = M; k = [j for j, d in enumerate(days) if d[:7] == ms[m]]; a, b = D[[int(days[j][8:]) - 1 for j in k]], np.asarray(short[k], float); ok = (b > 1000); q = np.nan_to_num(a[ok]) / b[ok]; same.append((float(np.median(q)), float((abs(q - 1) < .1).mean()), int(ok.sum())))
    np.savez_compressed(f"{keep}/trades.npz", months=np.array(ms), x=X, same=np.array(same)); return ms, X, np.array(same)


# ---------------------------------------------------------------- 第九十九輪

READY, NOW = 15, N.NOW; MAIN, REST, SHORTS, LARGE, BUYS = WAYS = ("甲：剔除填補散戶買盤的沽空", "乙：只計其餘的沽空", "丙：只計散戶沽空", "丁：只計大額沽空", "戊：散戶買盤，愈高愈好"); SLACK, BETTER = .3, .3


def latest(days, ms):
    """每日收市後，最近已公布的是哪一個月（ms 的次序；沒有就是 −1）。一個月的檔案，當作翌月 15 日收市後才可以使用。"""
    at = {m: k for k, m in enumerate(ms)}; r = []
    for d in map(str, days):
        k = int(d[:4]) * 12 + int(d[5:7]) - 1 - (1 if int(d[8:10]) >= READY else 2); r.append(at.get(f"{k // 12}-{k % 12 + 1:02d}", -1))
    return np.array(r)


def split(X):
    """每月每間公司，正常交易時間之內各類沽空佔沽空股數的比例：散戶買入、散戶沽空、其餘、大額。X：月 × 公司 × 格。"""
    v = X[..., :CELLS].astype(float).reshape(*X.shape[:2], 4, 4, 4)[..., :3].sum(-1); all_ = v.sum((2, 3)); all_ = np.where(all_ > 0, all_, np.nan); return dict(buy=v[:, :, 3].sum(2) / all_, sell=v[:, :, 1].sum(2) / all_, rest=(v[:, :, 0] + v[:, :, 2]).sum(2) / all_, large=v[..., 3].sum(2) / all_)


def measures(short, part, at):
    """五種計法，全部改為愈低愈好。short：過去 20 日的沽空比例；part：split 的結果；at：latest 的結果。"""
    a, b, c, d = (np.where((at >= 0)[:, None], part[k][np.maximum(at, 0)], np.nan) for k in ("buy", "sell", "rest", "large")); r = short; return {MAIN: (1 - a) * r / (1 - a * r), REST: c * r / (1 - a * r - b * r), SHORTS: b * r, LARGE: d * r, BUYS: -a * r}


OPEN, MIDDAY, EARLY = CLOCK = ("己：只計開市首半小時的沽空", "庚：只計中段的沽空", "辛：剔除收市前半小時的沽空")


def clock(X):
    """第一百零一輪。每月每間公司，正常交易時間之內，三段時間各佔沽空股數的比例。"""
    v = X[..., :CELLS].astype(float).reshape(*X.shape[:2], 4, 4, 4)[..., :3].sum((2, 3)); all_ = v.sum(-1); return v / np.where(all_ > 0, all_, np.nan)[..., None]


def hours(short, part, at):
    """第一百零一輪的三種計法，全部愈低愈好。"""
    h = np.where((at >= 0)[:, None, None], part[np.maximum(at, 0)], np.nan); return {OPEN: h[..., 0] * short, MIDDAY: h[..., 1] * short, EARLY: (1 - h[..., 2]) * short}


def pick(r, span):
    """第一百零一輪登記的揀選條件：t 值最高的一種，要高過現有最少 0.3。"""
    t = {n: r[n]["fifth"][span]["t"] for n in (NOW, *CLOCK)}; best = max(CLOCK, key=t.get); return dict(t=t, best=best, go_on=bool(t[best] >= t[NOW] + BETTER))


def compare(p, X, can, spans):
    """每種計法與現有做法，用同一批公司及日子比較：最低五分之一（持有 20 日），每次 2 隻（持有 60 日）。"""
    z = N.inside(p.b.days, spans); r = {n: dict(fifth=W.fifth(W.group(p, 20, can, v), spans), two=H.each_day(W.group(p, 60, can, v), 2, 2 * W.SIDE, spans, 60, need=W.NEED)) for n, v in ({NOW: p.short} | X).items()}
    return r | {"與現有的名次相關": {n: {k: F.alike(np.where(can, p.short, np.nan), np.where(can, v, np.nan), q & can.any(1)) for k, q in z.items()} for n, v in X.items()}}


def choose(r, span):
    """登記的下載條件。"""
    t = {n: r[n]["fifth"][span]["t"] for n in (NOW, *WAYS)}; best = max(WAYS, key=t.get); one, two = t[MAIN] >= t[NOW] - SLACK, t[best] >= t[NOW] + BETTER
    return dict(t=t, best=best, checks={"甲不低於現有減 0.3": bool(one), "最高的一種高過現有最少 0.3": bool(two)}, go_on=bool(one or two), judge=[MAIN] * bool(one or two) + [best] * bool(two and best != MAIN))


def confirm(r, name, span):
    """登記的確認標準，與第九十三至九十五輪相同。"""
    x, y = r[name], r[NOW]; a, b = x["two"][span], y["two"][span]; t, u = x["fifth"][span]["t"], y["fifth"][span]["t"]; return N.decide(name, NOW, {"t 值達到 2.5": t >= 2.5, "t 值高於現有": t > u, "2 隻、60 日的勝率及每宗平均都高於現有": a["net_win"] > b["net_win"] and a["net"] > b["net"]})


def load(data, out, keep):
    f = np.load(f"{keep}/trades.npz"); p = N.Pool(data, out, holds=(20, 60), fix=B.whole); at = latest(p.b.days, [str(m) for m in f["months"]]); part = split(f["x"]); X = measures(p.short, part, at); return p, part, at, X, p.can & np.logical_and.reduce([np.isfinite(v) for v in X.values()]), [str(m) for m in f["months"]], f["same"]


def picture(part, can, at, ms):
    """描述：每年各類沽空佔多少（可以選的公司的平均），以及散戶買入的比例與上一個月的相關。"""
    seen = np.stack([can[at == k].any(0) if (at == k).any() else np.zeros(can.shape[1], bool) for k in range(len(ms))]); year = np.array([m[:4] for m in ms]); mean = {y: {k: float(np.nanmean(np.where(seen, v, np.nan)[year == y])) for k, v in part.items()} for y in sorted(set(year)) if seen[year == y].any()}
    return dict(yearly=mean, steady={k: float(np.nanmean([pd.Series(v[m][seen[m]]).corr(pd.Series(v[m - 1][seen[m]]), method="spearman") for m in range(1, len(ms)) if seen[m].sum() > 30])) for k, v in part.items()})


def first(data, out, keep):
    """只看 2018-07 之前，決定是否下載之後的檔案。"""
    p, part, at, X, can, ms, same = load(data, out, keep); old = {OLD: N.TWO[OLD]}; r = compare(p, X, can, old); q = N.inside(p.b.days, old)[OLD]; return r | dict(coverage=float(can[q].sum(1).mean() / p.can[q].sum(1).mean()), same=dict(median=float(np.median(same[:, 0])), lowest=float(same[:, 0].min()), close=float(np.average(same[:, 1], weights=same[:, 2]))), picture=picture(part, can & q[:, None], at, ms), verdict=choose(r, OLD))


def second(data, out, keep, chosen):
    """2018-08 之後，只判斷登記的一至兩種；其餘只作記錄。"""
    p, part, at, X, can, ms, same = load(data, out, keep); r = compare(p, X, can, N.TWO); q = N.inside(p.b.days, N.TWO)[NEW]; return r | dict(coverage=float(can[q].sum(1).mean() / p.can[q].sum(1).mean()), same=dict(median=float(np.median(same[:, 0])), lowest=float(same[:, 0].min()), close=float(np.average(same[:, 1], weights=same[:, 2]))), picture=picture(part, can, at, ms), verdict={n: confirm(r, n, NEW) for n in chosen})


def timed(data, out, keep, late=False):
    """第一百零一輪。late=False：只看 2018-07 之前，揀選；late=True：2018-08 之後，確認揀中的一種。"""
    f = np.load(f"{keep}/trades.npz"); p = N.Pool(data, out, holds=(20, 60), fix=B.whole); ms = [str(m) for m in f["months"]]; X = hours(p.short, clock(f["x"]), latest(p.b.days, ms)); can = p.can & np.logical_and.reduce([np.isfinite(v) for v in X.values()]); spans = N.TWO if late else {OLD: N.TWO[OLD]}; r = compare(p, X, can, spans)
    return r | dict(verdict=confirm(r, json.load(open(f"{HERE}/results/win_rate_trades.json"))["clock"]["verdict"]["best"], NEW) if late else pick(r, OLD))


BOTH = "壬：現有的沽空比例及散戶沽空，兩個名次平均"


def both(short, retail, can):
    """第一百零四輪。兩種沽空各自在當日可以選的公司之中排名次（0 至 1），再平均，愈低愈好。"""
    return (H.place(short, can) + H.place(retail, can)) / 2


def blend(data, out, keep, late=False):
    """第一百零四輪。late=False：只看 2018-07 之前，揀選；late=True：2018-08 之後，確認。"""
    p, part, at, X, can, *_ = load(data, out, keep); r = compare(p, {SHORTS: X[SHORTS], BOTH: both(p.short, X[SHORTS], can)}, can, N.TWO if late else {OLD: N.TWO[OLD]}); return r | dict(verdict=confirm(r, BOTH, NEW) if late else worth(r, OLD))


def worth(r, span):
    """第一百零四輪登記的揀選條件，兩項都要符合。"""
    a, b = r[BOTH], r[NOW]; x, y = a["two"][span], b["two"][span]; checks = {"t 值高過現有最少 0.3": a["fifth"][span]["t"] >= b["fifth"][span]["t"] + BETTER, "2 隻、60 日的勝率及每宗平均都不低於現有": x["net_win"] >= y["net_win"] and x["net"] >= y["net"]}; return dict(checks={k: bool(v) for k, v in checks.items()}, go_on=bool(all(checks.values())))


def merge(r):
    p = f"{HERE}/results/win_rate_trades.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["fetch", "pack", "first", "second", "clock", "clock_late", "blend", "blend_late"]); ap.add_argument("--data", required=True); ap.add_argument("--keep", required=True); ap.add_argument("--out"); ap.add_argument("--tool"); ap.add_argument("--agent"); ap.add_argument("--first"); ap.add_argument("--last"); a = ap.parse_args()
    if a.stage == "fetch":
        fetch(a.data, a.keep, os.path.abspath(a.tool), a.agent, a.first, a.last)
    elif a.stage == "pack":
        ms, X, same = pack(a.data, a.keep, a.out); print(ms[0], ms[-1], len(ms)); [print(m, *(round(v, 3) for v in q)) for m, q in zip(ms, same)]
    elif a.stage.startswith(("clock", "blend")):
        r = {a.stage: (timed if a.stage.startswith("clock") else blend)(a.data, a.out, a.keep, a.stage.endswith("_late"))}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        r = {"first": first(a.data, a.out, a.keep)} if a.stage == "first" else {"second": second(a.data, a.out, a.keep, json.load(open(f"{HERE}/results/win_rate_trades.json"))["first"]["verdict"]["judge"])}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
