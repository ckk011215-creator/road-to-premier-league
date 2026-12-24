"""第十二至六十輪改進的測試：不偷看未來、買賣日子及公布時間正確、判斷規則與登記相同。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip, json, os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
from test_win_rate import D, cut, world
if D is not None:
    import numpy as np
    import pandas as pd
    import win_basket as B
    import win_cost as C
    import win_goal as J
    import win_entry as E
    import win_filings as F
    import win_fresh as V
    import win_guard as G
    import win_model as M
    import win_next as X
    import win_quick as Q
    import win_rate as R
    import win_safe as S
    import win_short as K
    import win_steady as Y
    import win_timing as W


class Sample(unittest.TestCase):
    """共用的隨機市況。"""
    @classmethod
    def setUpClass(cls):
        cls.b = D.prepare(world(760, 240, 21)); rng = np.random.default_rng(3); cls.S = np.stack([rng.uniform(1, 5, cls.b.full.shape), np.full(cls.b.full.shape, 10.)])

    def pool(self, b=None, S=None):
        b, S = (self.b if b is None else b), (self.S if S is None else S)
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: b):
            np.save(f"{path}/short.npy", S); return X.Pool("", path)

    def spans(self):
        two = {X.OLD: ("2011-02-01", "2011-10-01"), X.NEW: ("2011-10-01", "2013-01-01")}; return mock.patch.object(X, "TWO", two)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Next(Sample):
    """第十二至十六輪。"""
    def test_same_pool_as_current_version(self):
        """可以選的公司、評分及收費與現有版本相同，只在當日已知的資料之內。"""
        p = self.pool(); b = self.b; vol = D.roll(b.R, 60).std().to_numpy(); q = pd.DataFrame(np.where(b.full, vol, np.nan)).rank(axis=1, pct=True).to_numpy(); s = K.ratio(self.S)
        np.testing.assert_array_equal(p.can, b.full & (q <= .5) & K.moving(b.AC) & np.isfinite(s)); part = self.pool(D.prepare(cut(world(760, 240, 21), 600)), self.S[:, :600]); np.testing.assert_array_equal(part.can, p.can[:600]); np.testing.assert_allclose(part.short, p.short[:600]); self.assertAlmostEqual(X.COST, .0085, places=3)

    def test_windows_use_the_same_firms_and_days(self):
        p = self.pool()
        with self.spans():
            r = X.windows(p)
        days = {n: r[n]["持有 60 日"]["two"][X.NEW]["days"] for n in r if n != "verdict"}; self.assertEqual(len(days), 5); self.assertEqual(len(set(days.values())), 1); s = K.ratio(self.S, 60, 45); a, c = (pd.DataFrame(x).rolling(60, min_periods=45).sum().to_numpy() for x in self.S); np.testing.assert_allclose(s, a / c)
        self.assertGreater(abs(r["5 日"]["持有 60 日"]["two"][X.NEW]["net"] - r["60 日"]["持有 60 日"]["two"][X.NEW]["net"]), 0)

    def test_recheck_only_uses_the_close_of_the_check_day(self):
        """第 20、40 日收市檢查，不合格就在下一個開市賣出；回報與逐宗手算相同，檢查日之後的資料不影響決定。"""
        rng = np.random.default_rng(5); low = rng.random((300, 30)) < .5; t, i = rng.integers(0, 230, 400), rng.integers(0, 30, 400); h = X.leave(low, t, i)
        for a, c, d in zip(t, i, h):
            self.assertEqual(d, 20 if not low[a + 20, c] else 40 if not low[a + 40, c] else 60)
        new = low.copy(); new[t[0] + 21:] = rng.random(new[t[0] + 21:].shape) < .5; self.assertEqual(X.leave(low, t[:1], i[:1])[0] == 20, X.leave(new, t[:1], i[:1])[0] == 20)
        p, b = self.pool(), self.b
        with self.spans():
            r = X.recheck(p)
        g = p.group(60); rank = K.place(-p.short, p.can); wins, held = [], []
        for d in np.flatnonzero((b.days >= "2011-10-01") & (g.can.sum(1) > 30)):
            for j in np.argsort(np.where(g.can[d], p.short[d], np.inf))[:2]:
                n = 20 if not rank[d + 20, j] > .8 else 40 if not rank[d + 40, j] > .8 else 60; o = lambda x: float(b.AO[x, j] if np.isfinite(b.AO[x, j]) else b.AC[x, j]); wins.append(o(d + 1 + n) / o(d + 1) - 1 - X.COST); held.append(n)
        z = r["最低 20% 才續揸"][X.NEW]; wins = np.array(wins); fine = np.isfinite(wins); self.assertEqual(z["trades"], len(wins)); self.assertTrue(fine.all()); self.assertAlmostEqual(z["net"], wins.mean(), places=6); self.assertAlmostEqual(z["net_win"], (wins > 0).mean()); self.assertAlmostEqual(z["days"], np.mean(held))
        self.assertAlmostEqual(sum(z["share"].values()), 1); self.assertLess(z["days"], 60); self.assertEqual(r[X.NOW][X.NEW]["days"], 60); self.assertAlmostEqual(r["揸滿 20 日"][X.NEW]["blind"], r["揸滿 20 日"][X.NEW]["net"])

    def test_dip_buys_the_biggest_fallers_inside_the_low_short_list(self):
        p, b = self.pool(), self.b
        with self.spans():
            r = X.dip(p)
        can = p.can & np.isfinite(p.y[20]); can[len(b.days) - 22:] = False; rank = K.place(-p.short, p.can); back = b.AC.astype(float) / np.vstack([np.full((5, b.AC.shape[1]), np.nan), b.AC[:-5].astype(float)]) - 1; v, w = [], []
        for d in np.flatnonzero(b.days >= "2011-10-01"):
            names = np.flatnonzero(can[d] & (rank[d] > .9) & np.isfinite(back[d]))
            if len(names) > 10:
                j = names[np.argsort(back[d, names])[:2]]; v.append(p.y[20][d, j].mean() - X.COST); w.append(p.y[20][d, names].mean() - X.COST)
        z = r["持有 20 日"]["過去 5 日跌得最多"][X.NEW]; self.assertGreater(z["days"], 100); self.assertEqual(z["days"], len(v)); self.assertAlmostEqual(z["net"], np.mean(v), places=6); self.assertAlmostEqual(z["pool_net"], np.mean(w), places=6)

    def test_market_wide_ratio_only_uses_the_past(self):
        p = self.pool(); z = X.unusual(p); part = X.unusual(self.pool(D.prepare(cut(world(760, 240, 21), 650)), self.S[:, :650])); np.testing.assert_allclose(part, z[:650]); d = 700; m = np.array([np.nanmean(np.where(self.b.full[x], p.short[x], np.nan)) for x in range(d - 249, d + 1)]); self.assertAlmostEqual(z[d], (m[-1] - m.mean()) / m.std(ddof=1), places=6)
        d = self.b.days
        with mock.patch.object(X, "TWO", {X.OLD: (d[510], d[600]), X.NEW: (d[600], "2099-01-01")}):                 # 要先有 250 日的平均，才知道高於還是低於平常
            r = X.crowd(p)
        self.assertEqual(sum(r[n][X.NEW]["days"] for n in ("低於平常才買", "高於平常才買")), r["任何時候"][X.NEW]["days"])

    def test_notices_count_from_the_first_close_after_publication(self):
        """下午四時或之後公布的，下一個交易日才知道；周末公布的當星期一；與業績同一份的不計；只計 20 個交易日；轉了編號就用新編號。"""
        days = pd.bdate_range("2015-01-01", periods=60).strftime("%Y-%m-%d").to_numpy(str); row = lambda when, items, form="8-K": [form, when[:10], when[:10], when, items]
        lists = {1: [row("2015-01-06T14:00:00.000Z", "5.02,9.01"), row("2015-01-14T21:30:00.000Z", "2.05"), row("2015-01-24T15:00:00.000Z", "2.06"), row("2015-01-07T14:00:00.000Z", "2.02,8.01"), row("2015-01-08T14:00:00.000Z", "1.01", "10-Q")], 2: [row("2015-01-12T14:00:00.000Z", "7.01"), row("2015-03-02T14:00:00.000Z", "7.01")], 3: [row("2015-03-02T14:00:00.000Z", "3.02")]}
        with tempfile.TemporaryDirectory() as path, mock.patch.object(F, "companies", lambda: {"A": [(1, "0000-00-00")], "B": [(2, "0000-00-00"), (3, "2015-02-01")]}):
            os.makedirs(f"{path}/lists")
            for c, rows in lists.items():
                with gzip.open(f"{path}/lists/{c}.json.gz", "wt") as f:
                    json.dump(dict(name="", sic="1", rows=rows), f)
            hit, listed = X.recent(np.array(["A", "B", "C"]), days, path)
        at = lambda k, j: list(days[np.flatnonzero(hit[k][:, j])]); self.assertEqual(listed.tolist(), [True, True, False]); self.assertEqual(at("5.02", 0)[0], "2015-01-06"); self.assertEqual(len(at("5.02", 0)), 20); self.assertEqual(at("2.05", 0)[0], "2015-01-15"); self.assertEqual(at("2.06", 0)[0], "2015-01-26")
        self.assertEqual(at("8.01", 0), []); self.assertEqual(at("1.01", 0), []); self.assertEqual(at("7.01", 1)[0], "2015-01-12"); self.assertEqual(len(at("7.01", 1)), 20); self.assertEqual(at("3.02", 1)[0], "2015-03-02"); self.assertFalse(any(hit[k][:, 2].any() for k in hit))

    def test_rules_match_the_registration(self):
        two = lambda w, n: dict(net_win=w, net=n); f = lambda x, t: dict(extra=x, t=t); v = lambda a, b, x, y: {"持有 60 日": dict(fifth={X.OLD: f(.1, a), X.NEW: f(b, 1)}, two={X.NEW: two(x, y)})}
        r = X.steadiest({"20 日": v(2, .1, .6, .03), "40 日": v(3, .2, .61, .031), "60 日": v(2.5, .9, .9, .9)}); self.assertEqual((r["chosen"], r["result"]), ("40 日", "有改善，值得用新數據驗證")); r = X.steadiest({"20 日": v(2, .1, .6, .03), "40 日": v(3, .2, .59, .031)}); self.assertEqual(r["result"], "保留現有做法"); self.assertEqual(X.steadiest({"20 日": v(4, .1, .6, .03), "40 日": v(3, .2, .7, .04)})["result"], "保留現有做法")
        q = lambda w, d, w2, d2: {X.OLD: dict(net_win=w, per_day=d), X.NEW: dict(net_win=w2, per_day=d2)}; base = {X.NOW: q(.7, 5, .62, 4)}; names = list(X.KEEP); r = X.quickest(base | {names[0]: q(.66, 9, .7, 9), names[1]: q(.68, 6, .60, 4), names[2]: q(.69, 5.5, .62, 5)}); self.assertEqual(r["chosen"], names[1]); self.assertEqual(r["result"], "有改善，值得用新數據驗證"); self.assertEqual(X.quickest(base | {n: q(.6, 9, .7, 9) for n in names})["result"], "保留現有做法"); self.assertEqual(X.quickest(base | {n: q(.69, 6, .58, 5) for n in names})["result"], "保留現有做法")
        a, b = X.NOTICES; g = lambda t, u: {"持有 20 日": {a: f(.1, t), b: f(.1, u)}}; r = X.found({"甲": g(2.6, 2.1), "乙": g(-3, 2.5), "丙": g(-2.5, -2), "丁": g(2.4, 5), "戊": {"持有 20 日": {a: None, b: f(.1, 9)}}, "己": g(3, 1.9)}); self.assertEqual(r["chosen"], ["甲", "乙", "丙", "己"]); self.assertEqual(r["passed"], ["甲", "丙"])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Fresh(Sample):
    """第十七至十九輪。"""
    def test_dividend_days_come_from_the_two_price_series(self):
        """除息日：實際股價跌了股息，已調整的股價沒有跌。拆股及沒有派息的日子不計。"""
        T = 600; px = np.full((T, 3), 100.); ac = np.full((T, 3), 100.); pay = [60, 123, 186, 249, 312, 375, 438]
        for d in pay:
            px[d:, 0] *= .99                                                                                          # 派 1%
        px[200:, 1] /= 2                                                                                              # 二拆一：不是派息
        ex = V.paid(type("B", (), dict(AC=ac.astype(np.float32), PX=px.astype(np.float32)))); self.assertEqual(list(np.flatnonzero(ex[:, 0])), pay); self.assertFalse(ex[:, 1:].any())
        soon, pays = V.upcoming(ex)
        for t in range(T):
            back = [d for d in pay if d <= t]; year = any(t - 251 <= d <= t - 232 for d in pay) and t >= 252 or any(max(t - 251, 0) <= d <= t - 232 for d in pay); self.assertEqual(pays[t, 0], any(d > t - 100 for d in back)); self.assertEqual(soon[t, 0], bool(year and pays[t, 0] and not any(d > t - 40 for d in back)), t)
        self.assertTrue(soon[311, 0]); self.assertTrue(soon[292, 0]); self.assertFalse(soon[291, 0]); self.assertFalse(soon[312, 0])                                      # 312 日除息：之前 20 日（292 至 311 日收市）應該已經預計到
        cutoff = 400; part = V.upcoming(ex[:cutoff]); np.testing.assert_array_equal(part[0], soon[:cutoff]); np.testing.assert_array_equal(part[1], pays[:cutoff])

    def test_versus_is_the_difference_of_daily_means(self):
        rng = np.random.default_rng(2); y = rng.normal(0, .05, (80, 60)); a = rng.random(y.shape) < .3; days = np.arange(80).astype(str); d, w = V.versus(y, a, ~a, days, 20); self.assertAlmostEqual(d[10], y[10][a[10]].mean() - y[10][~a[10]].mean()); self.assertAlmostEqual(w[10], (y[10][a[10]] > 0).mean() - (y[10][~a[10]] > 0).mean()); self.assertTrue(np.isnan(d[58:]).all())

    def test_outside_share_uses_real_shares_and_real_prices(self):
        b = self.b; rng = np.random.default_rng(8); times = np.full(b.full.shape, 2.); vol = np.nan_to_num(b.DV) / (b.PX * 2); S = np.stack([vol * .1, vol * rng.uniform(.2, .4, b.full.shape)]); x = V.outside_share(b, S, times); t, i = 500, 7; m = lambda k, n: np.nansum((S[k] * b.PX * 2)[t - n + 1:t + 1, i]) / np.nansum(b.DV[t - n + 1:t + 1, i].astype(float))
        self.assertAlmostEqual(x[V.ITEMS[0]][t, i], m(1, 20), places=5); self.assertAlmostEqual(x[V.ITEMS[1]][t, i], m(1, 5) / m(1, 60), places=5); self.assertAlmostEqual(x[V.ITEMS[2]][t, i], .1, places=5); self.assertTrue(np.isnan(V.outside_share(b, S * 10, times)[V.ITEMS[0]][t, i]))

    def test_fear_gates_only_use_the_past(self):
        rng = np.random.default_rng(4); vix, close = 20 + np.cumsum(rng.normal(0, .3, 900)), 100 * np.cumprod(1 + rng.normal(0, .01, 900)); g, known = V.alarm(vix, close); h, k = V.alarm(vix[:700], close[:700]); self.assertFalse(known[:249].any()); self.assertTrue(known[300:].all())
        for n in g:
            np.testing.assert_array_equal(h[n], g[n][:700])
        t = 650; self.assertEqual(g[V.FEAR][t], vix[t] > np.median(vix[t - 249:t + 1])); real = lambda d: np.std(close[d - 19:d + 1] / close[d - 20:d] - 1, ddof=1) ** 2 * 252; q = [(vix[d] / 100) ** 2 - real(d) for d in range(t - 249, t + 1)]; self.assertEqual(g[V.GAP][t], q[-1] > np.median(q))

    def test_fresh_rules_and_fees(self):
        f = lambda *t: {k: dict(extra=np.sign(x) * .01, t=x) for k, x in zip("甲乙", t)}; self.assertTrue(V.strong(f(2, 2.5))); self.assertFalse(V.strong(f(1.9, 4))); self.assertFalse(V.strong(f(3, -3)))
        a = lambda w, n, q: dict(net_win=w, net=n, pool_net=q); g = lambda before, w, n, q, two: dict(before={V.FIRST: dict(net=before)}, after={V.WHOLE: a(w, n, q)} | dict(zip(X.TWO, (a(z, 0, 0) for z in two)))); base = g(0, .66, .034, .02, (.70, .62)); fine = g(2, .69, .04, .03, (.71, .64)); weak = g(1, .9, .9, .9, (.9, .9)); r = V.scared({"任何時候": base, V.GAP: fine, V.FEAR: weak}); self.assertEqual((r["chosen"], r["result"]), (V.GAP, "有改善，值得用新數據驗證"))
        for bad in (g(2, .67, .04, .03, (.71, .64)), g(2, .69, .03, .03, (.71, .64)), g(2, .69, .04, .01, (.71, .64)), g(2, .69, .04, .03, (.71, .61))):
            self.assertEqual(V.scared({"任何時候": base, V.GAP: bad, V.FEAR: weak})["result"], "保留現有做法")
        c = [R.round_trip(2, *R.costs(x)["ibkr"]) for x in (160, 500, 1000)]; self.assertTrue(c[0] > c[1] > c[2]); self.assertAlmostEqual(c[0], X.COST)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Entry(Sample):
    """第二十至二十五輪。"""
    def later(self):
        """要先有 270 日沽空數據的測試分段。"""
        d = self.b.days; two = {X.OLD: (d[320], d[500]), X.NEW: (d[500], "2099-01-01")}; return mock.patch.object(E, "OWN", two)

    def test_compared_with_its_own_usual_level(self):
        """平常的水平不包括最近 20 日，亦不包括之後的數據。"""
        p = self.pool(); gap, z = E.own(p.S, p.short); d, j = 600, 7; a, c = p.S[0][d - 269:d - 19, j], p.S[1][d - 269:d - 19, j]; self.assertEqual(len(a), 250); self.assertAlmostEqual(gap[d, j], p.S[0][d - 19:d + 1, j].sum() / p.S[1][d - 19:d + 1, j].sum() - a.sum() / c.sum()); past = p.short[d - 269:d - 19, j]; self.assertAlmostEqual(z[d, j], gap[d, j] / past.std(ddof=1))
        part = E.own(p.S[:, :601], p.short[:601]); np.testing.assert_allclose(part[0], gap[:601]); np.testing.assert_allclose(part[1], z[:601]); self.assertFalse(np.isfinite(gap[:200]).any())
        can, x = E.versions(p, p.can); m = np.flatnonzero(can[d]); r = lambda v: pd.Series(v[d, m]).rank().to_numpy(); mix = x[E.OTHERS[2]][d, m]; np.testing.assert_allclose(np.argsort(mix, kind="stable")[:3], np.argsort(r(p.short) + r(gap), kind="stable")[:3]); self.assertTrue(np.isfinite(mix).all())
        with self.later():
            r = E.compared(p)
        self.assertEqual(len({v["持有 20 日"]["two"][X.NEW]["days"] for n, v in r.items() if n != "verdict"}), 1); self.assertIn(r["verdict"]["chosen"], E.OTHERS)

    def test_limit_orders(self):
        """開市已經夠平就用開市價；最低價剛好等於限價不算；停牌不成交；等滿 5 日就在當日收市買。"""
        f = lambda *x: np.array(x, np.float32)[:, None]; close = f(100, 101, 100, 103, 104, 105, 106); b = SimpleNamespace(AC=close, AO=f(100, 100, 98, 102, 103, 104, 105), AL=f(99, 99, 97, 101, 102, 103, 104), trade=np.ones((7, 1), bool)); t = i = np.zeros(1, int); run = lambda below, **k: tuple(float(x[0]) for x in E.limit(SimpleNamespace(**(vars(b) | k)), t, i, below))
        self.assertEqual(run(.005), (99.5, 1.)); self.assertEqual(run(.01), (98., 1.)); self.assertEqual(run(.025), (97.5, 1.)); self.assertEqual(run(.03), (105., 0.)); self.assertEqual(run(.05), (105., 0.)); off = b.trade.copy(); off[2] = False; self.assertEqual(run(.01, trade=off), (105., 0.)); self.assertEqual(run(.005, trade=off), (99.5, 1.)); self.assertEqual(run(.01, AO=f(100, np.nan, np.nan, 102, 103, 104, 105)), (99., 1.))
        b = self.b; rng = np.random.default_rng(2); t, i = rng.integers(100, 700, 500), rng.integers(0, 200, 500); paid, done = E.limit(b, t, i, .01)
        for a, j, x, ok in zip(t, i, paid, done):
            goal = b.AC[a, j] * .99; want = None
            for d in range(a + 1, a + 6):
                if b.trade[d, j] and (b.AO[d, j] <= goal or b.AL[d, j] < goal):
                    want = b.AO[d, j] if b.AO[d, j] <= goal else goal; break
            self.assertEqual(ok, want is not None); self.assertAlmostEqual(float(x), float(b.AC[a + 5, j] if want is None else want), places=4)
        self.assertTrue(0 < done.mean() < 1)

    def test_buying_methods_share_the_same_shares_and_sale_day(self):
        p, b = self.pool(), self.b
        with mock.patch.object(K, "FIRST", str(b.days[280])), self.spans():
            r = E.entries(p); two, crowd = E.picks(p, 60); base = p.buy(60)
        for k in base:                                                                                                # 現有做法的數字，與之前各輪使用的計法相同
            for m in ("net_win", "net", "pool_win", "pool_net", "days"):
                self.assertAlmostEqual(r["持有 60 日"][X.NOW][k][m], base[k][m], places=6)
        t, i = two; v = E.price(b, t + 61, i) / b.AC[t + 1, i] - 1 - X.COST; z = b.days[t] >= "2011-10-01"; self.assertAlmostEqual(r["持有 60 日"][E.CLOSE][X.NEW]["net"], v[z].mean(), places=6); x = r["持有 60 日"]["限價低 1%"][X.NEW]; self.assertAlmostEqual(x["change"], x["net"] - base[X.NEW]["net"], places=6); self.assertTrue(0 < x["filled"] < 1); self.assertEqual(set(np.bincount(t)[np.unique(t)]), {2}); self.assertTrue(p.can[crowd].all())

    def test_quick_profit_matches_the_one_by_one_version(self):
        """一次過計算的止賺，與第十一輪逐宗計算的程式相同，包括停牌及除牌。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); rng = np.random.default_rng(4); t, i = rng.integers(100, 730, 800), rng.integers(0, 240, 800)
        for take in (.03, .05, 9.):
            x, held = E.touch(b, t, i, take, 20); y = Y.outcomes(pn, t, i, take if take < 9 else 0, 0, 0., 20); np.testing.assert_allclose(x, y[:, 0], atol=2e-6); np.testing.assert_array_equal(held, y[:, 1])
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            r = E.quick(self.pool())
        a, c = (r["升 3% 就賣"][n][X.NEW] for n in ("IBKR 收費", "免佣券商")); self.assertGreater(c["net"] - a["net"], .004); self.assertLess(c["net"] - a["net"], .005); self.assertLess(a["held"], 20); self.assertEqual(r[E.FULL]["IBKR 收費"][X.NEW]["held"], 20); self.assertGreater(c["net_win"], r[E.FULL]["免佣券商"][X.NEW]["net_win"])

    def test_month_end_buying_days(self):
        days = np.array(["2020-01-30", "2020-01-31", "2020-02-03", "2020-02-04", "2020-02-28"]); np.testing.assert_array_equal(E.from_end(days), [2, 1, 3, 2, 1]); b = self.b; early = {E.FIRST: (b.days[100], b.days[300]), X.OLD: (b.days[300], b.days[500]), X.NEW: (b.days[500], "2099-01-01")}
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: b):
            np.save(f"{path}/short.npy", self.S); p = X.Pool("", path, holds=(20,))
        with mock.patch.object(E, "MONTHS", early), self.spans():
            r = E.month(p)
        left = E.from_end(b.days); y = D.forward(b, 25).astype(float); calm = b.full & (K.place(p.vol, b.full) <= .5) & p.moves; v = []
        for d in range(500, len(b.days) - 27):
            m = calm[d] & np.isfinite(y[d])
            if left[d + 1] == 2 and m.sum() > 30:
                v.append((y[d, m] - X.COST).mean())
        x = r["倒數第 2 個交易日"]["everyone"][X.NEW]; self.assertEqual(x["days"], len(v)); self.assertAlmostEqual(x["net"], np.mean(v), places=6); self.assertGreater(r[E.ANY]["everyone"][X.NEW]["days"], 15 * x["days"]); self.assertGreater(x["days"], 5); self.assertEqual(set(r["days"]), set(early))

    def test_luck_correction(self):
        """全部沒有用的資料，校正之後不會當作可信；真正有用的會找到；計入其他資料之後的機會不會低過單獨看。"""
        rng = np.random.default_rng(8); e = rng.normal(0, .02, (1500, 41)); wave = np.stack([np.convolve(x, np.ones(20) / 20, "valid") for x in e.T], 1); wave[:, 3:6][rng.random((len(wave), 3)) < .2] = np.nan; mean, t, alone, fair = E.shuffle(wave, 800); self.assertGreater(fair.min(), .05); self.assertTrue((fair >= alone - 1e-9).all()); good = wave.copy(); good[:, 7] += .004; r = E.shuffle(good, 800); self.assertLess(r[3][7], .02); self.assertEqual(int(np.argmax(r[1])), 7); np.testing.assert_allclose(r[0], np.nanmean(good, 0)); np.testing.assert_array_equal(E.shuffle(good, 50)[3], E.shuffle(good, 50)[3])
        p, b = self.pool(), self.b; hi, lo = E.two_sides(p.short, p.y[20], b.full); g = K.Group(b.days, b.full, p.y[20], p.short, p.vol, p.moves, 20); d = g.gap(); m = np.isfinite(d); self.assertGreater(m.sum(), 300); np.testing.assert_allclose(lo[m], d[m], atol=1e-9); up = g.gap(0, .2); m = np.isfinite(up); np.testing.assert_allclose(hi[m], up[m], atol=1e-2)
        flag = np.random.default_rng(1).random(b.full.shape) < .1; yes, no = E.two_sides(flag, p.y[20], b.full); d = 500; can = b.full[d] & np.isfinite(p.y[20][d]); y = p.y[20][d]; self.assertAlmostEqual(yes[d], y[can & flag[d]].mean() - y[can].mean()); self.assertAlmostEqual(no[d], y[can & ~flag[d]].mean() - y[can].mean()); self.assertEqual([E.believe(x) for x in (.049, .05, .2, .21)], ["仍然可信", "有跡象，不能排除運氣", "有跡象，不能排除運氣", "不能排除運氣"])

    def test_commission_free_account(self):
        """免佣券商：每邊按 0.20% 計，沒有最低收費；買多幾隻，每宗的收費比例相同。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days); p = self.pool()
        for k, fee, low, high in ((2, "free", .0035, .0045), (10, "free", .0035, .0045), (2, "ibkr", .007, .011), (10, "ibkr", .02, .045)):
            log = Y.ladder(pn, p.short, p.can, None, 300, 4, False, k, hold=20, fee=fee)[1]; gap = np.array([(1 + x[3]) / (1 + x[4]) - 1 for x in log]); self.assertGreater(len(log), 5 * k); self.assertTrue(low < np.median(gap) < high, (k, fee, float(np.median(gap))))
        r = Y.look(pn, p.short, p.can, None, b.days[300], 4, False, 3, 5, hold=20, fee="free"); self.assertTrue(0 <= r["good_month"] <= 1); self.assertGreater(r["trades"], 50)

    def test_rules_match_the_registration(self):
        f = lambda t: {X.OLD: dict(extra=0, t=t[0]), X.NEW: dict(extra=0, t=t[1])}; two = lambda w, n: {X.NEW: dict(net_win=w, net=n)}; v = lambda t, w, n=.03, q=.62: {"持有 20 日": dict(fifth=f(t), two=two(w, .01)), "持有 60 日": dict(fifth=f(t), two=two(q, n))}; a, b, c = E.OTHERS; base = {X.NOW: v((3, 2.4), .53)}
        r = E.unusual(base | {a: v((2, 9), .9), b: v((3.5, 2.6), .551), c: v((1, 9), .9)}); self.assertEqual((r["chosen"], r["result"]), (b, "有改善，值得用新數據驗證")); self.assertEqual([E.unusual(base | {a: v((2, 9), .9), b: x, c: v((1, 9), .9)})["result"] for x in (v((3.5, 2.45), .6), v((3.5, 2.6), .545), v((3.5, 2.6), .6, .029), v((3.5, 2.6), .6, .03, .61))], ["保留現有做法"] * 4)
        g = lambda n1, n2, w, q: {X.OLD: dict(net=n1), X.NEW: dict(net=n2, net_win=w, pool_net=q)}; now = {X.NOW: g(.03, .03, .62, .01)}; r = E.cheapest(now | {"甲": g(.031, .031, .62, .011), "乙": g(.0305, .05, .9, .05)}); self.assertEqual((r["chosen"], r["result"]), ("甲", "有改善，值得用新數據驗證")); self.assertEqual([E.cheapest(now | {"甲": x})["result"] for x in (g(.029, .04, .7, .02), g(.031, .029, .7, .02), g(.031, .031, .61, .02), g(.031, .031, .7, .009))], ["保留現有做法"] * 4)
        q = lambda w, n, pw=.5, pn=0: {k: dict(net_win=w, net=n, pool_win=pw, pool_net=pn) for k in (X.OLD, X.NEW)}; self.assertTrue(E.useful(q(.6, .001))["passed"]); self.assertEqual([E.useful(x)["passed"] for x in (q(.59, .01), q(.7, 0), q(.7, .01, .7), q(.7, .01, .5, .01), q(.7, .01) | {X.OLD: dict(net_win=.59, net=.1, pool_win=0, pool_net=0)})], [False] * 5)
        m = lambda first, n, w, low: dict(everyone={E.FIRST: dict(net=first, net_win=.5)} | {k: dict(net=n, net_win=w) for k in X.TWO}, low={k: dict(net=low) for k in X.TWO}); z = {E.ANY: m(.01, .01, .55, .01)}; names = list(E.TURNS); r = E.turning(z | {names[0]: m(.02, .0121, .571, .011), names[1]: m(.015, .1, .9, .1), names[2]: m(0, .1, .9, .1)}); self.assertEqual((r["chosen"], r["result"]), (names[0], "有改善，值得用新數據驗證")); self.assertEqual([E.turning(z | {n: x for n in names})["result"] for x in (m(.02, .0119, .6, .02), m(.02, .02, .569, .02), m(.02, .02, .6, .01))], ["保留現有做法"] * 3)
        u = lambda d, y, g: dict(drawdown=d, yearly=y, good_year=g); n = list(E.SIZES); every = {x: u(-.33, .1, .9) for x in n}; old = every | {X.NOW: u(-.33, .1, .75), n[1]: u(-.29, .095, .8), n[2]: u(-.25, .08, .95)}; self.assertEqual(E.spread(old)["chosen"], n[1]); r = E.spread(old, {X.NOW: u(-.33, .1, .75), n[1]: u(-.299, .091, .75)}); self.assertEqual(r["result"], "有改善，值得用新數據驗證"); self.assertEqual([E.spread(old, {X.NOW: u(-.33, .1, .75), n[1]: x})["result"] for x in (u(-.31, .1, .8), u(-.2, .1, .74), u(-.2, .08, .8))], ["保留現有做法"] * 3); self.assertIsNone(E.spread(every | {X.NOW: u(-.33, .1, .75)})["chosen"])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Timing(Sample):
    """第二十六至二十九輪。"""
    def test_three_ways_to_measure_the_ratio(self):
        p, b = self.pool(), self.b; rng = np.random.default_rng(9); traits = [np.where(b.full, rng.random(b.full.shape), np.nan) for _ in range(2)]; x = W.measures(p.S, p.short, traits, b.full); d, j = 500, 11; one = p.S[0][d - 19:d + 1, j] / p.S[1][d - 19:d + 1, j]; self.assertAlmostEqual(x["每日相等"][d, j], one.mean()); self.assertAlmostEqual(x["每日中位數"][d, j], np.median(one))
        m = b.full[d] & np.isfinite(x["扣除公司特性"][d]); self.assertGreater(m.sum(), 100); left = x["扣除公司特性"][d, m]; self.assertAlmostEqual(left.mean(), 0); self.assertTrue(all(abs(np.corrcoef(left, t[d, m])[0, 1]) < 1e-8 for t in traits)); biased = p.short + 3 * np.nan_to_num(traits[0]); np.testing.assert_allclose(W.plain(biased, traits, b.full)[d, m], left, atol=1e-9)                       # 加入純粹來自公司特性的部分，結果不變
        part = W.measures(p.S[:, :501], p.short[:501], [t[:501] for t in traits], b.full[:501])
        for n in x:
            np.testing.assert_allclose(part[n], x[n][:501])

    def test_buying_moments_only_use_the_past(self):
        rng = np.random.default_rng(3); days = pd.bdate_range("2014-01-01", periods=900).strftime("%Y-%m-%d").to_numpy(str); close = 100 * np.cumprod(1 + rng.normal(0, .012, 900)); g, known = W.moments(days, close); h, k = W.moments(days[:700], close[:700]); self.assertFalse(known[:249].any()); self.assertTrue(known[249:].all())
        for n in g:
            np.testing.assert_array_equal(h[n][:699], g[n][:699])
        for t in (400, 555, 690):
            self.assertEqual(g["大市跌了 5%"][t], close[t] <= close[t - 249:t + 1].max() * .95); self.assertEqual(g["大市剛回落"][t], close[t] < close[t - 5]); self.assertEqual(g["冬季"][t], days[t + 1][5:7] in ("11", "12", "01"))
        self.assertTrue(all(0 < v[known].mean() < 1 for v in g.values()))

    def test_profit_target_can_follow_each_share(self):
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); rng = np.random.default_rng(4); t, i = rng.integers(100, 730, 200), rng.integers(0, 240, 200); take = rng.uniform(.02, .07, 200).astype(np.float32); x, held = E.touch(b, t, i, take, 20)
        for n in range(200):
            y = Y.outcomes(pn, t[n:n + 1], i[n:n + 1], take[n], 0, 0., 20)[0]; self.assertAlmostEqual(x[n], y[0], places=5); self.assertEqual(held[n], y[1])
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); r = W.stretch(p); q = E.quick(p)
        x, y = r[W.FIXED][X.NEW], q["升 4% 就賣"]["免佣券商"][X.NEW]; self.assertEqual(set(x) - set(y), {"take"}); np.testing.assert_allclose([x[k] for k in y], [y[k] for k in y], rtol=1e-4); self.assertLess(r["每日波幅的 2.5 倍"][X.NEW]["held"], r["每日波幅的 4.5 倍"][X.NEW]["held"])

    def test_idle_cash_shrinks_the_fall(self):
        """只投入一半：總值等於現金加上投入部分，跌幅較細；收費按較小的每注金額計，所以每宗的收費比例較高。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days, spy=b.spy); p = self.pool(); go = lambda **k: Y.look(pn, p.short, p.can, None, b.days[300], 10, False, 1, hold=20, **k); full, half = go(), go(capital=80., idle=80 * R.FX)
        v = Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20, 80.)[0][9:] + 80 * R.FX; v = v / v[0]; self.assertAlmostEqual(half["drawdown"], (v / np.maximum.accumulate(v) - 1).min()); self.assertGreater(half["drawdown"], full["drawdown"]); self.assertLess(half["net"], full["net"]); i = Y.index(pn, b.days[300]); m = b.AC[299:, b.spy]; self.assertAlmostEqual(i["yearly"], float(m[-1] / m[0]) ** (252 / (len(m) - 1)) - 1, places=5)

    def test_rules_match_the_registration(self):
        f = lambda a, c: {X.OLD: dict(t=a), X.NEW: dict(t=c)}; two = lambda w, n: {X.NEW: dict(net_win=w, net=n)}; v = lambda t, w20, w60, n60: {"持有 20 日": dict(fifth=f(*t), two=two(w20, 0)), "持有 60 日": dict(fifth=f(*t), two=two(w60, n60))}; a, b, c = W.MEASURES; base = {X.NOW: v((3, 2.36), .53, .62, .03)}; rest = {b: v((2, 9), .9, .9, .9), c: v((1, 9), .9, .9, .9)}
        r = W.sharper(base | rest | {a: v((3.1, 2.5), .53, .621, .031)}); self.assertEqual((r["chosen"], r["result"]), (a, "有改善，值得用新數據驗證")); self.assertEqual([W.sharper(base | rest | {a: x})["result"] for x in (v((3.1, 2.49), .6, .7, .04), v((3.1, 2.6), .52, .7, .04), v((3.1, 2.6), .6, .62, .04), v((3.1, 2.6), .6, .7, .03))], ["保留現有做法"] * 4)
        q = lambda w1, n1, w2, n2: {X.OLD: dict(net_win=w1, net=n1), X.NEW: dict(net_win=w2, net=n2)}; now = {W.FIXED: q(.67, .009, .66, .005)}; x, y, z = W.STRETCH; r = W.looser(now | {x: q(.75, .008, .9, .9), y: q(.68, .009, .661, .005), z: q(.6, .012, .9, .9)}); self.assertEqual((r["chosen"], r["result"]), (y, "有改善，值得用新數據驗證")); bad = q(.7, .001, .9, .9); self.assertIsNone(W.looser(now | {x: bad, y: bad, z: bad})["chosen"]); self.assertEqual(W.looser(now | {x: bad, y: q(.68, .009, .66, .006), z: bad})["result"], "保留現有做法")
        a = lambda w, n, q: dict(net_win=w, net=n, pool_net=q); g = lambda before, w, n, q, two: dict(before={V.FIRST: dict(net=before)}, after={V.WHOLE: a(w, n, q)} | dict(zip(X.TWO, (a(z, 0, 0) for z in two)))); r = V.scared({"任何時候": g(0, .66, .034, .02, (.70, .62)), W.WHEN[0]: g(1, .9, .9, .9, (.9, .9)), W.WHEN[1]: g(2, .69, .04, .03, (.71, .64)), W.WHEN[2]: g(1.5, .9, .9, .9, (.9, .9))}, W.WHEN); self.assertEqual((r["chosen"], r["result"]), (W.WHEN[1], "有改善，值得用新數據驗證"))


