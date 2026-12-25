"""第一百二十六輪的測試：每個技術訊號與逐日慢慢計算的結果相同、不偷看未來、賣法與之前相同。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_basket as B, win_map as M, win_signals as S


def smooth(x, a, least):
    """指數平均：由第一個有數的值開始；數據未夠就不計。"""
    out, now, n = [np.nan] * len(x), np.nan, 0
    for t, v in enumerate(x):
        if v == v:
            now = v if n == 0 else now + a * (v - now); n += 1
            out[t] = now if n >= least else np.nan
    return np.array(out)


def slow(C, O, Hi, Lo, V):
    """逐日計算一間公司的十四個訊號。"""
    T = len(C); avg = lambda n: np.array([np.nan if t < n - 1 else C[t - n + 1:t + 1].mean() for t in range(T)]); m20, m50, m200 = avg(20), avg(50), avg(200); macd = smooth(C, 2 / 13, 12) - smooth(C, 2 / 27, 26); line = smooth(macd, .2, 9); d = np.r_[np.nan, np.diff(C)]
    def rsi(n):
        u, v = smooth(np.where(d == d, np.maximum(d, 0), np.nan), 1 / n, n), smooth(np.where(d == d, np.maximum(-d, 0), np.nan), 1 / n, n); return 100 * u / (u + v)
    r14, r2 = rsi(14), rsi(2); low = m20 - 2 * np.array([np.nan if t < 19 else C[t - 19:t + 1].std() for t in range(T)]); raw = np.array([np.nan if t < 13 else 100 * (C[t] - Lo[t - 13:t + 1].min()) / (Hi[t - 13:t + 1].max() - Lo[t - 13:t + 1].min()) for t in range(T)]); k = np.array([np.nan if t < 15 else raw[t - 2:t + 1].mean() for t in range(T)]); q = np.array([np.nan if t < 17 else k[t - 2:t + 1].mean() for t in range(T)]); r = {n: np.zeros(T, bool) for n in S.ALL}; put = lambda n, t, v: r[S.ALL[n]].__setitem__(t, bool(v))
    dip = lambda t: r2[t] < 10 and C[t] > m200[t]
    for t in range(4, T):
        put(0, t, m50[t] > m200[t] and m50[t - 1] <= m200[t - 1]); put(1, t, C[t] > m200[t] and C[t - 1] <= m200[t - 1]); put(2, t, macd[t] > line[t] and macd[t - 1] <= line[t - 1]); put(7, t, r14[t] > 30 and r14[t - 1] <= 30); put(8, t, C[t] > low[t] and C[t - 1] <= low[t - 1]); put(9, t, k[t] > q[t] and k[t - 1] <= q[t - 1] and k[t - 1] < 20)
        put(6, t, O[t] >= 1.02 * C[t - 1] and C[t] >= O[t]); put(12, t, C[t] < C[t - 1] < C[t - 2] < C[t - 3] and C[t - 3] >= C[t - 4]); put(13, t, dip(t) and not dip(t - 1) and r2[t - 1] == r2[t - 1])
        if t >= 21:
            put(3, t, C[t] > Hi[t - 20:t].max() and C[t - 1] <= Hi[t - 21:t - 1].max()); put(5, t, V[t] >= 2 * V[t - 20:t].mean() and C[t] / C[t - 1] - 1 >= .02)
        if t >= 251:
            put(4, t, C[t] > C[t - 250:t].max() and C[t - 1] <= C[t - 251:t - 1].max())
        if t >= 10 and C[t] < C[t - 10]:
            body = abs(C[t] - O[t]); put(10, t, min(C[t], O[t]) - Lo[t] >= 2 * body and Hi[t] - max(C[t], O[t]) <= .1 * (Hi[t] - Lo[t]) and Hi[t] > Lo[t]); put(11, t, C[t - 1] < O[t - 1] and C[t] > O[t] and O[t] <= C[t - 1] and C[t] >= O[t - 1])
    return r


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Signals(base.Sample):
    def market(self):
        """加入較大的成交量變化及裂口，令每一種訊號都會出現。"""
        b = SimpleNamespace(**vars(self.b)); rng = np.random.default_rng(8); C = b.AC.astype(float); gap = np.exp(rng.normal(0, .012, C.shape)); O = np.r_[C[:1], C[:-1] * gap[1:]]; spread = np.exp(np.abs(rng.normal(0, .006, C.shape)) * (rng.random(C.shape) < .7)); b.AC, b.AO, b.AH, b.AL = C, O, np.maximum(C, O) * spread, np.minimum(C, O) / np.exp(np.abs(rng.normal(0, .01, C.shape))); b.DV = np.where(np.isfinite(C), C * rng.lognormal(12, .6, C.shape), np.nan); return b

    def test_every_signal_matches_a_slow_check(self):
        b = self.market(); sig = S.signals(b); self.assertEqual(list(sig), list(S.ALL)); seen = dict.fromkeys(S.ALL, 0)
        for i in range(0, 240, 12):
            ok = np.isfinite(b.AC[:, i])
            if not ok.all():
                continue
            want = slow(*(x[:, i] for x in (b.AC, b.AO, b.AH, b.AL, b.DV / b.AC)))
            for n in S.ALL:
                np.testing.assert_array_equal(np.asarray(sig[n])[4:, i], want[n][4:], err_msg=f"{n} {i}"); seen[n] += int(want[n].sum())
        self.assertTrue(all(v > 0 for v in seen.values()), seen)

    def test_never_uses_later_data(self):
        b = self.market(); a = S.signals(b); c = SimpleNamespace(**vars(b)); cut = 600
        for k, f in (("AC", 1.2), ("AO", .9), ("AH", 1.5), ("AL", .8), ("DV", 4.)):
            x = getattr(b, k).copy(); x[cut:] *= f * np.exp(np.random.default_rng(2).normal(0, .03, x[cut:].shape)); setattr(c, k, x)
        z = S.signals(c)
        for n in S.ALL:
            np.testing.assert_array_equal(a[n][:cut], z[n][:cut], err_msg=n); self.assertFalse(np.array_equal(a[n][cut:], z[n][cut:]), n)

    def test_exits_are_the_same_rule_as_before(self):
        b = self.b; net, held = S.exits(b); T = len(b.days); pn = SimpleNamespace(T=T, AC=b.AC.astype(float), AO=b.AO.astype(float), last=np.full(b.AC.shape[1], T - 1), trade=b.trade); rng = np.random.default_rng(4); n = 0
        for t, i in zip(rng.integers(1, T - 1, 900), rng.integers(0, b.AC.shape[1], 900)):
            if not np.isfinite(net[t, i]):
                continue
            e = M.leave(pn, t + 1, i, S.GOAL, S.HOLD, S.CAP, S.SIDE); self.assertEqual(e, t + 1 + held[t, i]); price = lambda d: M.W.price(pn, d, i); self.assertAlmostEqual(net[t, i], price(e) * (1 - S.SIDE) ** 2 / price(t + 1) - 1, places=6); n += 1
        self.assertGreater(n, 500); self.assertTrue(np.isnan(net[T - 1 - S.CAP:]).all()); self.assertTrue(np.isfinite(net[T - 2 - S.CAP]).any()); self.assertLessEqual(held.max(), S.CAP); self.assertTrue((net[held < S.HOLD][np.isfinite(net[held < S.HOLD])] > -.5).all())

    def test_kinds_by_hand(self):
        a, b, c = (np.zeros((9, 1), bool) for _ in range(3)); a[1], b[3], c[4], a[8] = True, True, True, True; r = S.kinds({"a": a, "b": b, "c": c}, ("a", "b", "c")); self.assertEqual([np.flatnonzero(r[k][:, 0]).tolist() for k in S.MANY], [[1], [3, 8], [4]])                             # 第 8 日：過去 5 日有 c（第 4 日）及 a

    def test_tell_by_hand(self):
        days = np.array(["2010-01-04", "2010-01-05", "2018-09-04", "2018-09-05"]); y = np.full((4, 40), -.01); y[:, :10] = .02; can = np.ones((4, 40), bool); can[3, 5:] = False; on = np.zeros((4, 40), bool); on[0, [0, 1, 20]] = True; on[1, 0] = True; on[2, 30] = True; on[3, 0] = True
        with mock.patch.object(S.H, "apart", lambda x, h: float(np.nansum(x))):
            r = S.tell(days, y, can, on, 20, S.N.TWO)
        a, z = (r[s] for s in S.N.TWO); self.assertEqual((a["count"], a["days"], z["count"], z["days"]), (4, 2, 1, 1)); self.assertAlmostEqual(a["win"], 3 / 4); self.assertAlmostEqual(a["pool_win"], .25); self.assertAlmostEqual(a["net"], (.02 * 3 - .01) / 4); self.assertAlmostEqual(z["net"], -.01); pool = (.02 * 10 - .01 * 30) / 40; self.assertAlmostEqual(z["pool_net"], pool); self.assertAlmostEqual(r["t"], (.01 - pool) + (.02 - pool) + (-.01 - pool))                                 # 最後一日少過 31 間可以選，不計

    def test_decide(self):
        def one(t=3., win=.6, net=.02, last=.02):
            v = dict(win=win, pool_win=.55, net=net, pool_net=.01); return {"持有 20 日": {s: v | dict(net=last if s == S.N.NEW else net) for s in S.N.TWO} | dict(t=t)}
        got = lambda **k: S.decide({"a": one(**k)}, ("a",))["a"]["result"]; self.assertEqual([got(), got(t=2.8), got(win=.5), got(net=.005), got(last=.009)], ["合格"] + ["不合格"] * 4)

    def test_whole_round(self):
        b = B.whole(self.market()); b.days = self.b.days; can = b.full & S.H.moving(b.AC); spans = {S.EARLY: ("2010-01-01", "2011-02-01"), S.N.OLD: ("2011-02-01", "2011-10-01"), S.N.NEW: ("2011-10-01", "2013-01-01")}; sig = S.signals(b)
        with mock.patch.object(S.N, "TWO", {k: spans[k] for k in (S.N.OLD, S.N.NEW)}):
            r = S.table(b, can, sig, spans)
        self.assertEqual(set(r), set(S.ALL)); self.assertNotIn(S.EARLY, r[S.ALL[5]]["持有 5 日"]); self.assertIn(S.EARLY, r[S.ALL[12]]["持有 5 日"]); x = r[S.ALL[12]]["持有 20 日"][S.N.OLD]; y = (1 + S.D.forward(b, 20).astype(float)) * (1 - S.SIDE) ** 2 - 1; ok = can & np.isfinite(y); on = (b.days >= "2011-02-01") & (b.days < "2011-10-01") & (ok.sum(1) > S.LEAST); m = sig[S.ALL[12]] & ok & on[:, None]; self.assertEqual(x["count"], m.sum()); self.assertAlmostEqual(x["net"], y[m].mean(), places=6); self.assertAlmostEqual(x["win"], (y[m] > 0).mean(), places=6)
        self.assertEqual(len(S.decide(r)), 14)


if __name__ == "__main__":
    unittest.main()
