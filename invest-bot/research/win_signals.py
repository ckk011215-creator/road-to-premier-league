"""第一百二十六輪：網上教學最常見的技術訊號，逐個量度真實勝率。規則在計算之前寫在 WIN_RATE.md。
用法：python win_signals.py --data 資料夾
資料夾由 win_data.py 產生。結果寫入 results/win_rate_signals.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np
import win_basket as B, win_data as D, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SIDE, GOAL, HOLD, CAP, LEAST, NEED = .0005, .03, 60, 120, 30, 2.9; EARLY = "1996-07 至 2009-08"; SPANS = {EARLY: ("1996-07-01", H.FIRST)} | N.TWO; NEW, DAYS = "新賣法", (5, 20, 60)
RISE = ("黃金交叉：50 日線升穿 200 日線", "收市價升穿 200 日線", "MACD 升穿訊號線", "突破過去 20 日最高價", "創一年新高", "成交量是平日兩倍而且升 2%", "裂口高開 2% 而且守得住")
FALL = ("RSI 由 30 以下升返上來", "由布林帶下軌以下升返上來", "KD 在低位升穿", "跌市之後出現錘頭", "跌市之後出現看漲吞沒", "連跌三日", "股價高於 200 日線而 RSI(2) 低於 10"); ALL = RISE + FALL
CLOSE = (ALL[0], ALL[1], ALL[2], ALL[4], ALL[7], ALL[8], ALL[12], ALL[13])                                                      # 只需要收市價；較早年代之後除牌的公司沒有開高低價及成交量，其餘訊號在該段時間不計
MANY = ("同類訊號 1 種", "同類訊號 2 種", "同類訊號 3 種或以上"); KINDS = {"追升": RISE, "撈底": FALL}


def rsi(C, n):
    """RSI，用原作者 Wilder 的平滑方法。"""
    d = C.diff(); up, down = (x.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() for x in (d, -d)); return 100 * up / (up + down)


def signals(b):
    """{訊號: 該日收市後是否剛剛出現}。股價全部已調整股息及拆股；只用當日或之前的資料。"""
    real = b.DV > 0; C = D.DF(b.AC.astype(float)); O, Hi, Lo = (D.DF(np.where(real, x, np.nan).astype(float)) for x in (b.AO, b.AH, b.AL)); V = D.DF(np.where(real, b.DV / b.AC, np.nan).astype(float)); R = C.pct_change(fill_method=None); ago = C.shift(1); mean = lambda n: C.rolling(n, min_periods=n).mean()
    def cross(x, y):                                                                                                              # 今日高於、昨日不高於
        return ((x > y) & (x.shift(1) <= y.shift(1))).to_numpy()
    m20, m50, m200 = mean(20), mean(50), mean(200); fast, slow = (C.ewm(span=n, adjust=False, min_periods=n).mean() for n in (12, 26)); macd = fast - slow; line = macd.ewm(span=9, adjust=False, min_periods=9).mean(); r14, r2 = rsi(C, 14), rsi(C, 2); low = m20 - 2 * C.rolling(20, min_periods=20).std(ddof=0)
    a, z = Lo.rolling(14, min_periods=14).min(), Hi.rolling(14, min_periods=14).max(); k = (100 * (C - a) / (z - a).where(z > a)).rolling(3, min_periods=3).mean(); d = k.rolling(3, min_periods=3).mean(); top = Hi.shift(1).rolling(20, min_periods=20).max(); year = ago.rolling(250, min_periods=250).max()
    body, foot, head, size, fell = (C - O).abs(), np.minimum(C, O) - Lo, Hi - np.maximum(C, O), Hi - Lo, C < C.shift(10); down = R < 0; dip = (r2 < 10) & (C > m200); high, new = C > top, C > year
    first = lambda x: (x & ~x.shift(1, fill_value=False)).to_numpy(); n = lambda x: x.to_numpy()
    return dict(zip(ALL, (cross(m50, m200), cross(C, m200), cross(macd, line), first(high) & n(ago <= top.shift(1)), first(new) & n(ago <= year.shift(1)), n((V >= 2 * V.shift(1).rolling(20, min_periods=20).mean()) & (R >= .02)), n((O >= 1.02 * ago) & (C >= O)),
        cross(r14, r14 * 0 + 30), cross(C, low), cross(k, d) & n(k.shift(1) < 20), n(fell & (foot >= 2 * body) & (head <= .1 * size) & (size > 0)), n(fell & (ago < O.shift(1)) & (C > O) & (O <= ago) & (C >= O.shift(1))), n(down & down.shift(1, fill_value=False) & down.shift(2, fill_value=False) & (R.shift(3) >= 0)), first(dip) & n(r2.shift(1) >= 0))))


def exits(b, goal=GOAL, hold=HOLD, cap=CAP, side=SIDE):
    """新賣法。每一格：該日收市後決定，下一個開市買入，之後每日收市看一次，何時賣出由 win_map.leave 的同一條規則決定。傳回（扣費後回報, 持有日數）。最後 cap 日買入的不計，因為不是每一宗都有結果。"""
    T = len(b.days); P = np.where(np.isfinite(b.AO), b.AO, b.AC).astype(float); A = b.AC.astype(float); keep = (1 - side) ** 2; net, held = np.full(P.shape, np.nan), np.zeros(P.shape, np.int16); wait = np.isfinite(P[1:]) & b.trade[1:]
    for d in range(1, cap + 1):
        n = T - 1 - d; now = A[d:T - 1] * keep / P[1:T - d] - 1; hit = wait[:n] & ((now >= goal) | (d == cap) | (now >= 0 if d >= hold else False)); net[:n][hit] = (P[d + 1:] * keep / P[1:T - d] - 1)[hit]; held[:n][hit] = d; wait[:n] &= ~hit
    net[max(T - 1 - cap, 0):] = np.nan; return net, held


def kinds(sig, names, back=5):
    """今日出現至少一個同類訊號，而過去 back 日（連今日）一共出現過多少種。"""
    any_, count = np.zeros_like(sig[names[0]]), 0
    for n in names:
        x = sig[n]; any_ = any_ | x; seen = x.copy()
        for j in range(1, back):
            seen[j:] |= x[:-j]
        count = count + seen
    return {MANY[0]: any_ & (count == 1), MANY[1]: any_ & (count == 2), MANY[2]: any_ & (count >= 3)}


def tell(days, y, can, on, h, spans):
    """每宗一票：出現訊號的買賣，與同一日全部可以選的公司比較。y 已扣收費。t 值用每日的分別，不重疊計算。"""
    ok = can & np.isfinite(y); w = (y > 0).astype(float); y = np.where(ok, y, 0.); n = ok.sum(1); m = on & ok; m[n <= LEAST] = False; c = m.sum(1); mean = lambda x, k, q: np.where(q > 0, np.where(k, x, 0).sum(1) / np.maximum(q, 1), np.nan); a, p, u, q = mean(y, m, c), mean(y, ok, n), mean(w, m, c), mean(w, ok, n); r = {}
    for s, (f, e) in spans.items():
        z = (days >= f) & (days < e) & (c > 0); k = c[z]
        r[s] = dict(count=int(k.sum()), days=int(z.sum()), win=float((u[z] * k).sum() / k.sum()), pool_win=float((q[z] * k).sum() / k.sum()), net=float((a[z] * k).sum() / k.sum()), pool_net=float((p[z] * k).sum() / k.sum())) if k.sum() else None
    f, e = min(v[0] for v in N.TWO.values()), max(v[1] for v in N.TWO.values()); z = (days >= f) & (days < e); return r | dict(t=H.apart(np.where(c > 0, a - p, np.nan)[z], h), t_win=H.apart(np.where(c > 0, u - q, np.nan)[z], h))


def decide(r, names=ALL, spans=tuple(N.TWO)):
    """登記的標準：每個訊號持有 20 日，三項都要符合。"""
    x = {}
    for n in names:
        v = r[n]["持有 20 日"]; c = {"兩段時間，每宗平均都高過同日隨便買": all(v[s] and v[s]["net"] > v[s]["pool_net"] for s in spans), "兩段時間，勝率都高過同日隨便買": all(v[s] and v[s]["win"] > v[s]["pool_win"] for s in spans), f"每日分別的 t 值是 {NEED} 或以上": v["t"] >= NEED}; x[n] = dict(checks={k: bool(q) for k, q in c.items()}, result="合格" if all(c.values()) else "不合格")
    return x


def world(data):
    b = B.whole(D.load(data)); return b, b.full & H.moving(b.AC)


def table(b, can, sig, spans=SPANS):
    """每個訊號、每種賣法的成績。"""
    y = {f"持有 {h} 日": ((1 + D.forward(b, h).astype(float)) * (1 - SIDE) ** 2 - 1, h) for h in DAYS}; net, held = exits(b); y[NEW] = net, HOLD; real = can & (b.DV > 0); r = {}
    for n, on in sig.items():
        base = can if n in CLOSE else real; use = spans if n in CLOSE else {k: v for k, v in spans.items() if k != EARLY}; r[n] = {w: tell(b.days, v, base, on, h, use) for w, (v, h) in y.items()}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); a = ap.parse_args(); b, can = world(a.data); sig = signals(b); more = {f"{k}：{n}": v for k, names in KINDS.items() for n, v in kinds(sig, names).items()}
    r = table(b, can, sig | more); r = {"成績": r, "judged": decide(r)}; json.dump(r, open(f"{HERE}/results/win_rate_signals.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