@unittest.skipIf(D is None, "未安裝研究用套件")
class Quick(Sample):
    """第三十至三十九輪。"""
    def test_worse_execution(self):
        """買貴、要高過止賺價才成交、期滿賣平：逐宗手算。"""
        b = self.b; rng = np.random.default_rng(14); t, i = rng.integers(100, 730, 150), rng.integers(0, 240, 150); x, held = E.touch(b, t, i, .04, 20, dear=.002, miss=.003, cheap=.004); plain, _ = E.touch(b, t, i, .04, 20); price = lambda d, j: b.AO[d, j] if np.isfinite(b.AO[d, j]) else b.AC[d, j]
        for n, (a, j) in enumerate(zip(t, i)):
            p = price(a + 1, j) * 1.002; goal = p * 1.04; out, days = price(a + 21, j) * .996, 20
            for d in range(20):
                if b.trade[a + 1 + d, j] and b.AH[a + 1 + d, j] >= goal * 1.003:
                    out, days = max(goal, b.AO[a + 1 + d, j] if d and np.isfinite(b.AO[a + 1 + d, j]) else goal), d + 1; break
            self.assertAlmostEqual(x[n], out / p - 1, places=5); self.assertEqual(held[n], days)
        self.assertLess(x.mean(), plain.mean())

    def test_years_add_up(self):
        with mock.patch.object(K, "FIRST", str(self.b.days[280])), mock.patch.object(E, "LATE", {}):
            p = self.pool(); r = Q.yearly(p); (t, i), _ = E.picks(p, 20)
        x = r[Q.QUICK]["years"]; y = E.touch(p.b, t, i, .04, 20)[0] - Q.FREE; self.assertEqual(sum(v["trades"] for v in x.values()), len(t)); self.assertAlmostEqual(sum(v["net"] * v["trades"] for v in x.values()) / len(t), y.mean(), places=6); c = r[Q.QUICK]["count"]; self.assertEqual(c["made_money"], sum(v["net"] > 0 for v in x.values())); self.assertEqual(c["years"], len(x))

    def test_risk_versions_and_skill(self):
        """用未來的答案作弊：兩個版本的大蝕必然較少；AUC 與逐對比較的定義相同。"""
        rng = np.random.default_rng(3); s, bad = rng.normal(size=60).round(1), rng.random(60) < .3; self.assertAlmostEqual(Q.auc(s, bad), np.mean([(a > c) + .5 * (a == c) for a in s[bad] for c in s[~bad]])); p, b = self.pool(), self.b; T = len(b.days); spans = {"舊": (str(b.days[320]), str(b.days[500])), X.NEW: (str(b.days[500]), "2100-01-01")}; truth = np.where(np.isfinite(p.y[60]), -p.y[60], np.nan)
        with mock.patch.object(K, "FIRST", str(b.days[320])), mock.patch.object(Q, "EARLY", spans):
            r = Q.risk(p, truth); q = E.picks(p, 60, p.can & np.isfinite(truth))[0]
        now, a, c = (r[n][X.NEW] for n in (X.NOW, Q.SCREEN, Q.PICKED)); self.assertGreater(a["tail"], now["tail"] + .02); self.assertGreater(c["tail"], now["tail"] + .02); self.assertEqual(c["pool_net"], now["pool_net"]); self.assertAlmostEqual(r["skill"][X.NEW]["AI"]["auc"], 1); self.assertLess(abs(r["skill"][X.NEW]["60 日波動"]["auc"] - .5), .15); self.assertEqual(r["skill"][X.NEW]["AI"]["low"], 0); z = b.days[q[0]] >= spans[X.NEW][0]; self.assertAlmostEqual(now["net"], (p.y[60][q][z] - X.COST).mean(), places=5)

    def test_share_put_in_follows_past_volatility(self):
        rng = np.random.default_rng(5); close = 100 * np.cumprod(1 + rng.normal(0, .01, 700) * np.repeat([1, 3, 1, 2, 1, 1, 1], 100)); a = Q.share(close); np.testing.assert_array_equal(Q.share(close[:500]), a[:500]); v = pd.Series(close).pct_change().rolling(20).std().to_numpy(); d = 390; self.assertAlmostEqual(a[d], np.clip(np.median(v[d - 249:d + 1]) / v[d], .3, 1)); self.assertTrue(np.nanmin(a) >= .3 and np.nanmax(a) <= 1)
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days, spy=b.spy); p = self.pool(); go = lambda x: Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20, part=x); (v, log), (w, same), (h, half) = go(None), go(np.ones(pn.T)), go(np.full(pn.T, .5)); np.testing.assert_array_equal(v, w); self.assertEqual([x[:4] for x in log], [x[:4] for x in half]); start = 160 * R.FX / 2; t, e, i, g, n = half[0]; put = start * .5; fee = R.fee(put, put / b.PX[t, i], *R.costs(160.)["ibkr"]); back = put * (1 + g); out = R.fee(back, back / b.PX[e, i], *R.costs(160.)["ibkr"]); self.assertAlmostEqual(n, (back - out) / (put + fee) - 1, places=6)

    def test_lower_risk_rules(self):
        o = next(iter(Q.EARLY)); v = lambda tail, w, n: dict(tail=tail, net_win=w, net=n); f = lambda a, c: {o: a, X.NEW: c}; base = {X.NOW: f(v(-.14, .7, .04), v(-.17, .62, .03))}; other = {Q.PICKED: f(v(-.05, .7, .036), v(0, 1, 1))}; r = Q.gentler(base | other | {Q.SCREEN: f(v(-.12, .7, .0371), v(-.1599, .62, .0271))}); self.assertEqual((r["chosen"], r["result"]), (Q.SCREEN, "有改善，值得用新數據驗證")); self.assertEqual([Q.gentler(base | other | {Q.SCREEN: f(v(-.12, .7, .04), x)})["result"] for x in (v(-.161, .7, .03), v(-.1, .619, .03), v(-.1, .7, .0269))], ["保留現有做法"] * 3)
        g = lambda d, y: dict(drawdown=d, yearly=y); fix = {Q.FIXED: g(-.3, .15)}; good, bad = fix | {Q.SCALED: g(-.2799, .15)}, fix | {Q.SCALED: g(-.281, .16)}; self.assertEqual(Q.timed(good, good)["result"], "有改善，值得用新數據驗證"); self.assertEqual([Q.timed(*x)["result"] for x in ((good, bad), (bad, good), (good, fix | {Q.SCALED: g(-.2, .149)}))], ["保留現有做法"] * 3)

    def test_wide_rule(self):
        v = lambda y, d, w, g: dict(yearly=y, drawdown=d, net_win=w, good_year=g); a, c, e = list(Q.WIDE)[:3]; low = {n: v(.05, -.1, 1, 1) for n in Q.WIDE}; old = {X.NOW: v(.18, -.23, .71, .89)} | low | {a: v(.121, -.239, .8, .9), c: v(.13, -.22, .85, .95), e: v(.2, -.25, .9, .99)}; now = {X.NOW: v(.18, -.32, .62, .78)} | low
        r = Q.safest(old, now | {c: v(.121, -.329, .73, .79)}); self.assertEqual((r["chosen"], r["result"]), (c, "有改善，值得用新數據驗證")); self.assertEqual([Q.safest(old, now | {c: x})["result"] for x in (v(.119, -.3, .8, .9), v(.13, -.331, .8, .9), v(.13, -.3, .71, .9), v(.13, -.3, .8, .77))], ["保留現有做法"] * 4); self.assertIsNone(Q.safest({X.NOW: v(.18, -.23, .71, .89)} | low, now)["chosen"])

    def test_each_trade_can_have_its_own_days(self):
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); rng = np.random.default_rng(8); t, i, days = rng.integers(100, 730, 200), rng.integers(0, 240, 200), rng.integers(1, 21, 200); x, held = E.touch(b, t, i, .04, days)
        for n in range(200):
            y = Y.outcomes(pn, t[n:n + 1], i[n:n + 1], .04, 0, 0., int(days[n]))[0]; self.assertAlmostEqual(x[n], y[0], places=5); self.assertEqual(held[n], y[1])
        self.assertTrue((held <= days).all()); self.assertEqual(len(E.touch(b, t[:0], i[:0], .04, 20)[0]), 0)

    def test_calendar_only_knows_the_past(self):
        """真正公布之前只知道預計日；公布之後就不再算；過了預計日仍未公布，當作隨時會公布。"""
        days = pd.bdate_range("2014-01-01", periods=900).strftime("%Y-%m-%d").to_numpy(str)
        def run(done):
            with mock.patch.object(Q.F, "companies", lambda: {"AA": [("1", "2009")]}), mock.patch.object(Q.F, "announced", lambda *_: done):
                return Q.calendar(days, ["AA", "BB"], "")
        plan, real, miss = run([100, 358, 625]); a = plan[:, 0]; self.assertTrue((a[300:358] == 360).all()); self.assertTrue((a[358:558] == Q.NEVER).all()); self.assertTrue((a[558:618] == 618).all()); np.testing.assert_array_equal(a[618:625], np.arange(619, 626)); self.assertEqual(a[625], Q.NEVER); self.assertTrue((a[:300] == Q.NEVER).all())
        self.assertEqual(miss.tolist(), [-2, 7]); self.assertEqual(np.flatnonzero(real[:, 0]).tolist(), [100, 358, 625]); self.assertTrue((plan[:, 1] == Q.NEVER).all()); part, _, _ = run([100, 358]); np.testing.assert_array_equal(part[:625], plan[:625]); self.assertEqual(part[640, 0], Q.NEVER)

    def quiet(self):
        """隨機的公布日：每間公司約每 63 個交易日一次。"""
        b = self.b; rng = np.random.default_rng(12); when = {str(n): sorted(set((rng.integers(0, 63) + 63 * np.arange(12) + rng.integers(-2, 3, 12)).clip(0, 755).tolist())) for n in b.names if str(n) != "SPY"}
        return when, mock.patch.object(Q.F, "companies", lambda: {n: [(n, "2009")] for n in when}), mock.patch.object(Q.F, "announced", lambda ids, *_: when[ids[0][0]])

    def test_versions_that_avoid_reports(self):
        b = self.b; when, firms, dates = self.quiet()
        with mock.patch.object(K, "FIRST", str(b.days[320])), mock.patch.object(E, "LATE", {}), self.spans(), firms, dates:
            p = self.pool(); r = Q.earnings(p, ""); q = E.quick(p); plan, real, _ = Q.calendar(b.days, b.names, ""); away = plan - np.arange(len(b.days))[:, None]; (t, i), _ = E.picks(p, 20, p.can & (away > Q.AHEAD)); u, j = E.picks(p, 20, p.can & (away > Q.SOON))[0]
        for k in ("net_win", "net", "pool_win", "pool_net", "held"):
            self.assertAlmostEqual(r[X.NOW][X.NEW][k], q["升 4% 就賣"]["免佣券商"][X.NEW][k], places=6)
        self.assertGreater(away[t, i].min(), 25); known = plan[t, i] < Q.NEVER; self.assertGreater(known.mean(), .1); days = np.clip(away[u, j] - 4, 1, 20); _, held = E.touch(b, u, j, .04, days); near = away[u, j] < 24; self.assertGreater(near.sum(), 20); self.assertTrue((u + 1 + held <= plan[u, j] - 3)[near].all()); self.assertTrue((days[~near] == 20).all())
        s = r["split"][X.NEW]; self.assertEqual(sum(x["trades"] for x in s.values()), r[X.NOW][X.NEW]["trades"]); x = np.sort(np.random.default_rng(1).normal(0, 1, 50)); self.assertAlmostEqual(Q.tail(x), x[:5].mean()); self.assertTrue(0 < r["known"]["share"] <= 1)

    def test_gates_only_use_the_past(self):
        p, b = self.pool(), self.b; g, known = Q.gates(p); part = self.pool(D.prepare(cut(world(760, 240, 21), 600)), self.S[:, :600]); h, k = Q.gates(part); np.testing.assert_array_equal(k, known[:600]); close = b.AC[:, b.spy].astype(float)
        for n in g:
            np.testing.assert_array_equal(h[n][k], g[n][:600][k])
        self.assertTrue(known[700]); z = []
        for d in range(451, 701):
            s = np.sort(p.short[d][p.can[d]]); z.append((s.mean() - s[:2].mean()) / s.std())
        self.assertEqual(g[Q.STRONG][700], z[-1] > np.median(z)); self.assertEqual(g[Q.LONG][700], close[700] > close[501:701].mean()); self.assertEqual(g[Q.SHORT][700], close[700] > close[651:701].mean())
        with mock.patch.object(K, "FIRST", str(b.days[320])), mock.patch.object(E, "LATE", {}), mock.patch.object(E, "OWN", {X.OLD: (str(b.days[500]), str(b.days[600])), X.NEW: (str(b.days[600]), "2100-01-01")}):
            r = Q.moment(p); (t, i), _ = E.picks(p, 20); ok = (g[Q.SHORT] & known)[t] & (t >= 600); y = E.touch(b, t[ok], i[ok], .04, 20)[0] - Q.FREE
        self.assertEqual(r[Q.SHORT][X.NEW]["trades"], ok.sum()); self.assertAlmostEqual(r[Q.SHORT][X.NEW]["net"], y.mean(), places=6)

    def test_ai_learns_the_real_rule_and_never_the_future(self):
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); t, i = np.nonzero(b.ok); full = b.full[t, i]; y = Q.answers(b, t, i, full); ok = np.isfinite(y); self.assertFalse(ok[~full].any()); self.assertLess(t[ok].max(), len(b.days) - 22); self.assertTrue(b.trade[t[ok] + 1, i[ok]].all())
        for n in np.random.default_rng(2).choice(np.flatnonzero(ok), 100, replace=False):
            self.assertAlmostEqual(y[n], Y.outcomes(pn, t[n:n + 1], i[n:n + 1], .04, 0, 0., 20)[0][0] - Q.FREE, places=5)
        tb = SimpleNamespace(year=np.repeat(np.arange(2005, 2016), 252)); days = M.training_days(tb, 2013, Q.HOLD, 2); first = np.searchsorted(tb.year, 2013); self.assertLess(days.max() + 1 + Q.HOLD, first); self.assertGreaterEqual(days.min(), 260)

    def test_ai_versions_share_one_pool(self):
        """用未來的答案作弊，評分必然較好；四個版本的對照完全相同，即是同一批公司。"""
        p, b = self.pool(), self.b; T = len(b.days); t, i = np.nonzero(b.full & (np.arange(T)[:, None] < T - 24)); known = np.full(b.full.shape, np.nan); known[t, i] = E.touch(b, t, i, .04, 20)[0]; rng = np.random.default_rng(6); spans = {"舊": (str(b.days[320]), str(b.days[500])), X.NEW: (str(b.days[500]), "2100-01-01")}
        with mock.patch.object(K, "FIRST", str(b.days[320])), mock.patch.object(Q, "EARLY", spans):
            r = Q.compare(p, np.where(np.isfinite(known), rng.random(known.shape), np.nan), known); can = p.can & np.isfinite(known); (_, crowd) = E.picks(p, 20, can)
        self.assertEqual(len({r[n]["two"][X.NEW]["pool_net"] for n in (X.NOW, Q.WIN, Q.GAIN, Q.BOTH)}), 1); self.assertGreater(r[Q.GAIN]["two"][X.NEW]["net_win"], .95); self.assertGreater(r[Q.GAIN]["fifth"][X.NEW]["t"], 5); self.assertGreater(r[Q.BOTH]["two"][X.NEW]["net"], r[X.NOW]["two"][X.NEW]["net"]); self.assertLess(abs(r[Q.WIN]["fifth"][X.NEW]["t"]), 3)
        d = int(np.median(crowd[0])); z = crowd[0] == d; self.assertGreater(z.sum(), 30); j = crowd[1][z]; q = pd.Series(known[d, j]).rank(pct=True) > .8; x = Q.fifth(p, can, -known, crowd, known[crowd], {"一日": (str(b.days[d]), str(b.days[d + 1]))} | spans); self.assertAlmostEqual(x["一日"]["extra"], known[d, j][q].mean() - known[d, j].mean())

    def test_curve_and_one_year_later(self):
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days, spy=b.spy)
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); c = Q.curve(p); (t, i), _ = E.picks(p, 20); z = b.days[t] >= X.TWO[X.NEW][0]; plain = E.price(b, t + 21, i) / E.price(b, t + 1, i) - 1 - Q.FREE
        r = list(c.values())[0]; self.assertEqual(len(c), 2); wins = [r[n][X.NEW]["held"] for n in Q.STEPS]; self.assertEqual(wins, sorted(wins)); self.assertAlmostEqual(r["不設止賺"][X.NEW]["net"], plain[z].mean(), places=5); self.assertEqual(r["不設止賺"][X.NEW]["held"], 20)
        x = Y.look(pn, p.short, p.can, None, b.days[300], 10, False, 1, hold=20, qs=(.1, .5)); v = Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20)[0][9:]; year = v[252:] / v[:-252] - 1; self.assertEqual(x["after"], {"10": float(np.quantile(year, .1)), "50": float(np.quantile(year, .5))}); self.assertAlmostEqual(x["after"]["10"], x["bad_year"]); self.assertNotIn("after", Y.look(pn, p.short, p.can, None, b.days[300], 10, False, 1, hold=20)); m = Y.index(pn, b.days[300], (.1,)); self.assertAlmostEqual(m["after"]["10"], m["bad_year"])

    def test_rules_match_the_registration(self):
        v = lambda tail, w, n, q: dict(tail=tail, net_win=w, net=n, pool_tail=q, pool_net=0.); f = lambda a, c: {X.OLD: a, X.NEW: c}; base = {X.NOW: f(v(-.08, .67, .009, -.08), v(-.09, .66, .005, -.09))}; good, bad = v(-.05, .7, .0081, -.05), v(-.01, .7, .0079, -.05); r = Q.calmer(base | {Q.SKIP: f(good, v(-.0849, .66, .0041, -.0849)), Q.LEAVE: f(bad, bad)}); self.assertEqual((r["chosen"], r["result"]), (Q.SKIP, "有改善，值得用新數據驗證"))
        for x in (v(-.0851, .7, .01, -.05), v(-.05, .659, .01, -.05), v(-.05, .7, .0039, -.05), v(-.05, .7, .01, -.0851)):
            self.assertEqual(Q.calmer(base | {Q.SKIP: f(good, x), Q.LEAVE: f(bad, bad)})["result"], "保留現有做法")
        self.assertIsNone(Q.calmer(base | {Q.SKIP: f(bad, bad), Q.LEAVE: f(bad, bad)})["chosen"])
        u = lambda w, n, q: dict(net_win=w, net=n, pool_net=q); g = lambda n, x: f(u(0, n, 0), x); now = {X.NOW: g(.009, u(.66, .005, .001))}; rest = {Q.LONG: g(.001, u(1, 1, 0)), Q.STRONG: g(.002, u(1, 1, 0))}; self.assertEqual(Q.timely(now | rest | {Q.SHORT: g(.01, u(.681, .006, .002))}), dict(chosen=Q.SHORT, checks={"勝率高至少 2 點": True, "每宗平均較高": True, "高過隨便買的差距不低於現有": True}, result="有改善，值得用新數據驗證"))
        self.assertEqual([Q.timely(now | rest | {Q.SHORT: g(.01, x)})["result"] for x in (u(.679, .006, .001), u(.7, .005, .0), u(.7, .006, .0021))], ["保留現有做法"] * 3)
        o = next(iter(Q.EARLY)); a = lambda n0, w, n, t: dict(two={o: u(0, n0, 0), X.NEW: u(w, n, 0)}, fifth={X.NEW: dict(t=t)}); now = {X.NOW: a(.02, .66, .005, 1), Q.WIN: a(.001, 1, 1, 9), Q.BOTH: a(.002, 1, 1, 9)}; self.assertEqual(Q.smarter(now | {Q.GAIN: a(.01, .66, .0051, 2.5)})["result"], "有改善，值得用新數據驗證"); self.assertEqual([Q.smarter(now | {Q.GAIN: x})["result"] for x in (a(.01, .659, .01, 3), a(.01, .7, .005, 3), a(.01, .7, .01, 2.49))], ["保留現有做法"] * 3)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Guard(Sample):
    """第四十至四十三輪。"""
    def panel(self):
        b = self.b; return SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days, spy=b.spy)

    def path(self, days=70, **change):
        """一隻股票，每日都是 100；change：名稱 -> {第幾日: 價錢}，第 0 日是買入日。"""
        x = {k: np.full((days + 1, 1), 100., np.float32) for k in ("AO", "AH", "AL", "AC")}
        for k, v in change.items():
            for d, z in v.items():
                x[k][d + 1, 0] = z
        return SimpleNamespace(trade=np.ones((days + 1, 1), bool), **x)

    def test_guard_by_hand(self):
        """啟動當日不賣；之後跌到賣出位就賣；開市已經低過，就用開市價；賣出位跟住最高價上移；先賣一半。"""
        go = lambda b, **k: tuple(float(v[0]) for v in G.leave(b, np.array([0]), np.array([0]), 60, **k)); up = dict(AH={2: 106}, AL={2: 100.5, 3: 104, 4: 100}, AO={3: 105, 4: 103, 60: 120}); near = lambda a, b: [self.assertAlmostEqual(x, y, places=5) for x, y in zip(a, b)]
        near(go(self.path(**up), arm=.05, floor=.01), (.01, 5)); near(go(self.path(**up | dict(AO={4: 99.5})), arm=.05, floor=.01), (-.005, 5)); near(go(self.path(**up), arm=.075, floor=.01), (.2, 60)); near(go(self.path(AO={60: 90}), arm=.05, floor=.01), (-.1, 60))
        near(go(self.path(AH={2: 106, 3: 110}, AL={2: 100, 3: 104, 4: 105}, AO={3: 105, 4: 107}), arm=.05, floor=.01, trail=.04), (.056, 5)); half = dict(AH={2: 108}, AO={2: 107, 3: 105, 60: 120}, AL={3: 104} | {d: 103 for d in range(4, 60)}); near(go(self.path(**half), arm=.05, half=True), (.135, 31.5))
        near(go(self.path(**half | dict(AL={3: 100})), arm=.05, floor=.01, half=True), (.04, 3.5))

    def test_two_versions_of_the_rule_agree(self):
        """一次過計算與戶口模擬用的逐宗計算相同。"""
        b, pn = self.b, self.panel(); rng = np.random.default_rng(31); t, i = rng.integers(60, 690, 150), rng.integers(0, 240, 150); kinds = set()
        for n, way in G.GUARDS.items():
            x, held = G.leave(b, t, i, 60, **way)
            for k, (a, j) in enumerate(zip(t, i)):
                p = float(E.price(b, a + 1, j)); s = G.sales(pn, a + 1, a + 61, j, p, **way); rest = 1 - sum(v[2] for v in s); kinds.add((n, len(s), round(rest, 1))); self.assertEqual([v[0] for v in s], sorted(v[0] for v in s))
                self.assertAlmostEqual(x[k], (sum(v[1] * v[2] for v in s) + rest * float(E.price(b, a + 61, j))) / p - 1, places=5); self.assertAlmostEqual(held[k], sum((v[0] - a) * v[2] for v in s) + rest * 60, places=5)
        self.assertEqual(len(kinds), 15)                                                                      # 每個版本可能出現的賣出組合全部見過

    def test_account_can_sell_in_parts(self):
        """沒有盤中賣出就與原本相同；一次賣出與止賺相同；分兩次賣出，每次都要收費。"""
        pn, p = self.panel(), self.pool(); go = lambda **k: Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20, **k); same = lambda a, b: (np.testing.assert_allclose(a[0], b[0], rtol=1e-12), self.assertEqual([x[:3] for x in a[1]], [x[:3] for x in b[1]]), np.testing.assert_allclose([x[3:] for x in a[1]], [x[3:] for x in b[1]], atol=1e-12))
        once = lambda pn, t, e, i, q: [(*h, 1.)] if (h := Y.target(pn, t, e, i, q, .04, 0)) else []; same(go(), go(ways=lambda *_: [])); same(go(take=.04), go(ways=once)); v, log = go(ways=lambda *a: G.sales(*a, .02, .01, 0., True)); seen = 0
        t, e, i, g, n = log[0]; fee = lambda w, d: R.fee(w, w / pn.PX[d, i], *R.costs(160.)["ibkr"]); start = 160 * R.FX / 2; q = float(E.price(self.b, t, i)); put = start - fee(start, t); parts = G.sales(pn, t, min(t + 20, pn.T), i, q, .02, .01, 0., True); rest = 1 - sum(x[2] for x in parts); parts = parts + ([(e, float(E.price(self.b, e, i)), rest)] if rest else [])
        back = sum(put / q * o * w - fee(put / q * o * w, d) for d, o, w in parts); self.assertAlmostEqual(n, back / (put + fee(start, t)) - 1, places=6); self.assertAlmostEqual(g, sum(o * w for _, o, w in parts) / q - 1, places=6); self.assertTrue({len(G.sales(pn, x[0], min(x[0] + 20, pn.T), x[2], float(E.price(self.b, x[0], x[2])), .02, .01, 0., True)) for x in log} >= {1, 2})

    def test_better_than_the_curve(self):
        """插值：與曲線上的點相同就是 0；規則與登記相同。"""
        c = [dict(net_win=.9, net=.01), dict(net_win=.7, net=.03), dict(net_win=.8, net=.015)]; self.assertAlmostEqual(G.between(c, .8), .015); self.assertAlmostEqual(G.between(c, .75), .0225); self.assertAlmostEqual(G.between(c, .6), .03); v = lambda w, n, b, pn=0., pb=.001: dict(net_win=w, net=n, better=b, pool_net=pn, pool_better=pb); f = lambda a, d: {X.OLD: a, X.NEW: d}
        a, d, e = list(G.GUARDS)[:3]; r = {G.FULL: f(v(.7, .04, 0), v(.62, .03, 0))} | {n: f(v(.8, .02, -.01), v(1, 1, 1)) for n in G.GUARDS} | {a: f(v(.74, .05, .02), v(1, 1, 1))}; good = v(.68, .025, .0021); test = lambda x: G.beats(r | {d: f(v(.76, .03, .001), x)}); self.assertEqual((test(good)["chosen"], test(good)["result"]), (d, "有改善，值得用新數據驗證"))
        self.assertEqual([test(x)["result"] for x in (v(.66, .025, .003), v(.7, .025, .0019), v(.7, .025, .003, .026), v(.7, .025, .003, 0., -.001))], ["保留現有做法"] * 4); g = lambda y, q, z: dict(yearly=y, drawdown=q, good_year=z); base = {X.NOW: g(.18, -.32, .78)}; n = G.FULL; ok = base | {n: g(.145, -.2999, .78)}
        self.assertEqual(G.calm(ok, ok, n)["result"], "有改善，值得用新數據驗證"); self.assertEqual([G.calm(ok, base | {n: x}, n)["result"] for x in (g(.143, -.2, .9), g(.2, -.301, .9), g(.2, -.2, .77))], ["保留現有做法"] * 3)

    def test_guard_study_uses_the_same_trades(self):
        with mock.patch.object(K, "FIRST", str(self.b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); r = G.guard(p); (t, i), _ = E.picks(p, 60); q = Q.deal(p, *E.picks(p, 60), None, 60, 9., X.COST); z = (p.b.days[t] >= X.TWO[X.NEW][0]) & (p.b.days[t] < X.TWO[X.NEW][1])
        self.assertEqual(r[G.FULL][X.NEW]["net"], q[X.NEW]["net"]); n = "一半升 5% 就賣，另一半持有滿 60 日"; x, _ = G.leave(p.b, t, i, 60, .05, half=True); self.assertAlmostEqual(r[n][X.NEW]["net"], x[z].mean() - X.COST - .35 / (160 * R.FX / 2), places=5); self.assertEqual({v[X.NEW]["trades"] for k, v in r.items() if k != "verdict"}, {int(z.sum())})

    def test_buying_later(self):
        b = self.b; rng = np.random.default_rng(9); t, i = rng.integers(100, 690, 200), rng.integers(0, 240, 200); x, held = E.touch(b, t, i, .04, 20, close=True); q = lambda d, j: float(E.price(b, d, j))
        for n, (a, j) in enumerate(zip(t, i)):
            p = float(b.AC[a + 1, j]); hit = [d for d in range(1, 20) if b.trade[a + 1 + d, j] and b.AH[a + 1 + d, j] >= np.float32(p) * 1.04]; out = max(p * 1.04, q(a + 1 + hit[0], j) if np.isfinite(b.AO[a + 1 + hit[0], j]) else 0) if hit else q(a + 21, j); self.assertAlmostEqual(x[n], out / p - 1, places=4); self.assertEqual(held[n], hit[0] + 1 if hit else 20)
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); r = G.late(p); self.assertEqual({v[X.NEW]["trades"] for v in r[Q.FULL].values()}, {r[Q.FULL]["次日開市（現有）"][X.NEW]["trades"]}); (t, i), _ = E.picks(p, 60); z = (t + 71 < len(b.days)) & (b.days[t] >= X.TWO[X.NEW][0]) & (b.days[t] < X.TWO[X.NEW][1]); self.assertAlmostEqual(r[Q.FULL]["遲 5 個交易日"][X.NEW]["net"], np.mean([q(a + 66, j) / q(a + 6, j) - 1 for a, j in zip(t[z], i[z])]) - X.COST, places=5)

    def test_counting_in_pounds(self):
        """沒有匯率的日子用之前最近的一日；檔案之後沒有匯率。匯率不變就等於美元；英鎊升值就少賺。股息稅只計買入之後的除息日。"""
        b = self.b; days = b.days; rows = ["Date,USD,JPY,GBP,"] + [f"{d},{1.2 if d < days[400] else 1.5},130,{.8 if n % 50 else 'N/A'}," for n, d in enumerate(days[:700]) if n != 333]
        with tempfile.TemporaryDirectory() as path:
            f = f"{path}/r.csv"; open(f, "w").write("\n".join([rows[0]] + rows[:0:-1])); g = G.rate(days, f)
            with mock.patch.object(K, "FIRST", str(days[280])), mock.patch.object(E, "LATE", {}), self.spans():
                p = self.pool(); r = G.pounds(p, f); (t, i), _ = E.picks(p, 60); z = (days[t] >= X.TWO[X.NEW][0]) & (days[t] < X.TWO[X.NEW][1]) & (t + 61 < 700)
        self.assertTrue(np.isnan(g[0])); self.assertTrue(np.allclose(g[1:400], 1.5)); self.assertTrue(np.allclose(g[401:700], 1.875)); self.assertTrue(np.isnan(g[700:]).all()); v = r[Q.FULL]; Dv = G.dividends(b); x = np.array([float(E.price(b, a + 61, j) / E.price(b, a + 1, j)) - X.COST - .15 * (Dv[a + 61, j] - Dv[a + 1, j]) for a, j in zip(t[z], i[z])]) * g[t[z] + 1] / g[t[z] + 61] - 1
        self.assertAlmostEqual(v[G.POUNDS][X.NEW]["net"], x.mean(), places=5); self.assertEqual(v[G.POUNDS][X.NEW]["trades"], int(z.sum())); c = SimpleNamespace(AC=np.array([[10.], [10.2], [10.2], [10.302]]), PX=np.array([[10.], [10.], [10.], [10.]])); np.testing.assert_allclose(G.dividends(c)[:, 0], [0, .02, .02, .03])



