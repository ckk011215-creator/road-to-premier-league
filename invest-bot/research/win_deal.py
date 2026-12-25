"""第一百四十八輪：買已經公布被收購的公司，等待收購完成。規則在計算之前寫在 WIN_RATE.md。
用法：python win_deal.py real  --data 資料夾 --out 資料夾 --rate 利率檔 --span old 或 new
      python win_deal.py judge
      python win_deal.py hold  --data 資料夾 --out 資料夾 --rate 利率檔 --span old 或 new      看過結果之後的補充：跌 5% 不賣，一直等到完成，最長 250 日
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生；利率檔是 CSV，要有 Date 及 TBILL3M（百分比）兩欄。結果寫入 results/win_rate_deal.json，只有統計數字。"""
import argparse, fcntl, gzip, heapq, json, os, warnings
import numpy as np
import win_basket as B, win_core as C, win_filings as F, win_match as A, win_order as X, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, WAIT, LIMIT, STOP, NEAR = 5, X.SIDE, 5, 250, .05, .97; JUMPS, QUIETS = (.05, .075, .10), (.005, .0075, .010); MAIN = (.075, .0075)
DEAL, CASH, BILL, ALL = "一半新賣法，一半收購對象", "一半新賣法，一半現金（沒有利息）", "一半新賣法，一半國庫券", "全部新賣法"


def merge(r):
    p = f"{HERE}/results/win_rate_deal.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def signed(pn, out):
    """在 j 日前後（前一日至後三日）有沒有「簽訂重大合約」公告（8-K 第 1.01 項）。"""
    days, ids, z = np.array([str(d)[:10] for d in pn.days]), F.companies(), np.zeros(pn.AC.shape, bool)
    for i, n in enumerate(pn.names):
        for cik, _ in ids.get(n, []):
            p = f"{out}/lists/{cik}.json.gz"
            for form, filed, _, _, items in (json.load(gzip.open(p))["rows"] if os.path.exists(p) else []):
                if form == "8-K" and "1.01" in (items or "").split(","):
                    q = int(np.searchsorted(days, filed)); z[max(q - 3, 0):q + 2, i] = True
    return z


def waiting(pn, full, sign, jump, quiet):
    """每日收市後，正在等待完成收購的公司。數值是公布當日（跳升日）的位置，−1 代表不合格。
    條件：跳升日比指數多升 jump 或以上，前後有簽約公告；翌日起至今最少 5 日，每日升跌的平均幅度低於 quiet；現價不低過跳升日收市價的 97%；仍然是成分股；跳升之後不超過 250 日。"""
    r = np.full(pn.AC.shape, np.nan); r[1:] = pn.AC[1:] / pn.AC[:-1] - 1; z = np.full(pn.AC.shape, -1); more = r - r[:, [pn.spy]]
    for j, i in np.argwhere((more >= jump) & sign & full):
        t = np.arange(j + WAIT, min(j + LIMIT, pn.T))
        if len(t):
            y = np.nan_to_num(r[j + 1:t[-1] + 1, i]); far = np.sqrt(np.cumsum(y ** 2) / np.arange(1, len(y) + 1)); ok = (far[t - j - 1] < quiet) & (pn.AC[t, i] >= NEAR * pn.AC[j, i]) & pn.trade[t, i] & full[t, i]; z[t[ok], i] = np.maximum(z[t[ok], i], j)
    return z


def leave(pn, t, i):
    """在 t 開市買入，在哪一日開市賣出，以及結局。收市價比買入價低 5% 或以上，當作收購失敗，下一日賣出；最長 250 日；期間停止買賣就是完成收購，按最後價收錢。"""
    d = np.arange(t, min(t + LIMIT, pn.T, int(pn.last[i]) + 1)); hit = pn.AC[d, i] <= (1 - STOP) * W.price(pn, t, i); e, why = (int(d[hit.argmax()]) + 1, "失敗") if hit.any() else (t + LIMIT, "到期")
    while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
        e += 1
    return (int(pn.last[i]) + 1, "完成") if pn.last[i] < min(e, pn.T - 1) else (e, why)


def plan(pn, wait, start, k=K):
    """戶口分 k 份，有空位就買入最近公布的一宗；同一宗只買一次。"""
    todo, until, used, r = [(start, n) for n in range(k)], {}, set(), []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = wait[t - 1].copy(); s[[i for i, e in until.items() if e >= t]] = -1
        for i in np.flatnonzero(s >= 0):
            if (i, s[i]) in used:
                s[i] = -1
        i = int(s.argmax())
        if s[i] < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e, why = leave(pn, t, i); gone = why == "完成"; until[i] = e; used.add((i, s[i])); r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r


def every(pn, wait, start, cash):
    """每一宗都買一次，由合格之後第一個開市買入（同一公司未賣出之前不重複買）。傳回每宗的統計。"""
    r, open_ = [], 0
    for i in np.flatnonzero((wait[start - 1:] >= 0).any(0)):
        until, seen = 0, set()
        for t in np.flatnonzero(wait[start - 1:, i] >= 0) + start:
            j = wait[t - 1, i]
            if t >= pn.T or t <= until or j in seen or not pn.trade[t, i]:
                continue
            e, why = leave(pn, t, i); until = e; seen.add(j)
            if e >= pn.T:
                open_ += 1; continue
            r.append((t, e, i, why, (1 - SIDE) * X.money(pn, e, i, why == "完成", None) / W.price(pn, t, i) - 1, W.price(pn, min(e, pn.T - 1), pn.spy) / W.price(pn, t, pn.spy) - 1, cash[min(e, pn.T - 1)] / cash[t] - 1))
    return r, open_


