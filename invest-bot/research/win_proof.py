"""第一百三十五輪：嚴格核對第一百三十四輪合格的做法。看過第一百三十四輪結果之後補充，只作核對。規則在計算之前寫在 WIN_RATE.md。
用法：python win_proof.py look  --data 資料夾 --out 資料夾 --span old、new 或 both [--rate 利率檔案]      收費、行業之內揀股、逐年、名單
      python win_proof.py swap  --data 資料夾 --out 資料夾 --span old、new 或 both                     保留持續性的隨機評分：把沽空比例在公司之間對調
      python win_proof.py judge
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_proof.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_core as C, win_filings_test as T, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); RULE, TIMES, SIDES = (200, .3, 60), 200, (.0005, .001, .002)                                     # RULE：第一百三十四輪合格的設定；SIDES：每邊收費
KINDS = ("其他", "金融", "地產及控股", "公用事業", "藥物及化工", "科技", "石油及天然氣", "零售及批發", "消費品製造"); ANY, WITHIN = "在全部公司之間對調", "只在同一行業之內對調"


def merge(r):
    p = f"{HERE}/results/win_rate_proof.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def load(data, out, span):
    pn, i0, m = C.load(data, out, "new" if span == "both" else span); i0 = int(np.searchsorted(pn.days, C.FULL)) if span == "both" else i0; V, s = C.value(data, out, pn), C.short(pn, out); return pn, i0, m, V, s, pn.full & H.moving(pn.AC) & np.isfinite(s)


def swap(s, rng, kind=None, tries=40):
    """把每間公司整段時間的沽空比例，在公司之間隨機對調，保留持續性。kind：只在同一行業之內對調。對調到的公司當日沒有數據，就再抽另一間；原本沒有數據的公司仍然沒有。"""
    out, n = np.full(s.shape, np.nan), s.shape[1]
    for _ in range(tries):
        to = np.arange(n)
        for i in [to] if kind is None else [np.flatnonzero(kind == k) for k in np.unique(kind)]:
            to[i] = rng.permutation(i)
        out = np.where(np.isfinite(out), out, s[:, to])
    return np.where(np.isfinite(s), np.where(np.isfinite(out), out, np.nanmedian(s, 1)[:, None]), np.nan)


def inside(V, can, score, n, part, kind):
    """每個行業各自保留評分最低的 part；行業之間的比例與市值最大的 n 間相同，行業之內按市值分配。"""
    whole = C.biggest(V, can, score, n)
    def f(t):
        i, w = whole(t); keep, out = [], []
        for k in np.unique(kind[i]):
            j = np.flatnonzero(kind[i] == k); a = j[np.argsort(score[t, i[j]], kind="stable")[:int(np.ceil(part * len(j)))]]; v = V[t, i[a]]; keep.append(i[a]); out.append(v / v.sum() * w[j].sum())
        return np.concatenate(keep), C.limit(np.concatenate(out))
    return f


def years(pn, v, start, m):
    """每個曆年高過指數多少。第一年由開始日起計。"""
    y, w, out = np.array([int(str(d)[:4]) for d in pn.days[start:]]), m[start:], {}
    for k in np.unique(y):
        i = np.flatnonzero(y == k); a = max(i[0] - 1, 0); out[int(k)] = float(v[i[-1]] / v[a] - w[i[-1]] / w[a])
    return out


def book(pn, f, i0, step, kind, base):
    """名單的樣子：每次有多少間、最大一間佔多少、每次換走多少、各行業比 base 多買或少買多少。"""
    r = []
    for j in C.begin(step):
        old = None
        for t in range(i0 + j, pn.T, step):
            i, w = f(t - 1); now = np.zeros(len(pn.names)); now[i] = w; b, u = base(t - 1); more = np.array([w[kind[i] == k].sum() - u[kind[b] == k].sum() for k in range(len(KINDS))]); turn = np.nan if old is None else np.abs(now - old).sum() / 2; r.append(np.r_[len(i), w.max(), np.sort(w)[-10:].sum(), turn, more]); e = min(t + step, pn.T - 1); g = now * np.nan_to_num(pn.AC[e] / pn.AC[t]); old = g / g.sum()
    a = np.nanmean(r, 0); return {"平均有多少間": float(a[0]), "最大一間": float(a[1]), "最大十間": float(a[2]), "每次換走": float(a[3]), "各行業多買或少買": dict(zip(KINDS, map(float, a[4:])))}


def test(data, out, span, rate=None):
    pn, i0, m, V, s, can = load(data, out, span); free, kind = C.interest(rate, pn), T.industry(T.Panel(data, out)); n, part, step = RULE; own, whole = C.biggest(V, can, s, n, part), C.biggest(V, can, s, n); go = lambda f, side=C.SIDE: C.middle([C.against(*C.hold(pn, f, i0 + j, step, side), m, free) for j in C.begin(step)])
    y = [years(pn, C.hold(pn, own, i0 + j, step)[0], i0 + j, m) for j in C.begin(step)]; r = {f"每邊收費 {x:.2%}": go(own, x) for x in SIDES} | {"不剔除": go(whole), "每個行業之內揀": go(inside(V, can, s, n, part, kind)), "逐年": {k: float(np.median([x[k] for x in y])) for k in y[0]}, "名單": book(pn, own, i0, step, kind, whole)}; return r


def chance(data, out, span):
    pn, i0, m, V, s, can = load(data, out, span); n, part, step = RULE; kind = T.industry(T.Panel(data, out)); kind[pn.spy] = 99; s = s.copy(); s[:, pn.spy] = np.nan; rows = np.unique([t - 1 for j in C.begin(step) for t in range(i0 + j, pn.T, step)])
    go = lambda score: float(np.median([(lambda a: a["extra"])(C.against(C.hold(pn, C.biggest(V, can, score, n, part), i0 + j, step)[0], np.empty(0), m)) for j in C.begin(step)])); own, score, r = go(s), np.full(s.shape, np.nan), {"own": go(s)}
    for q, (name, k) in enumerate(((ANY, None), (WITHIN, kind))):
        e = []
        for x in range(TIMES):
            score[rows] = swap(s[rows], np.random.default_rng([135, q, x]), k); e.append(go(score))
        e = np.array(e); r[name] = dict(low=float(np.quantile(e, .05)), middle=float(np.median(e)), high=float(np.quantile(e, .95)), beats=float((own > e).mean()))
    return r


def judge(r):
    """預先寫下的判斷。"""
    b = r["swap_new"][ANY]["beats"]; return {"對調評分": "通過" if b >= .95 else "勉強" if b >= .9 else "未能排除運氣", "beats": b, "每邊收費 0.20% 仍然高過指數": bool(r["look_new"]["每邊收費 0.20%"]["extra"] > 0)}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["look", "swap", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "both"]); ap.add_argument("--rate"); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_proof.json")))} if a.stage == "judge" else {f"look_{a.span}": test(a.data, a.out, a.span, a.rate)} if a.stage == "look" else {f"swap_{a.span}": chance(a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