@unittest.skipIf(D is None, "未安裝研究用套件")
class Safe(Sample):
    """第四十四至四十八輪。"""
    panel = Guard.panel if D is not None else None

    def test_waiting_for_the_planned_day(self):
        """賣出之後留作現金，下一次買入的日子與持有滿日數的戶口一樣；第一批買賣的結果不變；持有時間的比例計算正確。"""
        pn, p = self.panel(), self.pool(); go = lambda **k: Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20, **k); full, soon, late = go(), go(take=.02), go(take=.02, wait=True); day = lambda x: sorted(int(t) for t, *_ in x[1] if t + 20 < pn.T)                 # 最後未滿日數的不比較
        self.assertEqual(day(late), day(full)); self.assertGreater(len(soon[1]), len(late[1]) * 1.3); self.assertEqual(late[1][0], soon[1][0]); self.assertTrue(any(x[1] - x[0] < 20 for x in late[1])); self.assertEqual(set(np.diff(day(late))), {10})
        a = go(ways=lambda *a: G.sales(*a, .02, .01), wait=True); self.assertEqual(day(a), day(full)); v, log = late; quiet = [d for d in range(330, 700) if not any(x[0] <= d < x[1] for x in log) and not any(x[1] == d for x in log)]; self.assertTrue(quiet); np.testing.assert_allclose([v[d - 300] for d in quiet], [v[d - 301] for d in quiet])
        r = Y.look(pn, p.short, p.can, None, str(self.b.days[300]), 10, False, 1, busy=True, hold=20, take=.02, wait=True); self.assertAlmostEqual(r["busy"], sum(x[1] - x[0] for x in log) / (2 * len(v))); self.assertNotIn("busy", Y.look(pn, p.short, p.can, None, str(self.b.days[300]), 10, False, 1, hold=20))

    def test_daily_results_match_the_forward_test(self):
        """最低 2 隻、同一範圍平均、最低五分之一，與虛擬交易的計法相同；調換公司等於調換紀錄。"""
        with mock.patch.object(K, "FIRST", str(self.b.days[280])):
            p = self.pool(); x = S.Daily(p); good, (w, v, f, qw, qv) = x.run(); t = int(np.flatnonzero(good)[37]); can = p.can[t] & np.isfinite(p.y[60][t]); i = np.flatnonzero(can)[np.argsort(p.short[t][can])[:2]]; y = p.y[60][t, i] - X.COST; self.assertAlmostEqual(v[t], y.mean()); self.assertAlmostEqual(w[t], (y > 0).mean())
            z, _ = E.touch(self.b, np.array([t, t]), i, .04, 20); self.assertAlmostEqual(qv[t], z.mean() - Q.FREE, places=6); self.assertAlmostEqual(x.pool[1][t], p.y[60][t][can].mean() - X.COST); self.assertAlmostEqual(x.pool[0][t], (p.y[60][t][can] > X.COST).mean())
            every = self.b.full[t] & np.isfinite(p.short[t]) & np.isfinite(p.y[60][t]); low = K.place(-p.short[t:t + 1], every[None])[0] > .8; self.assertAlmostEqual(f[t], p.y[60][t][every & low].mean() - p.y[60][t][every].mean()); firms = np.r_[np.random.default_rng(1).permutation(240), 240]; other = SimpleNamespace(**p.__dict__); other.short = p.short[:, firms]; q = x.run(firms); np.testing.assert_allclose(q[1][2][good][:50], S.Daily(other).run()[1][2][good][:50])
            m = self.b.AC[:, self.b.spy].astype(float); np.testing.assert_array_equal(x.up[199:], m[199:] > pd.Series(m).rolling(200).mean().to_numpy()[199:])

    def test_one_year_of_forward_testing(self):
        """滿一年只計已經滿 60 日的 192 批；符合幾多項與逐日手算相同；完全冇分別的模型，真假機會各半。"""
        with mock.patch.object(K, "FIRST", str(self.b.days[280])), self.spans():
            p = self.pool(); x = S.Daily(p); res = x.run(); t, k, n = x.judge(res, "任何時候都買，持有 60 日", 1); good, (w, v, f, *_) = res; a = int(t[25]); z = np.arange(a, a + 192); z = z[good[z]]; self.assertEqual(n, 3); self.assertEqual(k[25], int(w[z].mean() > x.pool[0][z].mean()) + int(v[z].mean() > x.pool[1][z].mean()) + int(f[z].mean() > 0)); self.assertEqual(t[0], x.first); self.assertLess(t[-1] + 252, len(x.days))
            t, k, n = x.judge(res, "短炒參考版本", 1); z = np.arange(t[9], t[9] + 232); z = z[good[z]]; qw, qv = res[1][3:]; self.assertEqual((n, k[9]), (4, int(qw[z].mean() >= .6) + int(qv[z].mean() > 0) + int(qw[z].mean() > x.pool[2][z].mean()) + int(qv[z].mean() > x.pool[3][z].mean())))
            r = S.power(p, 3)["任何時候都買，持有 60 日"]["滿 1 年"]; self.assertEqual(r["開始日數目"], len(x.judge(res, "任何時候都買，持有 60 日", 1)[0])); self.assertTrue(0 <= r[S.FAKE] <= 1); self.assertAlmostEqual(r["全部符合之後，是真的機會"], r[S.TRUE] / (r[S.TRUE] + r[S.FAKE]))

    def test_crash_and_lots(self):
        """大跌市：隨機買入，大市低於 200 日線就不買新的。整批：每批平均後才判斷賺蝕。"""
        b, pn = self.b, self.panel(); pn.full, pn.grid = b.full, lambda v: K.place(D.roll(b.R, 60).std().to_numpy(), b.full); first = str(b.days[300])
        with tempfile.TemporaryDirectory() as path, mock.patch.object(R, "Panel", lambda *_: pn), mock.patch.dict(S.CRASH, {"2008": (first, "2100-01-01")}):
            np.save(f"{path}/r_vol60.npy", np.zeros(1)); r = S.crash(path, "2008", 6)
        can = b.full & K.moving(b.AC) & (pn.grid(0) <= .5); d = []
        for s in range(6):
            v, _ = Y.ladder(pn, np.random.default_rng(s).random(can.shape), can, None, 300, 30); v = v[29:] / v[29]; d.append((v / np.maximum.accumulate(v) - 1).min())
        self.assertAlmostEqual(r["任何時候都買"]["drawdown"], np.mean(d)); self.assertAlmostEqual(r["任何時候都買"]["worst_tenth"], np.quantile(d, .1)); self.assertGreater(r["只投入一半資金"]["drawdown"], r["任何時候都買"]["drawdown"]); low = S.under(pn); _, log = Y.ladder(pn, self.S[0], can, None, 300, 30, stop=low); self.assertFalse(low[[x[0] - 1 for x in log]].any())
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); g = p.group(60); r = S.batch(p, 4); v = S.lots(g, g.short, 5, .01, b.days >= K.FIRST); t = int(np.flatnonzero(np.isfinite(v))[11]); i = np.flatnonzero(g.can[t])[np.argsort(g.short[t][g.can[t]])[:5]]; self.assertAlmostEqual(v[t], g.y[t, i].mean() - .01)
            x = r[f"持有 60 日｜{S.BATCH}"][X.NEW]; z = (b.days >= X.TWO[X.NEW][0]) & (b.days < X.TWO[X.NEW][1]); q = S.lots(g, g.short, 2, X.COST, b.days >= b.days[280])[z]; q = q[np.isfinite(q)]; self.assertAlmostEqual(x["net_win"], (q > 0).mean()); self.assertAlmostEqual(x["net"], q.mean()); self.assertEqual(x["days"], len(q)); self.assertEqual(len(r), 11)

    def test_seven_numbers(self):
        """七個數字與逐日直接計算相同；滿一年只計已經有結果的日子；完全跟住沽空比例升跌的股票，相關係數是 1。"""
        with mock.patch.object(K, "FIRST", str(self.b.days[280])), self.spans():
            p = self.pool(); g = S.Gauge(p); res = g.values(); good, out = res; t = int(np.flatnonzero(good)[50]); i = np.flatnonzero(self.b.full[t] & np.isfinite(p.short[t]) & np.isfinite(p.y[60][t]) & np.isfinite(p.y[20][t])); s = p.short[t, i]; q = pd.Series(s).rank(pct=True).to_numpy(); u = pd.Series(-s).rank(pct=True).to_numpy()
            for j, h in ((0, 60), (1, 20)):
                y = p.y[h][t, i]; self.assertAlmostEqual(out[j][t], y[u > .8].mean() - y.mean()); self.assertAlmostEqual(out[j + 2][t], y[u > .8].mean() - y[q > .8].mean()); self.assertAlmostEqual(out[j + 4][t], -pd.Series(s).corr(pd.Series(y), method="spearman"), places=6)
            c = i[p.can[t, i]]; y = p.y[60][t]; self.assertAlmostEqual(out[6][t], y[c[np.argsort(p.short[t, c])[:20]]].mean() - y[c].mean()); d, v = g.yearly(res); z = np.arange(d[30], d[30] + 232); self.assertAlmostEqual(v[1][30], out[1][z[good[z]]].mean()); z = z[:192]; self.assertAlmostEqual(v[4][30], out[4][z[good[z]]].mean()); self.assertLess(d[-1] + 252, len(good))
            p.short = np.where(np.isfinite(p.y[60]), -p.y[60], p.short).astype(float); np.testing.assert_allclose(S.Gauge(p).values()[1][4][good], 1, atol=1e-6); r = S.gauge(self.pool(), 3); self.assertEqual(set(r), {*S.GAUGES, "verdict"})
        f = lambda a, b: {X.OLD: dict(power=a), X.NEW: dict(power=b)}; r = {n: f(.3, .3) for n in S.GAUGES} | {S.GAUGES[5]: f(.5, .4)}; self.assertEqual((S.quickest(r)["chosen"], S.quickest(r)["result"]), (S.GAUGES[5], "有改善，值得用新數據驗證")); self.assertEqual(S.quickest(r | {S.GAUGES[5]: f(.5, .399)})["result"], "保留現有做法")

    def test_rules_match_the_registration(self):
        """三個合格規則與登記相同。"""
        no, yes = "保留現有做法", "有改善，值得用新數據驗證"; g = lambda y, d, w=.7, q=.8, bad=0.: dict(yearly=y, drawdown=d, net_win=w, good_year=q, bad_year=bad); names = list(S.WAIT); base = {X.NOW: g(.18, -.32, .63, .78)}
        old = base | {n: g(.05, -.3, .69) for n in names} | {names[1]: g(.09, -.2, .69), names[2]: g(.2, -.2, .67)}; ok = g(.1, -.27, .68, .78) | {S.SAME: g(.09, -.27)}; new = lambda x: base | {n: x for n in names}; r = S.patient(old, new(ok)); self.assertEqual((r["chosen"], r["result"]), (names[1], yes))
        self.assertEqual([S.patient(old, new(x))["result"] for x in (ok | dict(drawdown=-.271), ok | dict(net_win=.679), ok | {S.SAME: g(.11, -.27)}, ok | dict(good_year=.77))], [no] * 4); self.assertIsNone(S.patient(base | {n: g(.3, -.33) for n in names}, new(ok))["chosen"])
        f = lambda a, b: {X.OLD: dict(net_win=a), X.NEW: b}; v = lambda w, n, p: dict(net_win=w, net=n, pool_win=p); now = {f"持有 60 日｜{S.BATCH}": f(.7, v(.62, .04, .6))}; many = {f"持有 60 日｜{k} 隻，免佣券商": f(.7 + k / 100, v(0, 0, 1)) for k in S.SIZES}; best = "持有 60 日｜20 隻，免佣券商"; go = lambda x: S.bundle(now | many | {best: f(.95, x)}); self.assertEqual((go(v(.65, .03, .64))["chosen"], go(v(.65, .03, .64))["result"]), (best, yes)); self.assertEqual([go(x)["result"] for x in (v(.649, .03, .6), v(.7, .0299, .6), v(.7, .04, .7))], [no] * 3)
        a, b, c, d = S.MIX; old = base | {a: g(.17, -.2, q=.93), b: g(.13, -.17, q=.927), c: g(.125, -.15, q=.92), d: g(.11, -.1, q=.99)}; ok = g(.1, -.2699, q=.8301, bad=-.0599); base[X.NOW] |= dict(bad_year=-.11); r = S.steady(old, base | {n: ok for n in S.MIX}); self.assertEqual((r["chosen"], r["result"]), (b, yes)); self.assertEqual([S.steady(old, base | {n: x for n in S.MIX})["result"] for x in (ok | dict(drawdown=-.271), ok | dict(good_year=.829), ok | dict(bad_year=-.061))], [no] * 3)