def tell(r, open_):
    """逐宗計的成績。資金年率：全部淨回報除以全部持有日數，再乘 252。"""
    if len(r) < 3:
        return dict(count=len(r), open=open_)
    held, net, m, bill = (np.array([x[k] - x[0] if k == 1 else x[k] for x in r], float) for k in (1, 4, 5, 6)); why = [x[3] for x in r]; mean = lambda x: float(x.mean()) if len(x) else 0.
    return dict(count=len(r), open=open_, win=mean(net > 0), net=mean(net), t=float(net.mean() / net.std(ddof=1) * np.sqrt(len(net))), gain=mean(net[net > 0]), lose=mean(net[net <= 0]), worst=float(net.min()), held=mean(held), rate=float(net.sum() / held.sum() * 252), bill=float(bill.sum() / held.sum() * 252), market=float(m.sum() / held.sum() * 252), beta=float(np.cov(net, m)[0, 1] / m.var(ddof=1)), sum=float(net.sum()), square=float((net ** 2).sum())) | {k: why.count(k) for k in ("完成", "失敗", "到期")}


def real(data, out, rate, span):
    pn, can, i0, m, scores, random = X.load(data, out, span, 36); full, cash, sign = B.whole(pn).full, C.interest(rate, pn), signed(pn, out); waits = {(a, b): waiting(pn, full, sign, a, b) for a in JUMPS for b in QUIETS}; names = list(pn.names); one = {n: every(pn, w, i0, cash) for n, w in waits.items()}
    for t, e, i, why, net, *_ in sorted(one[MAIN][0]):
        print(str(pn.days[t])[:10], str(pn.days[min(e, pn.T - 1)])[:10], names[i], why, f"{net:+.1%}")
    grid, r = list(waits.values()), {n: [] for n in ("戶口", DEAL, CASH, BILL, ALL)}
    for q, (h, s, ok, i) in enumerate(X.settings(scores, can, i0, random)):
        w = grid[q // 12]; x = plan(pn, w, i); net = np.array([(1 - SIDE) * X.money(pn, e, c, gone, p) / W.price(pn, t, c) - 1 for t, e, _, c, gone, p in x if e < pn.T]); v = X.account(pn, x, i, k=K); used = sum(min(e, pn.T) - t for t, e, *_ in x) / (K * (pn.T - i)); r["戶口"].append(C.against(v, net, m) | dict(used=float(used)))
        g, d, c = X.days(X.PICK, h); v = X.account(pn, X.plan(pn, s, ok, i, g, d, c), i)[d // X.K * (X.K - 1) - 1:]; a = pn.T - len(v); v = v / v[0]; w = X.account(pn, plan(pn, w, a), a, k=K); f = cash[a:] / cash[a]
        for n, y in {DEAL: .5 * v + .5 * w / w[0], CASH: .5 * v + .5, BILL: .5 * v + .5 * f, ALL: v}.items():
            r[n].append(C.against(y, np.array([]), m))
    return {"逐宗": {f"跳升 {a:.1%}，之後波幅低於 {b:.2%}": tell(*one[(a, b)]) for a, b in waits}} | {n: A.total(x) for n, x in r.items()}


def judge(r):
    """標準在計算之前寫下。逐宗的標準只看中間一格（跳升 7.5%，波幅低於 0.75%），戶口用 108 個設定的中位數。"""
    n = f"跳升 {MAIN[0]:.1%}，之後波幅低於 {MAIN[1]:.2%}"; one = [r[s]["逐宗"][n] for s in ("old", "new")]; two = [r[s] for s in ("old", "new")]; c, a, b = (sum(x[k] for x in one) for k in ("count", "sum", "square")); t = a / c / np.sqrt((b - a * a / c) / (c - 1) / c)
    checks = {"兩段時間，扣費後勝率都有 80% 或以上": all(x["win"] >= .8 for x in one), "兩段時間，每宗平均都賺錢，合計 t 值 2.5 或以上": all(x["net"] > 0 for x in one) and t >= 2.5, "兩段時間，投入資金的年率都高過國庫券最少 1 點": all(x["rate"] >= x["bill"] + .01 for x in one), "五份戶口最大跌幅兩段都不深過 15%": all(x["戶口"]["drawdown"] >= -.15 for x in two),
        "一半新賣法加一半收購對象，兩段都比留現金每年多最少 0.5 點，跌幅不深過 2 點": all(x[DEAL]["yearly"] >= x[CASH]["yearly"] + .005 and x[DEAL]["drawdown"] >= x[CASH]["drawdown"] - .02 for x in two)}
    return dict(count=int(c), t=float(t), checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "judge", "hold"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--rate"); ap.add_argument("--span", choices=["old", "new"]); a = ap.parse_args()
    if a.stage == "hold":
        STOP = 1.                                                                                                                 # 股價不會跌到零，等於不設止蝕
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_deal.json")))} if a.stage == "judge" else {a.span + ("_hold" if a.stage == "hold" else ""): real(a.data, a.out, a.rate, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