@unittest.skipIf(D is None, "未安裝研究用套件")
class Basket(Sample):
    """第五十至五十三輪。"""
    panel = Guard.panel if D is not None else None

    def test_missing_companies_come_back(self):
        """之後除牌的公司早年只有收市價：原本會篩走，更正之後會包括在內，用收市價買賣；資料齊全的市況不受影響。"""
        w = world(760, 240, 21); gone = np.arange(0, 240, 9)
        for k in ("AO", "AH", "AL", "DV"):
            x = getattr(w, k).copy(); x[:500, gone] = np.nan; setattr(w, k, x)
        old, new = D.prepare(w), B.whole(D.prepare(SimpleNamespace(**{k: v.copy() if isinstance(v, np.ndarray) else v for k, v in w.__dict__.items()}))); self.assertFalse(old.full[:500, gone].any()); self.assertTrue(new.full[300:500, gone].any()); np.testing.assert_array_equal(new.full, new.ok); np.testing.assert_allclose(new.AH[400, gone], new.AC[400, gone])
        t, i = np.full(3, 400), gone[:3]; x, held = E.touch(new, t, i, .02, 20)
        for n, j in enumerate(i):
            p = float(new.AC[401, j]); hit = [d for d in range(20) if new.trade[401 + d, j] and new.AC[401 + d, j] >= np.float32(p) * 1.02]; self.assertEqual(held[n], hit[0] + 1 if hit else 20)
        b = self.b; full = B.whole(D.prepare(world(760, 240, 21))); z = np.isfinite(b.AO) & np.isfinite(b.AH) & (b.DV > 0); np.testing.assert_array_equal(full.full[z], b.full[z]); self.assertFalse(b.full[~z].any()); z = np.isfinite(b.AH); np.testing.assert_array_equal(full.AH[z], b.AH[z]); p = self.pool(new); self.assertGreater(p.can[300:500, gone].sum(), 0); self.assertTrue(np.isfinite(p.y[60][400, gone]).all())

    def test_buying_days_and_industry_limit(self):
        """同日買幾隻不會重複；期滿的股票可以即時再買；同一行業不會超過上限。"""
        pn, p = self.panel(), self.pool(); kind = np.arange(240) % 4; kind = np.append(kind, 0); go = lambda spread=False, **k: Y.ladder(pn, p.short, p.can, kind, 300, 6, spread, 10, 60, fee="free", **k)[1]; same = lambda a, b: self.assertEqual([x[:3] for x in a], [x[:3] for x in b]); same(go(), go(starts=[6 * n for n in range(10)])); same(go(), go(True, most=99))
        a = go(**B.BUYS["一次過買 10 隻"]); days = sorted({int(x[0]) for x in a}); self.assertEqual(days, [300 + 60 * n for n in range(len(days))]); first = [x[2] for x in a if x[0] == 300]; s = np.where(p.can[299], p.short[299], np.inf); self.assertEqual(sorted(first), sorted(np.argsort(s)[:10].tolist()))
        s = np.where(p.can[359], p.short[359], np.inf); self.assertEqual(sorted(x[2] for x in a if x[0] == 360), sorted(np.argsort(s)[:10].tolist())); self.assertEqual({int(x[0]) for x in go(**B.BUYS["每 30 日買 5 隻"])} & set(range(300, 360)), {300, 330}); self.assertEqual({int(x[0]) for x in go(**B.BUYS["每 12 日買 2 隻"])} & set(range(300, 360)), {300, 312, 324, 336, 348})
        def most(log):
            return max(np.bincount([kind[x[2]] for x in log if x[0] <= d < x[1]]).max() for d in range(360, 640, 5))
        self.assertEqual(most(go(True, most=3)), 3); self.assertGreater(most(go()), 3)

    def test_whole_basket_by_hand(self):
        """整籃收市升到目標，下一個開市全部賣出並買下一籃；達不到就持有滿日數；收費買賣各一次。"""
        T = 200; AC = np.full((T, 12), 100.); AC[:, 1] = 100 + np.arange(T) * .5; pn = SimpleNamespace(AO=AC.copy(), AC=AC, trade=np.ones((T, 12), bool), T=T); score = np.tile(np.arange(12.), (T, 1)); can = np.ones((T, 12), bool); v, log = B.bundle(pn, score, can, 10, .05, 2, 60, .002)
        t, x, r = log[0]; gain = lambda a, b: (1 + AC[b, 1] / AC[a, 1]) / 2; d = next(d for d in range(10, 70) if gain(10, d) >= 1.05); self.assertEqual((t, x), (10, d + 1)); self.assertAlmostEqual(r, gain(10, d + 1) * .998 ** 2 - 1); self.assertEqual(log[1][0], d + 1); self.assertAlmostEqual(v[0], .998); self.assertAlmostEqual(v[d - 10], .998 * gain(10, d)); self.assertAlmostEqual(v[d + 1 - 10], (1 + r) * .998)
        v, log = B.bundle(pn, score, can, 10, 9., 2, 60, .002); self.assertEqual([x[:2] for x in log], [(10, 70), (70, 130), (130, 190)]); self.assertAlmostEqual(v[-1], np.prod([1 + x[2] for x in log]) * .998 * gain(190, 199)); can[:50] = False; self.assertEqual(B.bundle(pn, score, can, 10, 9., 2, 60)[1][0][0], 51)

    def test_thirty_years_of_insurance(self):
        """低於 200 日線：不買新的，或者全部賣出；三段時間各自由 1 計起。"""
        b, pn = self.b, self.panel(); pn.ok, pn.full, pn.grid = b.ok, b.full, lambda v: K.place(D.roll(b.R, 60).std().to_numpy(), b.ok); a, m, z = str(b.days[300]), str(b.days[500]), "2100-01-01"
        with tempfile.TemporaryDirectory() as path, mock.patch.object(R, "Panel", lambda *_: pn), mock.patch.object(B, "WHOLE", {"全段": ("1996-06-03", z), "後段": (m, z)}):
            np.save(f"{path}/r_vol60.npy", np.zeros(1)); pn.days = np.where(b.days < a, "1990-01-01", b.days); r = B.cover(path, 3)
        can = b.ok & K.moving(b.AC) & (pn.grid(0) <= .5); d = []
        for q in range(3):
            s = np.random.default_rng(q).random(can.shape, np.float32).astype(float); v, _ = Y.ladder(pn, s, can, None, 300 + q, 6, False, 10, 60, fee="free"); v = v[53:]; w = v[np.asarray(b.days)[300 + q + 53:] >= m]; d.append((w / np.maximum.accumulate(w) - 1).min())
        self.assertAlmostEqual(r["任何時候都買"]["後段"]["drawdown"], np.mean(d)); self.assertGreater(r["投入 50%"]["全段"]["drawdown"], r["任何時候都買"]["全段"]["drawdown"]); spy = b.AC[300:, b.spy].astype(float); self.assertAlmostEqual(r[B.MARKET]["全段"]["drawdown"], (spy / np.maximum.accumulate(spy) - 1).min())

    def test_rules_match_the_registration(self):
        g = lambda q, d: dict(good_year=q, drawdown=d); day, one, five, two = B.DAILY, "一次過買 10 隻", "每 30 日買 5 隻", "每 12 日買 2 隻"; f = lambda a, b, c: {day: g(.9, -.3), one: a, five: b, two: c}; ok, bad = g(.8801, -.3199), g(.9, -.3201)
        self.assertEqual(B.simplest(f(ok, ok, ok), f(bad, ok, ok))["chosen"], five); self.assertEqual(B.simplest(f(ok, ok, ok), f(ok, ok, ok))["chosen"], one); self.assertEqual(B.simplest(f(bad, bad, bad), f(ok, ok, ok))["result"], "保留現有做法"); self.assertEqual(B.simplest(f(ok, ok, ok), f(g(.8799, -.1), bad, ok))["chosen"], two)
        c = lambda a, b: ({day: g(.9, -.3), B.CAP: a}, {day: g(.8, -.35), B.CAP: b}); self.assertEqual(B.capped(*c(g(.9, -.2799), g(.8, -.3299)))["result"], "有改善，值得用新數據驗證"); self.assertEqual([B.capped(*c(*x))["result"] for x in ((g(.9, -.2801), g(.8, -.1)), (g(.9, -.1), g(.799, -.1)))], ["保留現有做法"] * 2)
        h = lambda w, y, d, q=.8, n=.03, p=.02: dict(net_win=w, yearly=y, drawdown=d, good_year=q, net=n, 隨便買=dict(net=p)); a, b, e = B.GOALS; old = {B.NONE: h(.7, .15, -.2), a: h(.9, .05, -.2), b: h(.8, .16, -.2), e: h(.749, .9, -.2)}; new = lambda x: {B.NONE: h(.7, .15, -.3), b: x}; r = B.bundled(old, new(h(.7501, .15, -.3))); self.assertEqual((r["chosen"], r["result"]), (b, "有改善，值得用新數據驗證"))
        self.assertEqual([B.bundled(old, new(x))["result"] for x in (h(.749, .15, -.3), h(.8, .149, -.3), h(.8, .15, -.3, .79), h(.8, .15, -.3, .8, .02, .02))], ["保留現有做法"] * 4)



@unittest.skipIf(D is None, "未安裝研究用套件")
class Goal(Sample):
    """第五十四至五十七輪。"""
    panel = Guard.panel if D is not None else None

    @staticmethod
    def flat(T=240, n=30):
        AC = np.full((T, n), 100.); return SimpleNamespace(AO=AC.copy(), AC=AC, trade=np.ones((T, n), bool), T=T, days=np.arange(T)), np.tile(np.arange(float(n)), (T, 1)), np.ones((T, n), bool)

    def test_one_basket_is_the_registered_method(self):
        """一籃、沒有止蝕的時候，與第五十三輪的程式完全相同；每日計的結果與戶口的每一籃相同。"""
        pn, p = self.panel(), self.pool()
        for goal, hold in ((.03, 60), (9., 60), (.015, 20)):
            for start in (300, 317):
                (a, la), (b, lb) = B.bundle(pn, p.short, p.can, start, goal, hold=hold), J.crew(pn, p.short, p.can, start, goal, hold=hold); np.testing.assert_allclose(a, b, rtol=1e-12); np.testing.assert_allclose(la, lb, rtol=1e-12)
                ts, x = J.every(pn, p.can, {"a": (goal, None)}, pn.days[250], p.short, hold=hold, draws=3); at = {t: n for n, t in enumerate(ts)}; n = 0
                for t, e, r in lb:
                    if t - 1 in at:
                        self.assertAlmostEqual(x[at[t - 1], 0, 0, 0], r, places=6); self.assertEqual(x[at[t - 1], 0, 1, 0], e - t); n += 1
                self.assertGreater(n, 3)
        spans = {"全部": ("1900-01-01", "2100-01-01")}
        with mock.patch.object(K, "FIRST", str(pn.days[300])):
            old = B.daily(p, spans=spans)["10 隻，升 3% 就賣"]["全部"]
        way = {"a": (.03, None)}; can = p.can & np.isfinite(p.y[60]); ts, x = J.every(pn, can, way, pn.days[300], p.short); new = J.tell(pn, ts, x, way, spans, 60)["a"]["全部"]
        for k in old:
            self.assertAlmostEqual(old[k], new[k], places=6, msg=k)

    def test_stop_fading_goal_and_teams_by_hand(self):
        """跌到界線就在下一個開市賣出；目標按已持有日數降低；分幾籃時各自滾存，不買其他籃子持有的股票。"""
        pn, s, can = self.flat(); pn.AC[15:, :10] = 94.; pn.AO[15:, :10] = 94.; v, log = J.crew(pn, s, can, 10, stop=-.05); self.assertEqual(log[0][:2], (10, 16)); self.assertAlmostEqual(log[0][2], .94 * .998 ** 2 - 1); self.assertEqual(J.crew(pn, s, can, 10)[1][0][:2], (10, 70)); self.assertEqual(J.crew(pn, s, can, 10, stop=-.0601)[1][0][:2], (10, 70))
        pn, s, can = self.flat(); pn.AC[12:, :10] = 101.5; pn.AO[12:, :10] = 101.5; log = J.crew(pn, s, can, 10, goal=J.FADE)[1]; self.assertEqual(log[0][:2], (10, 51)); self.assertAlmostEqual(log[0][2], 1.015 * .998 ** 2 - 1)            # 第 41 日收市（買入日是第 1 日）起，目標是 1%
        pn.AC[12:, :10] = pn.AO[12:, :10] = 102.5; self.assertEqual(J.crew(pn, s, can, 10, goal=J.FADE)[1][0][:2], (10, 31)); pn.AC[12:, :10] = pn.AO[12:, :10] = 103.5; self.assertEqual(J.crew(pn, s, can, 10, goal=J.FADE)[1][0][:2], (10, 13)); self.assertEqual([len(J.FADE), J.FADE[19], J.FADE[20], J.FADE[39], J.FADE[40]], [60, .03, .02, .02, .01])
        pn, s, can = self.flat(); pn.AC[60:, 5:10] = pn.AO[60:, 5:10] = 104.; v, log = J.crew(pn, s, can, 10, k=5, n=2, gap=30); self.assertEqual([x[:2] for x in log[:3]], [(10, 70), (40, 61), (61, 121)]); self.assertAlmostEqual(v[0], .5 + .5 * .998); self.assertAlmostEqual(v[31], .998); self.assertAlmostEqual(v[50], .5 * .998 * (1 + 1.04))
        w = np.random.default_rng(3).random((240, 30)); seen = []; real = np.argpartition
        with mock.patch.object(J.np, "argpartition", lambda a, k: seen.append((a, real(a, k)[:k])) or real(a, k)):
            log = J.crew(pn, w, can, 10, k=5, n=3, gap=20)[1]
        self.assertEqual(sum(np.isinf(a).sum() == 10 for a, _ in seen), len(seen) - 2); self.assertEqual([np.isinf(a).sum() for a, _ in seen[:3]], [0, 5, 10])

    def test_account_and_yearly_table(self):
        pn, p = self.panel(), self.pool(); f = str(pn.days[300]); a, b = J.account(pn, p.short, p.can, f, 4), B.account(pn, p.short, p.can, f, .03, 4); [self.assertAlmostEqual(a[k], b[k]) for k in b]
        v, log = J.crew(pn, p.short, p.can, 300, k=5, n=2, gap=30); c = J.account(pn, p.short, p.can, f, 1, k=5, n=2, gap=30); w = v[30:] / v[30]; self.assertAlmostEqual(c["drawdown"], (w / np.maximum.accumulate(w) - 1).min()); self.assertAlmostEqual(c["end"], w[-1] - 1); self.assertAlmostEqual(c["net_win"], np.mean([x[2] > 0 for x in log]))
        ts = np.arange(300, 306); x = np.zeros((6, 1, 2, 3)); x[:, 0, 0, 0] = [.03, .02, -.04, .01, .02, -.02]; x[:, 0, 0, 1:] = [[.01, -.01]] * 6; x[:, 0, 1] = 7; r = J.tell(pn, ts, x, {"a": 0}, {"z": (str(pn.days[300]), str(pn.days[304]))}, 1)["a"]["z"]; self.assertEqual((r["days"], r["held"]), (4, 7.)); self.assertAlmostEqual(r["net_win"], .75); self.assertAlmostEqual(r["net"], .005); self.assertAlmostEqual(r["luck_win"], .5); self.assertAlmostEqual(r["luck"], 0.); self.assertAlmostEqual(r["gain"], .02); self.assertAlmostEqual(r["loss"], -.04)

    def test_rules_match_the_registration(self):
        q = lambda w, n: dict(net_win=w, net=n); none, a, b, c = (f"10 隻，{n}" for n in J.QUICKS if n != "升 3% 就賣"); self.assertEqual(J.pick_quick({none: q(.9, .9), a: q(.8, .001), b: q(.7, .003), c: q(.699, .01)}), b); self.assertEqual(J.pick_quick({none: q(.9, .9), a: q(.65, .001), b: q(.6, .003), c: q(.5, .01)}), a)
        s = lambda y, d: dict(yearly=y, drawdown=d); x, y, z = list(J.STOPS)[1:]; self.assertEqual(J.pick_team({J.ONE: s(.1, -.4), "b": s(.09, -.3)}), "b"); self.assertEqual(J.pick_stop({J.FREE_FALL: s(.1, -.5), x: s(.0899, -.1), y: s(.0901, -.3), z: s(.1, -.4)}), y); self.assertEqual(J.pick_stop({J.FREE_FALL: s(.1, -.5), x: s(.08, -.1)}), J.FREE_FALL)
        t = list(J.TEAMS)[1]; day = lambda w, n, l: dict(net_win=w, net=n, luck=l); acc = lambda y, d, g, w=.8: dict(yearly=y, drawdown=d, good_year=g, net_win=w); best = dict(quick="k", teams=t, stops=x)
        make = lambda k=(.7, .004, .003), ka=(.1, -.2, .8), tt=(.1, -.3, .9, .79), ss=(.0901, -.2799, .5, .75): dict(quick={"k": day(*k)}, quick_account={"k": acc(*ka), J.QUICK: acc(.1, -.2, .8)}, teams={J.ONE: acc(.1, -.3, .9), t: acc(*tt)}, stops={J.FREE_FALL: acc(.1, -.3, .9), x: acc(*ss)}); yes, no = "有改善，值得用新數據驗證", "保留現有做法"; j = lambda **k: {n: v["result"] for n, v in J.judge(best, make(), make(**k)).items()}
        self.assertEqual(j(), dict(quick=yes, teams=yes, stops=yes))
        for k in ((.699, .004, .003), (.7, -.001, -.002), (.7, .003, .003)):
            self.assertEqual(j(k=k), dict(quick=no, teams=yes, stops=yes))
        for k in ((.099, -.2, .8), (.1, -.2, .799)):
            self.assertEqual(j(ka=k)["quick"], no)
        for k in ((.1, -.3, .899, .8), (.1, -.301, .9, .8), (.1, -.3, .9, .789)):
            self.assertEqual(j(tt=k), dict(quick=yes, teams=no, stops=yes))
        for k in ((.0899, -.2799, .5, .75), (.0901, -.2801, .5, .75), (.0901, -.2799, .5, .749)):
            self.assertEqual(j(ss=k), dict(quick=yes, teams=yes, stops=no))
        self.assertEqual(J.judge(best | dict(teams=J.ONE, stops=J.FREE_FALL), make(), make())["teams"]["result"], no)



@unittest.skipIf(D is None, "未安裝研究用套件")
class Cost(Goal):
    """第五十八至六十輪。"""
    test_one_basket_is_the_registered_method = test_stop_fading_goal_and_teams_by_hand = test_account_and_yearly_table = test_rules_match_the_registration = None

    def test_keeping_the_same_share_costs_nothing(self):
        """到期時最低的仍然是同一隻：繼續持有，只付一次買入收費；預設做法照舊每次付兩邊。"""
        pn, s, can = self.flat(); pn.AC = 100 * 1.001 ** np.arange(240.)[:, None] * np.ones(30); pn.AO, pn.PX, pn.last = pn.AC.copy(), pn.AC, np.full(30, 239); grow = lambda a, b: 1.001 ** (b - a)
        go = lambda **k: Y.ladder(pn, s, can, None, 10, 6, False, 1, 20, fee=(.002, 0.), again=True, **k); (a, la), (b, lb) = go(), go(keep=True); one = a[0] / .998; self.assertAlmostEqual(b[-1], one * .998 * grow(10, 239)); n = len(la); self.assertEqual(n, 11); self.assertAlmostEqual(a[-1], one * .998 ** (2 * n + 1) * grow(10, 239)); self.assertEqual([x[:3] for x in la], [x[:3] for x in lb]); np.testing.assert_allclose(b, one * .998 * 1.001 ** np.arange(230))
        half = Y.ladder(pn, s, can, None, 10, 6, False, 1, 20, fee=(.002, 0.), again=True, keep=True, part=np.full(240, .5))[0]; w = one * .5; self.assertAlmostEqual(half[-1], one - w * 1.002 + w * grow(10, 239)); np.testing.assert_allclose(Y.ladder(pn, s, can, None, 10, 6, False, 3, 20, fee="free")[0], Y.ladder(pn, s, can, None, 10, 6, False, 3, 20, fee=(.002, 0.))[0])
        w = np.random.default_rng(5).random((240, 30)); x, y = (Y.ladder(pn, w, can, None, 10, 2, False, 3, 20, fee=(.002, 0.), again=True, keep=q) for q in (False, True)); moved = {(q[0], q[2]) for q in x[1]}; self.assertEqual(sum((q[1], q[2]) in moved for q in x[1]) == 0, np.allclose(x[0], y[0]))

    def test_changing_baskets_keeps_the_overlap(self):
        """不保留的時候與第五十三輪相同；保留的時候只有離開及新加入的股票付收費。"""
        pn, p = self.panel(), self.pool()
        for goal, hold in ((.03, 60), (9., 20)):
            (a, la), (b, lb) = J.crew(pn, p.short, p.can, 300, goal, hold=hold), C.swap(pn, p.short, p.can, 300, goal, hold=hold, keep=False); np.testing.assert_allclose(a, b, atol=1e-5); np.testing.assert_allclose([x[:3] for x in la], [x[:3] for x in lb], atol=1e-5)
        pn, s, can = self.flat(); s[60:] = np.abs(np.arange(30) - 9.6); pn.AC[40:, :5], pn.AO[40:, :5] = 90., 90.; pn.AC[40:, 5:10], pn.AO[40:, 5:10] = 110., 110.; v, log = C.swap(pn, s, can, 10, 9.); self.assertEqual([x[:2] for x in log], [(10, 70), (70, 130), (130, 190)]); self.assertEqual([x[3] for x in log], [5, 10, 10])
        one = .998 / 10; keep, out = 5 * one * 1.1, 5 * one * .9 * .998; self.assertAlmostEqual(log[0][2], keep + out - 1); after = keep + out * .998; self.assertAlmostEqual(v[60], after); self.assertAlmostEqual(v[-1], after); self.assertAlmostEqual(log[1][2], after / (keep + out) - 1); self.assertAlmostEqual(log[2][2], 0.)
        v, log = C.swap(pn, s, can, 10, .5, keep=False); self.assertEqual([x[3] for x in log], [0, 0, 0]); self.assertAlmostEqual(v[-1], .998 ** 7)
        pn, s, can = self.flat(400); s[60:] = np.abs(np.arange(30) - 9.6); pn.AC[40:, :5], pn.AO[40:, :5] = 90., 90.; pn.AC[40:, 5:10], pn.AO[40:, 5:10] = 110., 110.; r = C.basket(pn, s, can, 10, 1, goal=9.); self.assertAlmostEqual(r["kept"], 55 / 60); self.assertAlmostEqual(r["net_win"], 0.); self.assertEqual(r["trades"], 6)

    def test_strength_by_hand(self):
        x = np.arange(40.)[None] + 1; can = np.ones((1, 40), bool); self.assertAlmostEqual(C.strength(x, can)[0], (20.5 - 4.5) / 19.5); y = x.copy(); y[0, :8] -= 10; self.assertAlmostEqual(C.strength(y, can)[0], (20.5 + 5.5) / 19.5); can[0, 30:] = False; self.assertTrue(np.isnan(C.strength(x, can)[0]))
        z = np.arange(10.); self.assertEqual(C.thirds(z, 5).tolist(), [-1] * 5 + [2] * 5); self.assertEqual(C.thirds(-z, 5)[-1], 0); self.assertEqual(C.thirds(np.array([1., 2, 3, 4, 2.5]), 4)[-1], 1); self.assertEqual(C.thirds(np.array([1., np.nan, 3, 4, 2.5]), 4)[-1], -1)
        d = np.array([1., 2, 3, 0, 1, 2, 5, 5]); a, b = np.arange(8) < 3, (np.arange(8) >= 3) & (np.arange(8) < 6); r = C.contrast(d, a, b, 1); self.assertAlmostEqual(r["gap"], 1.); self.assertAlmostEqual(r["t"], 1 / np.sqrt(2 / 3))

    def test_cost_rules_match_the_registration(self):
        f = lambda y, g, d: dict(yearly=y, good_year=g, drawdown=d); make = lambda *x: {C.EXCHANGE: {"a": dict(before=f(.1, .8, -.3), after=f(*x))}}; ok = (.1031, .7901, -.3099); go = lambda x, y: C.settle(make(*x), make(*y))["a"]["result"]; self.assertEqual(go(ok, ok), "採用")
        for bad in ((.1029, .8, -.3), (.2, .7899, -.3), (.2, .8, -.3101)):
            self.assertEqual({go(ok, bad), go(bad, ok)}, {C.KEEP})
        g = lambda a, t, w: {"強減弱，20 日": dict(gap=a, t=t), "最強三分之一": dict(win=w), "全部": dict(win=.7)}; go = lambda x, y: C.picky({X.OLD: g(*x), X.NEW: g(*y)})["result"]; self.assertEqual(go((.01, 2., 0), (.01, 1.5, .7301)), "只在訊號強的日子買"); self.assertEqual({go(*x) for x in (((.01, 1.99, 0), (.01, 1.5, .8)), ((.01, 2., 0), (.01, 1.49, .8)), ((.01, 2., 0), (.01, 1.5, .7299)), ((-.01, 2., 0), (.01, 1.5, .8)))}, {C.KEEP})


if __name__ == "__main__":
    unittest.main()
